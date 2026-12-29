"""Actual CAM planar ground-copper corridor witness.

Not a current-distribution, impedance, thermal or fabrication approval. Raw
reference projection remains unchanged. Only strict mapped same-revision
two-layer copper and round drilled barrel evidence are supported.
"""
from collections import defaultdict,deque
from pathlib import Path
import math,sys,zipfile,hashlib
from shapely.geometry import Point,Polygon
from shapely.ops import unary_union

def polygons(g):
    return [g] if g.geom_type=='Polygon' and not g.is_empty else [q for q in getattr(g,'geoms',[]) if q.geom_type=='Polygon' and not q.is_empty]

def drilled_void(x,y,d):
    # Circumscribed round hole ensures no manufactured drill void becomes
    # a false planar copper path, even with polygon tessellation.
    return Point(x,y).buffer(d/2/math.cos(math.pi/256),quad_segs=64)

def corridor(ground,targets,holes,pairs,width):
    if set(ground)!={1,2} or type(width) not in (int,float) or not math.isfinite(width) or width<=0:
        raise ValueError('invalid two-layer corridor width or physical map')
    if any(not g.is_valid or g.is_empty for g in ground.values()):raise ValueError('unknown mapped ground geometry')
    drills=unary_union([drilled_void(*h) for h in holes])
    physical={l:g.difference(drills) for l,g in ground.items()}
    nodes={};attachments=defaultdict(list);edges=defaultdict(list);all_target={}
    # Positive-area connected interior means a planar corridor at least this
    # diameter; extra 20nm mm tolerance avoids under-eroding numeric edges.
    for l,g in physical.items():
        eroded=g.buffer(-width/2-.00002,quad_segs=64)
        for j,q in enumerate(polygons(eroded)):
            if q.area>1e-10:nodes[l,j]=q
    for t in targets:
        name=t['name']
        if name in all_target or t.get('net')!='GND' or not t.get('supported'):
            raise ValueError('ambiguous or unsupported actual ground anchor')
        all_target[name]=t
        if t['kind'] in ('PTH','via'):
            x,y=t['center']
            matches=[h for h in holes if math.hypot(h[0]-x,h[1]-y)<.004]
            if len(matches)!=1:raise ValueError('actual ground plated hole not uniquely matched')
        elif t['kind']!='SMD':raise ValueError('unknown actual anchor type')
        pad=t['target_geometry'].difference(drills)
        for key,shape in nodes.items():
            if key[0] in t['layers'] and shape.intersection(pad).area>1e-8:
                attachments[name].append(key)
        if t['kind'] in ('PTH','via'):
            # Same native actual plated barrel validated in full CAM graph.
            # This is a physical layer transition, not copper width through
            # the barrel itself (wall thickness and current rating unknown).
            for a in attachments[name]:
                for b in attachments[name]:
                    if a[0]!=b[0]:edges[a].append((b,name))
    def witness(a,b):
        starts=attachments[a];ends=set(attachments[b])
        q=deque(starts);visited={k:None for k in starts}
        while q:
            k=q.popleft()
            if k in ends:
                node=k;trans=[];path=[k]
                while visited[node] is not None:
                    prev,label=visited[node];trans.append(label);node=prev;path.append(node)
                return dict(status='planar_width_witness',nodes=[list(v) for v in reversed(path)],plated_transitions=list(reversed(trans)))
            for next,label in edges[k]:
                if next not in visited:visited[next]=(k,label);q.append(next)
        return dict(status='no_planar_width_witness',nodes=[],plated_transitions=[])
    rows=[]
    for a,b in pairs:
        if a==b or a not in all_target or b not in all_target:raise ValueError('explicit ground anchor pair not in verified source')
        rows.append(dict(source=a,target=b,source_contact_nodes=[list(k) for k in attachments[a]],
                         target_contact_nodes=[list(k) for k in attachments[b]],**witness(a,b)))
    return dict(min_planar_width_mm=float(width),pairs=rows,plane_corridor_component_count=len(nodes),
                nodes=[dict(layer=k[0],id=k[1],area_mm2=v.area,bounds_mm=list(v.bounds)) for k,v in nodes.items()],
                scope='geometric planar copper diameter witness only; barrel path is continuity, not barrel ampacity or return-current proof')
