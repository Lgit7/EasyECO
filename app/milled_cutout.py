"""Exact locked circular internal milled contour; not a drill or copper flash.
Only observed native FILL=layer12/CIRCLE and strict two-half-circle GKO.
"""
import math,re
from shapely.geometry import Point,box,LineString
from static_mechanical import MM

def native_cutouts(rows):
    out=[]
    for t,i,o in rows:
        if t!='FILL' or not o or o.get('layerId')!=12:continue
        p=o.get('path')
        if (o.get('locked') is not True or o.get('netName')!='' or o.get('fillStyle')!='SOLID'
            or o.get('isBridgingCopper') is not False or o.get('networkList')!=[] or o.get('refs')!=[]
            or o.get('width')!=.1 or not isinstance(p,list) or len(p)!=1 or not isinstance(p[0],list)
            or len(p[0])!=4 or p[0][0]!='CIRCLE'):
            raise ValueError('unverified native internal milling contour')
        _,x,y,r=p[0]
        if not all(type(v) in (int,float) and math.isfinite(v) for v in (x,y,r)) or not 0<r*MM<=100:
            raise ValueError('invalid native circular milling contour dimensions')
        q=dict(id=i,center_mm=[x*MM,y*MM],radius_mm=r*MM,native_width_mil=.1)
        if not i or any(v['id']==i for v in out):raise ValueError('duplicate native internal milling contour')
        out.append(q)
    return out

def disk(q):
    # Circumscribed 512-vertex disk: no native circle is under-excluded.
    r=q['radius_mm']/math.cos(math.pi/512)
    return Point(*q['center_mm']).buffer(r,quad_segs=128)

def physical_outline(outer,cutouts):
    if not cutouts:return outer
    if not outer.equals(box(*outer.bounds)):raise ValueError('circular cutout support requires exact rectangular outer frame')
    result=outer
    for q in cutouts:
        hole=disk(q)
        if not result.contains(hole) or result.boundary.intersects(hole):
            raise ValueError('circular milling contour meets outer edge or another cutout')
        result=result.difference(hole)
    if not result.is_valid or result.geom_type!='Polygon' or len(result.interiors)!=len(cutouts):
        raise ValueError('invalid physical board interior contour model')
    return result

def require_clearance_exclusions(cuts,rects,edge):
    # New POURs must not rely on the native editor guessing inner clearance.
    # The exact physical circular void and its requested margin must be covered
    # by already authorized explicit rectangles for each affected layer.
    for q in cuts:
        zone=disk(q).buffer(edge)
        if not any(rect.covers(zone) for rect in rects):
            raise ValueError('explicit cutout exclusion missing requested edge clearance')

def split_hole_polygon(g,rects):
    # A narrow exact representation for one explicit internal rectangular hole.
    # Two touching simple polygon definitions preserve its full union and
    # avoid unsupported multi-contour native POUR serialization.
    from shapely.geometry import Polygon
    from shapely.ops import split,unary_union
    if g.geom_type!='Polygon' or len(g.interiors)!=1:
        raise ValueError('unsupported multiple or nonpolygon internal copper exclusions')
    hole=Polygon(g.interiors[0])
    if not hole.equals(box(*hole.bounds)) or not any(hole.equals(r) for r in rects):
        raise ValueError('unverified internal rectangular copper exclusion')
    x=(hole.bounds[0]+hole.bounds[2])/2
    low,high=g.bounds[1],g.bounds[3]
    parts=list(split(g,LineString([(x,low-1),(x,high+1)])).geoms)
    if len(parts)!=2 or any(q.geom_type!='Polygon' or q.interiors or not q.is_valid or q.area<4. for q in parts):
        raise ValueError('unsupported hole-free native region partition')
    if not unary_union(parts).equals(g) or parts[0].intersection(parts[1]).area>1e-8:
        raise ValueError('native region partition changed allowed copper')
    return sorted(parts,key=lambda q:q.bounds)

def gko_circles(raw):
    s=raw.decode('ascii')
    if s.count('%FSLAX45Y45*%')!=1 or s.count('%MOMM*%')!=1 or s.count('M02*')!=1 or s.count('G75*')!=1 or not re.search(r'M02\*\s*$',s):
        raise ValueError('unsupported GKO internal milling units or terminator')
    # This narrow adapter permits only native GKO rectangle+observed circle blocks.
    blocks=list(re.finditer(r'G04 (Rect|Circle) Start\*(.*?)G04 \1 End\*',s,re.S))
    circles=[m for m in blocks if m[1]=='Circle']
    if len([m for m in blocks if m[1]=='Rect'])!=1 or not circles:
        raise ValueError('unverified GKO rectangle/circle contour inventory')
    if s.count('G04 Circle Start*')!=len(circles) or s.count('G04 Circle End*')!=len(circles):
        raise ValueError('ambiguous circle block grammar')
    residual=s
    for m in reversed(blocks):residual=residual[:m.start()]+residual[m.end():]
    # Only the observed header/footer grammar. Full-line matching forbids
    # concatenated/modal draw words hidden after a comment/header.
    allowed=r'(?:G04 [^*]*\*|%FSLAX45Y45\*%|%MOMM\*%|%ADD\d+C,[0-9]+\.[0-9]+\*%|G75\*|M02\*)'
    if any(not re.fullmatch(allowed,line.strip()) for line in residual.splitlines() if line.strip()):
        raise ValueError('unbound contour commands outside verified blocks')
    rect=next(m for m in blocks if m[1]=='Rect')
    lines=[line.strip() for line in rect[2].splitlines() if line.strip()]
    if len(lines)!=6:raise ValueError('unknown outer rectangle command count')
    q=re.fullmatch(r'G54D(\d+)\*',lines[0])
    if not q or re.findall(r'%ADD'+q[1]+r'C,([0-9]+\.[0-9]+)\*%',s)!=['0.254']:
        raise ValueError('unverified native outer rectangle aperture')
    corners=[]
    for k,line in enumerate(lines[1:]):
        q=re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0'+('2' if k==0 else '1')+r'\*',line)
        if not q:raise ValueError('invalid exact GKO outer rectangle command')
        corners.append(tuple(map(int,q.groups())))
    if corners[0]!=corners[-1] or len(set(corners[:-1]))!=4:
        raise ValueError('unclosed or ambiguous outer rectangle')
    xs={q[0] for q in corners};ys={q[1] for q in corners}
    if len(xs)!=2 or len(ys)!=2 or any((a[0]==b[0])==(a[1]==b[1]) for a,b in zip(corners,corners[1:])):
        raise ValueError('outer GKO rectangle is not exact orthogonal perimeter')
    rect_bounds=[min(xs)*1e-5,min(ys)*1e-5,max(xs)*1e-5,max(ys)*1e-5]
    out=[]
    for m in circles:
        lines=[line.strip() for line in m[2].splitlines() if line.strip()]
        if len(lines)!=4:raise ValueError('unsupported GKO circular contour command count')
        a=re.fullmatch(r'G54D(\d+)\*',lines[0])
        if not a:raise ValueError('missing native circle aperture')
        ap=re.findall(r'%ADD'+a[1]+r'C,([0-9]+\.[0-9]+)\*%',s)
        if len(ap)!=1 or abs(float(ap[0])-.0254)>1e-8:
            raise ValueError('unsupported internal circle GKO stroke')
        first=re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D02\*',lines[1])
        arc=lambda v:re.fullmatch(r'G03X(-?\d+)Y(-?\d+)I(-?\d+)J(-?\d+)D01\*',v)
        second,third=arc(lines[2]),arc(lines[3])
        if not first or not second or not third:raise ValueError('unsupported internal GKO arc grammar')
        x,y=map(int,first.groups());u,v,i,j=map(int,second.groups());a,b,k,l=map(int,third.groups())
        if (a,b)!=(x,y) or (k,l)!=(-i,-j) or (u,v)!=(x+2*i,y+2*j) or not (i or j):
            raise ValueError('GKO circle not an exact closed pair of semicircles')
        out.append(dict(center_mm=[(x+i)*1e-5,(y+j)*1e-5],radius_mm=math.hypot(i,j)*1e-5,stroke_mm=float(ap[0])))
    return rect_bounds,out

def verify_gko(cutouts,raw,copper,outer_bounds):
    if not cutouts:return []
    rect_bounds,arcs=gko_circles(raw)
    if len(outer_bounds)!=4 or any(abs(a-b)>.00002 for a,b in zip(rect_bounds,outer_bounds)):
        raise ValueError('actual GKO outer rectangle coordinate mismatch')
    if len(arcs)!=len(cutouts):raise ValueError('native/GKO internal contour count mismatch')
    remaining=list(arcs);proof=[]
    for c in cutouts:
        hits=[q for q in remaining if math.dist(q['center_mm'],c['center_mm'])<=.00002 and abs(q['radius_mm']-c['radius_mm'])<=.00002]
        if len(hits)!=1:raise ValueError('native/GKO internal circular contour coordinates mismatch')
        q=hits[0];remaining.remove(q)
        g=disk(c)
        overlaps={str(l):v.intersection(g).area for l,v in copper.items()}
        if any(a>1e-8 for a in overlaps.values()):
            raise ValueError('real manufacturing copper inside native milled opening')
        proof.append(dict(c,gko=q,actual_copper_inside_mm2=overlaps,
                          nearest_copper_mm={str(l):v.distance(g) for l,v in copper.items()},scope='actual GKO route contour, no drill or machining tolerance claim'))
    return proof

def verify_archive_legend(cuts,archive,parse):
    if not cuts:return []
    from itertools import groupby
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    ink={}
    for layer,ext,native in ((1,'.GTO','Gerber_TopSilkscreenLayer.GTO'),(2,'.GBO','Gerber_BottomSilkscreenLayer.GBO')):
        names=[n for n in archive.namelist() if n.upper().endswith(ext)]
        if names!=[native]:raise ValueError('missing/ambiguous actual silkscreen layer at milled cutout')
        g=Polygon()
        for dark,group in groupby(parse(archive.read(native)),key=lambda v:v[0]):
            shape=unary_union([o for _,o in group]);g=g.union(shape) if dark else g.difference(shape)
        if not g.is_valid:raise ValueError('unknown actual silkscreen geometry at milled cutout')
        ink[layer]=g
    report=[]
    for c in cuts:
        g=disk(c)
        areas={str(l):v.intersection(g).area for l,v in ink.items()}
        if any(a>1e-8 for a in areas.values()):raise ValueError('actual manufacturing silkscreen ink inside verified milled opening')
        report.append(dict(id=c['id'],actual_legend_inside_mm2=areas,
                           nearest_ink_mm={str(l):None if v.is_empty else v.distance(g) for l,v in ink.items()}))
    return report

def verify_drill_members(archive,primary_round,parse_round,has_npth):
    # Primary PTH is strictly cross-mapped to every native plated anchor.
    # Only the observed independently duplicate Via subfile is supported;
    # unknown/repeated drill files cannot omit manufactured openings.
    members=[n for n in archive.namelist() if n.lower().endswith('.drl')]
    accepted={'Drill_PTH_Through.DRL','Drill_PTH_Through_Via.DRL'}|({'Drill_NPTH_Through.DRL'} if has_npth else set())
    if len(members)!=len(set(members)) or set(members)-accepted or 'Drill_PTH_Through.DRL' not in members or ('Drill_NPTH_Through.DRL' in members)!=has_npth:
        raise ValueError('unexpected or missing actual drill member with milled opening')
    if 'Drill_PTH_Through_Via.DRL' in members:
        vias=parse_round(archive.read('Drill_PTH_Through_Via.DRL'))
        if not set(vias)<=set(primary_round):raise ValueError('Via drill file not exact subset of primary plated drills')

def verify_drills(cutouts,holes,slots=()):
    for q in cutouts:
        center=Point(*q['center_mm']);radius=q['radius_mm']
        for x,y,d in holes:
            if center.distance(Point(x,y))<=radius+d/2+.00002:raise ValueError('actual drill intersects internal milled opening')
        for a,b,d in slots:
            if center.distance(LineString([a,b]))<=radius+d/2+.00002:raise ValueError('actual slot intersects internal milled opening')
