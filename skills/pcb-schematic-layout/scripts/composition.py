from cluster_review import audit as base,parse,items,Path
import argparse
from shapely.geometry import Polygon,Point

import math,json
from collections import defaultdict,Counter
def loop(a,scale):
 if not a or isinstance(a[0],str):return None
 pos=[(a[0]*scale,a[1]*scale)];i=2
 while i<len(a):
  if a[i]=='L':i+=1;continue
  if a[i]=='ARC':
   theta=math.radians(a[i+1]);x,y=a[i+2]*scale,a[i+3]*scale;i+=4
   if abs(math.sin(theta/2))>1e-6:
    u,v=pos[-1];b=.5/math.tan(theta/2);cx=(u+x)/2-(y-v)*b;cy=(v+y)/2+(x-u)*b
    cnt=math.ceil(abs(theta)*12)
    for j in range(1,cnt):
     z=theta*j/cnt;pos.append((cx+(u-cx)*math.cos(z)-(v-cy)*math.sin(z),cy+(u-cx)*math.sin(z)+(v-cy)*math.cos(z)))
  elif isinstance(a[i],str):return None
  else:x,y=a[i]*scale,a[i+1]*scale;i+=2
  pos.append((x,y))
 if len(pos)<3:return None
 return Polygon(pos)
def audit(f,ref=None,layer=2,signal=1):
 r=base(f)
 c,a,ft,p,lines,vias,sy=parse(f)
 if r['kind']=='SCH_PAGE':
  rows=defaultdict(list)
  for i,b in c.items():
   if not a[i].get('Unique ID') or not a[i].get('Designator'):continue
   for axis,along in [('x','y'),('y','x')]:
    rows[axis,b[axis],a[i].get('Symbol'),b['rotation'],b['isMirror']].append((b[along],a[i]['Designator']))
  groups=[]
  for (axis,pos,*_),ls in rows.items():
   if len(ls)<3:continue
   ls.sort()
   gaps=[round(y[0]-x[0],3) for x,y in zip(ls,ls[1:])]
   groups.append(dict(axis=axis,at=pos,refs=[x[1] for x in ls],pitch=gaps))
  return dict(r,rows=groups)
 db=next(d for h,d in items(f) if h['docType']=='PCB')
 pours={i:b for (t,i),b in db.items() if t=='POUR'}
 fills={}
 active=False
 for l in f.read_text('utf8').splitlines():
  if '||' not in l:continue
  h,b=l.split('||',1);h=json.loads(h)
  if h['type']=='DOCHEAD':active=json.loads(b.rstrip('|'))['docType']=='PCB'
  if active and h['type']=='POURED':
   i=json.loads(h['id'])[1]
   if len(b)<3:fills.pop(i,None)
   else:fills[i]=json.loads(b.rstrip('|')).get('pourFill') or []
 r['pours']=[[i,b['layerId'],b.get('netName'),len(fills.get(i,[]))] for i,b in pours.items()]
 r['vias']=Counter(v.get('netName') or '' for v in vias)
 for pair in r['pairs']:
  net=pair['net']
  pair['vias']=r['vias'][net]
  graph=defaultdict(list)
  for b in lines:
   if b.get('netName')==net and b['layerId'] in (1,2):
    x,y=[(b['layerId'],b[t+'X'],b[t+'Y']) for t in ('start','end')]
    graph[x].append(y);graph[y].append(x)
  seen=set();stack=list(graph)[:1]
  while stack:
   x=stack.pop()
   if x not in seen:seen.add(x);stack.extend(graph[x])
  ends=[x for x in graph if len(graph[x])==1]
  pair['single_chain']=len(ends)==2 and len(seen)==len(graph) and all(len(g)<=2 for g in graph.values()) and not pair['vias'] and not any(k=='ARC' and b.get('netName')==net for (k,i),b in db.items())
 if not ref:return r
 from shapely.geometry import LineString
 from shapely.ops import unary_union
 shapes=[];skip=[]
 for i,b in pours.items():
  if (b.get('netName'),b['layerId'])!=(ref,layer):continue
  if not fills.get(i):skip.append(i)
  for g in fills.get(i,[]):
   try:
    if not g.get('fill') or g.get('strokeWidth'):raise ValueError()
    poly=Polygon()
    for path in g['path']:
     ring=loop(path,10)
     if ring is None or not ring.is_valid:raise ValueError()
     poly=poly.symmetric_difference(ring)
    if poly.is_empty:raise ValueError()
    shapes.append(poly)
   except (ValueError,IndexError,TypeError,KeyError):skip.append(i)
 plane=unary_union(shapes)
 gaps=[];total=0
 if shapes:
  for (k,i),b in db.items():
   if k!='LINE' or b['layerId']!=signal or not b.get('netName') or b['netName']==ref:continue
   seg=LineString([(b[t+'X'],b[t+'Y']) for t in ('start','end')])
   total+=seg.length*.0254
   diff=seg.difference(plane)
   if diff.length>.001:gaps.append([round(diff.length*.0254,4),b['netName'],i,[round(t*.0254,3) for t in diff.bounds]])
 def pt(v):return v['centerX'],v['centerY']
 rv=[v for v in vias if v.get('netName')==ref]
 near=[[v['netName'],[round(t*.0254,3) for t in pt(v)],round(min(math.dist(pt(v),pt(w)) for w in rv)*.0254,3) if rv else None] for v in vias if v.get('netName') and v['netName']!=ref]
 r['projection']=dict(status='NO_DATA' if not total else ('PARTIAL' if skip else 'SCREEN_ONLY'),ref=ref,layer=layer,signal=signal,skipped=skip,polygons=len(shapes),tested_mm=round(total,3),uncovered=sorted(gaps,reverse=True),via_distance=near)
 return r
if __name__=='__main__':
 ap=argparse.ArgumentParser()
 ap.add_argument('file',type=Path);ap.add_argument('--ref');ap.add_argument('--layer',type=int,default=2);ap.add_argument('--signal',type=int,default=1)
 args=ap.parse_args()
 if args.signal==args.layer:ap.error('choose distinct layers')
 print(json.dumps(audit(args.file,args.ref,args.layer,args.signal),ensure_ascii=False))
