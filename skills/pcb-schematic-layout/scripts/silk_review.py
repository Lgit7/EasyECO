"""Screen centered top designators against footprint silkscreen and count all routed branches."""
from pathlib import Path
import sys,json,math,hashlib
from collections import defaultdict
from shapely.geometry import LineString,box
from shapely import affinity
from cluster_review import parse
def inspect(path):
 c,a,ft,p,ls,vs,sy=parse(path)
 trace=defaultdict(float);omit=[];labels=[];polys=defaultdict(dict)
 for line in path.read_text('utf-8-sig').splitlines():
  if '||' not in line:continue
  h,s=line.split('||',1);h=json.loads(h);k=h['type'];i=h.get('id')
  if k=='DOCHEAD':
   b=json.loads(s.rstrip('|'));d=b['docType'];id0=b['uuid'];continue
  if d=='FOOTPRINT' and k=='POLY':
   if len(s)<3:polys[id0].pop(i,None)
   else:polys[id0][i]=json.loads(s.rstrip('|'))
  if d!='PCB' or len(s)<3:continue
  if k=='ARC':omit.append(i)
  if k=='ATTR':
   b=json.loads(s.rstrip('|'))
   if b.get('key')!='Designator' or not b.get('valueVisible'):continue
   if b.get('origin')!='CENTER_MIDDLE' or b.get('angle') or b.get('layerId')!=3:
    omit.append(i);continue
   x,y=b['x'],b['y'];r=b['fontSize']/2;w=r*.8*len(b['value'])
   labels.append((b['value'],box(x-w,y-r,x+w,y+r)))
 for b in ls:
  if b.get('netName') and b['layerId'] in (1,2):
   trace[b['netName']]+=.0254*math.hypot(b['startX']-b['endX'],b['startY']-b['endY'])
 outlines=[]
 for i,b in c.items():
  if b['layerId']!=1:omit.append(i);continue
  for g in polys[a[i].get('Footprint')].values():
   if g['layerId']!=3:continue
   t=[v for v in g['path'] if v!='L']
   if len(t)==6 and t[2]=='ARC' and 0<abs(t[3])<360:
    x,y,_,theta,u,v=t
    theta=math.radians(theta);h=.5/math.tan(theta/2)
    cx=(x+u)/2-(v-y)*h;cy=(y+v)/2+(u-x)*h
    t=[]
    for step in range(49):
     q=theta*step/48
     t.extend([cx+(x-cx)*math.cos(q)-(y-cy)*math.sin(q),cy+(x-cx)*math.sin(q)+(y-cy)*math.cos(q)])
   if len(t)<4 or len(t)%2 or any(isinstance(v,str) for v in t):omit.append(i);continue
   s=LineString(list(zip(t[::2],t[1::2]))).buffer(g['width']/2)
   outlines.append((a[i].get('Designator') or i,affinity.translate(affinity.rotate(s,b['angle'],origin=(0,0)),b['x'],b['y'])))
 from shapely.geometry import Point
 bodies=[];unknown=[]
 for i,b in c.items():
  if b['layerId']!=1:continue
  for pid,pad in ft.get(a[i].get('Footprint'),{}).items():
   q=pad.get('defaultPad') or {}
   if q.get('padType') not in ('RECT','ELLIPSE') or not q.get('width') or not q.get('height'):
    unknown.append([i,pid]);continue
   w,h=q['width']/2,q['height']/2
   obj=box(-w,-h,w,h) if q['padType']=='RECT' else affinity.scale(Point(0,0).buffer(1),w,h)
   obj=affinity.translate(affinity.rotate(obj,pad.get('padAngle') or 0),pad['centerX'],pad['centerY'])
   obj=affinity.translate(affinity.rotate(obj,b['angle'],origin=(0,0)),b['x'],b['y'])
   bodies.append((str(a[i].get('Designator') or i)+'.'+str(pad.get('num')),obj))
 from shapely.strtree import STRtree
 tree=STRtree([g for r,g in outlines])
 overlap=[];close=[]
 for pin,pad in bodies:
  for idx in tree.query(pad.buffer(.1/.0254)):
   tag,g=outlines[idx]
   gap=pad.distance(g)*.0254
   if gap<.1:close.append([pin,tag,round(gap,4)])
  for idx in tree.query(pad,predicate='intersects'):
   tag,g=outlines[idx]
   overlap.append([pin,tag,round(g.intersection(pad).area*.0254**2,6)])
 gaps=sorted([round(.0254*s.distance(g),3),r,n] for r,s in labels for n,g in outlines if s.distance(g)*.0254<.35)
 return dict(pad_outline_gap_under_0p1mm=close,pad_outline_hits=overlap,unsupported_pads=unknown,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),parts=len(c),labels=len(labels),outline_segments=len(outlines),omitted=omit,near_mm=gaps,top_bottom_line_mm={n:round(v,3) for n,v in trace.items()})
def actual_cam(path):
 from board_preflight import artwork
 from shapely.strtree import STRtree
 import zipfile
 with zipfile.ZipFile(path) as z:
  m,s=[list(artwork(z.read(name).decode())) for name in ('Gerber_TopSolderMaskLayer.GTS','Gerber_TopSilkscreenLayer.GTO')]
 if not m or not s:raise ValueError('missing top mask or legend features')
 tree=STRtree(s)
 hits=[]
 for pad in m:
  ids=tree.query(pad,predicate='intersects')
  if len(ids):
   hits.append(dict(opening_xy=[round(x,4) for x in pad.centroid.coords[0]],ink_bounds_mm=[[round(x,4) for x in s[i].bounds] for i in ids]))
 return dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),openings=len(m),overlaps=hits)
if __name__=='__main__':
 import argparse
 ap=argparse.ArgumentParser()
 ap.add_argument('boards',nargs='+',type=Path)
 ap.add_argument('--cam',type=Path)
 args=ap.parse_args()
 if args.cam and len(args.boards)!=1:ap.error('pair one board with one matching CAM archive')
 for name in args.boards:
  r=inspect(name)
  if args.cam:r['actual_top_cam']=actual_cam(args.cam)
  print(json.dumps(r,ensure_ascii=False))
