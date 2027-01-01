"""Fast conservative critical-corridor screen for physical placement proposals.

This is only selection evidence. Exact local full routing, native DRC, fresh
CAM and electrical/assembly review remain mandatory. No copied coordinates.
"""
import math
from shapely.geometry import box, LineString
from shapely.ops import unary_union

MM=.0254

def layer_keepouts(m,pos,rules):
    """Projected full body box is deliberately conservative; native route uses
    the independently read actual body/layers. A POUR-only rule is not a TRACK rule."""
    from power_copper import check_keepout_plan
    from skill_layout_stage import realised
    out={1:[],2:[]}
    for k in check_keepout_plan(rules):
        if k['ref'] not in pos:raise ValueError('keepout ref absent from layout')
        b=realised(m,k['ref'],pos[k['ref']])[0]
        d=k['margin_mm']/MM
        for l in k['layers']:
            if 'TRACK' in k['flags']:
                out[l].append((b[0]-d,b[1]-d,b[2]+d,b[3]+d))
    return out

def allowed_layers(a,b,net,net_layers=None,route_layers=None):
    ls=set(route_layers if route_layers is not None else (1,2))
    nl=set((net_layers or {}).get(net,(1,2)))
    if not ls or not nl or not ls<={1,2} or not nl<={1,2}:
        raise ValueError('invalid corridor layer policy')
    return sorted(set(a['layers'])&set(b['layers'])&ls&nl)

def direct_options(a,b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    sx=1 if dx>=0 else -1;sy=1 if dy>=0 else -1
    q=min(abs(dx),abs(dy))
    routes=[[a,(a[0]+sx*q,a[1]+sy*q),b],[a,(b[0]-sx*q,b[1]-sy*q),b]]
    for f in (.25,.5,.75):
        if abs(dx)>=abs(dy):
            t=(abs(dx)-abs(dy))*f
            routes.append([a,(a[0]+sx*t,a[1]),(a[0]+sx*(t+abs(dy)),b[1]),b])
        else:
            t=(abs(dy)-abs(dx))*f
            routes.append([a,(a[0],a[1]+sy*t),(b[0],a[1]+sy*(t+abs(dx))),b])
    for rr in routes:
        pp=[p for j,p in enumerate(rr) if j==0 or p!=rr[j-1]]
        if len(pp)>=2 and pp[0]!=pp[-1]:yield LineString(pp)

def screen(pads,frame,pairs,rules,layered=None,common=()):
    """Rank exact 45° candidate corridors, reserving prior selected foreign
    corridors at physical widths. A miss means direct trial unavailable, not
    a manufacturing defect or proof that no legal route exists."""
    layered=layered or {}; width=float(rules.get('width_mil',6));clear=float(rules.get('clearance_mil',6))
    if width<=0 or clear<0:raise ValueError('invalid corridor width/clearance')
    endpoints={}
    for p in pads:
        endpoints.setdefault((p['ref'],str(p['pin']),p['net']),[]).append(p)
    obstacles={}
    rows=[];prior=[]
    for q in pairs:
        n=q['net'];a=endpoints.get((*map(str,q['from']),n),[]);b=endpoints.get((*map(str,q['to']),n),[])
        row={'pair':q};rows.append(row)
        if len(a)!=1 or len(b)!=1:
            row['status']='ambiguous_or_missing_endpoint';continue
        a,b=a[0],b[0]
        w=float(rules.get('widths',{}).get(n,width));gap=w/2+clear
        if not math.isfinite(gap) or w<=0:raise ValueError('invalid net width')
        area=box(*frame).buffer(-gap)
        best=None
        for l in allowed_layers(a,b,n,rules.get('net_layers'),rules.get('route_layers')):
            k=(n,l)
            if k not in obstacles:
                obstacles[k]=unary_union([box(*p['box']) for p in pads if l in p['layers'] and p['net']!=n]+[box(*v) for v in [*common,*layered.get(l,[])]])
            ob=obstacles[k]
            for line in direct_options(tuple(a['xy']),tuple(b['xy'])):
                if not area.covers(line) or line.distance(ob)<gap-1e-7:continue
                if any(x!=n and z==l and line.distance(y)<gap+radius-1e-7 for x,z,y,radius in prior):continue
                rank=(line.length,l)
                if best is None or rank<best[0]:best=(rank,line)
        if best is None:row['status']='direct_corridor_unavailable';continue
        (length,l),line=best
        prior.append((n,l,line,w/2));row.update(status='direct_geometry',layer=l,length_mm=length*MM)
    return dict(scope='direct_corridor_rank_only',rows=rows,missing_count=sum(r['status']!='direct_geometry' for r in rows),weighted_mm=sum(r['pair'].get('weight',1)*r.get('length_mm',0) for r in rows),native_verified=False)

def placement_screen(m,frame,pos,graph,rules):
    from skill_layout_stage import realised,side_opening
    pads=[p for r,z in pos.items() for p in realised(m,r,z)[2]]
    from mechanical_locator_geometry import clearance_mil
    clear=float(rules.get('clearance_mil',6));common=[]
    for v in m.get('static_mechanical',[]):
        a,b,c,d=v['box']
        add=clearance_mil(v,clear)-clear if v.get('kind')=='mechanical_locator' else 0.
        common.append((a-add,b-add,c+add,d+add))
    for r,z in pos.items():
        hit=side_opening(m,r,z,frame,float(rules.get('edge_mm',3))/MM)
        if hit:common.append(hit['corridor'])
    pairs=[p for p in graph.get('pairs',[]) if p.get('mandatory')]
    # Preserve declared topology order, and only screen real bound pairs.
    return screen(pads,frame,pairs,rules,layer_keepouts(m,pos,rules),common)
