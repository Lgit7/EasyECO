"""Narrow fresh-native empty NET serialization witness for a true NC board.

Not a circuit, route, CAM or fabrication approval. No default removal/ignore of NET
records. Only one observed default record may be added by a live native save.
"""
from collections import Counter
from dataclasses import dataclass
import copy,hashlib,json,time,zipfile
from pathlib import Path,PurePosixPath
from pcb_review import inspect_project
from transaction import binding
from native import records,read,decode
from native_authority import saved_identity
from pcb_visual import collect_visual
from crosscheck import sheet
from skill_teardrop_stage import compare_official

ID='["NET",""]'
BODY={'netType':None,'specialColor':None,'retLine':True,'differentialName':None,'isPositiveNet':False,'equalLengthGroupName':None}
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False)
ATOM=canon(['NET',ID,BODY])
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def need(ok,message):
    if not ok:raise ValueError('empty NET normalization: '+message)
def delta(before,after):
    """Exact addition, no deletion, no altered primitive; both counters complete."""
    need(isinstance(before,Counter) and isinstance(after,Counter),'invalid counters')
    need(before[ATOM]==0 and after[ATOM]==1 and not (before-after) and after-before==Counter({ATOM:1}),'not exactly one default empty NET addition')
def _blank_scope(index):
    idx,_,board,pages=inspect_project(index)
    parts=read(idx)['parts'];seen=set();explicit=set();marker_ids=set()
    for page in pages:
        for ref,item in sheet(page):
            need(ref not in seen and ref in parts and item['pins']==parts[ref]['pins'],'ambiguous or mismatched schematic ref/pin identity');seen.add(ref)
            for pin in item.get('no_connect',[]):explicit.add((ref,str(pin)))
        for t,i,o in records(page,'SCH_PAGE'):
            if t=='ATTR' and o and o.get('key')=='NO_CONNECT':
                parent=o.get('parentId');key=(str(page),parent)
                need(o.get('value')=='yes' and isinstance(parent,str) and bool(parent) and key not in marker_ids,'ambiguous explicit NC marker');marker_ids.add(key)
    blank={(r,str(p)) for r,v in parts.items() for p,n in v['pins'].items() if n==''}
    need(blank and blank==explicit and len(marker_ids)==len(blank),'missing or ambiguous real explicit NC scope')
    need(seen==set(parts),'schematic/PCB ref mismatch')
    # Bind every physical native footprint pad, PAD_NET atom and pinSwap key.
    # This narrow exception does not infer embedded/multiple or standalone pads.
    visual,libs=collect_visual(board,parts);need(not visual['missing_footprints'] and not visual['omitted'],'unresolved actual footprint geometry')
    rows=list(records(board,'PCB'));refs={};components={};padnets={}
    fixed_mechanical={}
    if any(t=='PAD' and o for t,i,o in rows):
        from static_mechanical import objects
        need(bool(objects(rows)[1]),'unsupported standalone physical PAD')
        from mechanical_copper import verified_visual_fixed
        from skill_copper_stage import region_model
        _,outline=region_model(board)
        fixed_mechanical=verified_visual_fixed(rows,outline,visual['pads'])
    for t,i,o in rows:
        if t=='ATTR' and o and o.get('key')=='Designator':
            r=o.get('value');cid=o.get('parentId');need(r in parts and isinstance(cid,str) and r not in refs and cid not in refs.values(),'ambiguous physical ref');refs[r]=cid
        elif t=='COMPONENT':
            need(o and i not in components,'missing or duplicate physical component');components[i]=o
        elif t=='PAD_NET':
            key=decode(i);need(isinstance(key,list) and len(key)==4 and key[0]=='PAD_NET' and all(isinstance(k,str) for k in key[1:]) and tuple(key[1:]) not in padnets and o and isinstance(o.get('padNet'),str),'ambiguous physical PAD_NET');padnets[tuple(key[1:])]=o['padNet']
        elif t=='PAD' and o:need(i in fixed_mechanical,'unsupported standalone physical PAD')
        if o and t in ('LINE','ARC','VIA','POUR','FILL') and (t in ('VIA','POUR') or o.get('layerId') in (1,2)):
            need(isinstance(o.get('netName'),str) and bool(o['netName']),'unbound conductive object')
    need(set(refs)==set(parts) and set(refs.values())==set(components),'physical component identity incomplete')
    expected={};physical_nc=[]
    for ref,part in parts.items():
        cid=refs[ref];fp=visual['footprint_bindings'][ref];pads=libs.get(fp,{});seen_pins=set();swap=components[cid].get('pinSwapInfo')
        need(isinstance(swap,dict) and pads and set(swap)=={cid+i for i in pads},'actual physical pad/pinSwap identity incomplete')
        for pid,pad in pads.items():
            n=str(pad.get('num'));need(n in part['pins'] and n not in seen_pins and isinstance(part['pins'][n],str),'unsupported or ambiguous multi-pad logical pin');seen_pins.add(n)
            key=(cid,n,pid);net=part['pins'][n];expected[key]=net
            if not net:physical_nc.append([ref,n,cid,pid])
        need(seen_pins==set(part['pins']),'logical pin/physical pad inventory mismatch')
    need(expected==padnets and len(physical_nc)==len(blank),'actual physical PAD_NET scope mismatch')
    return {'nc_pins':[list(x) for x in sorted(blank)],'physical_nc_atoms':sorted(physical_nc),'physical_pad_count':len(expected),'fixed_mechanical_ids':sorted(fixed_mechanical)}
def static_delta(source,candidate,before,after):
    delta(before,after)
    src,sb,board,pages=inspect_project(source);dst,db,post,postpages=inspect_project(candidate)
    need(src!=dst and sb.keys()==db.keys(),'source/candidate binding')
    # Re-read actual records; caller-supplied stale/fabricated counters cannot waive a change.
    omit={'POUR','POURED','PRIMITIVE','META','CANVAS','ACTIVE_LAYER','SILK_OPTS'}
    def exact_counter(path):return Counter(canon([t,i,o]) for t,i,o in records(path,'PCB') if t not in omit)
    need(exact_counter(board)==before and exact_counter(post)==after,'actual noncopper counters differ from supplied witnesses')
    need(all(db[k]==v for k,v in sb.items() if k!=str(board.relative_to(src.parent)).replace('\\','/')),'non-PCB file changed')
    expect=[o for t,i,o in records(board,'PCB') if t=='NET' and i==ID]
    got=[o for t,i,o in records(post,'PCB') if t=='NET' and i==ID]
    need(expect==[] and len(got)==1 and canon(got[0])==canon(BODY),'raw empty NET wrong count/fields')
    need(saved_identity(src)[0]==saved_identity(dst)[0] and read(src)['parts']==read(dst)['parts'],'pad/ref/UID/pose changes')
    nc=_blank_scope(src);need(nc==_blank_scope(dst),'NC scope changed')
    return {'source_binding':sb,'candidate_binding':db,**nc,'empty_net':{'id':ID,'body':dict(BODY)}}
def _zip(receipt,path,started_ms=None,now_ms=None):
    path=Path(path)
    need(isinstance(receipt,dict) and isinstance(receipt.get('sha256'),str) and receipt.get('path') and Path(receipt['path']).resolve()==path.resolve() and digest(path)==receipt['sha256'],'stale or missing actual CAM receipt')
    if started_ms is not None:
        stamp=path.stat().st_mtime_ns//1_000_000
        need(type(now_ms) is int and started_ms-2000<=stamp<=now_ms+2000,'stale CAM file timestamp')
    names=receipt.get('files');need(isinstance(names,dict) and {'Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL','FlyingProbeTesting.json'}<=set(names),'incomplete actual CAM member manifest')
    with zipfile.ZipFile(path) as z:
        actual=z.namelist();need(len(set(actual))==len(actual) and set(actual)==set(names) and z.testzip() is None,'actual CAM member inventory or CRC mismatch')
        for name,expected in names.items():
            q=PurePosixPath(name);need(not q.is_absolute() and '..' not in q.parts and '\\' not in name and not name.endswith('/') and isinstance(expected,dict),'invalid CAM member')
            need(type(expected.get('bytes')) is int and expected['bytes']>0 and z.getinfo(name).file_size==expected['bytes'],'actual CAM member size mismatch')
            with z.open(name) as f:need(hashlib.file_digest(f,'sha256').hexdigest()==expected.get('sha256'),'actual CAM member hash mismatch')
def _native_drc(v,started_ms,now_ms):
    need(isinstance(v,dict) and v.get('state')=='passed' and type(v.get('totalCount')) is int and v['totalCount']==0 and type(v.get('failedItems')) is int and v['failedItems']==0 and v.get('violations')==[] and type(v.get('checkedAt')) is int and started_ms-2000<=v['checkedAt']<=now_ms+2000,'missing/stale fresh native no-error DRC')
def _native_rats(r):
    need(isinstance(r,dict) and r.get('items')==[] and r.get('hasMore') is False and type(r.get('total')) is int and r['total']==0,'native ratlines not zero')
@dataclass(frozen=True)
class _Pending:
    source:Path
    candidate:Path
    pre_path:Path
    post_path:Path
    facts:dict
    pre_receipt:dict
    post_receipt:dict
    started_ms:int
def begin(source,candidate,before,after,*,native_operation,pre_native,post_native,pre_gerber,post_gerber,pre_path,post_path,started_ms):
    """Called only after direct live native calls in the copper stage, not from a receipt."""
    facts=static_delta(source,candidate,before,after)
    return live_witness(source,candidate,facts,native_operation=native_operation,pre_native=pre_native,post_native=post_native,
                        pre_gerber=pre_gerber,post_gerber=post_gerber,pre_path=pre_path,post_path=post_path,started_ms=started_ms)
def live_witness(source,candidate,facts,*,native_operation,pre_native,post_native,pre_gerber,post_gerber,pre_path,post_path,started_ms):
    """Requires a live pair of raw exports; static replay never calls this."""
    need(isinstance(native_operation,dict) and native_operation.get('saved') is True and type(native_operation.get('rebuilt')) is int and native_operation['rebuilt']>0,'no fresh native save/rebuild')
    now=time.time_ns()//1_000_000
    need(type(started_ms) is int and now-900000<=started_ms<=now,'fresh local stage start missing')
    need(isinstance(pre_native,dict) and isinstance(post_native,dict),'missing live native outputs')
    _native_drc(pre_native.get('drc'),started_ms,now);_native_drc(post_native.get('drc'),started_ms,now)
    need(pre_native['drc']['checkedAt']<post_native['drc']['checkedAt'],'missing distinct native checks')
    _native_rats(pre_native.get('rats'));_native_rats(post_native.get('rats'))
    need(pre_native.get('netlist') and post_native.get('netlist'),'missing fresh raw authoritative netlists')
    proof=compare_official(source,candidate,pre_native['netlist'],post_native['netlist'])
    need(proof.get('all_other_raw_fields_equal') is True and not proof.get('embedded_vias'),'unsupported netlist evidence')
    identities=saved_identity(source)[0];n=sum(len(x['pins']) for x in identities.values())
    need(type(proof.get('parts')) is int and proof['parts']==len(identities) and type(proof.get('pins')) is int and proof['pins']==n==facts['physical_pad_count'],'official physical NC binding incomplete')
    _zip(pre_gerber,pre_path,started_ms,now);_zip(post_gerber,post_path,started_ms,now)
    need(Path(pre_path).resolve()!=Path(post_path).resolve() and pre_gerber['sha256']!=post_gerber['sha256'],'same or stale CAM captures')
    facts.update(status='pending_actual_cam',official_pin_count=n,pre_gerber_sha256=pre_gerber['sha256'],post_gerber_sha256=post_gerber['sha256'],native_pre_checked_at=pre_native['drc']['checkedAt'],native_post_checked_at=post_native['drc']['checkedAt'])
    return _Pending(Path(source),Path(candidate),Path(pre_path),Path(post_path),facts,copy.deepcopy(pre_gerber),copy.deepcopy(post_gerber),started_ms)
def finish(pending,*,policy,power_proof=(),resolved_keepouts=()):
    """Own the actual independent CAM computation; no report dict accepted from callers."""
    need(type(pending) is _Pending,'no live native pending witness')
    f=pending.facts
    def unchanged():
        need(binding(pending.source)==f['source_binding'] and binding(pending.candidate)==f['candidate_binding'],'source or candidate changed after native')
        _zip(pending.pre_receipt,pending.pre_path,pending.started_ms,time.time_ns()//1_000_000);_zip(pending.post_receipt,pending.post_path,pending.started_ms,time.time_ns()//1_000_000)
        need(digest(pending.pre_path)==f['pre_gerber_sha256'] and digest(pending.post_path)==f['post_gerber_sha256'],'CAM changed after native')
    unchanged()
    from skill_copper_stage import cam_compare
    cam=cam_compare(pending.source,pending.candidate,pending.pre_path,pending.post_path,policy,power_proof,resolved_keepouts,
        projection_bindings=({"design_files":f["source_binding"],"gerber_sha256":f["pre_gerber_sha256"]},
                             {"design_files":f["candidate_binding"],"gerber_sha256":f["post_gerber_sha256"]}))
    unchanged()
    need(isinstance(cam,dict) and isinstance(cam.get('before'),dict) and isinstance(cam.get('after'),dict),'no current independent CAM')
    for key in ('before','after'):
        c=cam[key];need(type(c.get('probe_pins')) is int and c['probe_pins']==f['official_pin_count'] and c.get('shorts')==[] and c.get('splits')=={},'CAM pin coverage/short/split mismatch')
        ids=f.get('fixed_mechanical_ids',[])
        actual=c.get('fixed_mechanical_copper',{}).get('holes',[])
        need(sorted(h.get('id') for h in actual)==ids,'standalone mechanical hole fresh CAM scope mismatch')
    if f.get('float_endpoint'):
        from floating_keepout_serialization import isolated_lands
        f=dict(f,retained_float_topology=isolated_lands(cam,f))
    return dict(f,status='verified_only_empty_net_metadata',scope='native serialization only; not board acceptance'),cam
