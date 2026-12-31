"""Exact two-segment corners, separate from tees, vias and pad centres. Units mm."""
import math
from collections import defaultdict

TERMINAL_EPS_MM = 1e-6
_OUTER_LAYERS = ("TopLayer", "BottomLayer")


def bind_pth_corner(ref, footprint_id, pad_id, native):
    """Optional source witness; never infer plating or a land from a routing bbox."""
    land = native.get("defaultPad") or {}
    hole = native.get("hole") or {}
    ident = (ref.get("des"), ref.get("num"), footprint_id, pad_id, ref.get("net"))
    if (not all(type(v) is str and v for v in ident)
            or ref["num"] != str(native.get("num"))
            or tuple(ref.get("layers", ())) != _OUTER_LAYERS
            or type(native.get("layerId")) is not int or native["layerId"] != 12 or native.get("plated") is not True
            or native.get("padType") != "NORMAL" or native.get("specialPad") != []
            or native.get("unusedInnerLayers") or native.get("startLayer") or native.get("endLayer")
            or any(type(native.get(k)) not in (int,float) or native[k] != 0 for k in ("padOffsetX","padOffsetY"))
            or hole.get("holeType") != "ROUND"
            or land.get("padType") not in ("ELLIPSE", "RECT")
            or land.get("radius", 0) != 0):
        return None
    dims = (hole.get("width"), hole.get("height"), land.get("width"), land.get("height"))
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in dims):
        return None
    hw, hh, lw, lh = dims
    if abs(hw-hh) > 1e-9 or min(lw, lh) <= max(hw, hh):
        return None
    # Only the common inscribed round portion of the known outer land is used.
    return (ident, tuple(ref["center"]), max(hw, hh)*.0254/2, min(lw, lh)*.0254/2)


def _pad_at_xy(pad, xy):
    center = pad.get("center")
    return center is not None and math.dist(center, xy) <= TERMINAL_EPS_MM


def _terminal_stop(pads, tracks, vias, net, layer, rays):
    """Two actual track endpoints at a single plated terminal, both entering its annulus."""
    if not pads:
        return False
    ends = [(tracks[i][f"x{k}"], tracks[i][f"y{k}"]) for i,k,*_ in rays]
    near = [p for p in pads if any(_pad_at_xy(p, xy) for xy in ends)]
    if len(near) != 1:
        return False
    p = near[0]
    proof = p.get("pth_corner")
    if (not proof or layer not in _OUTER_LAYERS or tuple(p.get("layers", ())) != _OUTER_LAYERS
            or net != p.get("net") or not all(_pad_at_xy(p, e) for e in ends)):
        return False
    ident, center, hole_r, land_r = proof
    if (ident[:2] != (p.get("des"), p.get("num")) or ident[-1] != net
            or center != tuple(p["center"]) or not 0 < hole_r < land_r):
        return False
    from shapely.geometry import Point, Polygon
    site = Point(center)
    land = p.get("pad_shape")
    if (land is None or land.geom_type != "Polygon" or not land.is_valid
            or site.distance(land.boundary) <= hole_r + TERMINAL_EPS_MM or not land.contains(site)):
        return False
    # A second land over the stop can never explain away a right angle.
    for other in pads:
        if other is p or layer not in other.get("layers", ()):
            continue
        shape = other.get("pad_shape")
        if shape is None and other.get("poly"):
            shape = Polygon(other["poly"])  # can veto only; cannot authorize a stop
        if shape is None or not shape.is_valid or shape.distance(site) <= TERMINAL_EPS_MM:
            return False
    # The midpoint is in actual annular metal, not in the drill or merely on
    # a bbox boundary. The two trace rays must individually reach it.
    r = (hole_r + land_r) / 2
    if min(r - hole_r, land_r - r) <= TERMINAL_EPS_MM:
        return False
    def reaches(q0, q1):
        # Exact intersection with a circle strictly inside the annular land.
        dx,dy=q1[0]-q0[0],q1[1]-q0[1]
        length=math.hypot(dx,dy)
        if length <= TERMINAL_EPS_MM:return False
        ux,uy=dx/length,dy/length
        x,y=q0[0]-center[0],q0[1]-center[1]
        projection=x*ux+y*uy
        if projection < -TERMINAL_EPS_MM:return False
        disc=r*r - (x*x+y*y) + projection*projection
        if disc < 0:return False
        travel=math.sqrt(disc)-projection
        if not 0 <= travel < length-TERMINAL_EPS_MM:return False
        contact=Point(q0[0]+travel*ux,q0[1]+travel*uy)
        return (site.distance(contact) > hole_r+TERMINAL_EPS_MM and land.contains(contact)
                and land.boundary.distance(contact) > TERMINAL_EPS_MM)

    legs=[]
    for (i,k,ux,uy,length), start in zip(rays,ends):
        t=tracks[i];tip=(t[f"x{3-k}"], t[f"y{3-k}"])
        if reaches(start,tip):
            legs.append([i]);continue
        # Some imports split a fan-out before its centreline leaves the drill.
        # Accept at most one actual, unbranched same-width continuation through
        # the ring. A stub ending in the hole, a tee or a reversal is no proof.
        if (length <= TERMINAL_EPS_MM or math.dist(tip,center) >= r
                or any(math.dist(tip, (v["x"],v["y"])) <= TERMINAL_EPS_MM for v in vias)
                or any(_pad_at_xy(o,tip) for o in pads)):
            return False
        from shapely.geometry import LineString
        junction=Point(tip)
        links=[]
        for j,u in enumerate(tracks):
            if j==i or u["layer"]!=layer:continue
            q=(u["x1"],u["y1"]);v=(u["x2"],u["y2"])
            if LineString((q,v)).distance(junction)>TERMINAL_EPS_MM:continue
            if u["net"]!=net or u["w"]!=t["w"]:return False
            if math.dist(q,tip)<=TERMINAL_EPS_MM:links.append((j,q,v))
            elif math.dist(v,tip)<=TERMINAL_EPS_MM:links.append((j,v,q))
            else:return False  # interior T contact, not a unique fan-out
        if len(links)!=1:return False
        j,q,v=links[0];ll=math.dist(q,v)
        if (ll<=TERMINAL_EPS_MM or (ux*(v[0]-q[0])+uy*(v[1]-q[1]))/ll < math.sqrt(.5)-1e-7
                or not reaches(q,v)):return False
        legs.append([i,j])
    if set(legs[0]) & set(legs[1]):return False
    return dict(net=net,layer=layer,des=p['des'],num=p['num'],footprint=ident[2],
                pad_id=ident[3],center_mm=center,annulus_witness_radius_mm=r,track_indices=legs)


def corners(tracks,vias,pads=(),terminal_hits=None):
    have_terminal=any(p.get("pth_corner") is not None for p in pads)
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
        stop = have_terminal and _terminal_stop(pads,tracks,vias,n,z,rays)
        if stop:
            if terminal_hits is not None:terminal_hits.append(stop)
            continue
        yield (n,z,x,y),a,b

def chamfer(tracks,vias,pads,clear):
    from shapely.geometry import LineString,Point,Polygon
    copper=[(p["net"],p["layers"],Polygon(p["poly"]),0) for p in pads]
    obstacles=copper+[(v["net"],("TopLayer","BottomLayer"),Point(v["x"],v["y"]),v["pad"]/2) for v in vias]
    def line(t):return LineString([(t["x1"],t["y1"]),(t["x2"],t["y2"])])
    fixed=0
    for (n,z,x,y),a,b in list(corners(tracks,vias,pads)):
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
