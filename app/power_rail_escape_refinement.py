"""Bounded, single-branch trial for a rail rejected by actual pad/route clearance.
Pure geometry: recompute full-board routes before choosing. No project writes.
"""
import math
from shapely.geometry import box,Polygon,LineString,Point
from shapely.ops import unary_union
from power_witness_bank import fit_trial_bank,SUPPORTED_REASON

def escape_variants(start,end,step):
    """Native x/y mm. H/45/V or V/45/H, no endpoint/width/net changes."""
    sx,sy=start;ex,ey=end;dx=ex-sx;dy=ey-sy
    if not all(math.isfinite(n) for n in (dx,dy,step)) or not 0<step<min(abs(dx),abs(dy)):return []
    ax,ay=math.copysign(1,dx),math.copysign(1,dy);out=[]
    # Both orthogonal launch directions; discard any pattern needing a U-turn.
    if abs(dy)>=(abs(dx)-step)-1e-8:
        out.append([(sx+ax*step,sy),(ex,sy+ay*(abs(dx)-step))])
    if abs(dx)>=(abs(dy)-step)-1e-8:
        out.append([(sx,sy+ay*step),(sx+ax*(abs(dy)-step),ey)])
    return out
def refine(m,route_policy,layout,original_paths,rail_policy,*,max_attempts=12):
    from directed_paths import compile_paths,LAYERS
    from skill_route_stage import metrics
    from power_copper import main_path_lines
    def hold(reason,**extra):return original_paths,dict(changed=False,reason=reason,scope='offline trial only',**extra)
    if not 1<=max_attempts<=24:return hold('invalid bounded search')
    rails=layout.get('power_bank_preflight',{}).get('rails',[])
    if len(rails)!=1 or len(rail_policy.get('power_copper_plan',[]))!=1 or layout.get('power_bank_preflight',{}).get('conflicts_count')!=0:return hold('not solitary noncompeting rail')
    rr=rails[0];r=rail_policy['power_copper_plan'][0]
    if rr.get('status')!='unresolved' or rr.get('issues')!=[SUPPORTED_REASON] or r.get('layer') not in (1,2) or (r.get('net'),r.get('layer'))!=(rr.get('net'),rr.get('layer')):return hold('no eligible rail')
    net=r['net'];layer=r['layer'];ls=LAYERS[layer-1];w=r['width_mm'];neck=r['min_neck_mm']
    # Additional capabilities need explicit masks. Never silently discard a keepout.
    if not 0.3<=neck<=w<=5 or rail_policy.get('keepout_plan') or rail_policy.get('copper_plan',{}).get('excluded_regions_mm') or m.get('static_mechanical') or m.get('milled_cutouts'):return hold('unsupported specific board masks or rail policy')
    if not original_paths or len(original_paths)>96:return hold('no small bound path set')
    from copper_generation_margin import generation_edge_mm
    clear=float(route_policy['clearance_mil'])*.0254;edge=generation_edge_mm(rail_policy)
    if clear<=0 or edge<=0:return hold('no positive physical clearances')
    fr=box(*(t*.0254 for t in m['bounds'])).buffer(-edge,join_style=2)
    # Preserve explicit geometry constraints that actually reach the copper model.
    # Known absolute, unconditional route keepouts conservatively apply to the
    # trial rail on its layer. Other kinds/conditional domains are unsupported.
    if route_policy.get('reserved_corridors') or route_policy.get('zones'):return hold('unbound route/copper constraint')
    for rect in route_policy.get('rectangles',[]):
        if not isinstance(rect,dict) or rect.get('kind')!='keepout' or rect.get('nets') or not isinstance(rect.get('layers'),(tuple,list)) or not isinstance(rect.get('rect_mm'),(tuple,list)) or len(rect['rect_mm'])!=4:return hold('unbound keepout geometry')
        if layer in rect['layers']:
            bounds=rect['rect_mm']
            if not all(type(a) in (int,float) and math.isfinite(a) for a in bounds) or bounds[0]>=bounds[2] or bounds[1]>=bounds[3]:return hold('bad keepout geometry')
            fr=fr.difference(box(*bounds))
    per={}
    for a in m['refs']:
        k=(a['des'],str(a['num']))
        if k in per:return hold('nonunique model pads')
        per[k]=a
    endpoints=rr['anchors']; requested={(str(ref),str(pin)) for ref,pin in r['anchors']}
    if len(requested)!=len(endpoints) or requested!={(a['ref'],a['pin']) for a in endpoints}:return hold('rail anchor identities differ')
    if any((k not in per or per[k]['net']!=net or ls not in per[k]['layers']) for k in requested):return hold('rail anchor mismatch')
    centres=[dict(ref=a['ref'],pin=a['pin'],xy=per[(a['ref'],a['pin'])]['center']) for a in endpoints]
    blocked=unary_union([Polygon(x['poly']).buffer(clear,join_style=2) for x in per.values() if x['net']!=net and ls in x['layers']]) if any(x['net']!=net and ls in x['layers'] for x in per.values()) else Polygon()
    stroke=lambda t: LineString([(t['x1'],t['y1']),(t['x2'],t['y2'])])
    def evaluate(rows):
        pol=dict(route_policy,route_paths=rows); t,v=compile_paths(m,pol); st=metrics(m,pol,t,v,m['nets'])
        if st['errors']:return None
        merged=unary_union(main_path_lines([stroke(z) for z in t if z['net']==net and z['layer']==ls],centres))
        foreign=unary_union([stroke(z).buffer(z['w']/2+clear) for z in t if z['layer']==ls and z['net']!=net]+[Point(z['x'],z['y']).buffer(z['pad']/2+clear) for z in v if z['net']!=net])
        if foreign.is_empty:foreign=Polygon()
        g,pf=fit_trial_bank(rr,centres,merged,fr,foreign,blocked,w,neck,single_explicit_rail=True)
        return st,merged,foreign,g,pf
    try:base=evaluate(original_paths)
    except (ValueError,KeyError,TypeError):return hold('baseline cannot be independently replayed')
    if not base:return hold('baseline has other design rule errors')
    st0,main,fg,shape,proof=base
    if shape is not None or 'width meets physical guard'!=proof.get('reason','').removeprefix('required trial-route '):return hold('no physical rail-witness collision')
    hard=unary_union([fg,blocked]);radius=max(w*.16,neck/2); hits=[]
    for i,row in enumerate(original_paths):
        if row['net']!=net or row['layer']!=layer or any(b[2]!=layer for b in row['bends']):continue
        start=tuple(per[tuple(row['from'])]['center']);end=tuple(per[tuple(row['to'])]['center'])
        shape=LineString([start]+[b[:2] for b in row['bends']]+[end])
        # Main graph nodes are rounded to six decimals in mm. A 2-nm
        # attribution tolerance is diagnostic only; all final guards use original geometry.
        overlap=shape.intersection(main.buffer(.000002)).length
        if overlap<.01:continue
        area=shape.buffer(radius).intersection(hard).area
        if area>1e-8:hits.append((-area,i,start,end))
    if not hits:return hold('no isolated same-layer branch touches hard clearance')
    crit0={(c['net'],tuple(sorted((tuple(c['from']),tuple(c['to']))))):c['route_length_mm'] for c in st0['critical_chains']}
    budgets={(c['net'],tuple(sorted((tuple(c['from']),tuple(c['to']))))):c for c in layout.get('power_quality',{}).get('rows',[]) if c.get('mandatory')}
    options=[]; trials=0;seen=set()
    for _,i,aa,bb in sorted(hits):
        for d in (.25,.5,.75):
          for flip in (False,True):
            a,b=(bb,aa) if flip else (aa,bb)
            for bends in escape_variants(a,b,d):
              bends=bends[::-1] if flip else bends
              key=i,tuple(bends)
              if key in seen:continue
              seen.add(key); trials+=1
              rows=list(original_paths);rows[i]=dict(original_paths[i],bends=[[x,y,layer] for x,y in bends])
              try:item=evaluate(rows)
              except (ValueError,KeyError,TypeError):item=None
              if item and item[3] is not None:
                st,_,_,pg,pf=item; crit={(c['net'],tuple(sorted((tuple(c['from']),tuple(c['to']))))):c['route_length_mm'] for c in st['critical_chains']}
                # No new vias, no missing/invalid power relationship, bounded length cost.
                if set(crit)==set(crit0) and st['vias']<=st0['vias'] and st['total_length_mm']<=st0['total_length_mm']+min(1.,st0['total_length_mm']*.01) and all(k in crit and q['direct_mm']<=q['budget_mm'] and crit[k]<=q['budget_mm']*1.5 for k,q in budgets.items()):
                    options.append((st['total_length_mm'],i,rows,pf,st))
              if trials>=max_attempts:break
            if trials>=max_attempts:break
          if trials>=max_attempts:break
        if trials>=max_attempts:break
    if not options:return hold('bounded search found no fully verified improvement',trials=trials)
    _,i,better,pf,st=min(options,key=lambda e:(e[0],e[1]))
    return better,dict(changed=True,scope='compiled trial only; native repour, DRC, CAM/return unverified',branch=[original_paths[i]['from'],original_paths[i]['to']],trials=trials,net=net,layer=layer,score_evidence=pf,old_length_mm=st0['total_length_mm'],new_length_mm=st['total_length_mm'],old_vias=st0['vias'],new_vias=st['vias'],recompiled=st)

def user_keeps_route(policy,context,rows):
    # Only this planner's *own* local provisional paths may be polished. A
    # designer-specified/full/locked route or opt-out takes precedence before
    # any model load, even if a caller accidentally reaches compare().
    if not isinstance(policy,dict) or policy.get('route_engine')!='local' or not isinstance(context,dict):return True
    cfg=(policy,context,context.get('policy',{}),context.get('routing_policy',{}),context.get('authorization',{}))
    for p in cfg:
        if not isinstance(p,dict):return True
        if any(k in p for k in ('route_paths','route_paths_pcb_sha256','locked_routes','prescribed_routes','immutable_routes','locked_segments','fixed_paths')):return True
        if any(p.get(k) is True for k in ('preserve_routes','lock_routes','read_only_geometry')):return True
        if any(k in p and p[k] is not True for k in ('allow_route_rework','allow_route_changes','allow_rail_polish')):return True
        if p.get('route_engine') not in (None,'local'):return True
    # An external assembly envelope is not by itself a copper keepout. This
    # optional search does not model that assembly contract and leaves its winner untouched.
    for p in (policy,context.get('policy',{}),context.get('routing_policy',{})):
        if not isinstance(p,dict):return True
        for k in ('ground_nets','ground'):
            if k in p and (not isinstance(p[k],(list,tuple)) or len(p[k])!=1 or p[k][0] not in ('GND',)):return True
        if any(p.get(k) for k in ('ground_domains','domain_layout','domain_copper','domains','domain_regions','intentional_ground_domains','milled_cutouts','keepout_plan','zones','reserved_corridors','differential_pairs','assembly_modules','external_module_envelope')):return True
        cp=p.get('copper_plan',{})
        if not isinstance(cp,dict) or cp.get('excluded_regions_mm'):return True
    if not isinstance(rows,list) or not rows:return True
    if any(not isinstance(v,dict) or any(v.get(k) for k in ('locked','fixed','manual','authored','do_not_modify')) for v in rows):return True
    return False

def refine_selected(winner,rows,policy,pairs,context):
    """Winner-only integration; don't multiply geometric search by every placement."""
    if user_keeps_route(policy,context,rows):return rows,{}
    from pathlib import Path
    from transaction import binding
    from native_authority import saved_identity
    from skill_route_stage import board_model,normalize_policy,sha
    from skill_pipeline import layout_route_updates
    from local_planner import chains,targets_without_tags,bank_anchor_evidence,bank_anchor_screen
    from directed_paths import compile_paths
    from power_bank_route_alignment import route_bank_alignment
    from copy import deepcopy
    prior=winner.get('power_bank_preflight',{})
    if prior.get('unresolved_count')!=1 or prior.get('conflicts_count')!=0 or len(prior.get('rails',[]))!=1:return rows,{}
    idx=Path(winner['candidate']);original=binding(idx);m=board_model(idx,context.get('policy'))
    if sha(m['pcb'])!=winner['pcb_sha256'] or saved_identity(idx)[0]!=saved_identity(Path(context['baseline_index']))[0]:raise ValueError('selected layout identity changed before bounded rail polish')
    if m.get('milled_cutouts') or m.get('static_mechanical') or any(x.get('physical_atom_receipt') for x in m.get('refs',())):return rows,{}
    # The upstream comparison already checked the same source identity and never edits it.
    m['source_verified']=True
    q=dict(context['routing_policy'])
    keep=layout_route_updates(dict(mechanical_keepouts=[v['corridor'] for v in winner['mechanical'].values()]),dict(candidates=[winner],selected=winner['candidate']),m['pcb'])['mechanical_keepouts']
    q['mechanical_keepouts']=q.get('mechanical_keepouts',[])+keep
    if policy.get('keepout_plan'):return rows,{}
    p0=[{k:p[k] for k in ('net','from','to')} for p in pairs];targets=chains(m,p0)
    priority={a['net'] for a in targets}|set(q.get('critical_nets',[]))|{a['net'] for a in p0}
    nq=normalize_policy(dict(q,critical_pairs=targets_without_tags(targets),critical_nets=m['nets'],route_engine='specified',route_paths=rows),m)
    newer,e=refine(m,nq,winner,rows,policy)
    if binding(idx)!=original:raise ValueError('selected layout changed during bounded rail polish')
    if not e.get('changed'):return rows,{'post_selected_rail_refinement':e}
    stats=e.pop('recompiled');t,v=compile_paths(m,dict(nq,route_paths=newer))
    groups=bank_anchor_evidence(m,prior);contact=bank_anchor_screen(groups,t)
    old=dict(winner['route_screen'])
    if contact['failure_count']>old.get('bank_anchor_screen',{}).get('failure_count',0):return rows,{}
    align=route_bank_alignment(prior,t,clearance_mm=nq['clearance_mil']*.0254)
    if align['missing_route_count']>old.get('bank_route_alignment',{}).get('missing_route_count',0):return rows,{}
    cl=sum(z['route_length_mm'] for z in stats['critical_chains']);cv=sum(x['net'] in priority for x in v)
    score=stats['total_length_mm']+4*cl+6*stats['vias']+10*cv+.4*stats['layer_length_mm'].get('BottomLayer',0)+.12*stats['short_segments']
    bp={(r['net'],tuple(sorted((tuple(r['from']),tuple(r['to']))))):r['route_length_mm'] for r in stats['critical_chains']}
    needed=[];weighted=worst=0.
    for x in winner.get('power_quality',{}).get('rows',[]):
        k=(x['net'],tuple(sorted((tuple(x['from']),tuple(x['to'])))));length=bp.get(k)
        if x['mandatory']:
            if length is None or x['direct_mm']>x['budget_mm'] or length>x['budget_mm']*1.5:return rows,{}
            needed.append(dict(role=x['role'],net=x['net'],**{'from':x['from'],'to':x['to']},status='ok',length_mm=length,budget_mm=x['budget_mm']))
            worst=max(worst,length/max(.01,x['budget_mm']))
        if length is not None:weighted+=x['weight']*length
    attempts=deepcopy(old['attempts'])
    for a in attempts:
        if a.get('selected'):a['selected_before_rail_polish']=True;a['selected']=False
    ar={k:stats[k] for k in ('errors','right_angles','clearance_violations','short_segments','segments','vias','total_length_mm','critical_chains','layer_length_mm')}
    ar.update(round=max((a['round'] for a in attempts if isinstance(a.get('round'),int)),default=0)+1,phase='post_selection_rail_trial',selected=True,bank_anchor_screen=contact,selection_basis='full compiled rail geometry and all original rule checks')
    attempts.append(ar)
    return newer,dict(score=score,critical_length_mm=cl,critical_vias=cv,bank_anchor_screen=contact,bank_route_alignment=align,attempts=attempts,attempt_order=list(old.get('attempt_order',[]))+[ar['round']],power_actual=dict(chains=needed,mandatory_failures=0,weighted_pair_mm=weighted,worst_ratio=worst),post_selected_rail_refinement=e)
