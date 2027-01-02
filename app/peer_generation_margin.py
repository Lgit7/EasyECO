"""Soft, post-route peer-bank separator. Never changes a hard/native rule.

Only trim surplus from a bound existing legal proposal; never generate a new
route, widen into a neighbour, promote a corridor, erase holes or remove
anchors. A missed preference is review feedback, not invented compliance.
"""
import math
from itertools import combinations
from shapely.geometry import Polygon,Point,LineString,box
from shapely.ops import unary_union
from joint_native_banks import compatible,geometries
MM=.0254
STEP=.0001*MM

def target_mm(spacing):
    if not math.isfinite(spacing) or spacing<=0:raise ValueError('invalid true native peer clearance')
    # Geometry preference only. No stackup/process capability or current claim.
    return max(.4,spacing+.05)

def snapped(poly):
    if poly.geom_type!='Polygon' or poly.interiors or not poly.is_valid:raise ValueError('peer trim requires one simple polygon per rail')
    p=Polygon([(round(x/MM,4)*MM,round(y/MM,4)*MM) for x,y in poly.exterior.coords])
    if not p.is_valid or p.is_empty or p.interiors or p.area<.05:raise ValueError('invalid native-grid peer polygon')
    return p

def domain_for(row,vis,rows,outline,policy,keepouts,spacing,rounded_outline):
    from power_bank_realization import native_pad_rectangles,foreign_route_guard
    from power_witness_bank import physical_domain
    from power_bank_preflight import _physical
    from copper_generation_margin import outer_generation_region
    net,layer=row['net'],row['layer'];pads=native_pad_rectangles(vis)
    actual=_physical(pads)
    for a in row['anchors']:
        exact=[p for p in actual.get((a['ref'],a['pin']),[]) if p['net']==net and layer in p['layers']]
        if len(exact)!=1 or math.dist(exact[0]['xy'],a['xy'])>.00001:raise ValueError('unbound physical margin anchor')
    allowed=outline.buffer(-policy.get('copper_plan',{}).get('edge_clearance_mm',.5),join_style=2)
    if policy.get('copper_plan') is not None:allowed=allowed.intersection(outer_generation_region(outline,policy,rounded_outline=rounded_outline))
    for k in keepouts:
        if k['layer']==layer and 'POUR' in k['flags']:allowed=allowed.difference(box(*k['bounds_mm']))
    for e in policy.get('copper_plan',{}).get('excluded_regions_mm',[]):
        if e['layer']==layer:allowed=allowed.difference(box(*e['bounds_mm']))
    return physical_domain(pads,net,layer,spacing/MM,allowed,foreign_route_guard(rows,net,layer,spacing))

def trial_trim(old,other,goal,row,original,domain):
    from power_witness_bank import verify_observed_shape
    from power_bank_realization import promote_bank
    # Inscribed round buffer correction and positive design reserve for native
    # path quantization. Real output spacing is independently measured again.
    buffer_goal=(goal+.002)/math.cos(math.pi/128)
    raw=old.difference(other.buffer(buffer_goal,quad_segs=32))
    if raw.geom_type!='Polygon' or not raw.is_valid or raw.is_empty or raw.interiors:
        raise ValueError('margin would split copper or create an interior void')
    new=snapped(raw)
    if not domain.covers(new):
        raw=raw.intersection(domain.buffer(-8*STEP,join_style=2))
        new=snapped(raw)
    route=unary_union([LineString(p) for p in row['route_polylines']])
    verify_observed_shape(new,domain,route,row['anchors'],row['width_mm'],row['min_neck_mm'])
    if not original.buffer(3*STEP).covers(new) or not old.buffer(3*STEP).covers(new):
        raise ValueError('margin trim may not extend the previous bank')
    # Avoid exchanging a good current path for an arbitrarily smaller bank.
    # The cap applies only to optional trimming; it never relaxes neck/clearance.
    if new.area<.95*original.area or new.distance(other)<goal:raise ValueError('margin trim loses too much bank area or requested spacing')
    compact={}
    if row['strategy'] in ('prospective_anchor_bank','post_route_verified_anchor_bank') and row.get('bank_realization',{}).get('accepted') is True:
        prior=dict(net=row['net'],layer=row['layer'],bank_geometry_supported=True,strategy='convex_anchor_bank',
                   anchors=[dict(ref=a['ref'],pin=a['pin'],xy_mm=a['xy']) for a in row['anchors']],boundary_mm=list(new.exterior.coords))
        g,compact=promote_bank(prior,row['anchors'],route,domain,Polygon(),row['width_mm'],row['min_neck_mm'])
        if g is None:raise ValueError('optional trim would downgrade an independently promoted compact bank')
    return new,compact

def pair_report(shapes):
    return [dict(nets=[a[0],b[0]],layer=a[1],gap_mm=g.distance(h))
            for (a,g),(b,h) in combinations(sorted(shapes.items()),2) if a[1]==b[1] and a[0]!=b[0]]

def mark(package,spacing,target,shapes,reason,changed):
    specs,proof=package
    gaps=pair_report(shapes);short=[q for q in gaps if q['gap_mm']<target]
    status='needs_review_margin' if short else 'proposed_margin_met'
    for p in proof:
        key=p['net'],p['layer']
        p['peer_generation_margin']=dict(status=status,target_mm=target,hard_native_guard_mm=spacing,paired_gaps=gaps,
            insufficient_pairs=short,reason=reason,trim=changed.get(key),scope='soft power-region spacing preference; native saved definitions, repour CAM, DRC and returns still required')
    return package

def annotate_unmodified(package,spacing,reason):
    target=target_mm(spacing);shapes=geometries(package[1])
    # Legacy unsupported multi-piece geometries remain a conservative
    # generation candidate only. No trim and no claim about compactness.
    return mark(package,spacing,target,shapes,reason,{})

def apply_margin(package,spacing,vis,rows,outline,policy,keepouts,rounded_outline):
    target=target_mm(spacing);specs,proof=package
    source=geometries(proof);work=dict(source);bound={}
    pp={(p['net'],p['layer']):p for p in proof}
    # Only single simple contour rails can be safely reshaped. Measure every
    # sibling on its actual serialization grid before and after each candidate.
    try:work={key:snapped(g) for key,g in source.items()}
    except ValueError as e:return annotate_unmodified(package,spacing,str(e))
    if not compatible(work,target):return mark(package,spacing,target,work,'existing proposal already meets soft target after grid rounding',{})
    if compatible(work,spacing):
        # Do not introduce a new gate bypass; preserve original strict gate.
        return annotate_unmodified(package,spacing,'legacy proposal requires original native-grid spacing readback')
    original=dict(work);changed={};reasons=[]
    # Every accepted local trim must remove all deficit for its addressed pair.
    # Only up to one trial per existing pair, deterministic, no unbounded solver.
    for _ in range(len(pair_report(work))):
        conflicts=compatible(work,target)
        if not conflicts:break
        c=min(conflicts,key=lambda x:(x['gap_mm'],x['layer'],x['nets']))
        a,b=((k,c['layer']) for k in c['nets'])
        candidates=[]
        for key,peer in ((a,b),(b,a)):
            try:
                if key not in bound:bound[key]=domain_for(pp[key],vis,rows,outline,policy,keepouts,spacing,rounded_outline)
                new,compact=trial_trim(work[key],work[peer],target,pp[key],original[key],bound[key])
                candidates.append((1-new.area/original[key].area,key,new,compact))
            except (ValueError,KeyError,TypeError,RuntimeError) as e:reasons.append(' / '.join([str(key[0]),str(peer[0]),str(e)]))
        if not candidates:break
        _,key,new,compact=min(candidates,key=lambda t:(t[0],t[1]))
        work[key]=new;changed[key]=dict(compact=compact,physical_domain_wkb=bound[key].wkb_hex,removed_area_mm2=source[key].area-new.area)
    if compatible(work,target):
        return mark(package,spacing,target,original,'no full soft-margin solution in bounded one-sided surplus trim; kept the actual original legal geometry; '+ '; '.join(reasons[-4:]),{})
    if not changed:return annotate_unmodified(package,spacing,'no optional change')
    # Only emit complete sibling constellation after every new polygon and all
    # unchanged siblings satisfy the measured native-grid target. No half writes.
    out=[dict(s) for s in specs];result=[]
    for p in proof:
        row=dict(p);key=p['net'],p['layer']
        if key in changed:
            q=work[key]
            if len(row['region_names'])!=1:raise ValueError('unbound margin definition')
            matching=[s for s in out if (s['net'],s['layer'],s['name'])==(key[0],key[1],row['region_names'][0])]
            if len(matching)!=1:raise ValueError('ambiguous margin definition')
            coords=list(q.exterior.coords)
            matching[0]['path']=[coords[0][0]/MM,coords[0][1]/MM,'L']+[x/MM for pt in coords[1:] for x in pt]
            row.update(boundaries_mm=[coords],requested_area_mm2=q.area)
            compact=changed[key]['compact']
            if compact:row['bank_realization']=dict(row['bank_realization'],**compact)
        result.append(row)
    return mark((out,result),spacing,target,work,'selected complete soft-margin constellation by trimming physical surplus only',changed)

def verify_saved(proof,pours,to_polygon):
    from shapely import wkb
    from power_witness_bank import verify_observed_shape
    meta=[p.get('peer_generation_margin') for p in proof]
    if not any(meta):return None
    if any(not p for p in meta):raise ValueError('incomplete saved peer margin evidence')
    policy={(p['status'],p['target_mm'],p['hard_native_guard_mm']) for p in meta}
    if len(policy)!=1:raise ValueError('inconsistent peer margin proof')
    status,target,spacing=policy.pop();actual={}
    for p,receipt in zip(proof,meta):
        key=p['net'],p['layer'];shapes=[]
        for name in p['region_names']:
            matches=[v for v in pours if (v['net'],v['layer'],v['name'].casefold())==(key[0],key[1],name.casefold())]
            if len(matches)!=1:raise ValueError('unbound saved margin definition')
            v=matches[0]
            if v.get('ignored_paths') or len(v['groups'])!=1 or len(v['groups'][0]['paths'])!=1:raise ValueError('unsupported saved margin contour')
            g=to_polygon(v['groups'][0]['paths'][0]);shapes.append(g)
            if g.geom_type!='Polygon' or g.is_empty or not g.is_valid or g.interiors:raise ValueError('invalid saved margin definition')
        actual[key]=unary_union(shapes)
        if receipt.get('trim'):
            if len(shapes)!=1:raise ValueError('changed saved margin must be one contour')
            domain=wkb.loads(bytes.fromhex(receipt['trim']['physical_domain_wkb']))
            route=unary_union([LineString(x) for x in p['route_polylines']])
            verify_observed_shape(shapes[0],domain,route,p['anchors'],p['width_mm'],p['min_neck_mm'])
    if compatible(actual,spacing):raise ValueError('saved peer margin definitions violate original strict clearance')
    short=compatible(actual,target)
    if status=='proposed_margin_met' and short:raise ValueError('saved peer margin missed confirmed generated target')
    return dict(status='saved_margin_met' if not short else 'needs_review_margin',hard_native_guard_mm=spacing,
        target_mm=target,actual_pairs=pair_report(actual),insufficient_pairs=short,
        scope='actual saved definition boundary spacing only; not repour copper, thermal or electrical release')
