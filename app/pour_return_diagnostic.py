"""Diagnostic same-net copper corridor / opposite-plane area evidence.

Never infers load current, current distribution, thermal performance or return
impedance. Requires independent native/physical CAM graph and same-run binding.
Straight or one orthogonal bend only. SMD same-layer supported. PTH / slot /
cross-layer pair paths remain blocked (graph continuity is not path proof).
"""
import hashlib,json,math,zipfile
from collections import defaultdict
from pathlib import Path
from shapely.geometry import LineString
MM=.0254

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def diagnose_pair(a,b,sig,gnd,width,*,area_tolerance_mm2=1e-7):
    """a,b actual previously native/physical-bound probe contact (millimetres).
    sig and gnd exact same-net and opposite-layer mapped copper polygons.
    A candidate corridor is only a geometric witness; a pass says nothing
    about actual signal or return paths. No tolerance based on fraction.
    """
    if not(math.isfinite(width) and 0<width<=10):
        raise ValueError('missing/unsupported explicit width')
    if a==b:raise ValueError('coincident terminals lack path evidence')
    candidates=[]
    points=[tuple(a),tuple(b)]
    bends=[None,(a[0],b[1]),(b[0],a[1])]
    for bend in bends:
        path=[points[0]]+([bend] if bend and bend not in points else [])+[points[1]]
        line=LineString(path)
        if line.length<=0:continue
        region=line.buffer(width/2,cap_style=2,join_style=1,quad_segs=32)
        if not region.is_valid or region.is_empty:continue
        signal_gap=region.difference(sig).area
        ground_gap=region.difference(gnd).area
        candidates.append({
            'polyline_mm':[list(pt) for pt in path],
            'length_mm':line.length,
            'corridor_mm2':region.area,
            'same_net_copper_gap_mm2':signal_gap,
            'opposite_ground_gap_mm2':ground_gap,
            'opposite_ground_covered_mm2':max(0,region.area-ground_gap),
            'same_net_width_supported':signal_gap<=area_tolerance_mm2,
            'opposite_ground_area_supported':ground_gap<=area_tolerance_mm2,
        })
    if not candidates:raise ValueError('no valid candidate corridor')
    valid=[r for r in candidates if r['same_net_width_supported']]
    choice=min(valid,key=lambda r:(r['opposite_ground_gap_mm2'],r['length_mm'])) if valid else min(candidates,key=lambda r:(r['same_net_copper_gap_mm2'],r['length_mm']))
    return dict(best=choice,candidates=candidates,diagnostic_status='bounded_corridor_geometry_supported' if choice['same_net_width_supported'] and choice['opposite_ground_area_supported'] else 'geometry_evidence_missing_or_gap',electrical_return_verified=False)

def probe_index(archive):
    """Native pads cross-validated by caller's successful full cam_capture."""
    with zipfile.ZipFile(archive) as z:
        data=json.loads(z.read('FlyingProbeTesting.json').decode('utf-8-sig'))
    if data.get('lengthUnit')!='mil':raise ValueError('probe coordinate unit unsupported')
    fields=data['pins']['fields'];result={}
    for raw in data['pins']['rows']:
        p=dict(zip(fields,raw));p.pop('PIN_NO',None);key=p['PIN_NAME']
        if key in result and result[key]!=p:raise ValueError('ambiguous probe contact')
        result[key]=p
    return result

def key(p):
    if not isinstance(p,(tuple,list)) or len(p)!=2:
        raise ValueError('invalid physical terminal identity')
    return str(p[0])+'_'+str(p[1])

def audit(index,archive,policy,expected_binding,expected_cam_sha):
    """Return a report, always needs_review or blocked, never release passes.

    Must pass exact candidate binding and archive SHA from the known native
    capture receipt. No file writes. Existing stage remains authority on
    replaced-path reference projection. Invoke in stage AFTER strict CAM proof
    (recomputed here), then retain this supplemental diagnostic.
    """
    from skill_copper_stage import cam_capture,inspect_project,region_model,binding
    from native import records
    index=Path(index).resolve();archive=Path(archive).resolve()
    if not expected_binding or binding(index)!=expected_binding or sha(archive)!=expected_cam_sha:
        raise ValueError('stale/unauthorized PCB-CAM binding')
    _,_,board,_=inspect_project(index);_,outline=region_model(board)
    graph,_,ground,_,mapped=cam_capture(index,archive,policy,outline,include_nets=True,
        projection_binding={"design_files":expected_binding,"gerber_sha256":expected_cam_sha})
    if (graph['shorts'] or graph['splits'] or graph['ground_root_count']!=1 or any(v>.005 for v in graph['orphan_area_mm2'].values())):
        raise ValueError('strict full CAM graph fails; return diagnostic cannot be credible')
    probe=probe_index(archive)
    policy_nets=set(policy.get('critical_nets',[]))
    power=defaultdict(list)
    for r in policy.get('power_copper_plan',[]):
        if r.get('net'):power[r['net']].append(r)
    targets=sorted(policy_nets|set(power))
    pair_input=defaultdict(dict)
    for q in policy.get('critical_pairs',[]):
        n=q.get('net')
        if n in targets:
            a,b=key(q['from']),key(q['to'])
            pair_input[n][tuple(sorted((a,b)))]=(a,b,'critical_pair')
    cells=defaultdict(list);pours=defaultdict(int)
    for t,i,b in records(board,'PCB'):
        if not b:continue
        net=b.get('netName')
        if net not in targets:continue
        if t=='LINE' and b.get('layerId') in (1,2):
            cells[net].append(b)
        elif t=='POUR' and b.get('layerId') in (1,2):
            pours[net]+=1
    reports=[];feedback=[]
    for n in targets:
        plan=power[n]
        pairs=dict(pair_input[n])
        if len(plan)==1:
            anchors=[key(pin) for pin in plan[0].get('anchors',[])]
            for target in anchors[1:]:
                pair=(anchors[0],target)
                pairs.setdefault(tuple(sorted(pair)),(*pair,'declared_anchor_pair'))
        no_line=not cells[n]
        # Explicitly examine actual power copper even when some traces remain.
        # No path receipt or current model -> always require return review.
        if not no_line and not plan:continue
        row={'net':n,'pour_count':pours[n],'line_count':len(cells[n]),'pure_pour':no_line and bool(pours[n]),
             'declared_pair_count':len(pairs),
             'mapped_copper_area_by_layer_mm2':{str(l):mapped[n,l].area for l in (1,2) if (n,l) in mapped},
             'electrical_return_verified':False,'status':'needs_review','pairs':[],'blockers':[]}
        if no_line and not pours[n]:
            row['blockers'].append('no native routing or copper region evidence')
        if not pairs:
            row['blockers'].append('no explicit physical source/target pairs, do not infer load direction from area')
        if len(plan)!=1:
            row['blockers'].append('no unique explicit power region/neck policy')
        for a,b,origin in pairs.values():
            rec={'from':a,'to':b,'origin':origin,'electrical_return_verified':False}
            pa,pb=probe.get(a),probe.get(b)
            if not pa or not pb or pa.get('NET_NAME')!=n or pb.get('NET_NAME')!=n:
                rec.update(diagnostic_status='unverified_pair_identity')
            elif (pa.get('PIN_TYPE')!='SMD' or pb.get('PIN_TYPE')!='SMD' or pa.get('LAYER')!=pb.get('LAYER') or pa.get('LAYER') not in ('T','B')):
                rec.update(diagnostic_status='unsupported_PTH_slot_or_cross_layer_path')
            elif len(plan)!=1:
                rec.update(diagnostic_status='no_unique_width_policy')
            else:
                layer=1 if pa['LAYER']=='T' else 2
                rec.update(layer=layer,width_mm=plan[0].get('min_neck_mm'))
                sig=mapped.get((n,layer))
                if sig is None or sig.is_empty or layer!=plan[0].get('layer'):
                    rec.update(diagnostic_status='missing_same_net_copper_on_declared_layer')
                else:
                    try:
                        p1=(float(pa['PIN_X'])*MM,float(pa['PIN_Y'])*MM)
                        p2=(float(pb['PIN_X'])*MM,float(pb['PIN_Y'])*MM)
                        rec.update(diagnose_pair(p1,p2,sig,ground[3-layer],float(plan[0]['min_neck_mm'])))
                    except (ValueError,TypeError,KeyError) as e:
                        rec.update(diagnostic_status='unsupported_path',reason=str(e))
            row['pairs'].append(rec)
        if any(pair['diagnostic_status']!='bounded_corridor_geometry_supported' for pair in row['pairs']):
            row['blockers'].append('one or more explicit terminal pairs lack bounded copper/ground area witness')
        row['blockers'].append('actual load distribution, return impedance, temperature and thermal-path assessment not demonstrated')
        reports.append(row)
        bad=[pair for pair in row['pairs'] if pair['diagnostic_status']!='bounded_corridor_geometry_supported']
        if bad or not pairs:
            feedback.append({'kind':'evidence_blocker','source_stage':'copper','message':'Actual poured rail return path requires bound terminal/polygon evidence, not zero trace length','refs':[],'nets':[n],'metrics':{'pure_pour':row['pure_pour'],'missing_pair_count':len(bad)}})
    if binding(index)!=expected_binding or sha(archive)!=expected_cam_sha:
        raise ValueError('PCB or CAM changed during diagnostic')
    return {'status':'needs_review','electrical_return_verified':False,'release_authorized':False,
            'pcb_binding':expected_binding,'cam_sha256':expected_cam_sha,
            'strict_graph':{k:graph[k] for k in ('probe_pins','plated_holes','plated_slots','shorts','splits','ground_root_count')},
            'reports':reports,'feedback':feedback,'method':'actual mapped same-net copper corridor area and opposite-GND area; bounded same-layer SMD paths only; not actual current/return proof'}

