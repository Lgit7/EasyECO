"""Post-route compact two-layer rail-bank geometry. No project writes or acceptance.

An isolated fallback for one explicitly authorised, non-sensitive rail with known
pad clearances. Never creates tracks, bridges copper holes or deletes obstacles.
The existing promote_bank() independent geometry requirements remain mandatory.
"""
import math
from shapely.geometry import Point, MultiPoint, Polygon, LineString, box
from shapely.ops import unary_union
from power_bank_preflight import _components
from power_bank_realization import promote_bank

SUPPORTED_REASON='no single simple eroded prospective bank reaches all anchors'

def fit_trial_bank(prior,centres,route,allowed,foreign_guard,pad_guard,width,neck,*,single_explicit_rail):
    """All shapes in native XY mm. Both guards contain original required clearance.
    Caller must already have compared same-revision main same-net paths and pads.
    No application to multi-rail arbitration, sensitive nets or unknown geometry.
    """
    scope='offline geometric proposal only; native repour, DRC, CAM and return verification still required'
    def refuse(reason):return None,{'accepted':False,'reason':reason,'scope':scope}
    from joint_native_banks import DRAFT
    drafting=single_explicit_rail is DRAFT
    if single_explicit_rail is not True and not drafting:return refuse('requires one explicit rail or unpublished joint candidate')
    if not isinstance(prior,dict):return refuse('unsupported preflight status or missing physical binding')
    pending=(prior.get('status')=='unresolved' and prior.get('issues')==[SUPPORTED_REASON] and prior.get('bank_geometry_supported') is False)
    collision_retry=(prior.get('status')=='geometry_supported_prospective' and prior.get('bank_geometry_supported') is True and prior.get('issues')==[] and prior.get('strategy') in ('convex_anchor_bank','rectangular_anchor_bank'))
    span_retry=(drafting and prior.get('status')=='geometry_supported_prospective' and prior.get('strategy')=='span_corridor'
                and prior.get('bank_geometry_supported') is True and prior.get('issues')==[])
    if not (pending or collision_retry or span_retry):return refuse('unsupported preflight status or missing physical binding')
    if prior.get('scope')!='prospective_geometry_not_copper_or_electrical_proof':return refuse('unknown preflight scope')
    if not isinstance(prior.get('net'),str) or not prior['net'] or prior['net'].upper() in ('GND','SW','SW_NODE','LX','PH','PHASE','BOOT','BST','FB') or prior.get('layer') not in (1,2):return refuse('sensitive or invalid net/layer')
    if any(type(a) not in (float,int) or not math.isfinite(a) for a in (width,neck)) or not .3<=neck<=width<=5:return refuse('unsupported width/neck')
    if any(g is None or not g.is_valid for g in (route,allowed,pad_guard,foreign_guard)) or route.geom_type not in ('LineString','MultiLineString') or route.is_empty or route.length<1e-6 or allowed.geom_type not in ('Polygon','MultiPolygon') or allowed.is_empty:return refuse('missing valid trial geometry')
    if any(g.geom_type not in ('Polygon','MultiPolygon') for g in (pad_guard,foreign_guard)):return refuse('guards must be known area geometry, even if empty')
    if collision_retry:
        # Recompute the specific hard-guard collision for this exact shape/route;
        # labels, provided failure strings, or an unrelated failed gate are never enough.
        try:
            prior_shape,replay=promote_bank(prior,centres,route,allowed,foreign_guard,width,neck)
        except (KeyError,ValueError,TypeError,IndexError,ArithmeticError):
            return refuse('invalid bound native bank before retry')
        can_joint_retry=(drafting and (prior_shape is not None or replay.get('reason')=='actual main-route footprint is not inside prospective bank'))
        if not can_joint_retry and (prior_shape is not None or replay.get('reason')!='prospective bank conflicts with actual foreign route copper and clearance'):
            return refuse('bound same-revision rail did not fail the foreign-copper guard')
    try:
        pa=prior['anchors']; expected={(str(a['ref']),str(a['pin'])):tuple(a['xy_mm']) for a in pa}
        actual={(str(a['ref']),str(a['pin'])):tuple(a['xy']) for a in centres}
    except (KeyError,TypeError,ValueError):return refuse('malformed native anchor data')
    if len(expected)<2 or len(pa)!=len(expected) or len(centres)!=len(actual) or set(actual)!=set(expected):return refuse('duplicate or mismatched physical anchors')
    if any(len(x)!=2 or any(type(v) not in (float,int) or not math.isfinite(v) for v in x) for x in list(expected.values())+list(actual.values())):return refuse('nonfinite/invalid anchor')
    if any(math.dist(v,actual[k])>.00001 for k,v in expected.items()) or any(route.distance(Point(p))>.025 for p in actual.values()):return refuse('trial route or official anchor location mismatch')
    if len(set(actual.values()))!=len(actual):return refuse('coincident physical anchor locations')
    if route.geom_type=='MultiLineString':
        # Shared endpoints may form a branched tree; a flood over whole geometry
        # tests actual connectivity, not a bbox or one DRC-like scalar.
        parts=list(route.geoms)
        if len(parts)>256:return refuse('main witness geometry too complex for bounded verification')
        todo=[0]; remaining=set(range(1,len(parts)))
        while todo:
            i=todo.pop(); adj={j for j in remaining if parts[i].intersects(parts[j])}; remaining-=adj; todo.extend(adj)
        if remaining:return refuse('disconnected main same-layer witness')
    hard=unary_union([pad_guard,foreign_guard]); raw_allowed=allowed.difference(hard)
    # Reserve four output quanta for new shapes. This only tightens spacing.
    # Readback is checked against the ORIGINAL permitted domain, independently.
    legal=raw_allowed.buffer(-4*.0001*.0254,join_style=2)
    witness=route.buffer(max(width*.16,neck/2))
    # An obstacle that intersects the required footprint must be resolved with a
    # route/layout correction. No etching away a required minimum footprint.
    if not legal.buffer(.0001).covers(witness) or hard.intersection(witness).area>1e-8:return refuse('required trial-route width meets physical guard')
    hull=MultiPoint(list(actual.values())).convex_hull
    x0,y0,x1,y1=hull.bounds; h=width/2
    shapes=[('convex_anchor_bank',hull.buffer(h,cap_style=3,join_style=2)),('rectangular_anchor_bank',box(x0-h,y0-h,x1+h,y1+h))]
    proposals=[]
    for strat,base in shapes:
        clipped=unary_union([base,witness.buffer(.02,join_style=2)]).intersection(legal)
        pieces=[g for g in _components(clipped) if all(g.buffer(1e-8).covers(Point(v)) for v in actual.values())]
        if len(pieces)!=1:continue
        g=pieces[0]
        if not g.is_valid or g.interiors or g.area<.05 or len(g.exterior.coords)>2048 or g.intersection(hard).area>1e-8:continue
        bound=dict(net=prior['net'],layer=prior['layer'],bank_geometry_supported=True,strategy=strat,anchors=pa,boundary_mm=list(g.exterior.coords))
        new,proof=promote_bank(bound,centres,route,legal,foreign_guard,width,neck)
        if new is not None:
            proof=dict(proof,scope=scope,method='post_route_clip_verified_connected_component',original_preflight_status=prior['status'],hard_guard_overlap_mm2=new.intersection(hard).area,original_route_unchanged=True)
            proposals.append((new.area,strat,new,proof))
    if not proposals:return refuse('no simple compact bank retains whole routed footprint with original guards')
    _,_,shape,proof=min(proposals,key=lambda x:(x[0],x[1]))
    return shape,proof

def fit_native_pad_row_bank(prior,centres,route,allowed,foreign_guard,width,neck,*,pad_rows,clearance_mil,single_explicit_rail):
    """Build a conservative hard mask from all declared pads, including unknown-net ones.
    Every target physical pad must resolve to exactly one same-net same-layer native pad.
    """
    from power_bank_preflight import _physical,MM
    def refuse(reason):return None,{'accepted':False,'reason':reason,'scope':'physical pad lookup; no copper or manufacturing proof'}
    if not isinstance(prior,dict) or prior.get('layer') not in (1,2) or type(clearance_mil) not in (int,float) or not math.isfinite(clearance_mil) or clearance_mil<=0:return refuse('unbound native pad clearance or layer')
    if not isinstance(pad_rows,list) or not pad_rows:return refuse('empty native pad universe')
    try:
        phys=_physical(pad_rows);wanted=prior['net'];layer=prior['layer']
        for a in centres:
            found=[p for p in phys.get((str(a['ref']),str(a['pin'])),[]) if p['net']==wanted and layer in p['layers']]
            if len(found)!=1 or math.dist(found[0]['xy'],a['xy'])>.00001:return refuse('selected anchor not bound to unique physical same-net pad')
        other=[p['geom'].buffer(clearance_mil*MM,join_style=2) for records in phys.values() for p in records if layer in p['layers'] and p['net']!=wanted]
        guard=unary_union(other) if other else Polygon()
        return fit_trial_bank(prior,centres,route,allowed,foreign_guard,guard,width,neck,single_explicit_rail=single_explicit_rail)
    except (TypeError,ValueError,KeyError,IndexError):return refuse('unrepresentable physical pad geometry')

def physical_domain(pad_rows,net,layer,clearance_mil,board_and_keepouts,foreign_guard):
    """Independent original allowed geometry, never derived from the proposed bank."""
    from power_bank_preflight import _physical,MM
    if not pad_rows or not net or layer not in (1,2) or not math.isfinite(clearance_mil) or clearance_mil<=0:raise ValueError('cannot bind independent native bank domain')
    phys=_physical(pad_rows)
    other=[v['geom'].buffer(clearance_mil*MM,join_style=2) for sub in phys.values() for v in sub if v['net']!=net and layer in v['layers']]
    forbidden=unary_union([foreign_guard]+other)
    domain=board_and_keepouts.difference(forbidden)
    if domain.is_empty or not domain.is_valid or domain.geom_type not in ('Polygon','MultiPolygon'):raise ValueError('invalid independent native bank domain')
    return domain

def verify_observed_shape(physical,domain,route,anchors,width,neck):
    """Strict post-snap OR actual saved polygon, against original constraints."""
    if physical.geom_type!='Polygon' or not physical.is_valid or physical.is_empty or physical.interiors:raise ValueError('observed trial bank not one simple polygon')
    if not domain.covers(physical):raise ValueError('observed trial bank escapes unrounded physical clearance domain')
    if not physical.covers(route.buffer(max(width*.16,neck/2))):raise ValueError('observed trial bank no longer covers required routed witness')
    if not any(all(q.distance(Point(a['xy']))<=neck/2+.015 for a in anchors) for q in _parts(physical.buffer(-neck/2))):raise ValueError('observed trial bank lost required neck to a real terminal')
    if any(not physical.covers(Point(a['xy'])) for a in anchors):raise ValueError('observed trial bank lost terminal')
    return True

def _parts(g):
    from power_bank_preflight import _components
    return _components(g)

def verify_saved_witness(proofs,region,pour,actual):
    """Executed after close/reopen, for the exact saved net/layer/region name."""
    from shapely import wkb
    exact=[p for p in proofs if p.get('strategy')=='post_route_verified_anchor_bank' and region['name'] in p.get('region_names',())]
    if not exact:return None
    if len(exact)!=1:raise ValueError('ambiguous witness bank region')
    p=exact[0];meta=p['bank_realization']
    if (p['net'],p['layer'])!=(pour['net'],pour['layer']) or len(pour['groups'])!=1 or len(pour['groups'][0]['paths'])!=1:raise ValueError('saved witness bank identity/ring mismatch')
    # Proofs are emitted only by this same source-bound pass, not read from user config.
    domain=wkb.loads(bytes.fromhex(meta['physical_domain_wkb']));route=unary_union([LineString(z) for z in p['route_polylines']])
    return verify_observed_shape(actual,domain,route,p['anchors'],p['width_mm'],p['min_neck_mm'])
