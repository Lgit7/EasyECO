"""Bounded additive via-centre teardrop experiment on isolated saved projects.
Uses prior native TEARDROP schema verified in an earlier native trial. No generic pad/width claims.
Strict two-layer, no active pour, no keepout/cutout/unknown geometry, explicit allowed
nets; real CAM clearance screen + native reopened DRC + actual added CAM copper.
"""
import hashlib,json,math,uuid,zipfile
from pathlib import Path
from collections import Counter
from native import records,decode,read
from pcb_review import inspect_project
from output_paths import copy_project,plain
from transaction import binding
from edit import Document
from skill_copper_stage import region_model,cam_capture,drill_points,invoke,save_gerber,MM
from shapely.geometry import Point,LineString,Polygon,box
from shapely import STRtree
def sha(b):return hashlib.sha256(b).hexdigest()
def endpoint(o,k):return (o[k+'X']*MM,o[k+'Y']*MM)
def objmap(board):
    result={}
    for t,i,o in records(board,"PCB"):
        if (t,i) in result:raise ValueError("duplicate active native object")
        result[t,i]=o
    return result
def geom(body):
    from region_preview import path_commands
    from skill_copper_stage import geom_commands
    return geom_commands(path_commands(body["path"]))
def plan(index,archive,allowed_nets,*,count=2,clear_mm=.18):
    if not isinstance(allowed_nets,list) or not allowed_nets or not set(allowed_nets)<={'+5V','VEE'}:
        raise ValueError("narrow experiment only explicit non-GND power nets +5V/VEE; do not infer other net safety")
    if type(count)!=int or not 1<=count<=3 or not .1524<=clear_mm<=.5:raise ValueError("scope/count/clearance")
    idx,_,board,_=inspect_project(index);m,outline=region_model(board)
    rows=objmap(board)
    if set(m['copper_layers'])!={1,2} or not outline.equals(box(*outline.bounds)) or m['objects']:
        raise ValueError("requires rectangular two-layer board with no actual fills/pours/keepouts")
    if any(t in ('ARC','TEARDROP','PAD','TRACK','COPPER','SOLIDREGION','PLANE','REGION','FILL') for t,i in rows):raise ValueError("unsupported/preexisting complex copper")
    before,copper,ground,orphan=cam_capture(idx,archive,{},outline)
    if before["shorts"] or before["splits"] or any(x>.005 for x in before["orphan_area_mm2"].values()):
        raise ValueError("baseline manufacturing copper not clean")
    with zipfile.ZipFile(archive) as z:
        raw=z.read('Drill_NPTH_Through.DRL')
        if not raw.startswith(b';TYPE=NON_PLATED'):raise ValueError('NPTH type')
        npth=drill_points(raw.replace(b';TYPE=NON_PLATED',b';TYPE=PLATED',1))
    holes=[Point(x,y).buffer(d/2,quad_segs=32) for x,y,d in npth]
    from pcb_visual import collect_visual
    vis,_=collect_visual(board,read(idx)['parts'])
    if vis['omitted'] or vis['missing_footprints']:raise ValueError("unknown pad geometry")
    pad_obstacles=[]
    for p in vis['pads']:
        q=p['instance']; x,y=p['x'],p['y']
        if q['layer']==2:y=-y
        angle=math.radians(q['angle'])
        x0=(q['x']+x*math.cos(angle)-y*math.sin(angle))*MM
        y0=(q['y']+x*math.sin(angle)+y*math.cos(angle))*MM
        s=p['shape'];radius=math.hypot(s['width'],s['height'])*MM/2
        if radius<=0:raise ValueError("unknown pad size")
        pad_obstacles.append(Point(x0,y0).buffer(radius,quad_segs=32))
    pad_tree=STRtree(pad_obstacles)
    tracks=[(i,o,LineString([endpoint(o,'start'),endpoint(o,'end')]).buffer(o['width']*MM/2,quad_segs=32)) for (t,i),o in rows.items() if t=='LINE' and o.get('layerId') in (1,2)]
    vias=[(i,o,Point(o['centerX']*MM,o['centerY']*MM).buffer(o['viaDiameter']*MM/2,quad_segs=48)) for (t,i),o in rows.items() if t=='VIA']
    ttree=STRtree([x[2] for x in tracks]);vtree=STRtree([x[2] for x in vias])
    accepted=[];reasons=Counter()
    for vid,v,vg in vias:
        if v.get('netName') not in allowed_nets or v.get('locked') or v.get('viaType','NORMAL')!='NORMAL' or v.get('unusedInnerLayers') or v.get('startLayer') or v.get('endLayer'):continue
        c=(v['centerX']*MM,v['centerY']*MM);R=v['viaDiameter']*MM/2
        for layer in (1,2):
            # Select only exactly one straight track entering the via centre
            # on this layer. Branch, pass-through or non-centre contact excluded.
            hits=[tracks[k] for k in ttree.query(vg,predicate='intersects') if tracks[k][1]['layerId']==layer]
            if len(hits)!=1:reasons['via branch or no track']+=1;continue
            tid,t,tg=hits[0]
            if t.get('netName')!=v['netName'] or t.get('locked'):reasons['locked or foreign net']+=1;continue
            a,b=endpoint(t,'start'),endpoint(t,'end')
            if math.dist(a,c)>.0002:a,b=b,a
            if math.dist(a,c)>.0002:reasons['offset contact']+=1;continue
            w=t['width']*MM;L=math.dist(a,b)
            if 2*R<1.8*w or L<2*R+.25:reasons['small via or short neck']+=1;continue
            dx,dy=(b[0]-a[0])/L,(b[1]-a[1])/L
            def pt(at,side):return (c[0]+dx*at-dy*side,c[1]+dy*at+dx*side)
            # Shoulder begins inside half of circular annulus. Linear taper
            # lands on original line, no routing or holes modified.
            wide=R*.9;neck=w/2;length=min(R+.55,L*.65)
            if wide<=neck or length<R+.1:reasons['no width gain']+=1;continue
            g=Polygon([pt(0,wide),pt(length,neck),pt(length,-neck),pt(0,-wide)])
            if not g.is_valid or g.area<=0 or not outline.buffer(-.3).covers(g):reasons['board edge or invalid shape']+=1;continue
            if any(h.distance(g)<.3 for h in holes):reasons['NPTH clearance']+=1;continue
            pc=[q for q in (list(copper[layer].geoms) if copper[layer].geom_type=="MultiPolygon" else [copper[layer]]) if q.covers(Point(c))]
            if len(pc)!=1:reasons['ambiguous physical copper root']+=1;continue
            # All other actual copper is an exclusion (even disconnected
            # same-net copper). Full baseline CAM graph has no short/split.
            foreign=copper[layer].difference(pc[0])
            dist=foreign.distance(g) if not foreign.is_empty else 1000
            if dist<clear_mm:reasons['actual copper clearance']+=1;continue
            # Do not affect other branch geometry, other vias, pads, or
            # manufacturing copper structures beyond this single neck.
            if any(i!=tid and t2['layerId']==layer and shape.intersects(g) for i,t2,shape in (tracks[k] for k in ttree.query(g,predicate='intersects'))):
                reasons['second track intersection']+=1;continue
            if len(pad_tree.query(g,predicate='intersects')):reasons['other pad intersection']+=1;continue
            if any(i!=vid for i,v2,s in (vias[k] for k in vtree.query(g,predicate='intersects'))):reasons['other via intersection']+=1;continue
            gain=g.difference(copper[layer]).area
            if gain<.001 or gain>0.15:reasons['no useful added copper']+=1;continue
            if any(x['layer']==layer and x['geometry'].distance(g)<clear_mm for x in accepted):reasons['overlapping candidate']+=1;continue
            xyz=list(g.exterior.coords)
            path=[round(xyz[0][0]/MM,6),round(xyz[0][1]/MM,6),'L']+[round(x/MM,6) for p in xyz[1:] for x in p]
            body=dict(partitionId='',groupId=0,netName=v['netName'],layerId=layer,path=path,refs=[tid,vid],locked=False)
            ident=hashlib.sha256(('easyeco-via-neck:'+tid+':'+vid).encode()).hexdigest()[:20]
            accepted.append(dict(id=ident,body=body,geometry=g,net=v['netName'],layer=layer,via=vid,track=tid,clearance_mm=dist,original_width_mm=w,via_diameter_mm=2*R,expected_add_mm2=gain,length_mm=length))
            if len(accepted)==count:return accepted,dict(screened=dict(reasons),baseline_cam=before)
    return accepted,dict(screened=dict(reasons),baseline_cam=before)
def write_candidate(index,dest,items):
    idx,old,board,_=inspect_project(index);dest=Path(dest)
    if not items:raise ValueError("no valid contacts")
    copy_project(idx.parent,dest,symlinks=False);target=dest/idx.name
    if binding(target)!=old:raise ValueError('copy mismatch')
    _,_,pcb,_=inspect_project(target)
    raw=pcb.read_bytes();doc=Document(pcb,"PCB")
    # Append only when main PCB is last native document; no arbitrary format insertion.
    heads=[decode(l.split(b'||',1)[1].rstrip(b'|\r\n').decode('utf8')) for l in doc.lines if b'"type":"DOCHEAD"' in l.split(b'||',1)[0] or b'"type": "DOCHEAD"' in l.split(b'||',1)[0]]
    if not heads or heads[-1]['docType']!='PCB':raise ValueError("main document not final")
    tickets=[];ids=set()
    for line in doc.lines:
        if not line.strip():continue
        h=decode(line.split(b'||',1)[0].decode('utf-8-sig'))
        tickets.append(h.get('ticket',0));ids.add(h.get('id'))
    ticket=max(tickets)
    doc.prepare_append()
    for item in items:
        if item['id'] in ids:raise ValueError("collision")
        ticket+=1
        h=dict(type='TEARDROP',ticket=ticket,id=item['id'])
        doc.lines.append((json.dumps(h,separators=(',',':'))+'||'+json.dumps(item['body'],separators=(',',':'))+'|\n').encode())
    pcb.write_bytes(b''.join(doc.lines))
    orig=objmap(board);after=objmap(pcb)
    if {k:v for k,v in after.items() if k not in orig} != {('TEARDROP',it['id']):it['body'] for it in items} or any(after[k]!=v for k,v in orig.items()):
        raise ValueError('additive native readback mismatch')
    if binding(idx)!=old:raise ValueError('source changed')
    return target

def verified_native_save(index):
    from native_drc import CODE,cli,uuid
    p,_,board,_=inspect_project(index)
    session=cli('open','--path',str(p),'--mode','offline','--headless')
    sid=str(session['sessionId'])
    try:
        if Path(session['path']).resolve()!=p.resolve() or session.get('headless') is not True:
            raise ValueError('unexpected session')
        source=CODE.split('for (const id of pages)')[0]+"""
await open(board);
const saved=await eda.pcb_Document.save();
if(saved!==true) throw Error("save failed");
return {saved};
"""
        r=cli('invoke','--session',sid,'--timeout','120000','--args',json.dumps({'board':uuid(board,'PCB')}),'--code',source)
        if r.get('saved') is not True:raise ValueError('native save failed')
        return r
    finally:cli('session','close','--session',sid)
def compare_manufacturing(source,target,before_zip,after_zip,items):
    _,_,a,_=inspect_project(source);_,_,b,_=inspect_project(target)
    _,outline=region_model(a)
    pre,c0,g0,o0=cam_capture(source,before_zip,{},outline)
    post,c1,g1,o1=cam_capture(target,after_zip,{},outline)
    from shapely import union_all
    if pre['shorts'] or pre['splits'] or post['shorts'] or post['splits'] or any(x>.005 for x in post['orphan_area_mm2'].values()):
        raise ValueError('actual copper graph short/open/island')
    for k in ('probe_pins','components','plated_holes','via_count'):
        if pre[k]!=post[k]:raise ValueError('manufacturing pin or hole count changed')
    detail=[];layers={}
    for l in (1,2):
        expected=union_all([geom(x['body']) for x in items if x['layer']==l])
        added=c1[l].difference(c0[l]);removed=c0[l].difference(c1[l])
        outside=added.difference(expected.buffer(.002)).area if not expected.is_empty else added.area
        if removed.area>.0005 or outside>.0005:raise ValueError('actual copper changed outside teardrops')
        layers[str(l)]=dict(added_mm2=added.area,removed_mm2=removed.area,unexpected_mm2=outside)
        for it in items:
            if it['layer']!=l:continue
            g=geom(it['body']);miss=g.difference(c1[l]).area
            new=added.intersection(g.buffer(.002)).area
            if miss/g.area>.01 or new<.001 or abs(new-it['expected_add_mm2'])>.002:
                raise ValueError('teardrop not exported as expected actual gained copper '+it['id'])
            detail.append(dict(id=it['id'],net=it['net'],layer=l,expected_mm2=it['expected_add_mm2'],actual_added_mm2=new,uncovered_fraction=miss/g.area,clearance_mm=it['clearance_mm']))
    return dict(before=pre,after=post,layers=layers,teardrops=detail)

def compare_official(source,target,pre_raw,post_raw):
    """Official export is full-equality except per-open projectId metadata,
    permitted only for exact copied index/board/schematic identity plus complete
    saved footprint/pad/UID and raw mapping equality. Do not discard other fields.
    """
    from pcb_visual import collect_visual
    from native_drc import uuid
    src,sb,a,ap=inspect_project(source);dst,tb,b,bp=inspect_project(target)
    if sha(src.read_bytes())!=sha(dst.read_bytes()) or uuid(a,'PCB')!=uuid(b,'PCB') or any(sb[k]!=tb.get(k) for k in sb if k.startswith('sch/')):
        raise ValueError("copied project/document identity changed")
    x,y=decode(pre_raw),decode(post_raw)
    def project_id(d):
        if d.get('version')!='2.0.0' or not isinstance(d.get('projectId'),str) or not d['projectId'] or not isinstance(d.get('components'),dict) or not d['components']:
            raise ValueError("missing authoritative export identity")
        return d['projectId']
    pid1,pid2=project_id(x),project_id(y)
    if {k:v for k,v in x.items() if k!='projectId'}!={k:v for k,v in y.items() if k!='projectId'}:
        raise ValueError("official components/pins/net/rules or non-session fields changed")
    parts=read(src)['parts']
    if parts!=read(dst)['parts']:raise ValueError("saved PCB pad map changed")
    visual,_=collect_visual(a,parts)
    if visual['missing_footprints'] or visual['omitted']:raise ValueError("unresolved official footprint geometry")
    known_uid={}
    refs={}
    for t,i,o in records(a,'PCB'):
        if t=='ATTR' and o.get('key')=='Designator':refs[o['parentId']]=o['value']
        elif t=='ATTR' and o.get('key')=='Unique ID':known_uid[o['parentId']]=o['value']
    ref_uid={r:known_uid[i] for i,r in refs.items() if i in known_uid and r in parts}
    # Some legacy saves hold UID inside COMPONENT.attrs.
    for t,i,o in records(a,'PCB'):
        if t=='COMPONENT' and i in refs and refs[i] in parts:
            value=(o.get('attrs') or {}).get('Unique ID')
            if value:
                if refs[i] in ref_uid and ref_uid[refs[i]]!=value:raise ValueError("conflicting native UID")
                ref_uid[refs[i]]=value
    if set(ref_uid)!=set(parts):raise ValueError("saved native UID inventory incomplete")
    from native_authority import embedded_vias,parse_export
    exported=parse_export(pre_raw,index=src)[1]
    if any(q.get("pins")=={} for q in parts.values()):
        from mechanical_locator import locators
        if locators(src)!=locators(dst):raise ValueError("mechanical locator identity changed")
    if exported.keys()!=parts.keys():raise ValueError("official component coverage mismatch")
    vias=embedded_vias(src,parts,exported)
    if vias!=embedded_vias(dst,parts,exported):raise ValueError("embedded via mapping changed")
    seen=set();pins=0
    for uid,item in x['components'].items():
        prop=item['props'];r=prop['Designator']
        if r in seen or r not in parts or uid!=prop['Unique ID'] or uid!=ref_uid[r] or prop['Footprint']!=visual['footprint_bindings'][r]:
            raise ValueError("official component identity or footprint mismatch")
        actual={}
        for k,v in item['pinInfoMap'].items():
            if not k or v['number']!=k or not isinstance(v['net'],str):raise ValueError("invalid official pin identity")
            actual[k]=v['net']
        if actual!={k:v for k,v in parts[r]['pins'].items() if k not in vias.get(r,{})}:raise ValueError("official saved pad mapping mismatch")
        seen.add(r);pins+=len(actual)
    if seen!=set(parts):raise ValueError("official complete component coverage mismatch")
    return dict(parts=len(seen),pins=pins,embedded_vias=vias,raw_diff_only_projectId=pid1!=pid2,project_ids=[pid1,pid2],document_uuid=uuid(a,'PCB'),index_sha256=sha(src.read_bytes()),all_other_raw_fields_equal=True)

def verify_candidate(source,target,before_zip,after_zip,items,pre_raw,pre_drc):
    src,sb,a,_=inspect_project(source);dst,tb,b,_=inspect_project(target)
    orig=objmap(a);after=objmap(b);add={('TEARDROP',it['id']):it['body'] for it in items}
    # Native save may update presentation metadata and internal ticket numbers,
    # but never allow actual design/route/pad/rules to change.
    ignore={'META','CANVAS','ACTIVE_LAYER','PRIMITIVE','SILK_OPTS'}
    if {k:v for k,v in after.items() if k[0] not in ignore and k not in orig}!=add or any(after.get(k)!=v for k,v in orig.items() if k[0] not in ignore):
        raise ValueError('native reopen changed non-teardrop active geometry')
    if read(src)['parts']!=read(dst)['parts'] or any(sb[k]!=tb.get(k) for k in sb if k.startswith('sch/')):
        raise ValueError('schematic/pad inventory changed')
    r=invoke(dst,'inspect');cam=save_gerber(r.pop('manufacture'),Path(after_zip))
    with Path(after_zip).with_name('after-native-full.json').open('x',encoding='utf8') as f:json.dump({'binding':tb,'native':r},f,ensure_ascii=False,indent=2)
    if binding(dst)!=tb or binding(src)!=sb:raise ValueError('native reopen changed source/candidate')
    official=compare_official(src,dst,pre_raw,r['netlist'])
    for drc in (pre_drc,r['drc']):
        if drc.get('state')!='passed' or drc.get('failedItems')!=0 or drc.get('totalCount')!=0 or drc.get('violations')!=[]:
            raise ValueError('native detailed PCB DRC not clean')
    actual=compare_manufacturing(src,dst,before_zip,after_zip,items)
    return dict(candidate_binding=tb,official_netlist=official,native_drc=r['drc'],manufacture=cam,cam=actual)
# This experimental capability is separate from complete PCB-Skill acceptance.
# It never returns passed for unexamined SMD/PTH/width/ground/other contacts.
def run(index,context):
    issues=[];ev={}
    try:
        a=context.get("authorization",{})
        if a.get('operate_copies') is not True or a.get('native_offline') is not True or a.get('publish') is not False or a.get('external_ai') is not False or not context.get('source_binding'):
            raise ValueError('bounded local authorization required')
        p,old,_,_=inspect_project(index);stage=Path(context['stage_dir']).resolve(strict=True);plain(stage)
        policy=context.get('policy',{})
        allowed=policy.get('teardrop_allowed_nets')
        if not allowed:raise ValueError('explicit teardrop_allowed_nets needed for narrow +5V/VEE trial')
        baseline=stage/'PreCopy';copy_project(p.parent,baseline,symlinks=False);precopy=baseline/p.name
        if binding(precopy)!=old:raise ValueError('baseline copy mismatch')
        r=invoke(precopy,'inspect')
        pre=save_gerber(r.pop('manufacture'),stage/'before.zip')
        with (stage/'before-native-full.json').open('x',encoding='utf8') as f:json.dump({'binding':old,'native':r},f,ensure_ascii=False,indent=2)
        if binding(precopy)!=old:raise ValueError('baseline changed during native reopen')
        items,screen=plan(precopy,stage/'before.zip',allowed,count=policy.get('teardrop_trial_count',2))
        ev.update(source_binding=context['source_binding'],baseline=old,plan=screen,pre=pre,items=[{k:v for k,v in it.items() if k!='geometry'} for it in items])
        if not items:raise ValueError('no simple eligible contact')
        dst=write_candidate(precopy,stage/'TeardropCandidate',items)
        saved=verified_native_save(dst)
        result=verify_candidate(precopy,dst,stage/'before.zip',stage/'after.zip',items,r['netlist'],r['drc'])
        if binding(p)!=old:raise ValueError('input source changed')
        ev.update(saved=saved,result=result)
        return dict(status='needs_review',diagnostic_safe=True,candidate_index=str(dst),issues=['真实泪滴仅限两个圆形过孔的同网中心细线接入；未覆盖SMD/PTH/宽窄转换/GND/敏感网/活动铺铜，不是完整Skill验收。'],evidence=ev)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,ImportError) as e:
        return dict(status='blocked',diagnostic_safe=False,issues=[str(e)],evidence=ev)
