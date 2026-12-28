"""Exact two-segment corners, separate from tees, vias and pad centres. Units mm."""
import math
from collections import defaultdict

def corners(tracks,vias):
    nodes=defaultdict(list)
    stops={(v["net"],round(v["x"],6),round(v["y"],6)) for v in vias}
    for i,t in enumerate(tracks):
        for k in (1,2):
            x,y=t[f"x{k}"],t[f"y{k}"]
            dx,dy=t[f"x{3-k}"]-x,t[f"y{3-k}"]-y
            length=math.hypot(dx,dy)
            if length<1e-7:continue
            nodes[t["net"],t["layer"],round(x,6),round(y,6)].append((i,k,dx/length,dy/length,length))
    for (n,z,x,y),rays in nodes.items():
        if len(rays)!=2 or (n,x,y) in stops:continue
        a,b=rays
        if abs(a[2]*b[2]+a[3]*b[3])>1e-5:continue
        yield (n,z,x,y),a,b

def chamfer(tracks,vias,pads,clear):
    from shapely.geometry import LineString,Point,Polygon
    copper=[(p["net"],p["layers"],Polygon(p["poly"]),0) for p in pads]
    obstacles=copper+[(v["net"],("TopLayer","BottomLayer"),Point(v["x"],v["y"]),v["pad"]/2) for v in vias]
    def line(t):return LineString([(t["x1"],t["y1"]),(t["x2"],t["y2"])])
    fixed=0
    for (n,z,x,y),a,b in list(corners(tracks,vias)):
        t,u=tracks[a[0]],tracks[b[0]]
        if t["w"]!=u["w"]:continue
        centre=Point(x,y)
        if any(o["net"]==n and o["layer"]==z and j not in (a[0],b[0]) and line(o).distance(centre)<1e-5 for j,o in enumerate(tracks)):continue
        limit=min(.45,a[4]*.44,b[4]*.44)
        for f in (1,.72,.5,.3,.2,.1):
            step=limit*f
            # Imported SES paths also contain sub-20 µm stubs. Keep 1 µm
            # minimum and run the same clearance and post-write checks.
            if step<.001:break
            p,q=[(x+step*v[2],y+step*v[3]) for v in (a,b)]
            seg=LineString([p,q])
            if any(z in layers and ((net!=n and shape.distance(seg)<clear+t["w"]/2+r+1e-6) or
                   (net==n and shape.covers(centre) and not shape.intersects(seg))) for net,layers,shape,r in obstacles):continue
            if any(o["net"]!=n and o["layer"]==z and line(o).distance(seg)<clear+(o["w"]+t["w"])/2+1e-6 for o in tracks):continue
            for obj,ray,pt in ((t,a,p),(u,b,q)):
                obj[f"x{ray[1]}"],obj[f"y{ray[1]}"]=pt
            tracks.append(dict(t,x1=p[0],y1=p[1],x2=q[0],y2=q[1]))
            fixed+=1
            break
    return fixed
