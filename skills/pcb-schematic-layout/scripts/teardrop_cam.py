"""Strict metric, absolute Gerber subset for EasyEDA Pro teardrop coverage.
Independent implementation; dependency: Shapely 2.x. Unsupported grammar blocks release.
Reads ordered draws, flashes, polygon aperture macros and dark/clear polarity, not drill/DFM.
"""
import math, re
from itertools import groupby
from shapely import STRtree, union_all
from shapely.affinity import translate, rotate
from shapely.geometry import Point, LineString, box, Polygon, MultiPoint

def need(ok, msg):
    if not ok: raise ValueError(msg)

def arc(a,b,ij,mode):
    c=(a[0]+ij[0],a[1]+ij[1]); r=math.dist(c,a)
    need(r>0 and abs(math.dist(c,b)-r)<0.003,'inconsistent arc')
    start=math.atan2(a[1]-c[1],a[0]-c[0])
    end=math.atan2(b[1]-c[1],b[0]-c[0]); sign=1 if mode==3 else -1
    ang=((sign*(end-start))%(2*math.pi)) if a!=b else 2*math.pi
    step=min(math.radians(3),2*math.acos(max(-1,min(1,1-.0004/r))))
    n=max(2,math.ceil(ang/max(step,.00001)))
    return [a]+[(c[0]+r*math.cos(start+sign*ang*i/n),c[1]+r*math.sin(start+sign*ang*i/n)) for i in range(1,n)]+[b]

# Exact EasyEDA macro body: reject a different program even if its name is RoundRect.
ROUND='1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*'

def macro(body):
    out=Polygon()
    for stmt in body.rstrip('*').split('*'):
        v=stmt.split(',');need(len(v)>=4 and v[0]=='4' and v[1] in ('0','1'),'unsupported macro primitive: '+stmt[:40])
        count=int(v[2]);xy=list(map(float,v[3:-1]))
        need(count>=3 and len(xy)==2*(count+1) and xy[:2]==xy[-2:],'invalid macro outline')
        p=Polygon(zip(xy[::2],xy[1::2])); need(p.is_valid and not p.is_empty,'invalid macro polygon')
        p=rotate(p,float(v[-1]),origin=(0,0));out=out.union(p) if v[1]=='1' else out.difference(p)
    need(not out.is_empty,'empty macro');return out

def parse(data):
    text=data.decode('ascii'); fs=re.findall(r'%FSLAX(\d)(\d)Y(\d)(\d)\*%',text)
    need(len(fs)==1 and fs[0][:2]==fs[0][2:] and text.count('%MOMM*%')==1,'require one absolute leading-zero metric format')
    unit=10**-int(fs[0][1]); mac={};aps={};objects=[];pos=(0.,0.);active=None;op=2;mode=1;rg=None;dark=True;endmark=False
    multi=False;format_seen=False;units_seen=False
    for token in re.split('(%[^%]*%)',text):
        if token.startswith('%'):
            need(not endmark,'data after M02')
            s=''.join(token[1:-1].split())
            if re.fullmatch(r'FSLAX\d\dY\d\d\*',s):format_seen=True;continue
            if s=='MOMM*':units_seen=True;continue
            if s in ('LPD*','LPC*'):
                need(rg is None,'polarity in region');dark=s=='LPD*';continue
            if s.startswith('AM'):
                name,_,body=s[2:].partition('*');need(name not in mac and name and body,'invalid macro definition');mac[name]=ROUND if body==ROUND else macro(body);continue
            m=re.fullmatch(r'ADD(\d+)([A-Za-z_.$][\w.$]*)(?:,([^*]+))?\*',s)
            need(m,'unsupported extended Gerber command: '+s[:54]);d=int(m[1]);name=m[2]; vals=list(map(float,m[3].split('X'))) if m[3] else []
            need(d>=10 and d not in aps,'duplicate/invalid aperture D'+str(d))
            if name in ('C','R','O'):
                need(len(vals)==(1 if name=='C' else 2) and min(vals)>0,'unsupported holed/invalid aperture')
                if name=='C':g=Point(0,0).buffer(vals[0]/2,quad_segs=32)
                else:
                    w,h=vals
                    if name=='R':g=box(-w/2,-h/2,w/2,h/2)
                    elif w==h:g=Point(0,0).buffer(w/2,quad_segs=32)
                    else:
                        x=max(0,w-h)/2;y=max(0,h-w)/2
                        g=LineString([(-x,-y),(x,y)]).buffer(min(w,h)/2,quad_segs=32)
            else:
                need(name in mac,'undefined macro '+name)
                if isinstance(mac[name],str):
                    need(len(vals)==5 and vals[0]>0,'invalid RoundRect parameters')
                    dia,x,y,u,v=vals;g=MultiPoint([(x,y),(u,v),(-x,-y),(-u,-v)]).convex_hull.buffer(dia/2,quad_segs=32)
                else:
                    need(not vals,'unsupported macro arguments');g=mac[name]
            aps[d]=(name,g,vals);continue
        for part in token.split('*'):
            s=''.join(part.split())
            if not s:continue
            need(not endmark,'command after M02')
            if s.startswith('G04'):continue
            if s=='M02':need(rg is None,'unclosed region');endmark=True;continue
            if s=='G75':multi=True;continue
            if s=='G90':continue
            need(format_seen and units_seen,'geometry before format/units')
            if s=='G36':need(rg is None,'nested region');rg=[];continue
            if s=='G37':
                need(rg is not None and len(rg)>0,'empty/unopened region');g=Polygon()
                for contour in rg:
                    need(len(contour)>=3 and contour[0]==contour[-1],'unclosed/short contour')
                    p=Polygon(contour)
                    if not p.is_valid:
                        from shapely import make_valid
                        p=make_valid(p)
                        # Region path may retrace boundary. Retain only area, never linear artifacts.
                        geoms=list(p.geoms) if hasattr(p,'geoms') else [p]
                        p=union_all([q for q in geoms if q.geom_type in ('Polygon','MultiPolygon')])
                    need(not p.is_empty,'degenerate contour');g=g.symmetric_difference(p)
                objects.append((dark,g));rg=None;continue
            m=re.fullmatch(r'(?:G54)?D(\d+)',s)
            if m and int(m[1])>=10:
                active=int(m[1]);need(active in aps,'undefined aperture D'+m[1]);continue
            m=re.match(r'G0([123])',s)
            if m:mode=int(m[1]);s=s[m.end():]
            if not s:continue
            m=re.fullmatch(r'((?:[XYIJ][+-]?\d+)*)(?:D0([123]))?',s)
            need(m,'unsupported Gerber command: '+s[:54])
            if m[2]:op=int(m[2])
            words=re.findall(r'([XYIJ])([+-]?\d+)',m[1])
            d={a:int(b)*unit for a,b in words};need(len(words)==len(d),'duplicate coordinate')
            if not d:
                need(m[2] and op!=3,'positionless flash unsupported');continue
            p=(d.get('X',pos[0]),d.get('Y',pos[1]))
            need(not ({'I','J'}&d.keys()) or (op==1 and mode in (2,3)),'unexpected I/J')
            if op==2:
                if rg is not None:
                    if rg and len(rg[-1])==1:rg.pop()
                    rg.append([p])
            elif op==3:
                need(active in aps and rg is None,'invalid flash');objects.append((dark,translate(aps[active][1],*p)))
            else:
                if mode!=1:need(multi,'single quadrant circular mode unsupported')
                pts=[pos,p] if mode==1 else arc(pos,p,(d.get('I',0),d.get('J',0)),mode)
                if rg is not None:
                    if not rg:rg.append([pos])
                    need(rg[-1][-1]==pos,'discontinuous contour');rg[-1].extend(pts[1:])
                else:
                    need(active in aps,'draw without aperture');name,g,v=aps[active]
                    if name=='C':g=Point(*pos).buffer(v[0]/2,quad_segs=32) if pos==p and mode==1 else LineString(pts).buffer(v[0]/2,quad_segs=32)
                    else:
                        need(mode==1 and g.equals(g.convex_hull),'non-convex or arc aperture sweep unsupported')
                        g=translate(g,*pos).union(translate(g,*p)).convex_hull
                    objects.append((dark,g))
            pos=p
    need(endmark and rg is None,'incomplete Gerber: missing M02/region closure')
    return objects

class Copper:
    def __init__(self,data):
        o=parse(data);need(any(d and not g.is_empty and g.area>0 for d,g in o),'copper layer has no drawn positive geometry; needs explicit separate empty-layer review'); self.groups=[]
        for polarity,rows in groupby(o,key=lambda x:x[0]):
            shapes=[r[1] for r in rows]
            self.groups.append((polarity,shapes,STRtree(shapes)))
    def clip(self,shape):
        result=Polygon()
        for dark,shapes,tree in self.groups:
            idx=tree.query(shape,predicate='intersects')
            if len(idx):
                piece=union_all([shapes[i].intersection(shape) for i in idx])
                result=result.union(piece) if dark else result.difference(piece)
        return result
