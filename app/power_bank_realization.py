"""Promote prospective anchor banks only after actual trial route identity.
No native writes. Failure falls back to the existing corridor planner; all
production proof still comes from physical repour, CAM and native DRC.
"""
import math
from copper_generation_margin import generation_edge_mm
from shapely.geometry import Point,LineString,Polygon
from shapely.ops import unary_union
from power_bank_preflight import evaluate_bank_geometry, _components
MM=.0254

def native_pad_rectangles(vis):
    """Construct placement scoring pad records from actual native visual data."""
    from pcb_visual_graphics import instance_transform,pad_shape
    from PyQt6.QtCore import QPointF
    pads=[]
    for v in vis['pads']:
        t=instance_transform(v['instance'])
        xy=t.map(QPointF(v['x'],-v['y']))
        bb=t.map(pad_shape(v)).boundingRect()
        pads.append(dict(ref=v['ref'],pin=str(v['pin']),net=v['net'],xy=(xy.x(),-xy.y()),
                        box=(bb.left(),-bb.bottom(),bb.right(),-bb.top()),
                        layers=(1,2) if v['layer']==12 else (v['layer'],)))
    return pads

def prepared_bank_report(vis,outline,policy,keepouts,*,rounded_outline=None):
    """Purely prospective bank report from actual board already selected."""
    frame=[x/MM for x in outline.bounds]
    if not outline.equals(outline.envelope):
        from rounded_outline import polygon
        if not rounded_outline or not outline.equals(polygon(rounded_outline,MM)):raise ValueError('unverified non-rectangular bank geometry')
    rows=[dict(k) for k in keepouts]
    rows.extend(dict(layer=e['layer'],flags=['POUR'],bounds_mm=e['bounds_mm']) for e in policy.get('copper_plan',{}).get('excluded_regions_mm',[]))
    return evaluate_bank_geometry(native_pad_rectangles(vis),frame,policy.get('power_copper_plan',[]),
                                  float(policy.get('clearance_mil',6)),
                                  edge_clearance_mm=generation_edge_mm(policy),
                                  keepouts=rows,topology=policy.get('power_topology'),
                                  ground_nets=policy.get('ground_nets',['GND']),critical_pairs=policy.get('critical_pairs',[]),rounded_outline=rounded_outline)

def foreign_route_guard(rows,net,layer,clearance_mm):
    """Actual foreign traces/vias keepout for non-invasive bank proposal.
    Existing complex copper/arc not approximated: do not promote the bank.
    """
    shapes=[]
    for t,i,b in rows:
        if not b or b.get('netName')==net:continue
        l=b.get('layerId')
        if t=='LINE' and l==layer:
            g=LineString([(b['startX']*MM,b['startY']*MM),(b['endX']*MM,b['endY']*MM)])
            shapes.append(g.buffer(b['width']*MM/2+clearance_mm,cap_style=1))
        elif t=='VIA':
            shapes.append(Point(b['centerX']*MM,b['centerY']*MM).buffer(b['viaDiameter']*MM/2+clearance_mm))
        elif t in ('ARC','FILL','POUR','TEARDROP') and l==layer:
            raise ValueError('foreign native '+t+' needs exact obstacle evidence; preserve existing corridor planner')
        elif t=='POLY' and l==layer and b.get('polyType') not in ('BOARD_OUTLINE','GRAPHICAL'):
            raise ValueError('unsupported foreign copper polygon')
    return unary_union(shapes) if shapes else Polygon()

def promote_bank(row,centres,route,allowed,foreign_guard,width,neck):
    """Return (polygon|None, evidence). Never deletes/rewrites actual tracks.
    Native path coverage and connected full-width support stay mandatory.
    """
    def refuse(reason,**ctx):return None,dict(accepted=False,reason=reason,**ctx)
    if (not row or not row.get('bank_geometry_supported') or row.get('strategy') not in ('convex_anchor_bank','rectangular_anchor_bank')):
        return refuse('no prospective simple compact bank')
    expected={(str(a['ref']),str(a['pin'])):a['xy_mm'] for a in row.get('anchors',[])}
    actual={(str(a['ref']),str(a['pin'])):a['xy'] for a in centres}
    if set(expected)!=set(actual) or any(math.dist(x,actual[k])>.00001 for k,x in expected.items()):
        return refuse('prospective/native actual terminal identity or coordinate mismatch')
    if route.is_empty or route.length<=1e-7:
        return refuse('actual same-net routed witness absent')
    g=Polygon(row['boundary_mm'])
    if g.is_empty or not g.is_valid or g.interiors:
        return refuse('prospective bank not one simple polygon')
    if not allowed.buffer(1e-9).covers(g):
        return refuse('prospective bank outside authorized native copper frame/keepout')
    if g.intersection(foreign_guard).area>1e-8:
        return refuse('prospective bank conflicts with actual foreign route copper and clearance')
    corridor=route.buffer(width/2,cap_style=3,join_style=2)
    if not g.buffer(.0001).covers(route.buffer(max(width*.16,neck/2))):
        return refuse('actual main-route footprint is not inside prospective bank',
                      route_coverage=route.intersection(g).length/max(route.length,1e-9))
    matches=[p for p in _components(g.buffer(-neck/2)) if all(p.distance(Point(a['xy']))<=neck/2+.015 for a in centres)]
    if not matches:
        return refuse('prospective bank minimum geometric corridor cannot reach all physical anchors')
    ratio=g.area/max(corridor.area,1e-9)
    if ratio>2.5:
        return refuse('prospective bank too broad relative to actual trial corridor',area_ratio=ratio)
    # Do not promote a much narrower shape merely to win compactness.
    if ratio<.75:
        return refuse('prospective bank too little area relative to actual trial corridor',area_ratio=ratio)
    c=lambda p:4*math.pi*p.area/max(p.length*p.length,1e-9)
    compactness_gain=c(g)-c(corridor)
    if compactness_gain<.015 and ratio<1.05:
        return refuse('no material block shape improvement over routed corridor',area_ratio=ratio,compactness_gain=compactness_gain)
    return g,dict(accepted=True,area_ratio=ratio,compactness_gain=compactness_gain,
                  native_anchors=sorted(expected),route_coverage=route.intersection(g).length/max(route.length,1e-9),
                  scope='prospective geometry against actual route; native/CAM/return still required')

