"""Re-open and export one immutable revision; never self-sign or publish a board."""
from pathlib import Path
import base64,json,zipfile,uuid,datetime,hashlib,subprocess,shutil,os,sys
from transaction import binding
from output_paths import copy_project
from native import read
from native_drc import cli,CODE,uuid as doc_uuid,compare_exports,summarize
from crosscheck import audit
from bom import inventory
from skill_finish_stage import checked,script,sha
from pcb_visual import collect_visual

GERBER_CODE=CODE.replace('return {sch,pcb,source,layout};','''
const file = await eda.pcb_ManufactureData.getGerberFile('EasyECO-stage-evidence');
if (!file || typeof file.arrayBuffer !== 'function') throw Error('native Gerber file unavailable');
const bytes = new Uint8Array(await file.arrayBuffer());
if (!bytes.length || bytes.length > 32*1024*1024) throw Error('invalid Gerber byte count');
const abc='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
let gerber='';
for(let i=0;i<bytes.length;i+=3){const a=bytes[i],b=bytes[i+1]||0,c=bytes[i+2]||0;
 const v=(a<<16)|(b<<8)|c;gerber+=abc[(v>>18)&63]+abc[(v>>12)&63]+(i+1<bytes.length?abc[(v>>6)&63]:'=')+(i+2<bytes.length?abc[v&63]:'=');}
const doc=await eda.dmt_SelectControl.getCurrentDocumentInfo();
if(doc?.uuid!==board) throw Error('wrong board for manufacture evidence');
const padmap=[];
for(const p of await eda.pcb_PrimitiveComponent.getAll()){
 const pins=await p.getAllPins();
 padmap.push({ref:p.getState_Designator(),id:p.getState_PrimitiveId(),footprint:p.getState_Footprint(),pads:pins.map(z=>({pin:String(z.getState_PadNumber()),net:z.getState_Net(),x:z.getState_X(),y:z.getState_Y(),layer:z.getState_Layer()}))});
}
const flylines=await eda.pcb_Document.getRatlines();
return {sch,pcb,source,layout,gerber,size:bytes.length,padmap,flylines};
''')


def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_new(path,data):
    with path.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)


def saved_netlist(board,index):
    saved=read(index)['parts'];visual,_=collect_visual(board,saved);fallback=visual.get('device_fallback',{});resolved={k:dict(v) for k,v in saved.items()}
    # Only a real, uniquely resolved embedded DEVICE→FOOTPRINT binding may fill a missing Footprint.
    for ref,p in resolved.items():
        if p['footprint'] is None:
            row=fallback.get(ref,{});uid=row.get('footprint')
            if uid and row.get('device') and uid==visual.get('footprint_bindings',{}).get(ref) and uid in visual['footprints']:
                p['footprint']=uid
    return resolved,fallback


def coverage_differences(layout,saved):
    try:
        data=json.loads(layout);m={}
        for uid,c in data['components'].items():
            props=c['props'];ref=props['Designator']
            if ref in m: raise ValueError('duplicate native PCB reference: '+ref)
            m[ref]=(uid,props.get('Unique ID'),props.get('Footprint'),{str(k):v['net'] for k,v in c['pinInfoMap'].items()})
        differences=[]
        for ref in sorted(set(saved)|set(m)):
            if ref not in saved or ref not in m:differences.append(dict(ref=ref,field='coverage',saved=ref in saved,native=ref in m));continue
            a=saved[ref];uid,uidprop,fp,pins=m[ref]
            if uid!=uidprop:differences.append(dict(ref=ref,field='uid',native=uid,props=uidprop))
            if fp!=a['footprint']:differences.append(dict(ref=ref,field='footprint',native=fp,saved=a['footprint']))
            for pin in sorted(set(pins)|set(a['pins'])):
                if pins.get(pin)!=a['pins'].get(pin):differences.append(dict(ref=ref,pin=pin,field='net',native=pins.get(pin),saved=a['pins'].get(pin)))
        return differences
    except Exception as e:return [dict(field='parse',error=str(e))]

def native_export(index,files,board,pages,stage):
    # Unique stage-local copy. No user session, no C-drive temporary project.
    root=stage/('native-evidence-'+uuid.uuid4().hex);root.mkdir()
    copy=root/'copy'/index.name;copy_project(index.parent,copy.parent)
    tmp=root/'Temp';tmp.mkdir()
    env=dict(os.environ,TEMP=str(tmp),TMP=str(tmp),PYTHONDONTWRITEBYTECODE='1')
    exe=shutil.which('lceda-pro')
    if not exe:raise OSError('official lceda-pro missing')
    def call(*args):
        proc=subprocess.run([exe,*map(str,args)],cwd=root,env=env,capture_output=True,input=b'',timeout=200)
        r=json.loads(proc.stdout)
        if proc.returncode or r.get('ok') is not True:raise ValueError(str(r.get('error'))[:900])
        return r['value']
    code=root/'native-export.js';code.write_text(GERBER_CODE,encoding='utf-8')
    if binding(copy)!=files:raise ValueError('native evidence copy mismatch')
    args=dict(board=doc_uuid(board,'PCB'),pages=[doc_uuid(p,'SCH_PAGE') for p in pages]);start=utc()
    session=call('open','--path',str(copy),'--mode','offline','--headless');sid=str(session['sessionId'])
    try:
        if Path(session['path']).resolve()!=copy.resolve() or session.get('headless') is not True: raise ValueError('unexpected native session')
        raw=call('invoke','--session',sid,'--timeout','160000','--args',json.dumps(args),'--code-file',code)
    finally:call('session','close','--session',sid)
    after=binding(copy)
    if binding(index)!=files or after!=files:raise ValueError('source or reopened design changed; no same-revision proof')
    native_netlist=dict(source=raw.pop('source'),layout=raw.pop('layout'))
    write_new(root/'native-netlists.json',native_netlist)
    saved,fallback=saved_netlist(board,index)
    try:exports=compare_exports(native_netlist['source'],native_netlist['layout'],saved)
    except Exception as exc:exports=dict(error=str(exc),coverage_differences=coverage_differences(native_netlist['layout'],saved))
    exports['embedded_device_fallback']=fallback
    try:
        orig,reopened=audit(index),audit(copy)
        readback=dict(pcb_equal=read(index)==read(copy),schematic_equal=orig['schematic']==reopened['schematic'],bom_equal=inventory(index)==inventory(copy))
    except Exception as exc:readback=dict(error=str(exc))
    padmap=raw.pop('padmap'); flylines=raw.pop('flylines');write_new(root/'native-component-pad-map.json',padmap)
    pad_errors=[]
    if not isinstance(padmap,list) or not padmap:pad_errors.append('missing authoritative component pad map')
    else:
        known=read(index)['parts'];mapped={q['ref']:q for q in padmap}
        if len(mapped)!=len(padmap) or set(mapped)!=set(known):pad_errors.append('native pin map identity mismatch')
        for ref in set(mapped)&set(known):
            part=known[ref];pins={str(q['pin']):q.get('net') or '' for q in mapped[ref]['pads']}
            if pins!={str(k):v or '' for k,v in part['pins'].items()}:pad_errors.append('native pin map differs: '+ref)
    nfly=flylines.get('total') if isinstance(flylines,dict) else len(flylines) if isinstance(flylines,list) else None
    if type(nfly) is not int or nfly<0:pad_errors.append('unknown native flyline count')
    data=base64.b64decode(raw.pop('gerber'),validate=True)
    if raw.pop('size')!=len(data):raise ValueError('Gerber byte length mismatch')
    cam=root/'native-gerber.zip'
    with cam.open('xb') as f:f.write(data)
    with zipfile.ZipFile(cam) as z:
        names=z.namelist();
        if not names or z.testzip() is not None:raise ValueError('invalid Gerber archive')
        for n in names:
            if Path(n).is_absolute() or '..' in Path(n).parts:raise ValueError('unsafe Gerber archive entry')
    report=dict(design_files=files,reopened_files=after,changed_on_open=[],documents=args,results=raw,readback=readback,netlists=exports)
    try:report['summary']=summarize(report)
    except Exception as exc:report['summary']=dict(clean=False,error=str(exc))
    report['flylines']=nfly;report['pad_map_errors']=pad_errors;report['raw_flylines']=flylines
    write_new(root/'native-drc.json',report)
    receipt=dict(start_utc=start,end_utc=utc(),design_files=files,pcb_sha256=sha(board),gerber_sha256=sha(cam),netlists_sha256=sha(root/'native-netlists.json'),drc_sha256=sha(root/'native-drc.json'),pad_map_sha256=sha(root/'native-component-pad-map.json'),component_count=len(padmap),pad_count=sum(len(q['pads']) for q in padmap),flylines=nfly,gerber_members=names,scope='fresh offline native export, no independent release decision')
    write_new(root/'capture-receipt.json',receipt)
    return cam,report,receipt,root


def both_side_legend(cam,root):
    """Actual Gerber dark/clear composed ink vs mask, not text bounding boxes."""
    from itertools import groupby
    from shapely import union_all
    from shapely.geometry import Polygon
    from shapely.strtree import STRtree
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_cam import parse
        def geometry(data):
            rows=parse(data);result=Polygon()
            for dark,group in groupby(rows,key=lambda x:x[0]):
                compound=union_all([g for _,g in group]);result=result.union(compound) if dark else result.difference(compound)
            if not result.is_valid:raise ValueError('invalid composed legend/mask')
            return result
        out={}
        with zipfile.ZipFile(cam) as z:
            for side,mask,ink in (('top','.GTS','.GTO'),('bottom','.GBS','.GBO')):
                files=[]
                for ext in (mask,ink):
                    match=[n for n in z.namelist() if Path(n).suffix.upper()==ext]
                    if len(match)!=1:raise ValueError('missing/ambiguous '+ext)
                    files.append(match[0])
                openings,legend=[geometry(z.read(n)) for n in files]
                if openings.is_empty:raise ValueError('no mask openings '+side)
                out[side]=dict(mask=files[0],legend=files[1],mask_area_mm2=openings.area,ink_area_mm2=legend.area,overlap_mm2=legend.intersection(openings).area,minimum_separation_mm=None if legend.is_empty else legend.distance(openings),scope='actual composed Gerber geometry only; not ownership, font legibility, drill, board-edge or assembly clearance')
        return out
    finally:sys.path.remove(str(root/'scripts'))

def cam_face_preview(cam,root,dest):
    """Actual manufacturing geometry SVG views, explicit board side/mirror.

    The preview displays copper, exposed copper through mask, actual ink and
    board-outline geometry. It is not an assembled image or drill proof.
    """
    from itertools import groupby
    from shapely import union_all
    from shapely.geometry import Polygon
    from xml.sax.saxutils import escape
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_cam import parse
        def geometry(data):
            result=Polygon()
            for dark,group in groupby(parse(data),key=lambda x:x[0]):
                compound=union_all([g for _,g in group]);result=result.union(compound) if dark else result.difference(compound)
            if not result.is_valid:raise ValueError('invalid Gerber composed geometry')
            return result
        def paths(g,mirror,x0,x1):
            if g.is_empty:return ''
            if g.geom_type not in ('Polygon','MultiPolygon','GeometryCollection'):raise ValueError('non-polygon rendered Gerber')
            if g.geom_type!='Polygon':return ' '.join(paths(q,mirror,x0,x1) for q in g.geoms)
            rings=[g.exterior,*g.interiors];out=[]
            for ring in rings:
                pts=[((x0+x1-x) if mirror else x,-y) for x,y in ring.coords]
                out.append('M '+' L '.join(f'{x:.5f},{y:.5f}' for x,y in pts)+' Z')
            return ' '.join(out)
        out={}
        with zipfile.ZipFile(cam) as z:
            def item(exts):
                names=[n for n in z.namelist() if Path(n).suffix.upper() in exts]
                if len(names)!=1:raise ValueError('ambiguous/missing Gerber '+str(exts))
                return geometry(z.read(names[0])),names[0]
            edge,edge_name=item({'.GKO','.GML'});
            if edge.is_empty:raise ValueError('empty board outline')
            x0,y0,x1,y1=edge.bounds;w,h=x1-x0,y1-y0
            if not (w>0 and h>0):raise ValueError('invalid board outline')
            margin=1.;vb=(x0-margin,-y1-margin,w+2*margin,h+2*margin+3)
            for side,c,m,l,mirror in [('top','.GTL','.GTS','.GTO',False),('bottom','.GBL','.GBS','.GBO',True)]:
                copper,cname=item({c});mask,mname=item({m});legend,lname=item({l});surface=copper.intersection(mask)
                if copper.is_empty or mask.is_empty:raise ValueError('missing copper or mask '+side)
                layers=[(copper,'#337f91'),(surface,'#e9b968'),(legend,'#fff6d8'),(edge,'#a6b4cd')]
                header=f'{side.upper()} Gerber PHYSICAL FACE · '+('mirrored x' if mirror else 'native x')+' · '+sha(cam)[:16]
                svg=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]} {vb[1]} {vb[2]} {vb[3]}" width="1600" height="{1600*vb[3]/vb[2]:.0f}"><title>{escape(header)}</title><rect x="{vb[0]}" y="{vb[1]}" width="{vb[2]}" height="{vb[3]}" fill="#122630"/>']
                for g,colour in layers:svg.append(f'<path fill="{colour}" fill-rule="evenodd" d="{paths(g,mirror,x0,x1)}"/>')
                svg.append(f'<text x="{x0}" y="{-y0+2.5}" font-size="1.1" fill="#fff">{escape(header)}</text></svg>')
                f=dest/f'gerber-{side}-physical.svg'
                with f.open('x',encoding='utf8') as stream:stream.write(''.join(svg))
                out[side]=dict(path=str(f),sha256=sha(f),gerber_sha256=sha(cam),direction='bottom physical x-mirror' if mirror else 'top physical native x',layers=[cname,mname,lname,edge_name],scope='actual Gerber geometry; no drill or component-body rendering')
        return out
    finally:sys.path.remove(str(root/'scripts'))

def cam_connectivity(board,cam,padmap,root):
    """Independent algorithmic CAM copper/drill graph for supported through-hole stack.

    No inferred connectivity from net names or projection. Does not replace
    independently reviewed source/manifest, assembly or analog return review.
    """
    import re,math
    from itertools import groupby
    from collections import defaultdict
    from shapely import union_all
    from shapely.geometry import Polygon,Point
    from shapely.strtree import STRtree
    from native import records
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_cam import parse
        from teardrop_review import rows,members
        live=rows(board)
        def geom(data):
            result=Polygon()
            for pos,group in groupby(parse(data),key=lambda x:x[0]):
                shape=union_all([g for _,g in group]);result=result.union(shape) if pos else result.difference(shape)
            if not result.is_valid or result.is_empty:raise ValueError('empty or invalid copper layer')
            return list(result.geoms) if result.geom_type=='MultiPolygon' else [result]
        def drill(data):
            # Exact decimal metric EasyEDA Excellon only; slots/inch/modal
            # coordinates use another adapter rather than silent approximation.
            txt=data.decode('ascii');tools={};active=None;out=[]
            if 'METRIC,LZ,0000.00000' not in txt or 'G90' not in txt:raise ValueError('unsupported drill units/format')
            for line in txt.splitlines():
                line=line.strip()
                if not line or line.startswith(';') or line in ('M48','METRIC,LZ,0000.00000','%','G05','G90','M30'):continue
                m=re.fullmatch(r'T(\d+)C([0-9]+(?:\.[0-9]+)?)',line)
                if m:tools[m[1]]=float(m[2]);continue
                m=re.fullmatch(r'T(\d+)',line)
                if m:active=m[1];continue
                m=re.fullmatch(r'X(-?\d+(?:\.\d+)?)Y(-?\d+(?:\.\d+)?)',line)
                if m and active in tools:out.append((float(m[1]),float(m[2]),tools[active]));continue
                raise ValueError('unsupported drill operation '+line)
            return out
        with zipfile.ZipFile(cam) as z:
            copper_members=members(z,live); copper={layer:geom(z.read(n)) for layer,n in copper_members.items()}
            drills={n:drill(z.read(n)) for n in z.namelist() if n.lower().endswith('.drl')}
            if not drills:raise ValueError('missing drill data')
            pth=[];npth=[]
            for n,data in drills.items():
                if 'NPTH' in n.upper():npth+=data
                elif 'PTH' in n.upper():pth+=data
                else:raise ValueError('ambiguous drill plating '+n)
            pth=list(set(pth));npth=list(set(npth))
        parent={};trees={}
        for l,arr in copper.items():
            trees[l]=STRtree(arr)
            for i,g in enumerate(arr):parent[l,i]=(l,i)
        def find(a):
            while parent[a]!=a:parent[a]=parent[parent[a]];a=parent[a]
            return a
        def join(a,b):parent[find(a)]=find(b)
        def hits(l,p,r=0.003):return [(l,int(i)) for i in trees[l].query(p.buffer(r)) if copper[l][i].distance(p)<=r]
        issues=defaultdict(list);anchors=[];expected_pth=[];mapped={}
        for t,k,b in records(board,'PCB'):
            if t=='VIA':
                if b.get('viaType','NORMAL')!='NORMAL' or b.get('unusedInnerLayers') or b.get('startLayer') or b.get('endLayer'):raise ValueError('blind/buried via unsupported')
                expected_pth.append((b['centerX']*.0254,b['centerY']*.0254,k,'via'))
                anchors.append((k,b.get('netName') or '',b['centerX']*.0254,b['centerY']*.0254,list(copper)))
        for c in padmap:
            for p in c['pads']:
                name=c['ref']+'.'+str(p['pin']);net=p.get('net') or '';x=p['x']*.0254;y=p['y']*.0254;l=p['layer'];ls=list(copper) if l==12 else [l]
                if l==12:expected_pth.append((x,y,name,'pad'))
                if not set(ls)<=set(copper):issues['unknown_pad_layer'].append(name);continue
                anchors.append((name,net,x,y,ls));mapped[name]=net
        # Real drill coordinate matching; duplicate files are deduplicated only
        # when diameter and position match exactly. Distinct ambiguous hits fail.
        for x,y,name,kind in expected_pth:
            h=[q for q in pth if math.hypot(q[0]-x,q[1]-y)<=.003]
            if len(h)!=1:issues['missing_or_ambiguous_pth'].append([name,x,y,len(h)])
        for x,y,d in pth:
            matched=[q for q in expected_pth if math.hypot(q[0]-x,q[1]-y)<=.003]
            if len(matched)!=1:issues['unexpected_pth'].append([x,y,d,len(matched)])
            p=Point(x,y);ls=[]
            for l in copper:
                q=hits(l,p)
                if len(q)!=1:issues['pth_copper_missing_or_ambiguous'].append([x,y,l,len(q)])
                else:ls.extend(q)
            for a in ls[1:]:join(ls[0],a)
        roots=defaultdict(list);by_net=defaultdict(set)
        for name,net,x,y,ls in anchors:
            near=[]
            for l in ls:
                q=hits(l,Point(x,y))
                if len(q)!=1:issues['missing_or_ambiguous_anchor'].append([name,l,len(q)])
                else:near.extend(q)
            for a in near:
                rootid=find(a);roots[rootid].append((name,net));by_net[net].add(rootid)
        for rootid,arr in roots.items():
            nonempty={n for _,n in arr if n};empty=[name for name,n in arr if not n]
            if len(nonempty)>1 or (nonempty and empty):issues['cross_net_or_unnamed_shared_root'].append([list(sorted(nonempty)),empty,[name for name,n in arr]])
        for net,rs in by_net.items():
            if net and len(rs)>1:issues['split_nets'].append([net,len(rs)])
        occupied=set(roots);all_roots={find(a) for a in parent}
        if all_roots-occupied:issues['unanchored_copper_islands'].extend([list(a) for a in all_roots-occupied])
        for x,y,d in npth:
            for l,arr in copper.items():
                if any(arr[i].intersects(Point(x,y).buffer(d/2-.001)) for i in trees[l].query(Point(x,y).buffer(d/2))):issues['npth_copper_overlap'].append([l,x,y,d])
        return dict(pcb_sha256=sha(board),gerber_sha256=sha(cam),component_pad_anchors=len(mapped),native_pth_expected=len(expected_pth),actual_plated_drills=len(pth),actual_npth_drills=len(npth),layers={str(l):len(g) for l,g in copper.items()},network_count=len([n for n in by_net if n]),issues=dict(issues),scope='CAM geometry graph through-hole metric profile; no impedance, dielectric, solderability or independent signature')
    finally:sys.path.remove(str(root/'scripts'))

def run(index:Path,context:dict)->dict:
    issues=[];evidence={}
    try:
        index,files,board,pages,root=checked(index,context)
        evidence.update(index_binding=files,pcb_sha256=sha(board),skill_sha256=sha(root/'SKILL.md'))
        auth=context.get('authorization',{})
        if not all(auth.get(k) is True for k in ('native','native_offline','operate_copies')):
            return dict(status='blocked',issues=['native offline copy/export not authorized'],evidence=evidence)
        stage=Path(context['stage_dir']).resolve(strict=True)
        if stage==index.parent or index.parent in stage.parents:raise ValueError('stage cannot be within the input project directory')
        cam,report,receipt,evidence_dir=native_export(index,files,board,pages,stage)
        evidence.update(native_capture=receipt,native_report=report,artifact_dir=str(evidence_dir),gerber=str(cam))
        if not report['summary']['clean'] or report['flylines']!=0 or report['pad_map_errors']:issues.append('detailed native ERC/DRC, reopen or full dual netlist check not clean')
        names=receipt['gerber_members']; ext={Path(n).suffix.upper() for n in names}
        needed={'.GTL','.GBL','.GTS','.GBS','.GTO','.GBO','.GKO'}
        # Board-outline names vary; explicit absence is not converted to a pass.
        if not (needed-{'.GKO'}) <= ext or not ({'.GKO','.GML'} & ext):issues.append('missing copper, mask, legend or outline layers')
        drills=[n for n in names if any(x in n.lower() for x in ('drill','pth','npth')) and Path(n).suffix.lower() in ('.drl','.txt','.xln')]
        evidence['drill_members']=drills
        if not drills:issues.append('drill data not identified')
        for name,args in [('teardrop_review',(board,cam)),('board_preflight',(board,'--gerber',cam)),('silk_review',(board,'--cam',cam))]:
            evidence[name]=script(root,name,*args)
            if evidence[name].get('exit')!=0:issues.append(name+' reports candidates or unsupported geometry')
        try:
            evidence['both_side_legend']=both_side_legend(cam,root)
            if any(x['overlap_mm2']>1e-8 for x in evidence['both_side_legend'].values()):issues.append('actual Gerber silk/mask intersections')
        except Exception as exc:issues.append('unsupported actual both-side legend CAM: '+str(exc))
        try:evidence['gerber_physical_faces']=cam_face_preview(cam,root,evidence_dir)
        except Exception as exc:issues.append('actual Gerber face preview blocked: '+str(exc))
        try:
            evidence['cam_connectivity']=cam_connectivity(board,cam,json.loads((evidence_dir/'native-component-pad-map.json').read_text('utf8')),root)
            if evidence['cam_connectivity']['issues']:issues.append('actual CAM copper/drill graph findings')
        except Exception as exc:issues.append('CAM copper/drill graph unsupported: '+str(exc))
        # Must not accept a user-provided boolean/JSON as a reviewer identity.
        # Same-revision independent CAM graph (pads, plated/NPTH drill, shorts/opens,
        # islands, return paths), all four teardrop contact dispositions, actual
        # silk lettering & assembly and the human/agent blind review cannot be
        # auto-signed here. Emit the fully bound package for independent review.
        issues += ['independent same-revision copper/drill/net graph and both-side silk/assembly review required',
                   'independent blind reviewer decision required; automated export is not approval']
        if binding(index)!=files or sha(cam)!=receipt['gerber_sha256']:raise ValueError('evidence changed during review')
        hard=bool(not report['summary']['clean'] or report['flylines']!=0 or report['pad_map_errors'])
        return dict(status='blocked' if hard else 'needs_review',issues=issues,evidence=evidence,index=str(index))
    except Exception as e:return dict(status='blocked',issues=issues+[str(e)],evidence=evidence)
