"""Capability selection is internal to the authorized FullSkillDot runner.
Selection occurs once from saved preflight CAD and authority evidence, never
from user-provided booleans, and is immutable across rounds and stages.
Nonselected work keeps the existing gates and makes no FS46 compliance claim.
"""
import json,hashlib,sys,math
from pathlib import Path
MODE='official-fs45-and-derived-fs46-v1'
SCHEMA='full-skill-precise-cam-capability-v1'
AUTH_KEYS=('native','native_offline','operate_copies')
def need(v,m):
    if not v:raise ValueError('precision CAM capability HOLD: '+m)
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()
def allowed(auth):return all(auth.get(k) is True for k in AUTH_KEYS) and auth.get('publish') is False
def source_shape(index,files,policy,*,candidate):
    from pcb_review import inspect_project
    from native import records
    from skill_copper_stage import collect_regions,region_model
    from finish_repour_proof import policy_scope
    from skill_finish_exec import _target_objects
    from layout_skill import SCRIPTS
    ip,binding,board,_=inspect_project(index)
    need(binding==files,'source/candidate design binding differs')
    rows=list(records(board,'PCB'));o={(t,i):b for t,i,b in rows}
    need(len(o)==len(rows),'ambiguous native record identity')
    # The strict one-time creation-stability capability is only defined
    # for sources with no saved copper definitions or cached copper. Do
    # not select an existing fixed-pour process and later fall back.
    if not candidate:
        need(not any(t in ('POUR','POURED') for t,i in o),
             'existing native copper definition/cache; new-pours-only initial stability unsupported')
    m=collect_regions(rows)
    need(m.get('copper_layers')==[1,2] and not m.get('omitted') and not m.get('excluded') and not m.get('missing_cache'),'unsupported stack, unresolved region/cache or keepout scope')
    need(not any(t=='VIA' for t,i in o),'actual vias are outside current precision adapter')
    clearance,edge=policy_scope(o,policy,m)
    # The source may legitimately be schematic-only placement with no board
    # frame yet; do not invent one. Later the selected saved PCB must have
    # the real strict rectangle read by region_model.
    if candidate or m.get('outlines'):
        from shapely.geometry import box
        _,outline=region_model(board)
        need(outline.equals(box(*outline.bounds)),'unsupported/nonrectangular actual outline')
    else:
        frame=policy.get('board_mm')
        need(isinstance(frame,list) and len(frame)==2 and all(type(x) in (int,float) and math.isfinite(x) and 0<x<=500 for x in frame),'no real source frame or declared placement board')
    sys.path.insert(0,str(SCRIPTS))
    try:_,obs=_target_objects(board,SCRIPTS)
    finally:sys.path.remove(str(SCRIPTS))
    need(obs and all(x['kind']=='PTH' and x['supported'] is True and x['layers']=={1,2} and x.get('net') and x.get('name') and x.get('id') for x in obs),'not all uniquely supported electrical through-hole terminals')
    atoms=sorted([[q['name'],q['net'],q['id'],q['kind'],sorted(q['layers'])] for q in obs])
    need(len(atoms)==len({x[0] for x in atoms})==len({x[2] for x in atoms}),'ambiguous terminal identity')
    rules=[[t,i,v] for (t,i),v in sorted(o.items()) if t in ('RULE','RULE_TEMPLATE')]
    return dict(anchor_count=len(atoms),anchor_identity_sha256=digest(atoms),native_rules_sha256=digest(rules),copper_layers=[1,2],via_count=0,source_outline_present=bool(m.get('outlines')),effective_clearance_mm=clearance,edge_requirement_mm=edge)
def choose(index,files,policy,matched_pins,*,explicit_dot,session_id,auth):
    row=dict(schema=SCHEMA,session_id=session_id,source_design_files=files,effective_policy_sha256=digest(policy),
             origin='explicit_full_skill_dot' if explicit_dot else 'legacy_workflow',
             status='not_selected',reason='legacy/default workflow, no new FS46 compliance claim',native_authority_matched_pins=matched_pins)
    if explicit_dot:
        from transaction import binding
        need(type(explicit_dot) is bool and allowed(auth),'unapproved native capability selection')
        need(binding(index)==files,'changed source before capability selection')
        try:
            shape=source_shape(index,files,policy,candidate=False)
        except Exception as exc:
            row.update(status='not_selected',reason='precision adapter currently unsupported: '+str(exc)[:400]+'; existing legacy gates remain; no FS46 claim')
        else:
            need(type(matched_pins) is int and matched_pins==shape['anchor_count'],'actual native preflight authority differs from physical terminal inventory')
            row.update(status='selected',reason='authorized FullSkillDot and verified supported two-layer all-PTH physical/native-rule scope without existing native pours/cache',capability=shape,initial_stability_scope='new_pours_only')
        need(binding(index)==files,'changed source during capability selection')
    row['scope_sha256']=digest(row)
    return row
def validate(receipt):
    need(isinstance(receipt,dict),'missing native capability record')
    p=dict(receipt);h=p.pop('scope_sha256',None)
    need(p.get('schema')==SCHEMA and p.get('status') in ('selected','not_selected') and h==digest(p),'invalid capability receipt identity')
    if p['status']=='selected':need(p.get('origin')=='explicit_full_skill_dot' and isinstance(p.get('capability'),dict) and p.get('initial_stability_scope')=='new_pours_only','scope not authorized for new-pours-only initial stability')
    return receipt
def enabled(context,index=None):
    marker=context.get('native_cam_evidence_mode')
    chosen=context.get('precision_cam_scope')
    previous=context.get('previous',[])
    pre=next((s for s in previous if s.get('stage')=='preflight'),None) if isinstance(previous,list) else None
    old=pre.get('evidence',{}).get('precision_cam_scope') if pre else None
    # Default/standalone calls have neither proof nor marker. A selected
    # prior stage cannot become a legacy run if a later caller drops fields.
    if chosen is None and old is None:
        need(marker is None,'unbound precision mode marker')
        return False
    v=validate(chosen)
    need(old==v and context.get('session_id')==v['session_id'] and context.get('source_binding')==v['source_design_files'] and pre.get('input_binding')==v['source_design_files'] and pre.get('evidence',{}).get('matched_pins')==v['native_authority_matched_pins'],'source/session or preflight capability record changed')
    expected=dict(scope_sha256=v['scope_sha256'],effective_policy_sha256=v['effective_policy_sha256'],stage_policy_sha256=digest(context.get('policy')),candidate_binding_sha256=digest(context.get('index_binding')))
    need(context.get('precision_cam_stage_binding')==expected,'current policy/candidate scope binding missing or changed')
    if v['status']=='not_selected':
        need(marker is None,'unexpected precision activation outside supported scope');return False
    need(marker==MODE and allowed(context.get('authorization',{})),'selected precision scope cannot silently fall back')
    need(index is not None and isinstance(context.get('policy'),dict) and isinstance(context.get('index_binding'),dict),'selected candidate proof missing')
    current=source_shape(index,context['index_binding'],context['policy'],candidate=True)
    base=v['capability']
    for key in ('anchor_count','anchor_identity_sha256','native_rules_sha256','copper_layers','via_count','effective_clearance_mm','edge_requirement_mm'):
        need(current[key]==base[key],'selected physical capability changed: '+key)
    return True
