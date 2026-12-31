"""Alternative strict 1-Gerber-step proof by exact common positive material.

Same real immutable dark Gerber primitive, active parameters, multiplicity,
same native owner and same anchored physical root denote the same material.
Such material cannot itself be a new/lost remote change, even though separate
conservative inner/outer enclosures of an identical arc are not equal.

No enlarged displacement buffer, changed area budget, clearance, neck,
DRC, geometry or release authority. Unsupported input fails closed.
"""
from pathlib import Path
from collections import Counter,defaultdict
import json,math,hashlib,zipfile
from shapely import union_all
from shapely.geometry import Polygon
from finish_repour_proof import require,sha,bound_drc,check_tear_ops
from finish_gerber_bounds import shape,enclosure,EPS
from controlled_copper_repour import cache_geometry,map_copper,power_binding
from power_repour_binding import native_pairs,unique_owners
from full_skill_precision_cam import MODE,bound47,owned_cam
from precision_cam_scope import validate,digest
from transaction import binding
from pcb_review import inspect_project
from native import records
from copper_initial_stability import snapshot,verify_grid

def j(p):
    return json.loads(Path(p).read_bytes())

def stable_scope(index,files,stage,context,previous):
    """Eligible only for the actual saved selected-stability stage. The
    token is local controller data, never a model or native approval."""
    if not isinstance(previous,dict) or previous.get('stage')!='copper':return None
    e=previous.get('evidence',{});st=e.get('initial_copper_stability',{})
    if st.get('status')!='complete':return None
    token=dict(precision_scope=context['precision_cam_scope'],stage_binding=context['precision_cam_stage_binding'],
               prior_report_sha256=previous['report_sha256'])
    actual=stable_authority(index,files,stage,token)
    require(actual=={k:v for k,v in previous.items() if k!='report_sha256'},
            'controlled finish previous record differs from actual saved copper report')
    return token

def stable_authority(index,files,stage,token,policy=None):
    require(isinstance(token,dict) and set(token)=={'precision_scope','stage_binding','prior_report_sha256'},
            'missing explicit selected stabilized copper scope')
    stage=Path(stage).resolve(strict=True);index=Path(index).resolve(strict=True)
    require(stage.name=='04-finish' and index.parent==stage/'input' and binding(index)==files,
            'not live exact isolated finish input')
    cap=validate(token['precision_scope']);sb=token['stage_binding']
    require(cap['status']=='selected' and sb.get('scope_sha256')==cap['scope_sha256'] and
            sb.get('effective_policy_sha256')==cap['effective_policy_sha256'] and
            sb.get('candidate_binding_sha256')==digest(files) and
            (policy is None or sb.get('stage_policy_sha256')==digest(policy)),
            'controlled finish selection, source or stage policy changed')
    prev=stage.parent/'03-copper';report=prev/'stage-result.json'
    require(sha(report)==token['prior_report_sha256'],'prior actual copper report changed')
    row=j(report);e=row['evidence'];st=e['initial_copper_stability'];candidate=Path(row['candidate']).resolve(strict=True)
    require(row.get('stage')=='copper' and row.get('status') in ('passed','needs_review') and
            row.get('output_binding')==e.get('candidate_binding')==st.get('final_candidate_binding')==files and
            candidate==prev/'CopperStabilized'/index.name and binding(candidate)==files,
            'prior actual stable output not the current exact source')
    require(e.get('precision_cam_scope')==cap and e.get('precision_cam_required')==MODE and
            e['precision_cam_stage_binding']['scope_sha256']==cap['scope_sha256'] and
            e['precision_cam_stage_binding']['effective_policy_sha256']==cap['effective_policy_sha256'] and
            e['precision_cam_stage_binding']['stage_policy_sha256']==sb['stage_policy_sha256'] and
            e['precision_cam_stage_binding']['candidate_binding_sha256']==digest(row['input_binding']),
            'prior selected stage scope changed')
    exact=st.get('physical_cam_equivalent') is True and st.get('exact_legacy_and_precise_manufacturing_equivalence') is True and not st.get('controlled_same_root_repour_verified')
    controlled=st.get('physical_cam_equivalent') is False and st.get('exact_legacy_and_precise_manufacturing_equivalence') is False and st.get('controlled_same_root_repour_verified') is True
    require(st.get('status')=='complete' and st.get('native_rebuild_attempts')==1 and (exact or controlled) and
            st.get('manufacturing_approval') is False and st.get('protected_noncache_records_equal') is True and
            st.get('final_legacy_alias')==e.get('post_gerber'),'prior actual stability not proved')
    first=Path(st['first']['candidate']).resolve(strict=True);second=Path(st['second']['candidate']).resolve(strict=True)
    require(first==prev/'CopperCandidate'/index.name and second==candidate and binding(first)==st['first']['design_files'] and
            binding(second)==st['second']['design_files']==files,'prior actual stable side revision differs')
    m=[bound47(st[k]['precision_cam']) for k in ('first','second')]
    require(m[0]['raw_archive']!=m[1]['raw_archive'] and
            m[0]['physical']['same_revision_design_files']==binding(first) and m[1]['physical']['same_revision_design_files']==files,
            'prior actual same-revision precise sides reused/mismatched')
    raw=j(m[1]['raw_receipt']);alias=prev/'after-copper.zip'
    require(Path(e['post_gerber']['path']).resolve(strict=True)==alias and sha(alias)==e['post_gerber']['sha256']==raw['legacy_raw_archive_sha256'],
            'prior actual selected final copper native archive changed')
    created=e['native_operation']['created']
    ids=verify_grid(inspect_project(first)[2],e['ground_generation_grid'],created_ids=created)
    verify_grid(inspect_project(second)[2],e['ground_generation_grid'],created_ids=created,expected_ids=ids)
    return row

def official_side(index,raw,receipt,part,derived,policy,stage,progress_seen):
    raw=Path(raw).resolve(strict=True);derived=Path(derived).resolve(strict=True)
    rr=raw.parent/'capture-receipt.json';folder=raw.parent.parent
    require(folder.parent==stage and folder.name.startswith('native-evidence-') and
            raw==folder/'official-fs46'/'native-gerber-FS46.zip' and j(rr)==receipt,
            'not a fresh actual finish capture')
    meta_path=folder/'precision-cam-evidence.json';m=bound47(j(meta_path))
    require(Path(m['raw_archive']).resolve(strict=True)==raw and Path(m['review_archive']).resolve(strict=True)==derived and
            all(m.get(k)==part[k] for k in ('raw_receipt_sha256','derived_dir','derivation_receipt_sha256')) and
            m['physical']['same_revision_design_files']==binding(index),
            'actual dual precision capture detached')
    legacy=folder/'native-gerber.zip';lr=j(folder/'capture-receipt.json')
    bound_drc(legacy,lr);bound_drc(raw,receipt)
    # Actual independent re-read across both official precision originals
    # and the explicit derived format. No stored boolean substitutes.
    require(owned_cam(index,legacy,lr,raw,receipt,rr,m['derived_dir'],m['derivation_receipt_sha256'],policy,require_same_session=True)==m['physical'],
            'actual same-revision official CAM authority changed')
    from local_stage_progress import checkpoint
    stamp=(str(rr),m['raw_receipt_sha256'],m['derived_archive_sha256'])
    # A second layer may need its own complete proof. Re-run its actual
    # authority but do not claim the same dual capture as new progress.
    if stamp not in progress_seen:
        checkpoint('finish-common-dual',(rr,m['raw_receipt_sha256']),(derived,m['derived_archive_sha256']),
                   (meta_path,sha(meta_path)))
        progress_seen.add(stamp)
    return m

def native_delta(source,target,aobj,all_items,items,l):
    oldb=inspect_project(source)[2];newb=inspect_project(target)[2]
    def table(b):
        rows=list(records(b,'PCB'));v={(t,i):o for t,i,o in rows}
        require(len(v)==len(rows),'ambiguous native active record')
        return v
    old=table(oldb);new=table(newb)
    require(set(old)==set(aobj),'source/silk record set changed')
    for k,a in old.items():
        b=aobj[k]
        if a!=b:
            require(k[0]=='ATTR' and a.get('key')=='Designator' and a.get('valueVisible') and
                    {i:x for i,x in a.items() if i not in ('x','y','angle')}=={i:x for i,x in b.items() if i not in ('x','y','angle')},
                    'source changed beyond the verified designator-only candidate')
    require(isinstance(all_items,list) and all_items and len({x['id'] for x in all_items})==len(all_items),
            'not complete planned native taper identities')
    expected={}
    for x in all_items:
        g=x['geometry'];body=x['body'];xy=list(g.exterior.coords)
        path=[round(xy[0][0]/.0254,6),round(xy[0][1]/.0254,6),'L']+[round(v/.0254,6) for q in xy[1:] for v in q]
        require(g.geom_type=='Polygon' and g.is_valid and len(xy)==5 and body.get('path')==path and
                body.get('netName')==x['net'] and body.get('layerId')==x['layer'] and x['layer'] in (1,2),
                'native taper is not exact authorized planned polygon')
        expected[('TEARDROP',x['id'])]=body
    require([x['id'] for x in all_items if x['layer']==l]==[x['id'] for x in items] and
            {k:v for k,v in new.items() if k not in old}==expected and
            all(k[0]=='POURED' or new.get(k)==v for k,v in aobj.items()) and
            set(k for k in old if k[0]=='POURED')==set(k for k in new if k[0]=='POURED'),
            'actual saved candidate changes non-authorized native primitives')
    snapshot(oldb);snapshot(newb)
    return oldb,newb

def raw_sets(ops,root,mapping,geometry):
    copper={}
    for k,v in mapping.items():
        a=v[0] if k[0]=='region' else v
        name=k[1]
        require(a not in copper,'ambiguous repeated bound Copper raw atom')
        copper[a]=(name,geometry[name]['parent'])
    all_atoms=Counter(ops)
    require(all(v==1 for v in all_atoms.values()),'duplicate active tagged raw manufacturing atom')
    rawowners=unique_owners(set(k for _,k in ops),root)
    owned=defaultdict(Counter)
    for (section,a),count in all_atoms.items():
        key=rawowners[a];net=next(iter(key))[1]
        require(section in ('Copper','Track','Pad','TearDrop'),'unknown active manufacturing section')
        if section=='Copper':
            require(a in copper and copper[a][0]==net and count==1,'actual Copper parent/root ownership mismatch')
        owned[key][(section,a)]=count
    require(set(owned)==set(root),'missing actual anchored raw material')
    return owned,copper,rawowners

def check_owner_identity(C0,C1,O0,O1,scopes,G0,layer):
    for a in C0.keys()&C1.keys():
        require(C0[a]==C1[a] and O0[a]==O1[a],'identical raw copper active atom switched owner')
    for C,D in ((C0,C1),(C1,C0)):
        for a in C.keys()-D.keys():
            net,parent=C[a];r=scopes.get((net,layer),{})
            require(r.get('changed') is True and r.get('parent')==parent and net in G0,
                    'changed actual copper without the unchanged native parent/real updated cache')
    # Exact common active Track/Pads also must retain the actual root.
    for a in O0.keys()&O1.keys():require(O0[a]==O1[a],'actual common active atom changed physical root')


def matched_locals(all_items,items,bo,owners,ground,radius,local):
    l=items[0]['layer'];planned=union_all([x['geometry'] for x in items]).buffer(radius)
    require(local.equals(planned) and not planned.is_empty,'changed original authorized taper locality')
    owned={};actual=[k for t,k in bo if t=='TearDrop'];used=set()
    # Exact plan/actual corner mapping was already checked by the original
    # gate; independently bind the *individual* actual tear to its root.
    for atom in actual:
        matches=[]
        for t in items:
            try:check_tear_ops([atom],[t],coordinate_step=1e-6)
            except ValueError:continue
            matches.append(t)
        require(len(matches)==1 and matches[0]['id'] not in used,'actual taper is not one unique plan')
        t=matches[0];used.add(t['id']);root=owners[atom]
        require(next(iter(root))[1]==t['net'] and t['layer']==l and
                planned.covers(shape(atom)[1]),'actual taper escaped its declared physical root/locality')
        owned.setdefault(root,[]).append(t['geometry'])
    require(used=={t['id'] for t in items},'actual plan taper is missing')
    def for_root(key):
        if next(iter(key))[1]==ground:return local
        return union_all(owned.get(key,[])).buffer(radius) if key in owned else Polygon()
    return for_root

def remote_changed_upper(old,new,old_lower,new_lower,loc,step):
    # All dark raw drawings use absolute selected aperture geometry. Only
    # EXACTLY identical tagged active manufacturing operators with the same
    # count and actual root/owner can cancel; no rounded/near match.
    require(all(isinstance(q,tuple) and len(q)==2 and q[0] in ('Copper','Track','Pad','TearDrop')
                for q in list(old)+list(new)),
            'unsupported non-positive or unknown active material in common cancellation')
    require(all(v==1 for v in old.values()) and all(v==1 for v in new.values()),
            'duplicate active tagged raw material in common cancellation')
    common={q:n for q,n in old.items() if new.get(q)==n}
    A=[q[1] for q in old if q not in common]
    B=[q[1] for q in new if q not in common]
    # True A=C U X and B=C U Y. A remote point outside the 1tick
    # neighborhood of A cannot belong to common C, so ONLY actual newly
    # changed Y needs checking. Whole opposing LOWER (includes C lower)
    # remains conservative. No larger displacement radius/area allowance.
    # Empty (not small area!) residual required in both directions.
    rows=[]
    for q,lo in ((B,old_lower),(A,new_lower)):
        _,hi=enclosure(q)
        delta=hi.difference(loc).difference(lo.buffer(step*.999,quad_segs=16))
        require(delta.is_empty,'real remote edge moved beyond 1 Gerber step of changed common-material root')
        rows.append(dict(changed_primitives=len(q),nonlocal_residual_empty=True,nonlocal_residual_area_mm2=delta.area))
    identity=sorted(([q[0],q[1],n] for q,n in common.items()),key=lambda q:json.dumps(q,sort_keys=True))
    return dict(exact_common_atoms=len(common),exact_common_tagged_sha256=digest(identity),
                new_minus_old=rows[0],old_minus_new=rows[1])

def prove_common(source,target,aobj,policy,outline,layer,roots,ao,bo,local,items,all_items,objects,ground,
                 raw_before,raw_after,pre,post,before,after,derived_pair,token,step,clear,edge,exact_bound,progress_seen=None):
    require(step==.000001 and isinstance(derived_pair,dict) and set(derived_pair)=={'before','after'},
            'common-material proof needs actual fresh dual FS46 originals')
    source=Path(source).resolve(strict=True);target=Path(target).resolve(strict=True);stage=source.parent.parent
    require(target.parent.parent==stage and target.parent.name.startswith('teardrop-rebuilt-'),
            'not an isolated actual native repour candidate')
    prior=stable_authority(source,binding(source),stage,token,policy)
    oldb,newb=native_delta(source,target,aobj,all_items,items,layer)
    progress_seen=set() if progress_seen is None else progress_seen
    m0=official_side(source,raw_before,pre,derived_pair['before'],before,policy,stage,progress_seen)
    m1=official_side(target,raw_after,post,derived_pair['after'],after,policy,stage,progress_seen)
    require(m0['raw_archive']!=m1['raw_archive'],'reused before/after actual raw capture')
    scopes,models=native_pairs(source,target,aobj)
    G0,G1=[cache_geometry(m,scopes,layer) for m in models]
    require(G0.keys()==G1.keys() and ground in G0,'changed native pour scope')
    for n in G0:require(G0[n]['parent']==G1[n]['parent'],'changed same-ID native owner')
    non_ground=set(G0)-{ground}
    require(len(non_ground)<=1,'unsupported extra power copper')
    power=[power_binding(source,policy,outline,scopes,models[0],roots,objects,layer,n) for n in sorted(non_ground)]
    mA,mB=map_copper(ao,roots[1],G0),map_copper(bo,roots[3],G1)
    R0,C0,O0=raw_sets(ao,roots[1],mA,G0);R1,C1,O1=raw_sets(bo,roots[3],mB,G1)
    require(R0.keys()==R1.keys()==roots[0].keys(),'actual raw owner partition differs')
    check_owner_identity(C0,C1,O0,O1,scopes,G0,layer)
    from skill_finish_exec import repour_locality_radius
    radius=repour_locality_radius(oldb,policy)['radius_mm']
    for_root=matched_locals(all_items,items,bo,O1,ground,radius,local)
    # Re-read actual geometry for protected features, preserving the precise
    # outer verifier's original zero-loss requirement.
    from skill_copper_stage import cam_capture
    from layout_skill import SCRIPTS
    import sys
    sys.path.insert(0,str(SCRIPTS))
    try:
        from board_preflight import track
        protected=[q['geometry'] for q in objects if layer in q['layers']]
        protected.extend(track(v,t) for (t,i),v in aobj.items() if t in ('LINE','ARC') and v['layerId']==layer)
    finally:sys.path.remove(str(SCRIPTS))
    actual=[cam_capture(idx,cam,policy,outline,include_nets=True)[1][layer] for idx,cam in ((source,before),(target,after))]
    loss=actual[0].difference(actual[1]).intersection(union_all(protected)).area
    require(loss==0.,'actual protected copper loss')
    # Complete real native atom/root ownership proof just finished.
    from local_stage_progress import checkpoint
    checkpoint('finish-common-ownership-'+str(layer),(raw_after,post['gerber_sha256']),
               (Path(raw_after).parent/'capture-receipt.json',derived_pair['after']['raw_receipt_sha256']))
    rows=[];totals=[0.,0.]
    for k in sorted(roots[0],key=lambda k:(next(iter(k))[1],sorted(n for n,_ in k))):
        net=next(iter(k))[1];a0,a1,b0,b1=[r[k] for r in roots];near=for_root(k)
        g=b1.difference(a0).difference(near).area;h=a1.difference(b0).difference(near).area
        require(g+5e-7<=.0005 and h+5e-7<=.0005,'actual individual root outside original area budget')
        totals[0]+=g;totals[1]+=h
        result=remote_changed_upper(R0[k],R1[k],a0,b0,near,step)
        rows.append(dict(net=net,anchors=sorted(n for n,_ in k),outside_gain_upper_mm2=g,outside_loss_upper_mm2=h,**result))
    require(all(v+5e-7<=.0005 for v in totals),'actual combined roots outside original area budget')
    return dict(kind='exact common positive manufactured material cancellation; every changed root retains original 1 Gerber step',
                coordinate_step_mm=step,unchanged_guard_factor=.999,new_remote_tolerance=False,
                actual_source_prior_report_sha256=token['prior_report_sha256'],native_owned_copper_atom_count=[len(C0),len(C1)],
                roots=rows,combined_root_outside_gain_upper_mm2=totals[0],combined_root_outside_loss_upper_mm2=totals[1],
                protected_loss_mm2=loss,exact_edge_lower_mm=str(exact_bound),required_edge_mm=edge,
                required_foreign_clearance_mm=clear,power=power,manufacturing_approval=False)

