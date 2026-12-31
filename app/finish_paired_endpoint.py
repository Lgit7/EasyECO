"""Joint cap for two opposing PTH contacts on a single real straight track.
This operates on provisional designs only. Never a release or manufactured
coverage; both modified tapers still require export/native/individual CAM proof.
"""
import math
def centered_pair(track,rows,reserved):
    if len(rows)!=2 or len({z.get('target') for z in rows})!=2:return None
    if any(c.get('kind')!='PTH' or c.get('contact')!='endpoint' or c.get('track')!=track or not c.get('net') or c.get('layer') not in (1,2) or c.get('offset_endpoint_mm') for c in rows):return None
    if len({(c['net'],c['layer'],c.get('track_width_mm')) for c in rows})!=1:return None
    if sum(c['decision']=='unresolved' and c['reason']=='another contact already covers candidate gain' for c in rows)!=1:return None
    keep=[q for q in reserved if q['candidate_contact']['track']==track]
    if len(keep)!=1 or not any(c['decision']=='planned_not_verified' and c.get('id')==keep[0]['id'] and c['target']==keep[0]['candidate_contact']['target'] for c in rows):return None
    length=math.dist(rows[0]['end_mm'],rows[1]['end_mm'])
    if not math.isfinite(length) or length<=.04 or length>100:return None
    return keep[0],(length-.04)/2
def recover(index,cam,policy,inventory,proof,reserved,ledger,trial,compatible,keyer):
    bytrack={}
    for c in ledger['contact_ledger']: bytrack.setdefault(c['track'],[]).append(c)
    audit=[];facts=[]
    for track,rows in sorted(bytrack.items()):
        p=centered_pair(track,rows,reserved)
        if p is None:continue
        previous,cap=p; keyset={keyer(j) for j in rows}; pending=[c for c in inventory['candidates'] if keyer(c) in keyset]
        if len(pending)!=2:continue
        # Identify the actual native opposite endpoints in the planner, rather
        # than crediting any two close candidates as a single dual-ended trace.
        trialrows=dict(inventory,candidates=pending)
        plans,meta=trial(index,cam,policy,trialrows,proof,0,pair_caps={track:cap})
        if len(plans)!=2 or {keyer(q['candidate_contact']) for q in plans}!=keyset:continue
        prior=[q for q in reserved if q['id']!=previous['id']]
        if any(q['candidate_contact'].get('offset_endpoint_mm') is not None for q in plans):continue
        if any(not compatible(q,prior,float(policy['clearance_mil'])*.0254) for q in plans):continue
        a,b=plans
        if a['id']==b['id'] or a['id'] in {q['id'] for q in prior} or b['id'] in {q['id'] for q in prior}:continue
        if a['gain'].intersects(b['gain']) or a['geometry'].distance(b['geometry'])<.03995:continue
        evidence=dict(track=track,targets=[q['candidate_contact']['target'] for q in plans],
                      previous_selected_id=previous['id'],previous_expected_mm2=previous['expected_add_mm2'],
                      ids=[q['id'] for q in plans],expected_add_mm2=[q['expected_add_mm2'] for q in plans],
                      length_cap_mm=cap,tip_gap_mm=a['geometry'].distance(b['geometry']),
                      scope='provisional joint plan, individual fresh native and CAM verification still mandatory')
        # Atomic spec replacement only after both independently satisfy every
        # original geometry/profile veto and pass compatibility with old reservations.
        reserved[:]=prior+plans;idx={keyer(j):j for j in rows}
        for j in meta['contact_ledger']:
            record=idx[keyer(j)];previous_reason=record['reason']
            record.update(j,previous_reason=previous_reason,joint_endpoint_pair=track,joint_length_cap_mm=cap)
        facts.append(evidence)
    return facts
