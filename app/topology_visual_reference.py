"""Verified local historical visual notes and target-only transferable constraints.
Presence of images is not approval. Reference-examined and target-review state are separate.
"""
from pathlib import Path
from collections import defaultdict
import hashlib,json,math,zipfile
from topology_reference import sha,read_json,MM
_ALLOWED={'inductor_terminal_regions','parallel_caps_row','compact_return_device','edge_connector','preserve_return_plane','separate_power_domains'}
def load_visual_reference(profile,receipt_path,expected_sha256=None):
    empty=dict(status='local_visual_receipt_unavailable',visual_reference_examined=False,candidate_visual_reviewed=False,visual_reviewed=False,matched_count=0,rules=[])
    if not receipt_path or not profile.get('samples'):return empty
    try:
        rp=Path(receipt_path).resolve(strict=True)
        raw=rp.read_bytes()
        if expected_sha256 is not None and sha(raw)!=expected_sha256:raise ValueError('visual receipt digest changed')
        doc=json.loads(raw.decode('utf-8-sig'))
        if doc.get('protocol')!='local-reference-visual-v1' or doc.get('candidate_visual_reviewed') is not False:raise ValueError('wrong protocol')
        by={s['tag']:s for s in profile['samples']};matched=[]
        for r in doc['samples']:
            s=by.get(r['tag'])
            if not s:continue
            if not r.get('visual_reference_examined') or r['source_board_sha256']!=s['board_sha256'] or r['source_archive_sha256']!=s['source_sha256'] or r['source_document']!=s['document']:raise ValueError('source mismatch')
            if Path(r['source_archive_path']).resolve()!=Path(s['source_file']).resolve():raise ValueError('source path mismatch')
            if not all(r.get(k) is True for k in ('historical_archive_document_bytes_match','imported_board_uuid_match','imported_clusters_match','imported_pour_count_match')):raise ValueError('identity evidence incomplete')
            bindings=r['bindings']
            if not isinstance(bindings,dict) or len(bindings)<9 or not any(Path(p).name=='P1-all.png' for p in bindings) or not any(Path(p).name=='P1-1.png' for p in bindings) or not any(Path(p).name=='P1-2.png' for p in bindings):raise ValueError('views absent')
            for b,actual in bindings.items():
                if sha(Path(b).read_bytes())!=actual:raise ValueError('visual binding changed')
            hist=next((Path(p) for p in bindings if Path(p).name=='P1.json'),None)
            if hist is None or read_json(hist)['id']!=Path(s['document']).stem:raise ValueError('historical document mismatch')
            if not r['observations'] or not set(r['rules'])<=_ALLOWED:raise ValueError('no bounded observations')
            matched.append(r)
        if len({r['tag'] for r in matched})!=len(matched):raise ValueError('duplicate visual reference')
        if not matched:return dict(empty,status='local_visual_no_matching_sample')
        selected=set().union(*(set(r['rules']) for r in matched))
        rules=[r for r in doc['rules'] if r['id'] in selected and r['id'] in _ALLOWED]
        if {r['id'] for r in rules}!=selected:raise ValueError('missing rule descriptions')
        return dict(status='historical_local_visual_reference_examined',visual_reference_examined=True,candidate_visual_reviewed=False,visual_reviewed=False,
                    matched_count=len(matched),rules=rules,receipt_sha256=sha(rp.read_bytes()),receipt_path=str(rp),private_samples=matched)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        return dict(empty,status='local_visual_receipt_binding_failed')
def public_visual_summary(visual):
    """Only target-independent rule identifiers/counts; private observation text stays local."""
    return dict(status=visual['status'],visual_reference_examined=visual['visual_reference_examined'],candidate_visual_reviewed=False,visual_reviewed=False,
                matched_count=visual['matched_count'],rule_ids=sorted(r['id'] for r in visual['rules']),scope='reference observations only, actual candidate not reviewed')
def transfer_constraints(profile,parts,visual):
    ids={r['id'] for r in visual.get('rules',[])}
    groups=defaultdict(set)
    if 'parallel_caps_row' in ids and visual.get('visual_reference_examined') is True:
        grounds={r['net'] for r in profile.get('roles',[]) if r['role']=='return'}
        for p in profile.get('role_pairs',[]):
            if p['role'] not in ('rail_inductor_capacitor','controller_bypass'):continue
            ref,pin=p['to'];part=parts.get(ref,{})
            ps=part.get('pins',{});fp=part.get('footprint')
            ret=[str(pi) for pi,n in ps.items() if n in grounds]
            if not fp or ps.get(pin)!=p['net'] or len(ret)!=1 or pin==ret[0]:continue
            # Same physical footprint and same pin semantics; no forced grouping by C-prefix alone.
            roles=(p['role'],p['net'],tuple(p['from_']),fp,pin,ret[0],ps[ret[0]])
            groups[roles].add(ref)
    out=[]
    for (role,net,anchor,fp,power,ground,ret_net),refs in groups.items():
        if len(refs)<2:continue
        out.append(dict(role=role,net=net,anchor=list(anchor),refs=sorted(refs),footprint=fp,power_pin=power,return_pin=ground,return_net=ret_net,
                        guidance='same footprint and pin semantics: compare rows/columns with power/return terminal orientation; critical electrical/spacing gates first'))
    return dict(protocol='visual-target-constraints-v1',rule_ids=sorted(ids),alignment_groups=out,
                copper_role_intent=profile.get('copper_roles',[]) if 'inductor_terminal_regions' in ids else [],
                candidate_visual_reviewed=False)
def alignment_score(constraints,pad_rows):
    """Secondary metric; never override critical path, spacing, assembly or review."""
    p=defaultdict(list)
    for q in pad_rows:
        xy=q.get('xy')
        if isinstance(xy,(list,tuple)) and len(xy)==2 and all(isinstance(x,(int,float)) and math.isfinite(x) for x in xy):
            p[q.get('ref'),str(q.get('pin')),q.get('net')].append(xy)
    rows=[]
    for g in constraints.get('alignment_groups',[]):
        terms=[]
        for r in g['refs']:
            a=p.get((r,g['power_pin'],g['net']),[]);b=p.get((r,g['return_pin'],g['return_net']),[])
            if len(a)!=1 or len(b)!=1:break
            x,y=a[0];u,v=b[0]
            mag=math.hypot(x-u,y-v)
            if not mag:break
            terms.append(dict(power=(x,y),return_=(u,v),direction=((x-u)/mag,(y-v)/mag)))
        if len(terms)!=len(g['refs']):
            rows.append(dict(refs=g['refs'],status='unknown_missing_terminal',cost=None));continue
        # Rows compare like terminals, not just origins, so opposite capacitor orientations
        # do not create a visually tidy but electrically crossed bank.
        def span(k,axis):
            a=[r[k][axis] for r in terms]
            return (max(a)-min(a))*MM
        row_cost=span('power',1)+span('return_',1)
        col_cost=span('power',0)+span('return_',0)
        dir_mismatch=sum(1-max(-1,min(1,x[0]*terms[0]['direction'][0]+x[1]*terms[0]['direction'][1])) for x in (r['direction'] for r in terms[1:]))
        cost=min(row_cost,col_cost)+dir_mismatch
        rows.append(dict(refs=g['refs'],status='measured_pad_alignment',axis='row' if row_cost<=col_cost else 'column',alignment_spread_mm=round(min(row_cost,col_cost),3),direction_mismatch=round(dir_mismatch,6),cost=round(cost,6)))
    return dict(score=round(sum(r['cost'] for r in rows if r['cost'] is not None),6),missing_groups=sum(r['cost'] is None for r in rows),groups=rows,candidate_visual_reviewed=False,scope='alignment-only secondary score (no physical/visual release approval)')
