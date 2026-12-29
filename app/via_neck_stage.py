"""Explicitly authorized common-GND via land rework during the normal copper stage.

No operation by default. Only a strict physically better candidate can proceed
to ordinary finish/release review; the rework does not authorize release.
"""
import hashlib,json,math,re,zipfile
from pathlib import Path
from transaction import binding
from output_paths import copy_project,allowed_destination,plain
from pcb_review import inspect_project
from native import records,read
from via_neck_bound import bound_trial,policy_values
from ground_corridor import corridor
from shapely import union_all
from shapely.geometry import Point
def require(ok,msg):
    if not ok:raise ValueError(msg)
def plain_hash(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def board_binding(index):return inspect_project(index)[1]
def live(index,types):
    rows=[((t,i),v)for t,i,v in records(inspect_project(index)[2],'PCB')if t in types and isinstance(v,dict)]
    require(len(dict(rows))==len(rows),'ambiguous primitive identities')
    return dict(rows)
PATHS={'LINE','ARC','VIA'}
FIXED=PATHS|{'COMPONENT','ATTR','POLY','PAD','TEARDROP','REGION','POUR','FILL','NET','RULE'}
def validate(policy,source_index):
    if 'ground_via_rework' not in policy:return None
    w=policy['ground_via_rework']
    require(isinstance(w,dict) and set(w)=={'authorized','pairs','allowed_od_mil','proof_margin_mm','clearance_margin_mm'} and w['authorized'] is True,
            'existing via editing needs explicit true authorization and bounded policy')
    require(isinstance(policy.get('source_pcb_sha256'),str) and re.fullmatch('[0-9a-fA-F]{64}',policy['source_pcb_sha256']) is not None,
            'ground via rework requires exact authorized source PCB binding')
    require(policy['source_pcb_sha256'].lower()==plain_hash(inspect_project(source_index)[2]),'authorized source PCB changed')
    pairs=w['pairs']
    require(isinstance(pairs,list) and 1<=len(pairs)<=64 and all(isinstance(p,list) and len(p)==2 and all(isinstance(x,str) and x for x in p) and p[0]!=p[1] for p in pairs),'explicit GND terminal pairs required')
    normalized=[tuple(sorted(p))for p in pairs];require(len(set(normalized))==len(pairs),'duplicate terminal pair')
    parts=read(source_index)['parts']
    for p in pairs:
        for s in p:
            ref,sep,pin=s.rpartition('.')
            require(bool(sep and ref in parts and parts[ref]['pins'].get(pin)=='GND'),'requested anchor is not a real source GND pad')
    policy_values(policy,w['proof_margin_mm'],w['clearance_margin_mm'],w['allowed_od_mil'])
    require(.005<=w['proof_margin_mm']<=.1 and .002<=w['clearance_margin_mm']<=.1 and all(10<=d<=80 for d in w['allowed_od_mil']),'explicit local geometry limits exceeded')
    return w
def bound_path(path,root,directory=False):
    p=Path(path)
    require(p.is_absolute(),'relative evidence path')
    q=p.resolve(strict=True);r=Path(root).resolve(strict=True)
    require(q.is_relative_to(r) and q!=r and p==q,'artifact path escapes the stage')
    plain(q,directory)
    for a in q.parents:
        if a==r:break
        plain(a,True)
    return q
def receipt(index,result,stage):
    require(result.get('status')=='needs_review','ordinary independent release review absent or unexpectedly approved')
    ev=result['evidence'];files=binding(index);cam=bound_path(ev['gerber'],stage);rc=ev['native_capture'];rep=ev['native_report']
    from via_neck_bound import unique_names
    with zipfile.ZipFile(cam)as z:unique_names(z.namelist())
    from skill_finish_exec import capture_binding
    capture_binding(index,cam,rc)
    require(ev['index_binding']==files and rc['flylines']==0 and rep['flylines']==0 and rep['summary']['clean'] is True and rep['pad_map_errors']==[],
            'fresh clean native evidence required')
    graph=ev['cam_connectivity']
    require(not graph['issues'] and graph['actual_plated_drills']>=1,'strict actual connectivity evidence required')
    for s in ('top','bottom'):
        lg=ev['both_side_legend'][s];face=ev['gerber_physical_faces'][s];g=bound_path(face['path'],stage)
        require(face['sha256']==plain_hash(g) and face['gerber_sha256']==rc['gerber_sha256'] and math.isfinite(lg['overlap_mm2']) and lg['overlap_mm2']>=0,'same revision two-sided visual evidence missing')
    return ev,cam,rc
def screen(index,cam,proof,policy,w):
    return bound_trial(index,cam,proof,policy,w['pairs'],allowed_od_mil=w['allowed_od_mil'],
                       proof_margin_mm=w['proof_margin_mm'],clearance_margin_mm=w['clearance_margin_mm'])
def ground_data(index,cam,proof,policy):
    from skill_finish_exec import capture_binding,_target_objects
    from skill_copper_stage import region_model,cam_capture,drill_points
    from layout_skill import SCRIPTS
    import sys
    _,_,board=capture_binding(index,cam,proof);m,outline=region_model(board)
    g,cu,ground,_,nets=cam_capture(index,cam,policy,outline,include_nets=True)
    require(not g['shorts'] and not g['splits'] and g['ground_root_count']==1 and all(abs(v)<=1e-8 for v in g['orphan_area_mm2'].values()),'strict physical graph not clean')
    with zipfile.ZipFile(cam)as z:
        from via_neck_bound import unique_names
        unique_names(z.namelist())
        drills={}
        for n in z.namelist():
            if not n.lower().endswith(('.drl','.xln')):continue
            raw=z.read(n)
            if n.lower()=='drill_npth_through.drl':
                require(raw.startswith(b';TYPE=NON_PLATED'),'NPTH syntax differs')
                raw=raw.replace(b';TYPE=NON_PLATED',b';TYPE=PLATED',1)
            slots=[];ds=drill_points(raw,slots)
            require(not slots and len(set(ds))==len(ds),'drill geometry unsupported or ambiguous')
            drills[n]=sorted(ds)
    sys.path.insert(0,str(SCRIPTS))
    try:_,ts=_target_objects(board,SCRIPTS)
    finally:sys.path.remove(str(SCRIPTS))
    return g,cu,ground,nets,drills,outline,[t for t in ts if t['net']=='GND']
def full_container(board):
    """Exact ordered atoms across EVERY embedded document, not only PCB."""
    from native import decode
    raw=Path(board).read_text('utf-8-sig').splitlines();out=[];current=None;docs=set()
    for i,line in enumerate(raw):
        head,sep,payload=line.partition('||')
        require(bool(sep),'unrecognized complete native atom')
        h=decode(head);kind=h.get('type');require(isinstance(kind,str),'invalid native record header')
        if payload.endswith('|'):body=payload[:-1]
        else:
            require(i==len(raw)-1 and payload.endswith('}'),'unconfirmed native atom delimiter')
            body=payload
        v=decode(body) if body else None
        if kind=='DOCHEAD':
            require(isinstance(v,dict)and isinstance(v.get('docType'),str) and isinstance(v.get('uuid'),str),'unknown embedded document identity')
            current=(v['docType'],v['uuid']);require(current not in docs,'duplicate document identity');docs.add(current)
        require(current is not None,'missing native document head')
        out.append((current,h,v))
    require(len([d for d in docs if d[0]=='PCB'])==1,'exactly one PCB in native container required')
    return out

def typed_same(a,b):
    canonical=lambda x:json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
    return canonical(a)==canonical(b)

def compare_full_container(before_board,after_board,changes):
    """Permit just verified existing VIA diameter, real associated cache geometry,
    and the observed PCB DOCHEAD client/updateTime/version serialization.
    Unknown atoms and the embedded library are preserved identically.
    """
    from native import decode
    a=full_container(before_board);b=full_container(after_board)
    require(len(a)==len(b),'native atom inventory changed')
    before_pours={h['id'] for doc,h,v in a if doc[0]=='PCB' and h['type']=='POUR' and isinstance(v,dict) and v.get('netName')=='GND' and type(v.get('layerId'))is int and v['layerId']in (1,2)}
    changed=set();cache=[];head_changes=0
    for q,z in zip(a,b):
        doc,h,v=q;d2,h2,n=z
        require(typed_same(doc,d2) and typed_same(h,h2),'native document/header identity changed')
        if typed_same(v,n):continue
        require(doc[0]=='PCB' and isinstance(v,dict)and isinstance(n,dict),'embedded native atom changed')
        typ=h['type'];ident=h.get('id')
        if typ=='VIA' and ident in changes:
            od0,od1=changes[ident]
            require(ident not in changed and typed_same(v.get('viaDiameter'),od0) and typed_same(n,dict(v,viaDiameter=od1)) and od1>od0,'not exact authorized via diameter delta')
            changed.add(ident)
        elif typ=='POURED':
            key=decode(ident)
            require(isinstance(key,list) and len(key)==2 and key==['POURED',key[1]] and key[1] in before_pours and key[1] not in cache,'changed cache is not a unique existing real pour')
            require(set(v)==set(n)=={'pourFill'} and isinstance(v['pourFill'],list)and bool(v['pourFill']) and isinstance(n['pourFill'],list)and bool(n['pourFill']),'unsupported or disappearing real copper cache')
            cache.append(key[1])
        elif typ=='DOCHEAD':
            # The observed serializer changes only the current PCB client ID
            # and its paired millisecond revision/time. Every other field,
            # including UUID, format/edit settings, stays exactly equal.
            keys={'client','updateTime','version'}
            require(typed_same({k:x for k,x in v.items()if k not in keys},{k:x for k,x in n.items()if k not in keys}),'non-session PCB head field changed')
            for val in (v,n):
                require(isinstance(val.get('client'),str) and re.fullmatch('[0-9a-fA-F]{16}',val['client']) is not None and type(val.get('updateTime'))is int and val['updateTime']>=0 and type(val.get('version'))is str and val['version']==str(val['updateTime']),'unconfirmed native session serialization field')
            require(n['updateTime']>=v['updateTime'],'native PCB version regressed');head_changes+=1
        else:
            raise ValueError('protected/unknown native atom changed: '+typ)
    require(changed==set(changes),'not all authorized existing via changes found exactly once')
    return dict(protected_atom_count=len(a)-len(changed)-len(cache)-head_changes,session_head_change_count=head_changes,changed_poured_cache_ids=sorted(cache),changed_via_ids=sorted(changed))

def exact_new_via_flashes(cam,targets,changes,ground):
    from via_neck_bound import unique_names
    from via_neck_flash import flashes
    from skill_copper_stage import cam_parser
    actual={}
    selected={t['id']:t for t in targets if t['kind']=='via' and t['id'] in changes}
    require(set(selected)==set(changes),'missing distinctly mapped final via')
    with zipfile.ZipFile(cam)as z:
        names=z.namelist();unique_names(names);parser,_=cam_parser()
        for l,ext in ((1,'.gtl'),(2,'.gbl')):
            files=[n for n in names if n.lower().endswith(ext)]
            require(len(files)==1,'ambiguous copper flash member')
            data=z.read(files[0]);fl=flashes(data,l);dark=[g for is_dark,g in parser.parse(data)if is_dark]
            for oid,t in selected.items():
                fs=[v for v in fl if v[0]=='Via' and math.dist(v[2],t['center'])<=.00003]
                require(len(fs)==1,'missing actual enlarged via flash')
                f=fs[0][3];rad=changes[oid][1]*.0254/2
                x,y=t['center'];bounds=(x-rad,y-rad,x+rad,y+rad)
                require(max(abs(a-b)for a,b in zip(f.bounds,bounds))<=.00003 and f.hausdorff_distance(t['geometry'])<.0001,'Gerber flash differs from requested enlarged land')
                matches=[g for g in dark if len(g.bounds)==4 and max(abs(a-b)for a,b in zip(g.bounds,f.bounds))<.0000001 and g.hausdorff_distance(f)<.00015]
                require(len(matches)==1 and matches[0].difference(ground[l]).area<=1e-10,'actual enlarged flash is not wholly part of the composed ground root')
                actual.setdefault(oid,{})[str(l)]=dict(physical_diameter_mm=f.bounds[2]-f.bounds[0],matched_center_mm=list(fs[0][2]))
    return actual
def strict_recheck(route_index,baseline,prepared,candidate,base_release,new_release,stage,policy,w):
    be,bc,bp=receipt(baseline,base_release,stage)
    ne,nc,np=receipt(candidate,new_release,stage)
    proposed,trial=screen(baseline,bc,bp,policy,w)
    require(proposed is not None and trial.get('status')=='new_candidate_requires_native_rebuild','no reproducible physical proposal')
    require(inspect_project(prepared)[2].read_bytes()==proposed,'prepared PCB does not equal independently recomputed proposal')
    wanted=trial['changed_vias']
    prior=live(route_index,PATHS);oldpaths=live(baseline,PATHS);newpaths=live(candidate,PATHS)
    require(prior==oldpaths,'combined rail/route/via changes not authorized')
    require(oldpaths.keys()==newpaths.keys() and set(i for k,i in newpaths if newpaths[k,i]!=oldpaths[k,i])==set(wanted),'unexpected physical routing delta')
    for oid,(d0,d1) in wanted.items():
        k=('VIA',oid);v=oldpaths[k];require(newpaths[k]==dict(v,viaDiameter=d1) and v['viaDiameter']==d0 and d1>d0,'via trial altered more than pad diameter')
    container=compare_full_container(inspect_project(baseline)[2],inspect_project(candidate)[2],wanted)
    bf=binding(baseline);cf=binding(candidate);pf=binding(prepared)
    for f in (pf,cf):
        require(f.keys()==bf.keys() and all(v==f[k] for k,v in bf.items()if not k.endswith('.epcb2')),'protected project files changed')
    og,ocu,od,onet,oh,ob,ot=ground_data(baseline,bc,bp,policy)
    ng,ncu,nd,nnet,nh,nb,nt=ground_data(candidate,nc,np,policy)
    require(oh==nh and ob.equals(nb) and onet.keys()==nnet.keys(),'drill, outline or nets changed')
    require(be['cam_connectivity']['component_pad_anchors']==ne['cam_connectivity']['component_pad_anchors'] and be['cam_connectivity']['actual_plated_drills']==ne['cam_connectivity']['actual_plated_drills'] and be['cam_connectivity']['actual_npth_drills']==ne['cam_connectivity']['actual_npth_drills'],'anchor/drill inventory differs')
    require(all(ne['both_side_legend'][s]['overlap_mm2']<=be['both_side_legend'][s]['overlap_mm2']+1e-8 for s in ('top','bottom')),'CAM ink/mask worsened')
    for k in onet:
        require(onet[k].difference(nnet[k]).area<=1e-8,'prior net copper lost')
        if k[0]!='GND':require(nnet[k].difference(onet[k]).area<=1e-8,'foreign net copper changed')
    require(og['reference_projection'].keys()==ng['reference_projection'].keys(),'projection coverage inventory differs')
    for k in og['reference_projection']:
        for field in ('uncovered_mm','away_from_pth_mm'):
            require(ng['reference_projection'][k][field]<=og['reference_projection'][k][field]+1e-6,'reference coverage worsened')
    final_flashes=exact_new_via_flashes(nc,nt,wanted,nd)
    # New ground metal must be local to the enlarged land. A repour of the
    # same source definitions cannot be used to justify unrelated copper.
    local=union_all([Point(*t['center']).buffer(wanted[t['id']][1]*.0254/2+max(.1,policy['clearance_mil']*.0254),quad_segs=96)for t in nt if t['kind']=='via' and t['id']in wanted])
    require(not local.is_empty and all(nd[l].difference(od[l]).difference(local).area<=1e-8 for l in(1,2)),'nonlocal ground copper change')

    width,clear,edge,margin,extra=policy_values(policy,w['proof_margin_mm'],w['clearance_margin_mm'],w['allowed_od_mil'])
    for t in nt:
        if t['id'] not in wanted or t['kind']!='via':continue
        p=Point(*t['center']);v=p.buffer(wanted[t['id']][1]*.0254/2/math.cos(math.pi/384),quad_segs=96)
        require(all(v.distance(ncu[l].difference(nd[l]))>=clear+extra for l in (1,2)),'actual enlarged via lost foreign clearance reserve')
        require(nb.covers(v) and nb.boundary.distance(v)>=edge,'actual enlarged via board margin lost')
    pth=next(v for k,v in oh.items()if k.lower()=='drill_pth_through.drl')
    passed=lambda result:{(x['source'],x['target']) for x in result['pairs']if x['status']=='planar_width_witness'}
    counts={}
    for n in (width,width+margin):
        a=passed(corridor(od,ot,pth,w['pairs'],n));b=passed(corridor(nd,nt,pth,w['pairs'],n))
        require(a<=b,'some prior planar corridor lost')
        # No artificial approval; even with new witness some pairs may remain unresolved.
        counts[str(n)]=dict(before=len(a),after=len(b))
    require(counts[str(width+margin)]['after']>counts[str(width+margin)]['before'],'no actual positive-margin conductor improvement')
    return dict(baseline_binding=bf,candidate_binding=cf,proposal=trial,counts=counts,baseline_cam_sha256=bp['gerber_sha256'],candidate_cam_sha256=np['gerber_sha256'],actual_final_via_flashes=final_flashes,full_native_container=container,scope='verified planar geometric improvement, not electrical return or release approval')
def rework(route_index,context,result):
    policy=context.get('policy',{})
    if 'ground_via_rework' not in policy:return result
    ev=result.setdefault('evidence',{})
    # Fall back to the exact preceding valid candidate on every refusal.
    # Do not change its classification, issues, or native evidence.
    route_index=Path(route_index);source=Path(context['source_index']);stage=Path(context['stage_dir']);source_before=binding(source);route_before=binding(route_index)
    info={};base=None;bb=None
    try:
        w=validate(policy,source)
        auth=context.get('authorization',{})
        require(all(auth.get(k) is True for k in ('native','native_offline','operate_copies')) and auth.get('publish') is False and auth.get('external_ai') is False,'bounded offline native authorization missing')
        require(source_before==context['source_binding'] and route_before==context['index_binding'],'source/staged input binding differs')
        require(not ev.get('rail_trial') and not ev.get('via_trial'),'cannot combine via neck with other physical route ECO')
        require(result.get('status')=='needs_review' and result.get('diagnostic_safe') is True,'normal copper stage not safe for rework')
        base=bound_path(result['candidate_index'],stage)
        bb=binding(base);require(ev['candidate_binding']==bb and live(route_index,PATHS)==live(base,PATHS),'preceding copper result not bound or changed routes')
        # Run an independent actual export before any proposed mutation.
        from skill_release_stage import run as release
        from skill_copper_stage import _run
        work=stage/'GroundViaRework';work.mkdir()
        s0=work/'BaselineCapture';s0.mkdir()
        before=release(base,dict(context,stage_dir=s0,index_binding=bb,policy=policy,diagnostic=True))
        (s0/'result.json').write_text(json.dumps(before,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        be,bc,bp=receipt(base,before,stage)
        revised,info=screen(base,bc,bp,policy,w)
        if revised is None:
            ev['ground_via_rework']=dict(state='unchanged',diagnostic=info)
            return result
        folder=work/'ProposedInput';require(allowed_destination(base.parent,folder),'not an independent proposed copy')
        copy_project(base.parent,folder,symlinks=False);prepared=folder/base.name
        require(binding(prepared)==bb,'proposal copy mismatch')
        inspect_project(prepared)[2].write_bytes(revised)
        pb=binding(prepared)
        s1=work/'CopperRebuild';s1.mkdir()
        new=_run(prepared,dict(context,stage_dir=s1,index_binding=pb,policy=policy))
        (s1/'result.json').write_text(json.dumps(new,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        require(new.get('status')=='needs_review' and new.get('diagnostic_safe') is True,'new native copper stage not safe')
        cand=bound_path(new['candidate_index'],stage);cb=binding(cand)
        require(new['evidence']['candidate_binding']==cb,'new copper candidate mismatch')
        s2=work/'FinalCapture';s2.mkdir()
        after=release(cand,dict(context,stage_dir=s2,index_binding=cb,policy=policy,diagnostic=True))
        (s2/'result.json').write_text(json.dumps(after,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        proof=strict_recheck(route_index,base,prepared,cand,before,after,stage,policy,w)
        require(binding(source)==source_before and binding(route_index)==route_before and binding(base)==bb and binding(prepared)==pb and binding(cand)==cb,'protected source changed during rework')
        rec=dict(state='verified_rework_candidate',baseline=str(base),prepared=str(prepared),baseline_receipt=str(s0/'result.json'),candidate_receipt=str(s2/'result.json'),baseline_receipt_sha256=plain_hash(s0/'result.json'),candidate_receipt_sha256=plain_hash(s2/'result.json'),proof=proof)
        new['evidence']['ground_via_rework']=rec
        # Never promote status or lose unresolved baseline issues/feedback.
        new['issues']=list(dict.fromkeys(result.get('issues',[])+new.get('issues',[])))
        new['feedback']=result.get('feedback',[])+new.get('feedback',[])
        return new
    except Exception as exc:
        require(binding(source)==source_before and binding(route_index)==route_before,'protected source changed while rejecting via proposal')
        if bb is not None and binding(base)!=bb:
            return dict(status='blocked',diagnostic_safe=False,evidence=dict(ground_via_rework=dict(state='blocked_changed_baseline')),issues=['protected baseline copper candidate changed'])
        ev['ground_via_rework']=dict(state='rejected_kept_baseline',reason=str(exc),diagnostic=info)
        return result
def verify_change(route_index,candidate,evidence,policy,context):
    """Pipeline-level protected-scope gate; recompute from captured actual files."""
    w=validate(policy,Path(context['source_index']))
    require(w is not None and context['authorization'].get('operate_copies') is True and context['authorization'].get('native_offline')is True and context['authorization'].get('native')is True and context['authorization'].get('external_ai')is False and context['authorization'].get('publish')is False,'unauthorized via ECO')
    stage=Path(context['stage_dir']);r=evidence['ground_via_rework'];require(r['state']=='verified_rework_candidate','unverified via ECO')
    baseline=bound_path(r['baseline'],stage);prepared=bound_path(r['prepared'],stage)
    b=bound_path(r['baseline_receipt'],stage);n=bound_path(r['candidate_receipt'],stage)
    require(plain_hash(b)==r['baseline_receipt_sha256'] and plain_hash(n)==r['candidate_receipt_sha256'],'independent receipt changed')
    actual=strict_recheck(route_index,baseline,prepared,candidate,json.loads(b.read_text('utf8')),json.loads(n.read_text('utf8')),stage,policy,w)
    require(actual==r['proof'],'actual via ECO proof differs from stage result')
