"""Prospective bank geometry ranking for explicit rail roles.
Inputs are the actual physical pad rectangles from layout.realised(), in mil
with native +Y up. This is placement-time geometry, NOT actual copper, current,
thermal, DRC, or manufacturing evidence. Never creates native copper.
"""
import math
from collections import defaultdict
from shapely.geometry import Point, MultiPoint, Polygon, LineString, box
from shapely.ops import unary_union
MM=.0254
EPS=1e-8

def _finite(v):
    return type(v) in (int,float) and math.isfinite(v)

def _rect(v,scale=1.):
    if not isinstance(v,(tuple,list)) or len(v)!=4 or any(not _finite(x) for x in v):
        raise ValueError('invalid physical bounds')
    x0,y0,x1,y1=(x*scale for x in v)
    if x0>=x1 or y0>=y1:raise ValueError('empty physical bounds')
    return box(x0,y0,x1,y1)

def _key(pin):
    if not isinstance(pin,(tuple,list)) or len(pin)!=2:
        raise ValueError('invalid rail endpoint')
    return str(pin[0]),str(pin[1])

def _physical(pads):
    bank=defaultdict(list)
    for row in pads:
        pin=_key([row['ref'],row['pin']])
        xy=row['xy'];ls=row['layers']
        if not isinstance(xy,(tuple,list)) or len(xy)!=2 or any(not _finite(x) for x in xy):
            raise ValueError('unbound pad centre')
        if not ls or not set(ls)<=set((1,2)):
            raise ValueError('unsupported active pad layer in two-layer bank model')
        rec=dict(key=pin,net=row.get('net'),xy=tuple(x*MM for x in xy),
                 geom=_rect(row['box'],MM),layers=tuple(ls))
        if not rec['geom'].buffer(.0001).covers(Point(rec['xy'])):
            raise ValueError('pad centre is outside its bound rectangle')
        bank[pin].append(rec)
    return bank

def _blocked(keepouts,layer):
    shapes=[]
    for row in keepouts:
        if not isinstance(row,dict) or row.get('layer') not in (1,2):
            raise ValueError('resolved explicit keepout required')
        flags=row.get('flags')
        if not isinstance(flags,(list,tuple,set)) or not flags:
            raise ValueError('keepout flags required')
        region=_rect(row['bounds_mm'])
        if row['layer']==layer and 'POUR' in flags:shapes.append(region)
    return unary_union(shapes) if shapes else Polygon()

def _mst(pts):
    """Deterministic Prim over distinct anchor centres; Euclidean length only."""
    pts=sorted(set(pts));done={0};edges=[]
    while len(done)<len(pts):
        l,a,b=min((math.dist(pts[a],pts[b]),a,b) for a in done for b in range(len(pts)) if b not in done)
        done.add(b);edges.append((pts[a],pts[b],l))
    return edges

def _components(g):
    if g.geom_type=='Polygon':return [g] if not g.is_empty else []
    if g.geom_type=='MultiPolygon':return [p for p in g.geoms if p.area>EPS]
    if g.geom_type=='GeometryCollection':
        return [p for q in g.geoms for p in _components(q)]
    return []

def _quality(g,anchors,neck):
    """A same geometry component must cover every physical pad and eroded
    core must reach all terminal centres. This is conservative bbox evidence."""
    pieces=_components(g);picks=[]
    for poly in pieces:
        if any(not poly.buffer(1e-8).covers(Point(a['xy'])) for a in anchors):continue
        core=_components(poly.buffer(-neck/2))
        near=[q for q in core if all(q.distance(Point(a['xy']))<=neck/2+.015 for a in anchors)]
        if near:picks.append(poly)
    good=[q for q in picks if q.is_valid and not q.interiors and q.area>.05]
    if good:return max(good,key=lambda q:q.area),True
    return max(pieces,key=lambda q:q.area) if pieces else Polygon(),False

def _choices(pts,width):
    """A compact bank before trial lines. An MST-corridor diagnostic fallback
    must not be mislabeled a bank. Projection never authorizes native POUR."""
    hull=MultiPoint(pts).convex_hull
    yield 'convex_anchor_bank', hull.buffer(width/2,cap_style=3,join_style=2)
    xs,ys=zip(*pts);x0,x1=min(xs)-width/2,max(xs)+width/2;y0,y1=min(ys)-width/2,max(ys)+width/2
    yield 'rectangular_anchor_bank', box(x0,y0,x1,y1)
    edges=_mst(pts)
    yield 'span_corridor',unary_union([LineString([a,b]).buffer(width/2,cap_style=3,join_style=2) for a,b,w in edges])

def _sensitive(topology):
    if not isinstance(topology,dict):return set()
    return {n for s in topology.get('stages',[]) for k in ('switch_net','bootstrap_net','feedback_net') if (n:=s.get(k))}|set(topology.get('switch_nets',[]))

def evaluate_bank_geometry(pads,frame,power_plan,clearance_mil,*,edge_clearance_mm=.5,keepouts=(),topology=None,ground_nets=('GND',),critical_pairs=(),quick=False,planned_ground_layers=None,rounded_outline=None):
    """Prospective ranking. Pass exact two-layer pads/frame in mil. Power rail
    policy is explicit per-net/layer min_neck/width and actual terminal tuples.
    Returned polygons are advisory: joint layout can prioritize valid banks;
    actual route/repour/CAM/return proof remains necessary.

    quick=True omits geometry operations (for search loops): only anchors and
    spans. Full evaluate remains required on final trial candidates.
    """
    if not _finite(clearance_mil) or clearance_mil<0 or not _finite(edge_clearance_mm) or edge_clearance_mm<0:
        raise ValueError('invalid clearance/edge policy')
    if not isinstance(power_plan,list):raise ValueError('power rail list required')
    phys=_physical(pads);allpads=[p for q in phys.values() for p in q]
    if rounded_outline:
        from rounded_outline import polygon
        board=polygon(rounded_outline,MM).buffer(-edge_clearance_mm,join_style=2)
    else:board=_rect(frame,MM).buffer(-edge_clearance_mm,join_style=2)
    if board.is_empty:raise ValueError('board cannot hold copper at edge clearance')
    blocks={l:_blocked(keepouts,l) for l in (1,2)}
    clear=clearance_mil*MM;rows=[];shapes={};seen=set();cost=0.;sensitive=_sensitive(topology);grounds=set(ground_nets)
    for r in power_plan:
        n=r.get('net');l=r.get('layer');w=r.get('width_mm');neck=r.get('min_neck_mm')
        row={'net':n,'layer':l,'scope':'prospective_geometry_not_copper_or_electrical_proof','issues':[]}
        valid=(isinstance(n,str) and bool(n) and l in (1,2) and _finite(w) and _finite(neck)
               and .3<=neck<=w<=5 and isinstance(r.get('rationale'),str) and bool(r['rationale'].strip()))
        if not valid:row['issues'].append('invalid explicit rail width/neck/layer policy')
        if not n or n in grounds or n in sensitive or str(n).upper() in ('SW','LX','PH','PHASE','SW_NODE','BOOT','BST','FB'):
            row['issues'].append('protected or sensitive rail needs separate evidence; not widened as bank')
        if (n,l) in seen:row['issues'].append('duplicate rail/layer policy')
        seen.add((n,l))
        try:required=[_key(p) for p in r.get('anchors',[])]
        except (ValueError,TypeError):required=[]
        if len(required)<2 or len(set(required))!=len(required):row['issues'].append('unique explicit physical main anchors required')
        anchors=[]
        for k in required:
            cand=[p for p in phys[k] if p['net']==n and l in p['layers']]
            if len(cand)!=1:
                row['issues'].append('missing or ambiguous same-net physical anchor: '+'.'.join(k))
            else:anchors.append(cand[0])
        row['anchors']=[dict(ref=a['key'][0],pin=a['key'][1],xy_mm=list(a['xy'])) for a in anchors]
        pts=[a['xy'] for a in anchors]
        if len(set(pts))<2:row['issues'].append('coincident or absent centres')
        if row['issues']:
            row.update(status='unresolved',cost_mm=150.,bank_geometry_supported=False,boundary_mm=[])
            cost+=row['cost_mm'];rows.append(row);continue
        mst=sum(k for a,b,k in _mst(pts));diam=max(math.dist(a,b) for a in pts for b in pts)
        row.update(mst_mm=mst,max_anchor_span_mm=diam)
        compact_score=mst+.25*diam
        if quick:
            row.update(status='span_only_not_bank_evaluated',cost_mm=compact_score,bank_geometry_supported=False,boundary_mm=[])
            rows.append(row);cost+=compact_score;continue
        obstacles=[a['geom'].buffer(clear,join_style=2) for a in allpads if a['net']!=n and l in a['layers']]
        obstacles=unary_union(obstacles) if obstacles else Polygon()
        allowed=board.difference(blocks[l]).difference(obstacles)
        options=[]
        for strategy,g in _choices(pts,w):
            if g.is_empty or not g.is_valid:continue
            clipped=g.intersection(allowed)
            selected,connected=_quality(clipped,anchors,neck)
            parts=_components(clipped)
            discarded=clipped.area-selected.area
            blocked=max(0.,g.area-clipped.area)
            compactness=4*math.pi*selected.area/max(1e-9,selected.length**2)
            ratio=selected.area/max(w*mst+w*w,1e-9)
            # Only a useful, relatively bounded single simple region can rank
            # as an advance bank; an overly broad region incurs a penalty.
            area_excess=max(0.,ratio-2.0)
            blocked_fraction=blocked/max(g.area,1e-9)
            # Costs remain soft. No manufactured neck claim or acceptance.
            score=compact_score+8*blocked_fraction*w+4*area_excess*w+3*(1-min(1,max(0,compactness)))*w
            if strategy=='span_corridor':score+=2*w
            if not connected:score+=50+4*max(0,len(parts)-1)+5*discarded
            # Reject a giant square as a compact bank numerator win.
            if ratio>2.5:score+=10*(ratio-2.5)*w
            options.append((score,strategy,connected,selected,dict(desired_area_mm2=g.area,legal_area_mm2=clipped.area,
                selected_area_mm2=selected.area,blocked_area_mm2=blocked,blocked_fraction=blocked_fraction,
                discarded_area_mm2=discarded,compactness=compactness,area_to_mst_corridor=ratio,components=len(parts))))
        if not options:
            row.update(status='unresolved',cost_mm=compact_score+150,bank_geometry_supported=False,boundary_mm=[],issues=['no valid prospective region'])
        else:
            from joint_rail_feedback import option_order
            score,strategy,ok,g,metrics=min(options,key=lambda q:option_order(q,len(power_plan)>1))
            row.update(metrics)
            row.update(status='geometry_supported_prospective' if ok else 'unresolved',strategy=strategy,cost_mm=score,
                       bank_geometry_supported=ok,boundary_mm=[list(k) for k in g.exterior.coords] if g.geom_type=='Polygon' and not g.is_empty else [],
                       alternatives=[dict(strategy=s,bank_geometry_supported=a,cost_mm=c,**mm) for c,s,a,q,mm in options])
            if ok:shapes[(n,l)]=g
            else:row['issues'].append('no single simple eroded prospective bank reaches all anchors')
        cost+=row['cost_mm'];rows.append(row)
    conflicts=[]
    shape_items=sorted(shapes.items())
    for i,((n,l),g) in enumerate(shape_items):
        for (k,m),h in shape_items[i+1:]:
            if m!=l or k==n:continue
            overlap=g.buffer(clear/2).intersection(h.buffer(clear/2)).area
            if overlap>1e-5:
                conflicts.append({'nets':[n,k],'layer':l,'clearance_overlap_mm2':overlap})
                cost+=25+5*overlap
    windows=[]
    if not quick:
        # Potential opposite-ground availability from actual pad boxes and
        # explicit keepouts. No actual plane, route, return or impedance claim.
        opp_masks={}
        for layer in (1,2):
            pads_block=[p['geom'].buffer(clear,join_style=2) for p in allpads if layer in p['layers'] and p['net'] not in grounds]
            opp_masks[layer]=board.difference(blocks[layer]).difference(unary_union(pads_block) if pads_block else Polygon())
        for pair in critical_pairs:
            n=pair.get('net')
            if not n or n in grounds:continue
            a,b=_key(pair.get('from')),_key(pair.get('to'))
            aa=[k for k in phys.get(a,[]) if k['net']==n];bb=[k for k in phys.get(b,[]) if k['net']==n]
            row={'net':n,'from':list(a),'to':list(b),'role':pair.get('role'),'status':'potential_only','actual_return_verified':False}
            if len(aa)!=1 or len(bb)!=1 or len(aa[0]['layers'])!=1 or aa[0]['layers']!=bb[0]['layers']:
                row['status']='unsupported_or_cross_layer_or_ambiguous'
            elif aa[0]['xy']==bb[0]['xy']:
                row['status']='coincident_endpoints'
            elif planned_ground_layers is not None and 3-aa[0]['layers'][0] not in planned_ground_layers:
                row['status']='opposite_plane_not_planned'
            else:
                layer=aa[0]['layers'][0]
                width=.254 # explicitly only a common geometry probe width
                line=LineString([aa[0]['xy'],bb[0]['xy']])
                corridor=line.buffer(width/2,cap_style=2)
                gap=corridor.difference(opp_masks[3-layer]).area
                row.update(layer=layer,probe_width_mm=width,length_mm=line.length,prospective_return_void_mm2=gap,
                           probe_corridor_area_mm2=corridor.area)
                cost+=min(4.,gap/width)*(.5 if pair.get('role')!='feedback_upper' else 2.)
            windows.append(row)
    return {'mode':'prospective_rank_not_acceptance','edge_clearance_mm':edge_clearance_mm,
            'planned_ground_layers':None if planned_ground_layers is None else list(planned_ground_layers),
            'cost_mm':cost,'unresolved_count':sum(r['status']=='unresolved' for r in rows),
            'conflicts_count':len(conflicts),'rails':rows,'conflicts':conflicts,'return_windows':windows,
            'cam_verified':False,'electrical_return_verified':False,'release_authorized':False}
