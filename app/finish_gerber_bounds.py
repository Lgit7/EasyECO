"""Conservative geometry bounds on EasyEDA's simple positive metric Gerber subset.
No clearance waiver, no geometry edits, no blanket alternate parser. Unsupported is HOLD.
Ucamco Gerber 2026.05 section 4.7.2.2: with unequal endpoint radii all azimuths of
the directed arc lie in the concentric annulus between them. The half radial
spread + circular chord sagitta bounds a paired polyline in both directions.
The uncertain centerline swept by a circular aperture is bracketed by Minkowski
sums of this polyline with an inscribed polygon and a circumscribed polygon.
Inputs must be bounded, untransformed, dark-only, absolute, doubly explicit.
"""
from dataclasses import dataclass
from collections import Counter
import math,re
from shapely.geometry import Point,Polygon,LineString,box
from shapely import union_all,make_valid
EPS=4e-10
# explicit regular polygons, not a library-specific interpretation of quad_segs
N=4096
# Positive and negative intervals: math/GEOS are double, not certificate arithmetic.
_TAU=2*math.pi
_UNIT=tuple((math.cos(_TAU*i/N),math.sin(_TAU*i/N)) for i in range(N))
def disk(pt,r,outer=False):
    rr=(r+EPS if outer else r-EPS)/(math.cos(math.pi/N) if outer else 1.)
    if rr<=0 or not all(abs(v)<501 for v in pt):raise ValueError('circle extent')
    return Polygon([(pt[0]+rr*x,pt[1]+rr*y) for x,y in _UNIT])
def stroke(a,b,w,hi):
    d=w/2
    return disk(a,d,hi).union(disk(b,d,hi)).convex_hull
def sector(c,start,end,r,radial,d,hi):
    if not 0<=radial<d or r<=0:raise ValueError('unsupported degenerate ring')
    delta=(radial+EPS)*(1 if hi else -1)
    outer=r+(d+delta);inner=max(0.,r-(d+delta));span=end-start
    n=max(1,math.ceil(abs(span)/math.radians(.05)))
    k=1/math.cos(abs(span)/(2*n))
    vs=[(math.cos(start+span*j/n),math.sin(start+span*j/n)) for j in range(n+1)]
    coords=lambda w:[(c[0]+w*x,c[1]+w*y) for x,y in vs]
    o=coords(outer*(k if hi else 1));i=coords(inner*(1 if hi else k))
    if abs(abs(span)-_TAU)<1e-13:
        contour=Polygon(o[:-1],holes=[i[:-1]] if inner>0 else [])
    else:contour=Polygon(o+(list(reversed(i)) if inner>0 else [c]))
    if not contour.is_valid:raise ValueError('non-simple annulus')
    first=coords(r)[0];last=coords(r)[-1]
    return union_all([contour,disk(first,d+delta,hi),disk(last,d+delta,hi)])
def linear_contour(raw):
    pts=[(int(round(x*1000000)),int(round(y*1000000))) for x,y in raw]
    if len(pts)<4 or pts[0]!=pts[-1] or any(a==b for a,b in zip(pts,pts[1:])):
        raise ValueError('invalid closed Gerber region: zero-length or unclosed contour')
    segments=list(zip(pts,pts[1:]));counts=Counter(segments)
    if any(n!=1 for n in counts.values()):raise ValueError('repeated contour edge')
    cuts=set()
    for a,b in segments:
        if (b,a) in counts:
            if a[0]!=b[0] and a[1]!=b[1]:raise ValueError('diagonal cut-in')
            cuts.add(tuple(sorted((a,b))))
    if len({'H' if a[1]==b[1] else 'V' for a,b in cuts})>1:raise ValueError('inconsistent cut-in axes')
    edges=[(a,b) for a,b in segments if tuple(sorted((a,b))) not in cuts]
    adj=dict(edges)
    if len(adj)!=len(edges) or set(adj)!=set(adj.values()):raise ValueError('ambiguous boundary')
    loops=[];owner={}
    while adj:
        start=next(iter(adj));v=start;loop=[start]
        while v in adj:
            owner[v]=len(loops);v=adj.pop(v);loop.append(v)
        if v!=start or len(loop)<4:raise ValueError('non-simple contour cycle')
        p=Polygon(loop)
        if not p.is_valid or not p.exterior.is_simple or p.area<=0:raise ValueError('invalid or self-intersecting contour cycle')
        loops.append(p)
    roots=[i for i,p in enumerate(loops) if all(i==j or p.contains(q) and p.boundary.disjoint(q.boundary) for j,q in enumerate(loops))]
    if len(roots)!=1:raise ValueError('cut-in contour has no unique shell')
    ix=roots[0];shell=loops[ix];holes=[p for i,p in enumerate(loops) if i!=ix]
    if any(h.exterior.is_ccw==shell.exterior.is_ccw for h in holes):raise ValueError('wrong cut-in hole orientation')
    if any(not h.disjoint(h2) for i,h in enumerate(holes) for h2 in holes[:i]):raise ValueError('overlapping cut-in holes')
    final=Polygon(shell.exterior.coords,[list(h.exterior.coords) for h in holes])
    if not final.is_valid or len(cuts)!=len(holes):raise ValueError('incorrect cut-in count or invalid connected contour')
    parent=list(range(len(loops)))
    def find(i):
        while i!=parent[i]:i=parent[i]
        return i
    bridges=[]
    for a,b in sorted(cuts):
        if a not in owner or b not in owner or find(owner[a])==find(owner[b]):raise ValueError('cut-in must join two distinct rings')
        parent[find(owner[a])]=find(owner[b])
        bridge=LineString((a,b));hits=bridge.intersection(final.boundary)
        from shapely.geometry import MultiPoint
        if not hits.equals(MultiPoint([a,b])) or not final.covers(bridge) or any(not bridge.disjoint(j) for j in bridges):
            raise ValueError('unsupported touching, crossing or partial cut-in')
        bridges.append(bridge)
    def mm(r): return [(x*1e-6,y*1e-6) for x,y in r.coords]
    return Polygon(mm(shell.exterior),[mm(h.exterior) for h in holes])
def shape(k):
    t=k[0]
    if t=='region':
        # Ucamco 4.10: independent contours fill then union. No XOR or repair.
        p=union_all([linear_contour(raw) for raw in k[1]])
        if not p.is_valid or p.is_empty:raise ValueError('invalid manufacturing region')
        return p.buffer(-EPS,join_style='mitre'),p.buffer(EPS,join_style='mitre')
    if t=='R':
        _,(x,y),w,h=k
        return tuple(box(x-w/2-v,y-h/2-v,x+w/2+v,y+h/2+v) for v in (-EPS,EPS))
    if t=='C': return tuple(disk(k[1],k[2]/2,hi) for hi in (False,True))
    if t=='L': return tuple(stroke(k[1],k[2],k[3],hi) for hi in (False,True))
    if t not in ('CW','CCW'):raise ValueError('unknown primitive')
    _,a,b,c,width=k
    r0=math.dist(a,c);r1=math.dist(b,c);mean=(r0+r1)/2
    if min(r0,r1)<=0 or abs(r0-r1)>0.000015:raise ValueError('arc ambiguity')
    aa=math.atan2(a[1]-c[1],a[0]-c[0]);bb=math.atan2(b[1]-c[1],b[0]-c[0])
    sign=1 if t=='CCW' else -1; span=2*math.pi if a==b else (sign*(bb-aa))%(2*math.pi)
    if a!=b and span>math.radians(330):raise ValueError('near full unstable arc')
    return tuple(sector(c,aa,aa+sign*span,mean,abs(r0-r1)/2,width/2,hi) for hi in (False,True))
def read_ops(blob,*,tagged=False):
    text=blob.decode('ascii')
    fmt0=re.findall(r'%FSLAX4([56])Y4\1\*%',text)
    if len(fmt0)!=1 or any(text.count(s)!=1 for s in ('%MOMM*%','G75*','M02*')):raise ValueError('unsupported format')
    scale=10**int(fmt0[0]);unit=1/scale
    active=None; aps={}; pos=None;region=None;current=None;out=[];done=False;fmt=False;units=False;multi=False
    section=None
    def emit(k):
        if section not in ('Copper','Pad','Track','TearDrop'):raise ValueError('unknown or absent geometry section')
        out.append((section,k) if tagged else k)
    for line in text.splitlines():
        s=line.strip()
        if not s:continue
        if done:raise ValueError('trailing manufacturing data')
        if s==f'%FSLAX4{fmt0[0]}Y4{fmt0[0]}*%':fmt=True;continue
        if s=='%MOMM*%':units=True;continue
        if s=='G75*':multi=True;continue
        if s.startswith('G04 ') and s.endswith('*'):
            if s.endswith(' Start*'):
                if section is not None:raise ValueError('nested Gerber section')
                section=s[4:-7]
            if s.endswith(' End*'):
                if s[4:-5]!=section:raise ValueError('Gerber section mismatch')
                section=None
            continue
        if s=='M02*':
            if region is not None:raise ValueError('unfinished region')
            done=True;continue
        if not (fmt and units):raise ValueError('units')
        m=re.fullmatch(r'%ADD(\d+)([CR]),([0-9]{1,4}(?:\.[0-9]{1,6})?)(?:X([0-9]{1,4}(?:\.[0-9]{1,6})?))?\*%',s)
        if m:
            d=int(m[1]);v=tuple(float(x) for x in m.groups()[2:] if x is not None)
            if d<10 or d in aps or len(v)!=(2 if m[2]=='R' else 1) or not all(0<x<=8 for x in v):raise ValueError('aperture')
            aps[d]=(m[2],*v);continue
        m=re.fullmatch(r'(?:G54)?D(\d+)\*',s)
        if m:
            if region is not None or int(m[1]) not in aps:raise ValueError('aperture selector')
            active=aps[int(m[1])];continue
        if s=='G36*':
            if region is not None:raise ValueError('nested region')
            region=[];current=None;continue
        if s=='G37*':
            if not region or not all(len(c)>=4 and c[0]==c[-1] for c in region):raise ValueError('unclosed linear region')
            emit(('region',tuple(tuple(c) for c in region)));region=None;current=None;continue
        m=re.fullmatch(r'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*',s)
        if not m:raise ValueError('unsupported Gerber command '+s[:40])
        mode=int(m[1]);xy=tuple(int(x)*unit for x in (m[2],m[3]));op=int(m[6])
        if not all(abs(x)<500 for x in xy):raise ValueError('extent')
        if op==2 and mode==1 and not m[4]:
            if region is not None:current=[xy];region.append(current)
        elif op==3 and mode==1 and not m[4] and region is None and active:
            emit((active[0],xy,*active[1:]))
        elif op==1 and pos is not None:
            if region is not None and current and mode==1 and not m[4]:current.append(xy)
            elif region is None and active and active[0]=='C':
                if mode==1 and not m[4]:emit(('L',pos,xy,active[1]))
                elif multi and mode in (2,3) and m[4]:
                    # Form center in integer coordinates before unit conversion.
                    center=tuple((round(p*scale)+int(d))*unit for p,d in zip(pos,(m[4],m[5])))
                    emit(('CW' if mode==2 else 'CCW',pos,xy,center,active[1]))
                else:raise ValueError('unsupported curve')
            else:raise ValueError('invalid draw')
        else:raise ValueError('unsupported operand')
        pos=xy
    if section is not None or not done or not out:raise ValueError('incomplete export')
    return out
def enclosure(ops):
    if not ops:return Polygon(),Polygon()
    pieces=[shape(x) for x in set(ops)];return tuple(union_all(x) for x in zip(*pieces))
def compare(old,new,local):
    x=read_ops(old);y=read_ops(new)
    common=set(x)&set(y);A=set(x)-common;B=set(y)-common
    ca,cb=enclosure(common);al,ah=enclosure(A);bl,bh=enclosure(B)
    # Exact identical operators (dark only) have identical contribution C.
    # Thus Bnet\Anet subset B_hi \ (C_lo union A_lo), independently of
    # tessellation errors. We also print a stricter absolute bound w/o common
    # interpreter assumption. Every before,after owner must be checked elsewhere.
    alo=ca.union(al);ahi=cb.union(ah);blo=ca.union(bl);bhi=cb.union(bh)
    add_hi=bh.difference(alo).difference(local);sub_hi=ah.difference(blo).difference(local)
    d=dict(raw_common_primitives=len(common),changed_old=len(A),changed_new=len(B),
           gain_upper=add_hi.area,loss_upper=sub_hi.area,uncoupled_gain_upper=bhi.difference(alo).difference(local).area,
           uncoupled_loss_upper=ahi.difference(blo).difference(local).area)
    return d,(alo,ahi,blo,bhi)
