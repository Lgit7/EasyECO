"""Exact simple native axis-aligned R outline with fail-closed rounded support.

No board coordinate or special case. The rectangular bounds are only a packing
frame. The rounded contour is convex, and straight chords lie inside the true
quarter circles. Unknown outlines, rotation, multiple contours and collapsed
rounded cores are not silently replaced by bounding rectangles.
"""
import hashlib,math,re
from pathlib import Path
from shapely.geometry import Polygon,Point,box,LineString

MM=.0254
MAX_SAG_MM=.0001

def finite(v):
    return type(v) in (int,float) and math.isfinite(v)

def parse(path):
    if (not isinstance(path,list) or len(path) not in (5,6,7) or path[0]!="R"
        or not all(finite(v) for v in path[1:])):
        raise ValueError("unsupported board outline; one axis-aligned R required")
    x,y,w,h=map(float,path[1:5]); rot=float(path[5]) if len(path)>5 else 0.
    radius=float(path[6]) if len(path)>6 else 0.
    if w<=0 or h<=0 or rot!=0 or radius<0 or 2*radius>=min(w,h):
        raise ValueError("unsupported rotated/degenerate R board outline")
    bounds=[x,y-h,x+w,y]
    if not all(finite(v) for v in bounds):raise ValueError("invalid rounded outline coordinate extent")
    return dict(bounds_mil=bounds,radius_mil=radius)

def one(rows,required=True):
    matches=[(i,o) for t,i,o in rows if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
    if not matches and not required:return None
    if len(matches)!=1 or matches[0][1].get("layerId")!=11:
        raise ValueError("exactly one native board outline on layer 11 required")
    i,o=matches[0]
    return dict(parse(o.get("path")),native_id=i)

def rounded(rows):
    # Limit the new geometry support to the exact verified R grammar. Do not
    # change the legacy handling of unrounded/other shapes.
    outlines=[o for t,i,o in rows if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
    candidates=[o for o in outlines if isinstance(o.get("path"),list) and o["path"][:1]==["R"] and len(o["path"])>=7 and o["path"][6]!=0]
    if not candidates:return None
    spec=one(rows)
    if not spec["radius_mil"]:raise ValueError("ambiguous rounded outer boundary")
    return spec

def polygon(spec,scale=1.):
    l,b,u,t=[v*scale for v in spec["bounds_mil"]];r=spec["radius_mil"]*scale
    if not r:return box(l,b,u,t)
    # Adaptive inscribed tessellation, max sagitta in mm. A tiny inward
    # numerical reserve prevents floating-point vertices beyond the native arc.
    rmm=spec["radius_mil"]*MM
    angle=math.acos(max(-1.,min(1.,1-MAX_SAG_MM/rmm))) if rmm>MAX_SAG_MM else math.pi/4
    if angle<=0:raise ValueError("rounded outline precision outside supported geometry")
    n=max(16,math.ceil(math.pi/(4*angle)))
    if n>4096:raise ValueError("rounded outline precision outside supported geometry")
    rr=r-max(1e-10*scale,1e-12*r)
    if rr<=0:raise ValueError("rounded outline radius below numerical support")
    points=[]
    for cx,cy,a in ((u-r,b+r,-90),(u-r,t-r,0),(l+r,t-r,90),(l+r,b+r,180)):
        points.extend((cx+rr*math.cos(math.radians(a+90*k/n)),cy+rr*math.sin(math.radians(a+90*k/n))) for k in range(n+1))
    p=Polygon(points)
    if not p.is_valid or p.is_empty or p.geom_type!="Polygon":raise ValueError("invalid rounded outline tessellation")
    return p

def point_inside(spec,x,y,margin=0.):
    # Analytic circle-to-core-box distance on the exact native R, in mil.
    # Erosion of a rounded rectangle by a disk is the smaller concentric
    # rounded rectangle (and becomes straight after margin >= radius).
    if not all(finite(v) for v in (x,y,margin)) or margin<0:return False
    l,b,u,t=spec["bounds_mil"];r=spec["radius_mil"]
    eps=1e-8
    if min(x-l-margin,y-b-margin,u-x-margin,t-y-margin)<eps:return False
    if margin>=r:return True
    dx=max(l+r-x,0,x-(u-r));dy=max(b+r-y,0,y-(t-r))
    return math.hypot(dx,dy)<=r-margin-eps

def box_inside(spec,bounds,margin=0.):
    l,b,u,t=bounds
    if not all(finite(v) for v in bounds) or not l<=u or not b<=t:return False
    return all(point_inside(spec,x,y,margin) for x in (l,u) for y in (b,t))

def whole_shape_inside(spec,shape,margin_mm=0.):
    # Polygon is an inscribed convex subset; separately erode by the actual
    # desired stroke/drill radius or edge clearance. Centreline + this
    # erosion proves the full circular cap instead of an inscribed trace buffer.
    if not finite(margin_mm) or margin_mm<0 or shape.is_empty:return False
    p=polygon(spec,MM)
    if margin_mm:p=p.buffer(-margin_mm,join_style=2)
    return not p.is_empty and p.covers(shape)

def corner_keepouts(spec,margin_mm):
    """Staircase superset of missing corners of the inset, not a board outline.
    Used only to make existing rectangular search engines avoid false space.
    Independent exact physical geometry is still the final route gate.
    """
    if not finite(margin_mm) or margin_mm<0:raise ValueError("unknown rounding edge")
    l,b,u,t=[v*MM for v in spec["bounds_mil"]];r=spec["radius_mil"]*MM
    rad=r-margin_mm
    if rad<=0:return []
    n=max(8,math.ceil(math.pi*rad/(2*.12)))
    if n>4096:raise ValueError("rounded router corner staircase too large")
    cx=l+r;cy=b+r
    out=[]
    for k in range(n):
        a=k*math.pi/(2*n);z=(k+1)*math.pi/(2*n)
        x0=cx-rad*math.cos(a);x1=cx-rad*math.cos(z)
        y0=b+margin_mm;y1=cy-rad*math.sin(a)
        # Include the exact excluded strip and a tiny inward reserve.
        x1+=1e-8;y1+=1e-8
        for x0p,x1p in ((x0,x1),(u+l-x1,u+l-x0)):
            for y0p,y1p in ((y0,y1),(t+b-y1,t+b-y0)):
                if x1p>x0p and y1p>y0p:
                    out.append(dict(rect_mm=[x0p,y0p,x1p,y1p],layers=[1,2],kind="keepout",label="physical rounded board corner (search envelope)"))
    return out

def shape_to_native_grid(region):
    # Native POUR serialization may round to four decimal mils. Shrink
    # first by more than a diagonal grid step, quantize all vertices, then
    # require containment of the actual resulting straight polygon. No
    # rounded-rectangle approximation is ever expanded toward the edge.
    if region.geom_type!="Polygon" or region.is_empty or not region.is_valid or region.interiors:
        raise ValueError("rounded copper region needs one explicit simple polygon")
    g=region.buffer(-.00001,join_style=2)
    if g.geom_type!="Polygon" or g.is_empty or not g.is_valid or g.interiors:
        raise ValueError("no stable native grid rounded copper polygon")
    coords=[]
    for x,y in g.exterior.coords:
        q=(round(x/MM,4),round(y/MM,4))
        if not coords or coords[-1]!=q:coords.append(q)
    if coords[0]!=coords[-1]:coords.append(coords[0])
    p=Polygon([(a*MM,b*MM) for a,b in coords])
    if not p.is_valid or p.is_empty or p.area<4 or not region.covers(p):
        raise ValueError("rounded copper grid shape exceeds the actual inward guard")
    return [*coords[0],"L",*[v for pair in coords[1:] for v in pair]]

def assert_preserved(before_board,after_board):
    from native import numbered_records
    old=list(numbered_records(before_board,"PCB"));spec=rounded([(t,i,o) for _,t,i,o in old])
    if spec is None:return None
    new=list(numbered_records(after_board,"PCB"));after=rounded([(t,i,o) for _,t,i,o in new])
    if after!=spec:raise ValueError("actual rounded board outline identity changed")
    def atom(board,rows):
        nums=[n for n,t,i,o in rows if t=="POLY" and i==spec["native_id"] and o and o.get("polyType")=="BOARD_OUTLINE"]
        if len(nums)!=1:raise ValueError("rounded outline raw atom ambiguous")
        return Path(board).read_bytes().splitlines()[nums[0]]
    a,z=atom(before_board,old),atom(after_board,new)
    if a!=z:raise ValueError("protected rounded board outline raw record changed")
    return dict(spec,raw_record_sha256=hashlib.sha256(a).hexdigest(),scope="native outline atom unchanged; conservative actual geometry; not CAM proof")

def verify_holes(spec,holes,slots=()):
    for x,y,d in holes:
        if not all(finite(z) for z in (x,y,d)) or d<=0 or not whole_shape_inside(spec,Point(x,y),d/2):
            raise ValueError("actual round drilling leaves rounded board material")
    for a,b,d in slots:
        if not finite(d) or d<=0 or not whole_shape_inside(spec,LineString([a,b]),d/2):
            raise ValueError("actual slot leaves rounded board material")

def verify_gko(spec,raw):
    """Strict actual centreline proof: single closed 4 lines + 4 quarter arcs.
    Accept either traversal and any tangent start; unknown Gerber grammar,
    extra contours, flashes, approximation and wrong corner/radius fail.
    """
    txt=raw.decode("ascii")
    fs=re.findall(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%",txt)
    if len(fs)!=1 or fs[0][:2]!=fs[0][2:] or fs[0][1] not in ("5","6") or txt.count("%MOMM*%")!=1:
        raise ValueError("unsupported exact rounded GKO format")
    tick=10**-int(fs[0][1]);tol=2*tick
    aps={};active=None;mode=1;multi=False;fmt=units=False;pos=start=None;segments=[];endmark=False
    for token in re.split("(%[^%]*%)",txt):
        if token.startswith("%"):
            if endmark:raise ValueError("rounded GKO data after M02")
            s="".join(token[1:-1].split())
            if re.fullmatch(r"FSLAX\d\dY\d\d\*",s):fmt=True;continue
            if s=="MOMM*":units=True;continue
            if s=="LPD*":continue
            a=re.fullmatch(r"ADD(\d+)C,([0-9]+(?:\.[0-9]+)?)\*",s)
            if a and int(a[1]) not in aps and float(a[2])>0:
                aps[int(a[1])]=float(a[2]);continue
            raise ValueError("unknown rounded GKO extended command")
        for part in token.split("*"):
            s="".join(part.split())
            if not s:continue
            if endmark:raise ValueError("rounded GKO data after M02")
            if s.startswith("G04"):continue
            if s=="M02":endmark=True;continue
            if s=="G75":multi=True;continue
            if s=="G90":continue
            if not fmt or not units:raise ValueError("GKO geometry before format")
            a=re.fullmatch(r"(?:G54)?D(\d+)",s)
            if a and int(a[1]) in aps:active=int(a[1]);continue
            m=re.match(r"G0([123])",s)
            if m:mode=int(m[1]);s=s[m.end():]
            if not s:continue
            a=re.fullmatch(r"X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([12])",s)
            if not a or active not in aps:raise ValueError("unknown rounded GKO draw")
            q=tuple(int(v)*tick for v in a.groups()[:2]);ij=a.groups()[2:4]
            if a[5]=="2":
                if start is not None or ij!=(None,None):raise ValueError("extra rounded GKO contour")
                pos=start=q;continue
            if pos is None or q==pos:raise ValueError("degenerate rounded GKO segment")
            if mode==1:
                if ij!=(None,None):raise ValueError("linear GKO draw with arc offsets")
                segments.append(("line",pos,q,None,mode,aps[active]))
            else:
                if not multi or None in ij:raise ValueError("unsupported rounded GKO arc")
                c=tuple(v+int(w)*tick for v,w in zip(pos,ij))
                r0,r1=math.dist(pos,c),math.dist(q,c)
                cross=(pos[0]-c[0])*(q[1]-c[1])-(pos[1]-c[1])*(q[0]-c[0])
                if abs(r0-r1)>tol or r0<=tol or (cross>0)!=(mode==3):
                    raise ValueError("not an exact short quarter arc")
                segments.append(("arc",pos,q,c,mode,aps[active]))
            pos=q
    if not endmark or start is None or pos!=start or len(segments)!=8:
        raise ValueError("rounded GKO must be one closed eight-primitive outer contour")
    if len({v[-1] for v in segments})!=1:raise ValueError("mixed rounded GKO outline stroke")
    l,b,u,t=[v*MM for v in spec["bounds_mil"]];r=spec["radius_mil"]*MM
    pts=[(l+r,b),(u-r,b),(u,b+r),(u,t-r),(u-r,t),(l+r,t),(l,t-r),(l,b+r)]
    centers=[None,(u-r,b+r),None,(u-r,t-r),None,(l+r,t-r),None,(l+r,b+r)]
    expected=[("arc" if c else "line",a,z,c) for a,z,c in zip(pts,pts[1:]+pts[:1],centers)]
    same=lambda a,b:math.dist(a,b)<=tol
    directions=set()
    for k,start_point,end_point,c,mode,_ in segments:
        found=[(j,e,same(start_point,e[1]) and same(end_point,e[2])) for j,e in enumerate(expected)
            if k==e[0] and ((same(start_point,e[1]) and same(end_point,e[2])) or (same(start_point,e[2]) and same(end_point,e[1])))
            and (c is None or same(c,e[3]))]
        if len(found)!=1:raise ValueError("actual GKO rounded tangent/centre differs from native")
        j,e,forward=found[0];directions.add(forward);expected.pop(j)
        if k=="arc" and abs(math.dist(start_point,c)-r)>tol:raise ValueError("actual rounded GKO radius mismatch")
        if k=="arc" and (mode==3)!=forward:raise ValueError("actual GKO arc is not native quarter sweep")
    if expected or len(directions)!=1:raise ValueError("actual rounded GKO mixed/repeated perimeter")
    return dict(radius_mm=r,outer_bounds_mm=[l,b,u,t],line_count=4,quarter_arc_count=4,coordinate_tick_mm=tick,
        stroke_mm=segments[0][-1],gerber_sha256=hashlib.sha256(raw).hexdigest(),
        scope="exact closed native four-line/four-quarter-arc manufacturing outline centreline; no machining tolerance claim")

def verify_dark_shapes(spec,objects,*,raw=None):
    """Conservative envelope of every real parsed positive Gerber object.
    Ignore clear subtraction for this narrow physical-edge safety gate.
    Existing parser arc tolerance is 0.003mm endpoint + 0.0004mm chord;
    circular aperture polygon q=32. Use full extent as an overestimate of
    aperture radius and add a positive reserve. This is not a copper graph.
    """
    if raw is not None:
        # Bound the parser's tiny-step floor: actual arc I/J offsets below
        # 10,000 mm cannot exceed the documented sub-.0004mm sagitta.
        # This also rejects extreme/unverified offset geometry.
        txt=raw.decode("ascii")
        fs=re.findall(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%",txt)
        if len(fs)!=1 or fs[0][:2]!=fs[0][2:]:raise ValueError("unsupported actual Gerber coordinate format")
        unit=10**-int(fs[0][1])
        if any(abs(int(v))*unit>10000 for v in re.findall(r"[IJ]([+-]?\d+)",txt)):
            raise ValueError("actual Gerber arc exceeds bounded geometric approximation")
    count=0;minmargin=math.inf
    outline=polygon(spec,MM)
    for is_dark,g in objects:
        if not is_dark:continue
        if not g.is_valid or g.is_empty:raise ValueError("invalid actual rounded-board Gerber object")
        x,y,u,v=g.bounds;extent=max(u-x,v-y)
        delta=.0035+extent*(1-math.cos(math.pi/128))
        inner=outline.buffer(-delta,join_style=2)
        if inner.is_empty or not inner.covers(g):raise ValueError("actual Gerber positive material crosses/approaches rounded board edge without conservative proof")
        minmargin=min(minmargin,g.distance(outline.boundary)-delta);count+=1
    return dict(dark_objects=count,conservative_min_edge_mm=None if not count else minmargin,
        scope="positive shape envelope within physical rounded board; ignores subtractive clears, no electrical release claim")

def fixed_marker_radius(part,library,graphics,device_bounds):
    """Narrow nominal fiducial/drill marker envelope, not an assembly body.
    AABB of its circular silk strokes may overstate a fixed corner hole.
    Accept only one actual centred, empty-net round drilled footprint with
    equal hole/pad diameter and simple no-filled silk geometry. All other
    bodies remain subject to ordinary edge clearance; real legend/assembly
    acceptance is unchanged.
    """
    if device_bounds or len(library)!=1 or len(part.get("pins",{}))!=1 or any(part["pins"].values()):
        return None
    p=next(iter(library.values()));h=p.get("hole") or {};a=p.get("defaultPad") or {}
    d=h.get("width")
    if (not finite(d) or d<=0 or h.get("height")!=d or h.get("holeType")!="ROUND"
        or a.get("width")!=d or a.get("height")!=d or a.get("padType")!="ELLIPSE"
        or p.get("layerId")!=12 or type(p.get("plated")) is not bool or p.get("netName")!=""
        or p.get("centerX")!=0 or p.get("centerY")!=0 or p.get("padOffsetX")!=0 or p.get("padOffsetY")!=0
        or p.get("specialPad") not in ([],None) or str(p.get("num")) not in part["pins"]):return None
    if not graphics:return None
    extent=d/2
    circles=0
    for g in graphics:
        w=g.get("width");paths=g.get("paths")
        if g.get("category")!="silk" or g.get("mode")!="stroke" or g.get("layer") not in (3,4) or not finite(w) or w<=0 or not isinstance(paths,list) or not paths:return None
        for path in paths:
            if len(path)==1 and len(path[0])==4 and path[0][0]=="CIRCLE":
                x,y,r=path[0][1:];circles+=1
                if not all(finite(v) for v in (x,y,r)) or r<=0:return None
                extent=max(extent,math.hypot(x,y)+r+w/2)
            elif len(path)==2 and path[0][0]=="M" and path[1][0]=="L" and all(len(q)==3 and all(finite(v) for v in q[1:]) for q in path):
                extent=max(extent,*[math.hypot(*q[1:])+w/2 for q in path])
            else:return None
    return extent if circles==1 else None
