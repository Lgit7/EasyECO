"""One bounded official repour, for selected strict FullSkillDot only.

Preserve the first actual save and both fresh dual-format captures. A real
manufacturing command, geometry, native graph, outline, definition or rule
difference is a HOLD, never a reason to relax spacing or retry repeatedly.
"""
import base64,hashlib,json,math,re,zipfile
from pathlib import Path
from collections import Counter
from derived_gerber_fs46 import exact_members,LAYER_NAMES,fsha
from full_skill_precision_cam import words,bound47
from transaction import binding
from native import records,read,decode
from pcb_review import inspect_project
from output_paths import copy_project

def need(v,m):
    if not v:raise ValueError("initial copper stability HOLD: "+m)

def drill_semantics(data):
    # Only the precisely observed client timestamp field is inert. Keep
    # the exact version, TYPE, layer, hole-size and every unknown header.
    out=[];seen=0
    for line in data.splitlines():
        m=re.fullmatch(rb'(;EasyEDA Pro Client v[0-9]+[.][0-9]+[.][0-9]+), [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}',line)
        if m:
            seen+=1
            need(seen==1,"ambiguous repeated official drill timestamp")
            line=m[1]+b", <official timestamp>"
        out.append(line)
    return out

def same_artwork(before,after,precision):
    """Strict same-precision manufacturing identity, excluding only inert
    official timestamp fields. All Excellon semantics/unknown headers remain.
    No coordinate tolerance, area allowance, or reordered-primitive waiver.
    """
    need(precision in (5,6),"unknown official precision")
    out={}
    with zipfile.ZipFile(before) as a,zipfile.ZipFile(after) as b:
        aa,bb=a.namelist(),b.namelist()
        need(exact_members(aa) and exact_members(bb) and set(aa)==set(bb) and
             not a.testzip() and not b.testzip(),"different/incomplete CAM inventory")
        for n in sorted(aa):
            x,y=a.read(n),b.read(n)
            if n in LAYER_NAMES:
                r,s=words(x,precision),words(y,precision)
                need(r==s,"actual manufacturing primitives differ: "+n)
                out[n]={"meaningful_commands":len(r),"equal":True}
            elif n=="Drill_PTH_Through.DRL":
                r,s=drill_semantics(x),drill_semantics(y)
                need(r==s,"actual machining drill commands or semantic headers changed")
                out[n]={"semantic_lines":len(r),"equal":True}
            else:
                need(x==y,"actual auxiliary/probe member changed: "+n)
                out[n]={"byte_identical":True}
    return out

def check_operation(result,pour_ids,expected_state=None):
    def atoms(rows):
        need(isinstance(rows,list) and all(isinstance(r,dict) and set(r)=={'id','layer','net','islands'} for r in rows),"ambiguous native pour state")
        ids=[r['id'] for r in rows]
        need(len(ids)==len(set(ids)) and set(ids)==pour_ids,"native pour identity/coverage changed")
        return {r['id']:r for r in rows}
    need(result.get('saved') is True and type(result.get('rebuilt')) is int and result['rebuilt']>0
         and result.get('created')==[] and result.get('keepoutCreated')==[],"reopened native rebuild did not save or unexpectedly created objects")
    before,after=atoms(result.get('before')),atoms(result.get('after'))
    need(before==after,"rebuild changed native pour properties")
    if expected_state is not None:
        need(before==expected_state,"native operation properties differ from saved POUR definitions")

def snapshot(board):
    rows=list(records(board,'PCB'))
    need(len(rows)==len({(t,i) for t,i,o in rows}),"ambiguous physical record identity")
    # More restrictive than the routine copper-stage readback: no changed
    # native non-cache records (including complete POUR definitions/rules).
    fixed={ (t,i):o for t,i,o in rows if t!='POURED'}
    from skill_copper_stage import region_model
    model,_=region_model(board)
    defs=[p for p in model['objects'] if p['category']=='pour']
    caches=[p for p in model['objects'] if p['category']=='cached']
    ids={p['id'] for p in defs};parents={p['parent_id'] for p in caches}
    raw_defs={i:o for (t,i),o in fixed.items() if t=='POUR'}
    need(bool(ids) and len(ids)==len(defs)==len(caches)==len(raw_defs) and ids==parents==set(raw_defs)
         and not model['missing_cache'],"incomplete saved pour/cache inventory")
    raw_cache=sorted([[t,i,o] for t,i,o in rows if t=='POURED'],key=lambda v:v[:2])
    raw_parents={}
    for _,ident,body in raw_cache:
        try:k=json.loads(ident)
        except (TypeError,ValueError):raise ValueError("initial copper stability HOLD: unparsed raw POURED identity")
        need(isinstance(k,list) and len(k)==2 and k[0]=='POURED' and isinstance(k[1],str) and k[1] in ids and k[1] not in raw_parents,
             "unknown or duplicate raw POURED parent")
        need(isinstance(body,dict) and set(body)=={'pourFill'} and isinstance(body['pourFill'],list) and bool(body['pourFill']),
             "empty or unknown raw POURED declaration")
        groups=body['pourFill']
        for g in groups:
            need(isinstance(g,dict) and set(g)=={'fill','id','path','strokeWidth'} and
                 type(g['id']) is str and bool(g['id']) and type(g['fill']) is bool and
                 type(g['strokeWidth']) in (int,float) and math.isfinite(g['strokeWidth']) and
                 (g['strokeWidth']==0 if g['fill'] else g['strokeWidth']>0) and
                 isinstance(g['path'],list) and bool(g['path']),
                 "unknown raw POURED geometry group")
        need(len({g['id'] for g in groups})==len(groups),"duplicate raw POURED geometry group ID")
        raw_parents[k[1]]=ident
    # The ordinary preview deliberately ignores orphan cached shapes. A
    # strict stability proof must account for every raw declaration.
    need(len(raw_cache)==len(raw_parents)==len(ids) and set(raw_parents)==ids,
         "raw POURED count/parent coverage differs")
    need(all(p['net']==raw_defs[p['id']]['netName'] and p['layer']==raw_defs[p['id']]['layerId'] for p in defs)
         and all(p['id']==raw_parents[p['parent_id']] and p['net']==raw_defs[p['parent_id']]['netName']
                 and p['layer']==raw_defs[p['parent_id']]['layerId'] for p in caches),
         "raw/cache model parent net/layer declaration differs")
    raw_by_id={ident:body['pourFill'] for _,ident,body in raw_cache}
    for p in caches:
        groups=raw_by_id[p['id']]
        decoded=p['groups']
        need(len(decoded)==len(groups)==p['group_count'] and
             p['paths_count']==sum(len(g['paths']) for g in decoded) and
             all(q['mode']==('solid' if g['fill'] else 'stroke') and q['width']==g['strokeWidth']*10 and
                 len(q['paths'])==len(g['path']) for q,g in zip(decoded,groups)),
             "raw/cache decoded group/path inventory differs")
    h=hashlib.sha256(json.dumps(raw_cache,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return fixed,ids,h

def check_graph(result):
    row=result['after']
    need(row['shorts']==[] and row['splits']=={} and row['ground_root_count']==1 and
         row['via_count']==0 and all(v==0 for v in row['orphan_area_mm2'].values()),"actual CAM net graph not clean")
    need(set(row['delta'])=={'1','2'} and
         all(d[k]<=.005 for d in row['delta'].values() for k in
             ('outside_allowed_mm2','added_orphan_mm2','added_unapproved_mm2','removed_protected_mm2')),
         "actual CAM changed protected copper/exclusions")
    need(sum(d['added_mm2'] for d in row['delta'].values())>=.005,"no actual initial copper addition")
    need(all(v['status']=='geometry_supported' for v in row.get('power_regions',[])+row.get('keepout_actual',[])),
         "actual power bank neck/keepout proof not supported")

def capture_side(index,stage,policy,capability,row):
    from precision_cam_scope import source_shape
    from skill_release_stage import native_export
    from skill_finish_exec import capture_binding
    from finish_repour_proof import bound_drc
    idx,files,board,pages=inspect_project(index)
    now=source_shape(idx,files,policy,candidate=True)
    for key in ('anchor_count','anchor_identity_sha256','native_rules_sha256','copper_layers','via_count','effective_clearance_mm','edge_requirement_mm'):
        need(now[key]==capability[key],"selected candidate capability changed: "+key)
    cam,report,receipt,folder=native_export(idx,files,board,pages,stage,precision_policy=policy)
    row.update(candidate=str(idx),design_files=files,legacy_archive=str(cam),legacy_capture=receipt,
               capture_directory=str(folder),precision_cam=report.get('precision_cam',{}),native_summary=report.get('summary',{}))
    need(Path(folder).resolve().parent==Path(stage).resolve() and Path(cam).resolve()==Path(folder).resolve()/'native-gerber.zip',"capture not fresh stage-local")
    capture_binding(idx,cam,receipt);bound_drc(cam,receipt)
    rats=report.get('raw_flylines')
    need(report.get('summary',{}).get('clean') is True and isinstance(rats,dict) and rats.get('total')==0 and
         rats.get('items')==[] and rats.get('hasMore') is False,"native DRC/ERC or flyline proof not clean")
    meta=bound47(row['precision_cam']);raw=Path(meta['raw_archive'])
    raw_receipt=json.loads(Path(meta['raw_receipt']).read_bytes())
    need(Path(raw_receipt['new_index']).resolve()==Path(idx).resolve() and raw_receipt['design_files']==files and
         meta['physical']['legacy_gerber_sha256']==receipt['gerber_sha256'] and raw.parent.parent==Path(folder).resolve(),
         "fresh same-revision dual capture authority changed")
    capture_binding(idx,raw,raw_receipt)
    need(binding(idx)==files,"candidate changed during export")
    from local_stage_progress import checkpoint,active
    if active():checkpoint('reopened-side',(cam,receipt['gerber_sha256']),(meta['raw_receipt'],meta['raw_receipt_sha256']))
    netlists=json.loads((Path(folder)/'native-netlists.json').read_bytes())
    return dict(index=idx,files=files,board=board,legacy=Path(cam),raw=raw,receipt=receipt,raw_receipt=raw_receipt,
                meta=meta,report=report,layout_netlist=netlists['layout'],folder=Path(folder))

def prove_against_routed(side,origin,baseline_cam,baseline_binding,policy,power_proof,keepouts,row):
    from skill_copper_stage import cam_compare
    need(binding(origin)==baseline_binding['design_files'] and fsha(baseline_cam)==baseline_binding['gerber_sha256'],
         "original routed input or CAM changed")
    for field,cam,receipt in [('legacy_graph',side['legacy'],side['receipt']),('precise_graph',side['raw'],side['raw_receipt'])]:
        result=cam_compare(origin,side['index'],baseline_cam,cam,policy,power_proof,keepouts,
                           projection_bindings=(baseline_binding,{'design_files':side['files'],'gerber_sha256':receipt['gerber_sha256']}))
        row[field]=result
        check_graph(result)
        need(len(result['after'].get('power_regions',[]))==len(power_proof),"missing actual power proof")
        from local_stage_progress import checkpoint,active
        if active():
            need(binding(side['index'])==side['files'] and binding(origin)==baseline_binding['design_files'],"routed evidence changed")
            checkpoint('routed-legacy' if field=='legacy_graph' else 'routed-precise',
                       (cam,receipt['gerber_sha256']),(Path(cam).parent/'capture-receipt.json',fsha(Path(cam).parent/'capture-receipt.json')))
    need(binding(origin)==baseline_binding['design_files'],"routed design changed during CAM checks")

def stabilize(first,stage,policy,capability,origin,baseline_cam,baseline_binding,
              first_legacy,first_legacy_sha,power_proof,keepouts,record):
    """After an already safe initial creation, exactly one official rebuild."""
    from skill_copper_stage import invoke,isolate_native_save,save_gerber
    stage=Path(stage).resolve(strict=True);first=Path(first).resolve(strict=True)
    origin=Path(origin).resolve(strict=True);first_files=binding(first)
    record.update(status='hold',scope='selected strict FullSkillDot; one native reopen/rebuild only; no electrical/manufacturing approval',
                  first_creation_archive=str(first_legacy),first_creation_archive_sha256=first_legacy_sha,
                  native_rebuild_attempts=0,manufacturing_approval=False)
    need(first.parent==stage/"CopperCandidate" and origin.parent==stage/"input" and first.name==origin.name and
         Path(first_legacy).resolve()==stage/"after-copper-initial.zip" and Path(baseline_cam).resolve()==stage/"before-copper.zip" and
         fsha(first_legacy)==first_legacy_sha,"initial actual isolated save/capture changed")
    first_index,_,first_board,_=inspect_project(first)
    fixed,ids,cache_hash=snapshot(first_board)
    expected_state={i:dict(id=i,layer=o['layerId'],net=o['netName'],islands=o['keepIsland'])
                    for (t,i),o in fixed.items() if t=='POUR'}
    need(set(expected_state)==ids and all(v['islands'] is False for v in expected_state.values()),
         "saved POUR native definitions not uniquely supported")
    pre=record.setdefault('first',{});a=capture_side(first,stage,policy,capability,pre)
    need(a['files']==first_files,"initial actual native reopened copy changed")
    pre['legacy_same_as_initial_creation']=same_artwork(first_legacy,a['legacy'],5)
    prove_against_routed(a,origin,baseline_cam,baseline_binding,policy,power_proof,keepouts,pre)
    # A new independent work copy of the already saved exact definitions.
    work=stage/'CopperStabilizeWork';copy_project(first.parent,work,symlinks=False)
    working=work/first.name
    need(binding(working)==first_files and binding(first)==first_files,"stability input copy mismatch")
    record['native_rebuild_attempts']=1
    result=invoke(working,'rebuild')
    record['second_native_operation']=result
    check_operation(result,ids,expected_state)
    target,extraction=isolate_native_save(first,working,stage/'CopperStabilized')
    post=record.setdefault('second',{})
    post.update(candidate=str(target),design_files=binding(target),index_isolation=extraction)
    _,files,board,_=inspect_project(target)
    fixed2,ids2,cache_hash2=snapshot(board)
    need(fixed==fixed2 and ids==ids2 and binding(first)==first_files and read(first)['parts']==read(target)['parts'],
         "official repour changed definitions, route, rules, board, terminal or non-cache objects")
    record.update(native_defined_pours=len(ids),first_cache_sha256=cache_hash,second_cache_sha256=cache_hash2,
                  native_cache_records_equal=cache_hash==cache_hash2,protected_noncache_records_equal=True)
    from local_stage_progress import checkpoint,active
    if active():checkpoint('native-rebuild-saved',(board,fsha(board)))
    b=capture_side(target,stage,policy,capability,post)
    need(b['files']==files and a['folder']!=b['folder'],"second actual capture is not independent")
    prove_against_routed(b,origin,baseline_cam,baseline_binding,policy,power_proof,keepouts,post)
    # Preserve exact identity path. A distinct, evidence-bound controlled
    # source-repour path may prove genuine finite micro-change without
    # claiming raw primitive equality or weakening any physical limit.
    exact=True
    try:
        lx=same_artwork(a['legacy'],b['legacy'],5)
        px=same_artwork(a['meta']['review_archive'],b['meta']['review_archive'],6)
    except ValueError:
        if not (capability.get('anchor_count') and policy.get('copper_plan') and
                isinstance(policy.get('power_copper_plan'),list) and len(policy['power_copper_plan'])==1):raise
        from controlled_copper_repour import prove_stability
        cp=prove_stability(a,b,policy);exact=False
        record['controlled_same_root_repour']=cp
        record['controlled_policy']=json.loads(json.dumps(policy,ensure_ascii=False,sort_keys=True,allow_nan=False))
    if exact:
        record['legacy_artwork_equivalence']=lx
        record['precise_artwork_equivalence']=px
        need(pre['legacy_graph']==post['legacy_graph'] and pre['precise_graph']==post['precise_graph'],
             "actual first/second net graph, power, reference or physical metrics differ")
    # Keep the original after-copper filename contract. The primary final
    # archive is a byte-identical new alias of the second *fresh* native
    # export; the first archive and both precision captures stay intact.
    data=b['legacy'].read_bytes()
    need(hashlib.sha256(data).hexdigest()==b['receipt']['gerber_sha256'],"final fresh native CAM changed")
    final=save_gerber(dict(base64=base64.b64encode(data).decode('ascii'),size=len(data)),stage/'after-copper.zip')
    need(final['sha256']==b['receipt']['gerber_sha256'] and binding(first)==first_files and
         binding(target)==files and binding(origin)==baseline_binding['design_files'] and fsha(first_legacy)==first_legacy_sha,
         "protected source/initial/final capture changed")
    bound47(a['meta']);bound47(b['meta'])
    record.update(status='complete',physical_cam_equivalent=exact,exact_legacy_and_precise_manufacturing_equivalence=exact,
                  final_candidate_binding=files,final_legacy_alias=final,manufacturing_approval=False)
    if not exact:record['controlled_same_root_repour_verified']=True
    if active():checkpoint('stable-candidate',(stage/'after-copper.zip',final['sha256']),
                           (b['meta']['raw_receipt'],b['meta']['raw_receipt_sha256']))
    return target,files,final,post['legacy_graph'],b['report'],b['layout_netlist']


def inventory_fields(board):
    from skill_copper_stage import region_model
    model,_=region_model(board)
    defs=[p for p in model['objects'] if p['category']=='pour']
    caches=[p for p in model['objects'] if p['category']=='cached']
    return dict(post_regions=model['totals'],post_drawn=model['drawn'],
        saved_pours=[{k:p[k] for k in ("id","net","layer","keep_island","groups")} for p in defs],
        actual_copper=[{"id":p["parent_id"],"layer":p["layer"],"net":p["net"],"path_count":p["paths_count"]} for p in caches])

def verify_grid(board,grid,*,created_ids=None,expected_ids=None):
    from skill_copper_stage import region_model
    from ground_generation_grid import verify_saved
    model,_=region_model(board)
    all_defs=[v for v in model['objects'] if v['category']=='pour']
    defs=[v for v in all_defs if v['net']=='GND']
    # The official editor can normalize generated pour names to uppercase.
    # Normalize name only, like the creation gate; never net, layer or ID.
    fields={'method','native_grid_mil','native_grid_mm','source_outline_bounds_mil','path_bounds_mil',
            'minimum_exact_outer_edge_mm','requested_generation_edge_mm','prospective_area_delta_mm2',
            'manufactured_clearance_verified','native_cache_stability_verified','name','layer','net'}
    need(isinstance(grid,list) and len(grid)==len(defs)==2 and
         all(isinstance(v,dict) and set(v)==fields and type(v['name']) is str and bool(v['name'])
             and v['net']=='GND' and type(v['layer']) is int
             and v['native_grid_mil']==.0001 and v['native_grid_mm']==.00000254
             and v['manufactured_clearance_verified'] is False and v['native_cache_stability_verified'] is False
             and isinstance(v['path_bounds_mil'],list) and len(v['path_bounds_mil'])==4 for v in grid) and
         {v['layer'] for v in grid}=={1,2} and len({v['name'].casefold() for v in grid})==2,
         "missing/invalid exact new grid on both actual GND layers")
    ids={}
    for proof in grid:
        # A name collision on any other power/net/layer is ambiguous.
        matches=[v for v in all_defs if type(v.get('name')) is str and v['name'].casefold()==proof['name'].casefold()]
        need(len(matches)==1,"saved grid proof does not uniquely identify actual GND definition")
        q=matches[0]
        need(q['net']==proof['net'] and type(q['layer']) is int and q['layer']==proof['layer']
             and type(q['id']) is str and bool(q['id']) and q['id'] not in ids.values() and
             sum(v.get('id')==q['id'] for v in all_defs)==1,
             "saved grid net/layer or unique native ID differs")
        need(q['ignored_paths']==0 and len(q['groups'])==1 and len(q['groups'][0]['paths'])==1,
             "second actual GND definition has ambiguous contour")
        verify_saved(q['groups'][0]['paths'][0],proof)
        ids[str(q['layer'])]=q['id']
    if created_ids is not None:
        need(isinstance(created_ids,list) and all(type(v) is str and bool(v) for v in created_ids) and
             len(created_ids)==len(set(created_ids)) and set(ids.values())<=set(created_ids),
             "saved GND IDs are not from the original actual creation")
    if expected_ids is not None:
        need(ids==expected_ids,"saved GND native IDs changed between actual candidates")
    return ids

def member_alias(meta,path,expected):
    path=Path(path).resolve(strict=True)
    need(isinstance(meta,dict) and Path(meta.get('path','')).resolve(strict=True)==path and
         meta.get('sha256')==expected==fsha(path),"actual legacy CAM alias identity changed")
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        need(exact_members(names) and not z.testzip(),"actual legacy CAM alias inventory")
        members={n:dict(bytes=len(z.read(n)),sha256=hashlib.sha256(z.read(n)).hexdigest()) for n in names}
    need(meta.get('files')==members,"actual legacy member receipt differs")
    return path

def verify_side(row,expected,stage):
    """Re-read the actual candidate and dual raw receipts, not their flags."""
    from skill_finish_exec import capture_binding
    from finish_repour_proof import bound_drc
    idx,files,board,_=inspect_project(expected)
    need(Path(row.get('candidate','')).resolve(strict=True)==idx.resolve() and
         row.get('design_files')==files==binding(idx),"stability side candidate/binding changed")
    folder=Path(row['capture_directory']).resolve(strict=True)
    cam=Path(row['legacy_archive']).resolve(strict=True)
    need(folder.parent==stage and folder.name.startswith('native-evidence-') and
         cam==folder/'native-gerber.zip',"stale or foreign stage capture directory")
    receipt=row['legacy_capture']
    need(json.loads((folder/'capture-receipt.json').read_bytes())==receipt and
         receipt.get('design_files')==files and receipt.get('pcb_sha256')==fsha(board),"actual legacy capture receipt differs")
    capture_binding(idx,cam,receipt)
    bound_drc(cam,receipt)
    meta=bound47(row['precision_cam'])
    raw=Path(meta['raw_archive']).resolve(strict=True)
    raw_receipt=Path(meta['raw_receipt']).resolve(strict=True)
    rr=json.loads(raw_receipt.read_bytes())
    need(raw==folder/'official-fs46'/'native-gerber-FS46.zip' and raw_receipt==raw.parent/'capture-receipt.json' and
         Path(rr['new_index']).resolve(strict=True)==idx.resolve() and rr['design_files']==files and
         rr.get('legacy_raw_archive_sha256')==receipt['gerber_sha256'] and
         meta['physical']['same_revision_design_files']==files and
         meta['physical']['legacy_gerber_sha256']==receipt['gerber_sha256'] and
         set(meta['physical']['strict_graph'])=={'1','2'},"actual precise capture detached from saved side")
    capture_binding(idx,raw,rr)
    report=json.loads((folder/'native-drc.json').read_bytes())
    need(report['summary'].get('clean') is True and report['summary']==row.get('native_summary') and
         report.get('flylines')==0 and report.get('pad_map_errors')==[],"actual fresh native report not clean")
    return dict(index=idx,files=files,board=board,folder=folder,legacy=cam,receipt=receipt,meta=meta,report=report)

def proof_same(a,b):
    if type(a)!=type(b):return False
    if isinstance(a,float):return math.isfinite(a) and math.isfinite(b) and abs(a-b)<=1e-10
    if isinstance(a,dict):return a.keys()==b.keys() and all(proof_same(a[k],b[k]) for k in a)
    if isinstance(a,list):return len(a)==len(b) and all(proof_same(x,y) for x,y in zip(a,b))
    return a==b


def verify_evidence(evidence,candidate,files,*,stage_directory=None):
    """Hard gate again before finish and before a possible independent audit
    acceptance. First and second are distinct actual captures; metadata alone
    cannot substitute old artifacts or manufacture a stable result.
    """
    idx=Path(candidate).resolve(strict=True)
    stage=idx.parent.parent
    need(idx.parent==stage/'CopperStabilized' and (stage_directory is None or stage==Path(stage_directory).resolve(strict=True)) and
         binding(idx)==files==evidence.get('candidate_binding'),"not the selected final stability candidate")
    st=evidence.get('initial_copper_stability',{})
    exact=st.get('physical_cam_equivalent') is True and st.get('exact_legacy_and_precise_manufacturing_equivalence') is True
    controlled=(st.get('physical_cam_equivalent') is False and st.get('exact_legacy_and_precise_manufacturing_equivalence') is False
                and st.get('controlled_same_root_repour_verified') is True and isinstance(st.get('controlled_same_root_repour'),dict))
    need(st.get('status')=='complete' and st.get('native_rebuild_attempts')==1 and
         ((exact and not st.get('controlled_same_root_repour_verified')) or controlled) and
         st.get('manufacturing_approval') is False and st.get('final_candidate_binding')==files and
         st.get('protected_noncache_records_equal') is True,"missing one-time actual stable evidence")
    a=verify_side(st['first'],stage/'CopperCandidate'/idx.name,stage)
    from local_stage_progress import checkpoint,active
    if active():checkpoint('saved-side-a',(a['legacy'],a['receipt']['gerber_sha256']),
                           (a['meta']['raw_receipt'],a['meta']['raw_receipt_sha256']))
    b=verify_side(st['second'],idx,stage)
    if active():checkpoint('saved-side-b',(b['legacy'],b['receipt']['gerber_sha256']),
                           (b['meta']['raw_receipt'],b['meta']['raw_receipt_sha256']))
    need(a['folder']!=b['folder'] and a['index']!=b['index'] and b['files']==files and b['receipt']['design_files']==files,
         "first/second actual captures reused or different final revision")
    first_receipt=st.get('first_creation_legacy',{})
    original=member_alias(first_receipt,stage/'after-copper-initial.zip',st.get('first_creation_archive_sha256'))
    need(Path(st['first_creation_archive']).resolve(strict=True)==original,
         "first actual creation archive path changed")
    final=member_alias(evidence.get('post_gerber'),stage/'after-copper.zip',b['receipt']['gerber_sha256'])
    need(st.get('final_legacy_alias')==evidence['post_gerber'] and fsha(final)==fsha(b['legacy']),
         "selected final legacy alias is not the second actual raw capture")
    need(same_artwork(original,a['legacy'],5)==st['first']['legacy_same_as_initial_creation'],
         "first creation/reopened actual manufacturing identity changed")
    if exact:
        need(same_artwork(a['legacy'],b['legacy'],5)==st['legacy_artwork_equivalence'] and
             same_artwork(a['meta']['review_archive'],b['meta']['review_archive'],6)==st['precise_artwork_equivalence'],
             "fresh actual manufacturing equivalence changed")
    else:
        from precision_cam_scope import digest
        from controlled_copper_repour import prove_stability
        policy=st.get('controlled_policy')
        need(isinstance(policy,dict) and digest(policy)==evidence['precision_cam_stage_binding']['stage_policy_sha256'],
             "controlled actual policy is not bound to selected stage")
        need(proof_same(prove_stability(a,b,policy),st['controlled_same_root_repour']),
             "controlled actual repour geometry evidence changed")
    fa,ids,ha=snapshot(a['board']);fb,ids_b,hb=snapshot(b['board'])
    need(fa==fb and ids==ids_b and len(ids)==st['native_defined_pours'] and
         ha==st['first_cache_sha256'] and hb==st['second_cache_sha256'] and
         st['native_cache_records_equal']==(ha==hb),"actual raw definitions/cache identity differs")
    state={i:dict(id=i,layer=o['layerId'],net=o['netName'],islands=o['keepIsland'])
           for (t,i),o in fa.items() if t=='POUR'}
    check_operation(st['second_native_operation'],ids,state)
    created=evidence.get('native_operation',{}).get('created')
    need(isinstance(created,list) and all(type(v) is str and bool(v) for v in created)
         and len(created)==len(set(created)) and set(created)==ids,
         "actual native creation IDs do not match preserved POUR definitions")
    first_grid_ids=None
    for q,first in ((a,True),(b,False)):
        info=inventory_fields(q['board'])
        for k,v in info.items():
            need((st.get('first_creation_'+k) if first else evidence.get(k))==v,
                 "actual first/second copper CAD inventory differs: "+k)
        current_grid_ids=verify_grid(q['board'],evidence.get('ground_generation_grid'),
                                     created_ids=created,expected_ids=first_grid_ids)
        if first:first_grid_ids=current_grid_ids
    for side in (st['first'],st['second']):
        check_graph(side['legacy_graph']);check_graph(side['precise_graph'])
    need(st['first_creation_graph']==st['first']['legacy_graph'] and
         st['second']['legacy_graph']==evidence.get('cam'),"actual stage CAM graph evidence differs")
    if exact:
        need(st['first']['legacy_graph']==st['second']['legacy_graph'] and
             st['first']['precise_graph']==st['second']['precise_graph'],"actual first/second CAM graph evidence differs")
    else:
        # Re-run both actual whole graph/keepout/power/reference comparisons
        # against the original routed source; stored booleans do not pass.
        origin=stage/'input'/idx.name;baseline=stage/'before-copper.zip'
        base=evidence['input_binding']
        need(binding(origin)==base and fsha(baseline)==evidence['pre_gerber']['sha256'],
             "original routed comparison evidence changed")
        for q,which in ((a,'first'),(b,'second')):
            q['raw']=Path(q['meta']['raw_archive']);q['raw_receipt']=json.loads(Path(q['meta']['raw_receipt']).read_bytes())
            rebuilt={}
            prove_against_routed(q,origin,baseline,dict(design_files=base,gerber_sha256=fsha(baseline)),policy,
                                 evidence['power_proof'],evidence['resolved_keepouts'],rebuilt)
            need(all(proof_same(rebuilt[k],st[which][k]) for k in ('legacy_graph','precise_graph')),
                 "controlled actual routed graph proof changed")
    report=b['report']
    nets=json.loads((b['folder']/'native-netlists.json').read_bytes())
    need(evidence.get('post_drc')==report['results']['pcb'] and evidence.get('post_ratlines')==report['raw_flylines'] and
         evidence.get('post_native_netlist')==hashlib.sha256(json.dumps(decode(nets['layout']),sort_keys=True).encode()).hexdigest(),
         "selected second native DRC/flyline/netlist receipt differs")
    need(binding(a['index'])==a['files'] and binding(idx)==files and fsha(final)==b['receipt']['gerber_sha256'],
         "saved first/final authority changed during recheck")
    if active():checkpoint('stable-recheck',(final,b['receipt']['gerber_sha256']),
                           (b['meta']['raw_receipt'],b['meta']['raw_receipt_sha256']))
    return True
