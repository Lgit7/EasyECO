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

def native_export(index,files,board,pages,stage,*,precision_policy=None):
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
    text=GERBER_CODE;tool=None
    if precision_policy is not None:
        doc=call('doc','api','--class-name','PCB_ManufactureData','--method-name','getGerberFile')
        if 'integerNumber: 4, decimalNumber: 6' not in doc.get('example','') or '4:5' not in doc.get('remarks',''):
            raise ValueError('official native 4:6 export capability not documented')
        doctor=call('doctor')
        if doctor.get('connected') is not True or doctor.get('versionMatch') is not True or doctor.get('bridgeVersion')!='4.1.148.7025a4ca':
            raise ValueError('unverified official precision export authority')
        tool=dict(verified=True,bridge_version=doctor['bridgeVersion'],cli_sha256=sha(exe))
        write_new(root/'official-getGerberFile-doc.json',doc)
        needle="return {sch,pcb,source,layout,gerber,size:bytes.length,padmap,flylines};"
        if text.count(needle)!=1:raise ValueError('unrecognized native exporter body')
        additional="const file46=await eda.pcb_ManufactureData.getGerberFile('EasyECO-stage-evidence-4-6', false, 'mm', {integerNumber:4, decimalNumber:6});\nif(!file46 || typeof file46.arrayBuffer !== 'function') throw Error('official 4:6 Gerber unavailable');\nconst bytes46=new Uint8Array(await file46.arrayBuffer());\nif(!bytes46.length || bytes46.length>32*1024*1024) throw Error('invalid 4:6 archive');\nlet gerber46='';\nfor(let i=0;i<bytes46.length;i+=3){const a=bytes46[i],b=bytes46[i+1]||0,c=bytes46[i+2]||0;\n const v=(a<<16)|(b<<8)|c;gerber46+=abc[(v>>18)&63]+abc[(v>>12)&63]+(i+1<bytes46.length?abc[(v>>6)&63]:'=')+(i+2<bytes46.length?abc[v&63]:'=');}\nif ((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==board) throw Error('board changed in paired native export');\nreturn {sch,pcb,source,layout,gerber,size:bytes.length,padmap,flylines,gerber46,size46:bytes46.length};"
        text=text.replace(needle,additional)
    code=root/'native-export.js';code.write_text(text,encoding='utf-8')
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
    try:
        from native_authority import reconcile
        exports=reconcile(index,**native_netlist)
        for ref,atoms in exports["embedded_vias"].items():
            saved[ref]["pins"]={k:v for k,v in saved[ref]["pins"].items() if k not in atoms}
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
        known=saved;mapped={q['ref']:q for q in padmap}
        if len(mapped)!=len(padmap) or set(mapped)!=set(known):pad_errors.append('native pin map identity mismatch')
        for ref in set(mapped)&set(known):
            part=known[ref];pins={str(q['pin']):q.get('net') or '' for q in mapped[ref]['pads']}
            if pins!={str(k):v or '' for k,v in part['pins'].items()}:pad_errors.append('native pin map differs: '+ref)
    nfly=flylines.get('total') if isinstance(flylines,dict) else len(flylines) if isinstance(flylines,list) else None
    if type(nfly) is not int or nfly<0:pad_errors.append('unknown native flyline count')
    payload46=None
    if precision_policy is not None:
        payload46=base64.b64decode(raw.pop('gerber46'),validate=True)
        if raw.pop('size46')!=len(payload46):raise ValueError('4:6 Gerber byte length mismatch')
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
    if precision_policy is not None:
        from local_stage_progress import checkpoint
        checkpoint('native-capture',(cam,receipt['gerber_sha256']),
                   (root/'capture-receipt.json',sha(root/'capture-receipt.json')))
        from full_skill_precision_cam import produce
        report['precision_cam']=produce(index,cam,receipt,root,payload46,tool,precision_policy,opened_copy=copy,official_doc=root/'official-getGerberFile-doc.json')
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

def verified_pad_geometry(board,padmap,*,allow_slots=False):
    """Bind native API pad identity, location and layer to source plating.
    Do not join via a layer-12 pad unless proved to be a concentric round PTH.
    Slots have a separate strict CAM adapter, offset/special/NPTH are blockers.
    """
    import math
    from component_npth_cam import padmap_locators
    parts=read(board)['parts']
    if any(not p.get("pins") for p in parts.values()) or any(not c.get("pads") for c in padmap):
        padmap_locators(board,padmap)
    visual,_=collect_visual(board,parts)
    if visual['omitted'] or visual['missing_footprints']:raise ValueError('unknown exact physical pad geometry')
    physical={};fixed={}
    if any(not p.get('ref') or not p.get('pin') for p in visual['pads']):
        from native import records
        from skill_copper_stage import region_model
        from mechanical_copper import verified_visual_fixed
        _,outline=region_model(board)
        fixed=verified_visual_fixed(list(records(board,'PCB')),outline,visual['pads'])
    for p in visual['pads']:
        if p.get('id') in fixed and not p.get('ref') and not p.get('pin'):continue
        key=(p.get('ref'),str(p.get('pin')))
        physical.setdefault(key,[]).append(p)
    result={}
    for c in padmap:
        for p in c['pads']:
            key=(c['ref'],str(p['pin']));ps=physical.get(key,[])
            if len(ps)!=1 or key in result:raise ValueError('ambiguous saved/native pad identity '+str(key))
            q=ps[0];inst=q['instance'];x=q['x'];y=q['y']
            if inst['layer']==2:y=-y
            a=math.radians(inst['angle']);px=inst['x']+x*math.cos(a)-y*math.sin(a);py=inst['y']+x*math.sin(a)+y*math.cos(a)
            if math.hypot(px-p['x'],py-p['y'])*.0254>.003:raise ValueError('saved/native pad centre/mirror mismatch '+str(key))
            if (p.get('net') or '')!=(q.get('net') or ''):raise ValueError('saved/native physical pad net mismatch '+str(key))
            h=q.get('hole')
            if h:
                if q.get('plated') is not True:raise ValueError('unplated pad cannot join layers '+str(key))
                offset=bool(h.get('dx') or h.get('dy'))
                if offset and h.get('type')!='ROUND':raise ValueError('offset shaped hole requires exact adapter '+str(key))
                if p['layer']!=12 or q['layer']!=12 or min(h['width'],h['height'])<=0:raise ValueError('layer or hole geometry mismatch '+str(key))
                if h.get('type')=='ROUND' and abs(h['width']-h['height'])<=.001:
                    if offset:
                        from offset_round_drill import expected_round
                        dx,dy,d=expected_round(q)
                        result[key]=dict(plated=True,hole_mm=d,kind='round',center_mm=(dx,dy),offset_round=True,pad_center_mm=(px*.0254,py*.0254))
                    else:
                        result[key]=dict(plated=True,hole_mm=h['width']*.0254,kind='round',center_mm=(px*.0254,py*.0254))
                elif allow_slots and h.get('type')=='SLOT' and inst['layer']==1 and abs(h['width']-h['height'])>.001:
                    small,big=sorted((h['width'],h['height']))
                    theta=math.radians(inst['angle']+q['angle']+h['relative_angle']+(90 if h['height']>h['width'] else 0))
                    off=(big-small)*.0254/2.;xy=(px*.0254,py*.0254)
                    ends=tuple((xy[0]+sign*off*math.cos(theta),xy[1]+sign*off*math.sin(theta)) for sign in (-1,1))
                    result[key]=dict(plated=True,kind='slot',hole_mm=small*.0254,center_mm=xy,ends_mm=ends)
                else:raise ValueError('G85 slot or unsupported shaped hole requires separate exact CAM proof '+str(key))
            else:
                if p['layer'] not in (1,2) or q['layer'] not in (1,2):raise ValueError('unproved multilayer pad cannot join layers '+str(key))
                # Source pad may use layer-1 footprint on a mirrored instance.
                if p['layer']!=inst['layer']:raise ValueError('native/saved SMD side mismatch '+str(key))
                result[key]=dict(plated=False,hole_mm=None,kind='smd',center_mm=(px*.0254,py*.0254))
    if set(result)!=set(physical):raise ValueError('saved/native physical pad inventory differs')
    return result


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
        pad_geometry=verified_pad_geometry(board,padmap)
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
            if any(len(rows)!=len(set(rows)) for rows in drills.values()):raise ValueError('duplicate drill within actual file')
            pth=[];npth=[]
            for n,data in drills.items():
                if 'NPTH' in n.upper():npth+=data
                elif 'PTH' in n.upper():pth+=data
                else:raise ValueError('ambiguous drill plating '+n)
            pth=list(set(pth));npth=list(set(npth))
            fixed_mechanical={}
            from static_mechanical import objects
            raw=list(records(board,'PCB'))
            from milled_cutout import native_cutouts,verify_gko,verify_drills,verify_drill_members
            cuts=native_cutouts(raw);milling_proof=[]
            from rounded_outline import rounded as rounded_spec,verify_gko as verify_rounded_gko,verify_dark_shapes,verify_holes as verify_rounded_holes
            rounded=rounded_spec(raw);rounded_proof=None
            if rounded:
                if cuts:raise ValueError('combined rounded outer and internal milling unsupported')
                gko=z.read('Gerber_BoardOutlineLayer.GKO')
                rounded_proof=verify_rounded_gko(rounded,gko)
                rounded_proof['actual_copper_edge']={str(l):verify_dark_shapes(rounded,parse(z.read(n)),raw=z.read(n)) for l,n in copper_members.items()}
                verify_rounded_holes(rounded,pth+npth)
                rounded_proof['physical_holes_inside']=True
            if cuts:
                gko=z.read('Gerber_BoardOutlineLayer.GKO')
                from skill_copper_stage import region_model
                _,outline=region_model(board)
                border=union_all([o for polarity,o in parse(gko) if polarity])
                if border.is_empty or border.boundary.hausdorff_distance(outline.boundary)>.15:
                    raise ValueError('manufacturing/native board outline transform disagreement')
                milling_proof=verify_gko(cuts,gko,{l:union_all(g) for l,g in copper.items()},outline.bounds)
                from skill_copper_stage import drill_points
                strict_primary=drill_points(z.read('Drill_PTH_Through.DRL'))
                verify_drill_members(z,strict_primary,drill_points,bool(objects(raw)[1]))
                if set(strict_primary)!=set(pth):raise ValueError('independent plated drill inventory differs from primary')
                verify_drills(cuts,pth+npth)
            if objects(raw)[1]:
                from skill_copper_stage import region_model
                from mechanical_copper import verify_and_remove
                _,outline=region_model(board)
                if set(copper)!={1,2}:raise ValueError('fixed NPTH verification requires exactly two copper layers')
                files=[n for n in drills if 'NPTH' in n.upper()]
                if files!=['Drill_NPTH_Through.DRL']:raise ValueError('unresolved additional NON_PLATED drill file')
                physical,fixed_mechanical=verify_and_remove(raw,outline,z,{l:union_all(g) for l,g in copper.items()})
                if sorted(tuple(h['drill_mm']) for h in fixed_mechanical['holes'])!=sorted(npth):
                    raise ValueError('independent fixed NPTH inventory mismatch')
                copper={l:list(g.geoms) if g.geom_type=='MultiPolygon' else [g] for l,g in physical.items()}
        parent={};trees={}
        for l,arr in copper.items():
            trees[l]=STRtree(arr)
            for i,g in enumerate(arr):parent[l,i]=(l,i)
        def find(a):
            while parent[a]!=a:parent[a]=parent[parent[a]];a=parent[a]
            return a
        def join(a,b):parent[find(a)]=find(b)
        def hits(l,p,r=0.003):return [(l,int(i)) for i in trees[l].query(p.buffer(r)) if copper[l][i].distance(p)<=r]
        issues=defaultdict(list);anchors=[];expected_pth=[];mapped={};offset_round={}
        for t,k,b in records(board,'PCB'):
            if t=='VIA':
                if b.get('viaType','NORMAL')!='NORMAL' or b.get('unusedInnerLayers') or b.get('startLayer') or b.get('endLayer'):raise ValueError('blind/buried via unsupported')
                if b.get('holeDiameter',0)<=0 or b.get('viaDiameter',0)<=b['holeDiameter']:raise ValueError('invalid native via hole/annulus')
                expected_pth.append((b['centerX']*.0254,b['centerY']*.0254,k,'via',b['holeDiameter']*.0254))
                anchors.append((k,b.get('netName') or '',b['centerX']*.0254,b['centerY']*.0254,list(copper)))
        for c in padmap:
            for p in c['pads']:
                name=c['ref']+'.'+str(p['pin']);net=p.get('net') or '';x=p['x']*.0254;y=p['y']*.0254;l=p['layer'];ls=list(copper) if l==12 else [l]
                q=pad_geometry[c['ref'],str(p['pin'])]
                if l==12:
                    if q.get('offset_round'):
                        dx,dy=q['center_mm'];expected_pth.append((dx,dy,name,'pad',q['hole_mm']));offset_round[name]=q
                    else:expected_pth.append((x,y,name,'pad',q['hole_mm']))
                if not set(ls)<=set(copper):issues['unknown_pad_layer'].append(name);continue
                anchors.append((name,net,x,y,ls));mapped[name]=net
        # Real drill coordinate matching; duplicate files are deduplicated only
        # when diameter and position match exactly. Distinct ambiguous hits fail.
        from offset_round_drill import TOL_MM,complete_annulus
        def match(a,b,c,e):
            tol=TOL_MM if e[2] in offset_round else .003
            return math.hypot(a-e[0],b-e[1])<=tol and abs(c-e[4])<=tol
        for x,y,name,kind,diameter in expected_pth:
            h=[q for q in pth if match(*q,(x,y,name,kind,diameter))]
            if len(h)!=1:issues['missing_or_ambiguous_pth'].append([name,x,y,diameter,len(h)])
        for x,y,d in pth:
            matched=[q for q in expected_pth if match(x,y,d,q)]
            if len(matched)!=1:
                issues['unexpected_pth'].append([x,y,d,len(matched)])
                continue
            if any(math.hypot(x-a,y-b)<(d+c)/2 for a,b,c in npth):
                issues['plated_nonplated_drill_overlap'].append([x,y,d]);continue
            pt=Point(x,y);ls=[];complete=True;r=d/2+.015
            for l in copper:
                q=hits(l,pt)
                if len(q)!=1:
                    issues['pth_copper_missing_or_ambiguous'].append([x,y,l,len(q)]);complete=False
                elif matched[0][2] in offset_round and (hits(l,Point(*offset_round[matched[0][2]]['pad_center_mm']))!=q or not complete_annulus(copper[l][q[0][1]],(x,y,d))):
                    issues['offset_pth_annulus_or_pad_unproved'].append([x,y,d,l]);complete=False
                elif not all(copper[l][q[0][1]].covers(Point(x+r*math.cos(i*math.pi/8),y+r*math.sin(i*math.pi/8))) for i in range(16)):
                    issues['pth_annulus_unproved'].append([x,y,d,l]);complete=False
                else:ls.extend(q)
            # A missing/mismatched barrel is not a conductive graph edge.
            if complete and len(ls)==len(copper):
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
        return dict(pcb_sha256=sha(board),gerber_sha256=sha(cam),component_pad_anchors=len(mapped),native_pth_expected=len(expected_pth),actual_plated_drills=len(pth),actual_npth_drills=len(npth),layers={str(l):len(g) for l,g in copper.items()},network_count=len([n for n in by_net if n]),issues=dict(issues),fixed_mechanical_copper=fixed_mechanical,milled_cutouts=milling_proof,**({'physical_rounded_outline':rounded_proof} if rounded_proof else {}),scope='CAM geometry graph; source plated round hole diameter + actual matching drill + annular copper required; unsupported parts block; no impedance or independent signature')
    finally:sys.path.remove(str(root/'scripts'))

def match_all_drills(expected_round,expected_slots,actual_round,actual_slots,tolerance=.004):
    # A single manufactured hole cannot prove two source objects. No extra,
    # ambiguous, misplated, missing or wrong-diameter barrel is silently used.
    import math
    remaining=list(actual_round);round_map={}
    for name,x,y,d in expected_round:
        matches=[j for j,(a,b,c) in enumerate(remaining) if math.hypot(a-x,b-y)<tolerance and abs(c-d)<tolerance]
        if name in round_map or len(matches)!=1:raise ValueError('unmatched/ambiguous plated round drill '+name)
        round_map[name]=remaining.pop(matches[0])
    if remaining:raise ValueError('unmapped actual plated round drill')
    remaining_slots=list(actual_slots);slot_map={}
    for name,(a,b),d in expected_slots:
        matches=[j for j,(u,v,w) in enumerate(remaining_slots) if abs(w-d)<tolerance and min(max(math.dist(a,u),math.dist(b,v)),max(math.dist(a,v),math.dist(b,u)))<tolerance]
        if name in slot_map or len(matches)!=1:raise ValueError('unmatched/ambiguous G85 plated slot '+name)
        slot_map[name]=remaining_slots.pop(matches[0])
    if remaining_slots:raise ValueError('unmapped actual plated slot')
    return round_map,slot_map

def slot_cam_connectivity(index,board,cam,padmap_file,receipt,policy):
    """Fresh slot-aware physical graph proof, never fallback-by-assertion.
    Independently bind the exact native capture/pad map and source hole
    definitions to every actual Excellon drill and full saved copper graph.
    Rotated slots are only supported on the documented top-side through-hole
    subset; unknown/unplated/offset geometry and unsupported drill files block.
    """
    from collections import defaultdict
    import math
    from pcb_review import inspect_project
    from native_authority import embedded_vias
    from native import records
    from skill_copper_stage import cam_capture,region_model,drill_points
    from shapely.geometry import Point,LineString
    idx,files,pcb,_=inspect_project(index)
    cam=Path(cam);board=Path(board);padmap_file=Path(padmap_file)
    if pcb.resolve()!=board.resolve() or receipt.get('design_files')!=files or receipt.get('pcb_sha256')!=sha(board) or receipt.get('gerber_sha256')!=sha(cam) or receipt.get('pad_map_sha256')!=sha(padmap_file):
        raise ValueError('stale slot-aware native/CAM/physical pad-map binding')
    padmap=json.loads(padmap_file.read_text('utf8'))
    if receipt.get('component_count')!=len(padmap) or receipt.get('pad_count')!=sum(len(c['pads']) for c in padmap):raise ValueError('native receipt pad/component coverage mismatch')
    from component_npth_cam import padmap_locators,archive_members,NPTH,PTH,VIAS
    locators=padmap_locators(idx,padmap) if any(not c.get("pads") for c in padmap) else {}
    geom=verified_pad_geometry(board,padmap,allow_slots=True)
    expected_slots=[(r+'_'+p,v['ends_mm'],v['hole_mm']) for (r,p),v in geom.items() if v['kind']=='slot']
    if not expected_slots and not locators:raise ValueError('slot graph adapter requires actual source plated slot or verified component NPTH')
    if any(v.get('offset_round') for v in geom.values()):raise ValueError('mixed slot/offset-round geometry needs separate complete profile proof')
    expected_round=[(r+'_'+p,*v['center_mm'],v['hole_mm']) for (r,p),v in geom.items() if v['kind']=='round']
    saved,_=saved_netlist(board,idx);exported={}
    for c in padmap:
        ref=c['ref'];pins={str(p['pin']):p.get('net') or '' for p in c['pads']}
        if ref in exported or ref not in saved or len(pins)!=len(c['pads']):raise ValueError('ambiguous native physical component identity')
        if any(saved[ref]['pins'].get(k)!=n for k,n in pins.items()):raise ValueError('native physical component pin net mismatch '+ref)
        exported[ref]={'pins':pins}
    if set(saved)!=set(exported):raise ValueError('saved/native component inventory mismatch')
    embedded=embedded_vias(idx,saved,exported)
    source_vias=[]
    for t,i,v in records(board,'PCB'):
        if t!='VIA':continue
        if v.get('viaType','NORMAL')!='NORMAL' or v.get('unusedInnerLayers') or v.get('startLayer') or v.get('endLayer') or not 0<v.get('holeDiameter',0)<v.get('viaDiameter',0):
            raise ValueError('unsupported native plated via '+i)
        source_vias.append(('via:'+i,v['centerX']*.0254,v['centerY']*.0254,v['holeDiameter']*.0254))
    for ref,atoms in embedded.items():
        part=saved[ref]
        if part['layerId']!=1:raise ValueError('mirrored embedded via requires separate exact proof '+ref)
        a=math.radians(part['angle'])
        for name,atom in atoms.items():
            v=atom['via'];dx,dy=v['centerX'],v['centerY']
            if v.get('unusedInnerLayers') or v.get('startLayer') or v.get('endLayer'):raise ValueError('unsupported embedded plated via '+name)
            source_vias.append(('embedded:'+ref+'.'+name,(part['x']+dx*math.cos(a)-dy*math.sin(a))*.0254,(part['y']+dx*math.sin(a)+dy*math.cos(a))*.0254,v['holeDiameter']*.0254))
    expected_round+=source_vias
    with zipfile.ZipFile(cam) as z:
        names=[n for n in z.namelist() if n.lower().endswith('.drl')]
        allowed={PTH,VIAS}
        if locators:
            allowed.add(NPTH)
            if NPTH not in archive_members(z):
                raise ValueError("component NPTH release drill inventory missing")
        if len(set(names))!=len(names) or not {PTH}<=set(names) or not set(names)<=allowed:
            raise ValueError('unknown NPTH/other drill profile needs a separate complete slot-aware adapter')
        sl=[];rh=drill_points(z.read('Drill_PTH_Through.DRL'),sl)
        rounds,slots=match_all_drills(expected_round,expected_slots,rh,sl)
        if 'Drill_PTH_Through_Via.DRL' in names:
            vslots=[];vr=drill_points(z.read('Drill_PTH_Through_Via.DRL'),vslots)
            if vslots:raise ValueError('supplemental via file contains an unexpected slot')
            vrmap,_=match_all_drills(source_vias,[],vr,[])
            if vrmap!={name:rounds[name] for name,*_ in source_vias}:raise ValueError('supplemental plated via drill inventory differs from main file')
    model,outline=region_model(board)
    graph,copper,_,_=cam_capture(idx,cam,policy,outline,
        projection_binding={"design_files":receipt["design_files"],"gerber_sha256":receipt["gerber_sha256"]})
    # The independent physical proof must span the complete same source and
    # actual copper. No topology success if a count or full graph is missing.
    if set(copper)!={1,2} or graph.get('probe_pins')!=len(geom) or graph.get('components')!=len(saved) or graph.get('plated_holes')!=len(rounds) or graph.get('via_count')!=len(source_vias) or graph.get('embedded_vias')!=sum(map(len,embedded.values())):
        raise ValueError('slot-aware CAM full pad/hole/via coverage mismatch')
    npth_proof=graph.get("component_mechanical_npth",{})
    npth_holes=npth_proof.get("holes",[])
    if locators:
        if (len(npth_holes)!=len(locators) or {h.get("ref") for h in npth_holes}!=set(locators)
            or npth_proof.get("conductive_graph_edges_from_npth")!=0
            or graph.get("probe_components")!=len(saved)-len(locators)
            or npth_proof.get("main_plated_round_count")!=len(rounds)
            or npth_proof.get("main_plated_slot_count")!=len(slots)):
            raise ValueError("component NPTH and full electrical graph coverage differ")
    elif npth_proof:
        raise ValueError("unexpected component NPTH graph proof")
    slotgraph=graph.get('plated_slots',{})
    def cs(m):return {k:(tuple(sorted(tuple(x) for x in val[:2])),val[2]) for k,val in m.items()}
    if cs(slotgraph)!=cs(slots):raise ValueError('slot-aware CAM graph did not bind every exact plated slot')
    for name,(x,y,d) in rounds.items():
        if not all(g.covers(Point(x,y).buffer(d/2+.015,quad_segs=16)) for g in copper.values()):
            raise ValueError('actual plated round annulus not covered on both sides '+name)
    for name,(a,b,d) in slots.items():
        if not all(g.covers(LineString([a,b]).buffer(d/2+.015,quad_segs=16)) for g in copper.values()):
            raise ValueError('actual plated slot annulus not covered on both sides '+name)
    # Data errors are blockers, real graph issues stay explicit findings.
    findings={}
    if 'shorts' not in graph or 'splits' not in graph or set(graph.get('orphan_area_mm2',{}))!={'1','2'}:
        raise ValueError('incomplete actual slot-aware graph result')
    if graph['shorts']:findings['cross_net_or_unnamed_shared_root']=graph['shorts']
    if graph['splits']:findings['split_nets']=graph['splits']
    floating={l:v for l,v in graph['orphan_area_mm2'].items() if type(v) not in (int,float) or not math.isfinite(v) or v<0 or v>1e-8}
    if floating:findings['unanchored_copper_area_mm2']=floating
    if graph.get('ground_pads',0)>0 and graph.get('ground_root_count')!=1:findings['ground_roots']=graph.get('ground_root_count')
    if binding(idx)!=files or sha(cam)!=receipt['gerber_sha256'] or sha(board)!=receipt['pcb_sha256'] or sha(padmap_file)!=receipt['pad_map_sha256']:
        raise ValueError('slot-aware evidence changed during proof')
    return dict(graph,pcb_sha256=sha(board),gerber_sha256=sha(cam),pad_map_sha256=sha(padmap_file),
                component_pad_anchors=len(geom),native_pth_expected=len(rounds)+len(slots),actual_plated_drills=len(rounds)+len(slots),actual_npth_drills=len(npth_holes),
                source_round_drills=rounds,source_slot_drills=slots,issues=findings,
                scope='fresh independent slot-aware topology proof; source plating/geometry, exact native pad map, actual full Excellon and both-side annulus graph; no electrical return, thermal, visual or manufacturing approval')


def reference_projection_capture(index,board,cam,receipt,policy,connectivity,*,capture_directory,stage_directory):
    """Fresh final capture, not earlier copper/finish reference projection.

    Additional diagnostic for the existing two-layer single-GND Skill model.
    Keep the independent release copper/drill graph as authority; neither
    geometric projection nor attribution establishes electrical return.
    """
    import math
    from skill_finish_exec import capture_binding
    from skill_copper_stage import cam_capture,region_model
    def need(ok,msg):
        if not ok:raise ValueError("release reference projection: "+msg)
    idx,files,pcb=capture_binding(index,cam,receipt)
    need(Path(pcb).resolve()==Path(board).resolve(),"different final PCB")
    root=Path(cam).resolve(strict=True).parent
    stage=Path(stage_directory).resolve(strict=True)
    need(root==Path(capture_directory).resolve(strict=True) and root.parent==stage,
         "actual capture is not the current release stage export directory")
    # The trusted release exporter wrote this receipt and these raw native
    # records in its one fresh capture directory. Never compute a new receipt
    # from whatever artifacts happen to be found alongside a prior board.
    def exact_capture():
        capture_binding(idx,cam,receipt)
        need(json.loads((root/'capture-receipt.json').read_text('utf8'))==receipt,"different native capture receipt")
        for name,key in (('native-component-pad-map.json','pad_map_sha256'),
                         ('native-netlists.json','netlists_sha256'),('native-drc.json','drc_sha256')):
            need(sha(root/name)==receipt.get(key),"native capture artifact mismatch: "+name)
    exact_capture()
    native=json.loads((root/'native-drc.json').read_text('utf8'))
    padmap=json.loads((root/'native-component-pad-map.json').read_text('utf8'))
    drc=native.get('results',{}).get('pcb',{})
    need(native.get('design_files')==files==native.get('reopened_files') and
         native.get('changed_on_open')==[] and
         native.get('summary',{}).get('unchanged_readback') is True and
         native.get('pad_map_errors')==[] and type(native.get('flylines')) is int and native['flylines']==0 and
         type(receipt.get('flylines')) is int and receipt['flylines']==0 and
         drc.get('state')=='passed' and type(drc.get('totalCount')) is int and drc['totalCount']==0 and
         type(drc.get('failedItems')) is int and drc['failedItems']==0 and drc.get('violations')==[],
         "fresh native PCB, pad or connectivity readback not clean")
    need(isinstance(padmap,list) and bool(padmap) and type(receipt.get('component_count')) is int and
         receipt['component_count']==len(padmap) and type(receipt.get('pad_count')) is int and
         receipt['pad_count']>0 and receipt['pad_count']==sum(len(c['pads']) for c in padmap),"native pad map receipt mismatch")
    # Do not use the projection parser as a replacement for the separate
    # final source/plating/pad/drill/NPTH/full-component graph.
    need(isinstance(connectivity,dict),"missing independent final CAM connectivity")
    ordinary_layers=(set(connectivity.get('layers',{}))=={'1','2'} and
                     all(type(v) is int and v>0 for v in connectivity['layers'].values()))
    # The verified slot adapter uses the full physical graph's copper areas
    # and exact G85/round drill maps instead of component-count-by-layer.
    from component_npth_cam import padmap_locators
    locators=padmap_locators(idx,padmap) if any(not c.get("pads") for c in padmap) else {}
    slot_layers=(isinstance(connectivity.get('source_slot_drills'),dict)
                 and (bool(connectivity['source_slot_drills']) or bool(locators))
                 and isinstance(connectivity.get('source_round_drills'),dict) and
                 set(connectivity.get('copper_area_mm2',{}))=={'1','2'} and
                 all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in connectivity['copper_area_mm2'].values()))
    need(connectivity.get('pcb_sha256')==receipt['pcb_sha256'] and
         connectivity.get('gerber_sha256')==receipt['gerber_sha256'] and connectivity.get('issues')=={} and
         connectivity.get('component_pad_anchors')==receipt['pad_count'] and
         type(connectivity.get('actual_plated_drills')) is int and
         connectivity.get('native_pth_expected')==connectivity['actual_plated_drills'] and
         (ordinary_layers or slot_layers),
         "independent final CAM connectivity missing, stale or not clean")
    critical=policy.get('critical_nets',[])
    from reference_ground import single_reference
    reference=single_reference(policy)
    need(policy.get('ground_nets')==[reference] and isinstance(critical,list) and bool(critical) and
         all(type(n) is str and bool(n) for n in critical) and len(set(critical))==len(critical),
         "unsupported final reference-net policy")
    model,outline=region_model(pcb)
    need(set(model['copper_layers'])=={1,2},"unsupported final copper-layer scope")
    graph,_,_,_=cam_capture(idx,cam,policy,outline,
        projection_binding={"design_files":receipt['design_files'],"gerber_sha256":receipt['gerber_sha256']})
    need(graph.get('reference_net','GND')==reference and graph.get('shorts')==[] and graph.get('splits')=={} and graph.get('ground_root_count')==1 and
         graph.get('components')==receipt['component_count'] and graph.get('probe_pins')==receipt['pad_count'] and
         type(graph.get('plated_holes')) is int and isinstance(graph.get('plated_slots'),dict) and
         graph['plated_holes']+len(graph['plated_slots'])==connectivity['actual_plated_drills'] and
         set(graph.get('orphan_area_mm2',{}))=={'1','2'} and
         all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1e-8 for v in graph['orphan_area_mm2'].values()),
         "opposite-plane projection physical graph is incomplete or conflicts with final topology")
    if locators:
        proof=graph.get("component_mechanical_npth",{})
        holes=proof.get("holes",[])
        need(proof==connectivity.get("component_mechanical_npth")
             and len(holes)==len(locators) and {h.get("ref") for h in holes}==set(locators)
             and connectivity.get("actual_npth_drills")==len(locators)
             and proof.get("conductive_graph_edges_from_npth")==0
             and graph.get("probe_components")==receipt["component_count"]-len(locators),
             "final independent mechanical NPTH proof differs")
    if slot_layers:
        need(graph['plated_slots']==connectivity.get('plated_slots') and
             set(graph['plated_slots'])==set(connectivity['source_slot_drills']) and
             graph['plated_holes']==len(connectivity['source_round_drills']),
             "final slot/round inventory differs from independent slot proof")
    proj=graph.get('reference_projection')
    need(isinstance(proj,dict) and set(proj)==set(critical),"critical projection inventory mismatch")
    for row in proj.values():
        ks=('length_mm','opposite_ground_projection_mm','uncovered_mm','near_pth_mm','away_from_pth_mm')
        need(all(k in row and type(row[k]) in (int,float) and math.isfinite(row[k]) and row[k]>=0 for k in ks),
             "invalid final projection measurement")
        need(abs(row['length_mm']-row['opposite_ground_projection_mm']-row['uncovered_mm'])<=1e-8 and
             abs(row['near_pth_mm']+row['away_from_pth_mm']-row['uncovered_mm'])<=1e-8,
             "final projection uncovered length does not conserve measurement")
    exact_capture()
    return dict(pcb_sha256=receipt['pcb_sha256'],gerber_sha256=receipt['gerber_sha256'],
                design_files=files,pad_map_sha256=receipt['pad_map_sha256'],graph=graph,
                scope='fresh independent final CAM geometric reference projection only; no impedance, load, thermal or manufacturing approval',
                electrical_return_verified=False,manufacturing_approval=False)


def milled_legend(board,cam,root):
    from native import records
    from milled_cutout import native_cutouts,verify_archive_legend
    cuts=native_cutouts(list(records(board,'PCB')))
    if not cuts:return []
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_cam import parse
        with zipfile.ZipFile(cam) as z:
            return verify_archive_legend(cuts,z,parse)
    finally:sys.path.remove(str(root/'scripts'))

def rounded_final_outline(board,cam,root):
    """Independent final actual Gerber manufacturing contour, both surface
    faces and all actual drill openings. No fabricated manufacturing release.
    """
    from native import records
    from rounded_outline import rounded as rounded_spec,verify_gko,verify_dark_shapes,verify_holes
    from skill_copper_stage import drill_points
    from mechanical_copper import drill_parse
    spec=rounded_spec(list(records(board,'PCB')))
    if not spec:return None
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_cam import parse
        with zipfile.ZipFile(cam) as z:
            names=z.namelist()
            if len(names)!=len(set(names)):raise ValueError('ambiguous final rounded CAM member')
            outlines=[n for n in names if Path(n).suffix.upper() in ('.GKO','.GML')]
            if outlines!=['Gerber_BoardOutlineLayer.GKO']:raise ValueError('missing or multiple actual rounded manufacturing outline')
            proof=verify_gko(spec,z.read(outlines[0]))
            proof['actual_surface_geometry']={}
            for ext in ('.GTL','.GBL','.GTS','.GBS','.GTO','.GBO'):
                files=[n for n in names if Path(n).suffix.upper()==ext]
                if len(files)!=1:raise ValueError('missing/ambiguous actual rounded CAM face '+ext)
                raw=z.read(files[0]);result=verify_dark_shapes(spec,parse(raw),raw=raw)
                if ext in ('.GTL','.GBL','.GTS','.GBS') and not result['dark_objects']:
                    raise ValueError('empty actual rounded copper or mask opening '+ext)
                proof['actual_surface_geometry'][ext]=dict(result,member=files[0],member_sha256=hashlib.sha256(raw).hexdigest())
            members=[n for n in names if n.lower().endswith('.drl')]
            if 'Drill_PTH_Through.DRL' not in members or set(members)-{'Drill_PTH_Through.DRL','Drill_PTH_Through_Via.DRL','Drill_NPTH_Through.DRL'}:
                raise ValueError('unknown actual final rounded drill members')
            slots=[];holes=drill_points(z.read('Drill_PTH_Through.DRL'),slots)
            if 'Drill_PTH_Through_Via.DRL' in members and not set(drill_points(z.read('Drill_PTH_Through_Via.DRL')))<=set(holes):
                raise ValueError('actual final rounded via drill subset differs')
            npth=drill_parse(z.read('Drill_NPTH_Through.DRL')) if 'Drill_NPTH_Through.DRL' in members else []
            verify_holes(spec,holes+npth,slots)
            proof.update(pcb_sha256=sha(board),final_archive_sha256=sha(cam),physical_holes_inside=True,actual_round_drill_count=len(holes)+len(npth),actual_slot_count=len(slots))
        return proof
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
        from full_skill_precision_cam import enabled,MODE
        if context.get('precision_cam_scope') is not None:evidence['precision_cam_scope']=context['precision_cam_scope']
        if context.get('precision_cam_stage_binding') is not None:evidence['precision_cam_stage_binding']=context['precision_cam_stage_binding']
        use_precise=enabled(context,index)
        cam,report,receipt,evidence_dir=native_export(index,files,board,pages,stage,**({'precision_policy':context['policy']} if use_precise else {}))
        evidence.update(native_capture=receipt,native_report=report,artifact_dir=str(evidence_dir),gerber=str(cam))
        if use_precise:
            precision=report.get('precision_cam',{})
            evidence['precision_cam_required']=MODE
            evidence['precision_cam']=precision
            if precision.get('status')!='complete':issues.append('fresh precise CAM evidence blocked: '+str(precision.get('hold_reason','missing')))
            if precision.get('status')=='complete':
                try:
                    path=Path(precision['review_archive'])
                    evidence['fs46_both_side_legend']=both_side_legend(path,root)
                    if any(x['overlap_mm2']>1e-8 for x in evidence['fs46_both_side_legend'].values()):issues.append('precise FS46 actual silk/mask intersections')
                    dest=evidence_dir/'derived-physical-faces';dest.mkdir()
                    faces=cam_face_preview(path,root,dest)
                    if set(faces)!={'top','bottom'}:raise ValueError('both real derived faces required')
                    for row in faces.values():
                        if row['gerber_sha256']!=precision['derived_archive_sha256']:raise ValueError('derived face hash mismatch')
                    from full_skill_precision_cam import bound47
                    bound47(precision)
                    evidence['fs46_physical_faces']=faces
                    from local_stage_progress import checkpoint,active
                    if active():checkpoint('release-fs46-faces',*((row['path'],row['sha256']) for row in faces.values()))
                except Exception as err:issues.append('fresh precise physical face evidence incomplete: '+str(err))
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
            if isinstance(evidence[name].get('result'),dict):
                from local_stage_progress import checkpoint,active
                if active():checkpoint('release-script-'+name,(board,receipt['pcb_sha256']),(cam,receipt['gerber_sha256']))
            if evidence[name].get('exit')!=0:issues.append(name+' reports candidates or unsupported geometry')
        try:
            evidence['both_side_legend']=both_side_legend(cam,root)
            if any(x['overlap_mm2']>1e-8 for x in evidence['both_side_legend'].values()):issues.append('actual Gerber silk/mask intersections')
        except Exception as exc:issues.append('unsupported actual both-side legend CAM: '+str(exc))
        try:
            ml=milled_legend(board,cam,root)
            if ml:evidence['milled_legend']=ml
        except Exception as exc:issues.append('actual milled-opening legend review unresolved: '+str(exc))
        try:
            rounded_final=rounded_final_outline(board,cam,root)
            if rounded_final:evidence['physical_rounded_outline_cam']=rounded_final
        except Exception as exc:issues.append('actual rounded board physical outline/faces unresolved: '+str(exc))
        try:
            evidence['gerber_physical_faces']=cam_face_preview(cam,root,evidence_dir)
            if set(evidence['gerber_physical_faces'])=={'top','bottom'}:
                from local_stage_progress import checkpoint,active
                if active():checkpoint('release-legacy-faces',*((row['path'],row['sha256']) for row in evidence['gerber_physical_faces'].values()))
        except Exception as exc:issues.append('actual Gerber face preview blocked: '+str(exc))
        try:
            captured_padmap=json.loads((evidence_dir/'native-component-pad-map.json').read_text('utf8'))
            if any(not c.get("pads") for c in captured_padmap):
                # Full native pad map + exact main PTH/slots + separately
                # verified NPTH, including a round-only locator board.
                evidence['cam_connectivity']=slot_cam_connectivity(index,board,cam,evidence_dir/'native-component-pad-map.json',receipt,context.get('policy',{}))
            else:
                evidence['cam_connectivity']=cam_connectivity(board,cam,captured_padmap,root)
            from local_stage_progress import checkpoint,active
            if active():checkpoint('release-physical-graph',(cam,receipt['gerber_sha256']),
                                   (evidence_dir/'native-component-pad-map.json',receipt['pad_map_sha256']))
            if evidence['cam_connectivity']['issues']:issues.append('actual CAM copper/drill graph findings')
        except Exception as exc:
            if 'G85' not in str(exc):
                issues.append('CAM copper/drill graph unsupported: '+str(exc))
            else:
                # Fresh release capture, not a reused copper-stage score. Only
                # a fully bound source/native/Excellon/annulus graph can clear
                # this one specific unsupported-slot topology check.
                evidence['round_cam_scope_blocker']=str(exc)
                try:
                    graph=slot_cam_connectivity(index,board,cam,evidence_dir/'native-component-pad-map.json',receipt,context.get('policy',{}))
                    evidence['slot_cam_check']=graph
                    evidence['cam_connectivity']=graph
                    if graph['issues']:issues.append('actual slot-aware CAM copper/drill graph findings')
                except Exception as error:
                    issues.append('CAM copper/drill graph unsupported: '+str(exc))
                    issues.append('slot CAM verification unavailable: '+str(error))
        policy=context.get("policy",{})
        names=policy.get("ground_nets")
        projection_required=isinstance(names,list) and len(names)==1 and bool(policy.get("critical_nets"))
        if projection_required:
            try:
                evidence["reference_projection_capture"]=reference_projection_capture(
                    index,board,cam,receipt,policy,evidence.get("cam_connectivity"),
                    capture_directory=evidence_dir,stage_directory=stage)
            except Exception as exc:
                issues.append("independent final reference projection unavailable: "+str(exc))
        if len(policy.get("ground_nets",[]))>1:
            try:
                from domain_copper import current as domain_current
                from skill_copper_stage import region_model,geom_commands,cam_capture
                evidence["domain_graph"]=domain_current(index,cam,context["policy"],region_model=region_model,geom_commands=geom_commands,cam_capture=cam_capture)
            except Exception as exc:
                issues.append("independent final domain copper/zone proof unavailable: "+str(exc))
        # Must not accept a user-provided boolean/JSON as a reviewer identity.
        # Same-revision independent CAM graph (pads, plated/NPTH drill, shorts/opens,
        # islands, return paths), all four teardrop contact dispositions, actual
        # silk lettering & assembly and the human/agent blind review cannot be
        # auto-signed here. Emit the fully bound package for independent review.
        issues += ['independent same-revision copper/drill/net graph and both-side silk/assembly review required',
                   'independent blind reviewer decision required; automated export is not approval']
        if binding(index)!=files or sha(cam)!=receipt['gerber_sha256']:raise ValueError('evidence changed during review')
        hard=bool(not report['summary']['clean'] or report['flylines']!=0 or report['pad_map_errors'])
        if use_precise:hard=bool(hard or evidence.get('precision_cam',{}).get('status')!='complete' or set(evidence.get('fs46_physical_faces',{}))!={'top','bottom'})
        feedback=[]
        def fb(kind,message,metrics=None):feedback.append(dict(kind=kind,source_stage='release',message=message,refs=[],nets=[],metrics=metrics or {}))
        if report.get('results',{}).get('sch'):fb('engineering_blocker','Native schematic findings remain; source engineering review required.')
        if report['flylines'] not in (0,None) or report.get('summary',{}).get('pcb'):fb('retryable_geometry','Native PCB connectivity/DRC findings in the exact reopened candidate.',{'flylines':report['flylines'],'pcb':report.get('summary',{}).get('pcb',{})})
        if report.get('pad_map_errors') or 'cam_connectivity' not in evidence:fb('evidence_blocker','Independent exact pad, plating, drill or CAM graph proof incomplete.')
        if evidence.get('cam_connectivity',{}).get('issues'):fb('retryable_geometry','Actual same-revision CAM graph findings.',{'categories':list(evidence['cam_connectivity']['issues'])})
        if projection_required and 'reference_projection_capture' not in evidence:
            fb('evidence_blocker','Independent final same-revision reference projection unavailable; earlier geometry cannot prove the final CAM.')
        rem={k:v['overlap_mm2'] for k,v in evidence.get('both_side_legend',{}).items() if v['overlap_mm2']>1e-8}
        if rem:fb('retryable_geometry','Actual Gerber silk/mask intersections remain.',rem)
        if use_precise and hard:fb('evidence_blocker','Fresh high precision official CAM evidence must satisfy strict derivation, dual native identity, edge, clearance and two-sided physical face review; '+str(evidence.get('precision_cam',{}).get('hold_reason','')))
        fb('evidence_blocker','Independent visual/assembly, four contact classes and blind manufacturing reviewer remain necessary.')
        return dict(status='blocked' if hard else 'needs_review',issues=issues,evidence=evidence,index=str(index),feedback=feedback)
    except Exception as e:return dict(status='blocked',issues=issues+[str(e)],evidence=evidence)
