"""Prospective copper geometry policy at the layout boundary; never native copper or via approval."""
import math
from shapely.geometry import box, Point, Polygon
from shapely.ops import unary_union

MM=.0254

def number(x):return type(x) in (float,int) and math.isfinite(x)
def text(x):return isinstance(x,str) and bool(x.strip())
def valid_bounds(b):
    return isinstance(b,(list,tuple)) and len(b)==4 and all(number(v) for v in b) and b[0]<b[2] and b[1]<b[3]

def explicit_plan(policy):
    if 'copper_plan' not in policy:return None
    p=policy['copper_plan']
    if not isinstance(p,dict) or set(p)!={'net','layers','edge_clearance_mm','excluded_regions_mm','rationale'}:
        raise ValueError('unsupported explicit copper plan for layout')
    layers=p['layers'];edge=p['edge_clearance_mm'];ex=p['excluded_regions_mm']
    if (not isinstance(layers,list) or not layers or any(type(l) is not int or l not in (1,2) for l in layers)
        or len(set(layers))!=len(layers) or not number(edge) or not .3<=edge<=3 or not isinstance(ex,list) or not text(p['rationale'])):
        raise ValueError('unverified copper plane, layers, margin or rationale')
    from reference_ground import single_reference,declared_references
    names=policy.get('ground_nets')
    if p['net']=='GND' and isinstance(names,list) and len(names)>1:
        # Preserve the existing separately reviewed multi-domain ingress; this
        # does NOT authorize creating a combined single reference plane.
        if 'GND' not in declared_references(policy) or 'GND' not in names:
            raise ValueError('copper plane does not exactly match a verified declared ground')
    else:
        single_reference(policy,plane_net=p['net'])
    out=[]
    for e in ex:
        if (not isinstance(e,dict) or set(e)!={'layer','bounds_mm','reason'} or type(e['layer']) is not int
            or e['layer'] not in layers or not valid_bounds(e['bounds_mm']) or not text(e['reason'])):
            raise ValueError('unverified copper exclusion')
        out.append(dict(layer=e['layer'],bounds_mm=list(e['bounds_mm']),reason=e['reason']))
    return dict(net=p['net'],layers=list(layers),edge_clearance_mm=edge,excluded_regions_mm=out,rationale=p['rationale'])

def component_keepouts(model,positions,rules):
    from skill_layout_stage import realised
    from power_copper import check_keepout_plan
    out=[]
    for item in check_keepout_plan(rules):
        r=item['ref']
        if r not in positions:raise ValueError('unbound keepout component at layout')
        if r in model.get('visual',{}).get('device_fallback',[]):raise ValueError('unverified keepout footprint at layout')
        b=realised(model,r,positions[r])[0];m=item['margin_mm']
        bounds=[b[0]*MM-m,b[1]*MM-m,b[2]*MM+m,b[3]*MM+m]
        if not valid_bounds(bounds):raise ValueError('unverified keepout envelope')
        for layer in item['layers']:out.append(dict(layer=layer,flags=list(item['flags']),bounds_mm=bounds))
    return out

def bank_constraints(model,positions,rules,plan):
    out=component_keepouts(model,positions,rules)
    # Prospective power bank geometry must also respect independent physical
    # locator masks on both layers, without inventing a copper pad.
    from mechanical_locator_geometry import route_obstacles
    for q in route_obstacles(model.get('static_mechanical',[]),float(rules.get('clearance_mil',6))):
        for layer in q['layers']:
            out.append(dict(layer=layer,flags=['POUR','FILL','TRACK','VIA'],bounds_mm=q['rect_mm']))
    # Both actual GND creation and power_specs clip POUR geometry with these
    # layer-specific exclusions. They are NOT signal/track routing barriers.
    if plan:
        out.extend(dict(layer=e['layer'],flags=['POUR'],bounds_mm=e['bounds_mm']) for e in plan['excluded_regions_mm'])
    return out

def stitching_geometry(model,positions,pads,frame,corridors,rules,ground):
    """Conservative two-layer projection only; no drill size or copper authorization."""
    p=explicit_plan(rules)
    if not p or p['net']!=ground or set(p['layers'])!={1,2}:return None
    if (set(model.get('ground',[]))!={ground} or model.get('domain_layout') or model.get('static_mechanical') or model.get('rounded_outline')
        or model.get('stitch_layer_geometry') is not True):return None
    # Require explicit source-layer and physical-hole evidence. Embedded NPTH,
    # slots, and unrecognised footprint holes stay outside this simple helper.
    drills=[]
    for ref,pose in positions.items():
        o=model['o'][ref][pose[2]]
        if o.get('stitch_holes_supported') is not True:return None
        for q in o.get('stitch_drill_boxes',[]):
            if not valid_bounds(q):return None
            x,y=pose[:2]
            drills.append(box(q[0]+x,q[1]+y,q[2]+x,q[3]+y))
    if not valid_bounds(frame):return None
    clear=rules.get('clearance_mil',8)
    if not number(clear) or clear<=0:return None
    from copper_generation_margin import generation_edge_mm
    allowed=box(*frame).buffer(-generation_edge_mm(rules)/MM,join_style=2)
    excluded=[box(*(z/MM for z in e['bounds_mm'])) for e in p['excluded_regions_mm']]
    for e in component_keepouts(model,positions,rules):
        if set(e['flags']) & {'VIA','POUR','FILL','TRACK'}:excluded.append(box(*(z/MM for z in e['bounds_mm'])))
    # Candidate via spans both faces. Intersect the admissible projections
    # (equivalently subtract the union of exclusions). Respect physical
    # corridors even if they apply to only one face.
    hard=excluded+[q for q in corridors if not q.is_empty]
    if hard:allowed=allowed.difference(unary_union(hard))
    if allowed.is_empty:return None
    foreign=[];same=[]
    for q in pads:
        if not valid_bounds(q['box']) or not set(q['layers']) or not set(q['layers'])<={1,2}:return None
        (same if q['net']==ground else foreign).append(box(*q['box']))
    if not same:return None
    return dict(allowed=allowed,foreign=unary_union(foreign) if foreign else Polygon(),
                same=unary_union(same),drills=unary_union(drills) if drills else Polygon(),clear=clear)

def return_opportunities(ctx,groundpad):
    # A plated through-pad is already a two-face contact; do not suggest stitching it.
    if ctx is None or len(groundpad)!=1 or set(groundpad[0].get('layers',()))!={1}:return []
    p=groundpad[0];z=p['box'];x,y=p['xy'];clear=ctx['clear'];offset=max(clear,4)
    result=[]
    for pt in [(z[0]-offset,y),(z[2]+offset,y),(x,z[1]-offset),(x,z[3]+offset)]:
        q=Point(*pt)
        if not ctx['allowed'].contains(q):continue
        radius=min(q.distance(ctx['allowed'].boundary),q.distance(ctx['same']))
        # No implicit via-in-pad or hole overlap, even on the same net.
        for k in ('foreign','drills'):
            obj=ctx[k]
            if not obj.is_empty:radius=min(radius,q.distance(obj)-clear)
        if radius<=1e-6:continue
        result.append(dict(xy_mm=[v*MM for v in pt],free_geometry_radius_mm=radius*MM,state='candidate_only_needs_actual_copper_and_via_rule'))
    return result
