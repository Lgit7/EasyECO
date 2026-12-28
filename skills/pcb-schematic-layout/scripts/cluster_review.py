from pathlib import Path
import json,csv,collections,math,re,sys
from collections import defaultdict
def items(p):
 doc=None;out={}
 for line in p.read_text('utf8').splitlines():
  if '||' not in line:continue
  a,b=line.split('||',1);a=json.loads(a);t=a['type']
  if t=='DOCHEAD':
   if doc:yield doc,out
   doc=json.loads(b.rstrip('|'));out={};continue
  i=a.get('id')
  if t not in ('PIN','WIRE','ARC','PAD_NET','COMPONENT','ATTR','META','LINE','VIA','PAD','POUR','FILL','REGION','RECT','TEXT'):continue
  if len(b)<3:out.pop((t,i),None);continue
  out[t,i]=json.loads(b.rstrip('|'))
 if doc:yield doc,out
def parse(f):
 foot={};sy={};at=defaultdict(dict);co={};pads=defaultdict(list);lines=[];vias=[]
 for h,db in items(f):
  t=h['docType']
  if t=='FOOTPRINT':foot[h['uuid']]={i:a for (q,i),a in db.items() if q=='PAD'}
  if t=='SYMBOL':sy[h['uuid']]=db
  if t not in ('PCB','SCH_PAGE'):continue
  for (q,i),a in db.items():
   if q=='COMPONENT':co[i]=a;at[i].update(a.get('attrs') or {})
   if q=='ATTR':at[a['parentId']][a['key']]=a.get('value')
   if q=='PAD_NET':
    _,r,p,sid=json.loads(i)[:4]
    if a.get('padNet'):pads[r].append((p,sid,a['padNet']))
   if q=='LINE':lines.append(a)
   if q=='VIA':vias.append(a)
 return co,at,foot,pads,lines,vias,sy

def rot(x,y,r):
 a=math.radians(r);return x*math.cos(a)-y*math.sin(a),x*math.sin(a)+y*math.cos(a)
def sheet(f,j):
 c,a,_,_,l,_,sy=parse(f);res=[]
 for i,o in c.items():
  w=a[i]
  if not w.get('Unique ID'):continue
  db=sy.get(w.get('Symbol'),{});pins=defaultdict(dict)
  for (q,t),v in db.items():
   if q=='ATTR':pins[v.get('parentId')][v['key']]=v['value']
  pn={}
  for (q,t),v in db.items():
   if q!='PIN' or v.get('partId')!=o['partId']:continue
   d=pins[t];num=str(d.get('Pin Number'));x,y=rot(v['x'],v['y'],o['rotation'])
   x=o['x']+(-x if o['isMirror'] else x);y=o['y']+y
   groups={z['lineGroup'] for z in l if abs((x-z['startX'])*(y-z['endY'])-(y-z['startY'])*(x-z['endX']))<.001 and (x-z['startX'])*(x-z['endX'])+(y-z['startY'])*(y-z['endY'])<.001}
   pn[num]=(d.get('Pin Name',''),groups,{a[g]['NET'] for g in groups if a[g].get('NET')})
  res.append((j,i,w,o,pn))
 return res
import hashlib,statistics
def audit(f):
 docs=[h['docType'] for h,_ in items(f) if h['docType'] in ('SCH_PAGE','PCB')]
 if len(docs)!=1:raise ValueError('Need one native .esch2 or .epcb2')
 c,a,ft,p,l,v,sy=parse(f)
 refs={i:a[i].get('Designator') or i for i in c}
 result=dict(file=str(f),sha256=hashlib.sha256(f.read_bytes()).hexdigest(),kind=docs[0])
 if docs[0]=='SCH_PAGE':
  groups=defaultdict(set);nodes=set()
  for j,i,w,o,pins in sheet(f,1):
   if not w.get('Designator'):continue
   nodes.add(i)
   for _,gs,_ in pins.values():
    for g in gs:groups[g].add(i)
  shared=[ids for ids in groups.values() if len(ids)>1]
  linked=set().union(*shared)
  def labels(ids):return sorted(refs[i] for i in ids)
  return dict(result,total=len(nodes),linked=len(linked),single=labels(nodes-linked),
   passive_single=labels(i for i in nodes-linked if re.fullmatch('[RCLD][0-9]+',refs[i])),
   groups=[labels(g) for g in shared],excluded=labels(c.keys()-nodes))
 nets=defaultdict(list);length=defaultdict(float);points=[];skip=[]
 for i,b in c.items():
  if not p[i]:skip.append(refs[i])
  for num,sid,n in p[i]:
   pad=ft.get(a[i].get('Footprint'),{}).get(sid)
   xy=None
   if pad and b['layerId']==1:
    x,y=rot(pad['centerX'],pad['centerY'],b['angle'])
    xy=((x+b['x'])*.0254,(y+b['y'])*.0254)
    points.append(xy)
   else:skip.append([refs[i],num,n])
   nets[n].append((i,refs[i]+'.'+str(num),xy))
 for t in l:
  if t.get('netName') and t['layerId'] in (1,2):
   length[t['netName']]+=.0254*math.hypot(t['startX']-t['endX'],t['startY']-t['endY'])
 pairs=[]
 for n,ends in nets.items():
  if len(ends)!=2:continue
  (i,r,x),(j,s,y)=ends
  if i==j or not x or not y:continue
  d=math.dist(x,y)
  pairs.append(dict(net=n,pins=[r,s],span=round(d,3),line=round(length[n],3),extra=round(length[n]-d,3)))
 holes=[]
 if points:
  (x0,x1),(y0,y1)=[(min(t),max(t)) for t in zip(*points)]
  for i in range(1,20):
   for j in range(1,20):
    q=x0+i*(x1-x0)/20,y0+j*(y1-y0)/20
    holes.append((min(math.dist(q,t) for t in points),*q))
 peaks=[]
 for r,x,y in sorted(holes,reverse=True):
  if all(math.dist((x,y),z[1:])>z[0] for z in peaks):peaks.append([round(t,2) for t in (r,x,y)])
  if len(peaks)==3:break
 return dict(result,pairs=sorted(pairs,key=lambda t:-t['span']),void_rxy=peaks,skipped=skip,
  longest_lines=sorted(((round(d,3),n) for n,d in length.items()),reverse=True)[:15])
if __name__=='__main__':
 if len(sys.argv)<2:sys.exit('cluster_review.py PAGE.esch2 BOARD.epcb2 ...')
 for path in sys.argv[1:]:print(json.dumps(audit(Path(path)),ensure_ascii=False))
