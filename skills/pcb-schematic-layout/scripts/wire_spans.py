"""Profile physical wire groups and all track layers, without merging unrelated net labels."""
import sys,json,math,hashlib
from pathlib import Path
from collections import defaultdict
from cluster_review import items,parse
def report(f):
 kind,=[h['docType'] for h,d in items(f) if h['docType'] in ['PCB','SCH_PAGE']]
 c,a,ft,p,lines,v,sy=parse(f)
 sch=kind=='SCH_PAGE'
 groups=defaultdict(list)
 for b in lines:
  if sch:
   if not b.get('lineGroup'):continue
   group=b['lineGroup']
  else:
   if b.get('layerId') not in [1,2,*range(15,47)] or not b.get('netName'):continue
   group=b['netName']
  groups[group].append(b)
 rows=[]
 for g,ls in groups.items():
  layer=defaultdict(float);segs=[]
  for b in ls:
   x,y,u,w=[b[t] for t in ('startX','startY','endX','endY')]
   length=math.hypot(x-u,y-w)*(1 if sch else .0254)
   layer[b.get('layerId','sheet')]+=length
   segs.append([length,x,y,u,w])
  peak=max(segs)
  rows.append(dict(name=a[g].get('NET') if sch else g,id=g,length=round(sum(layer.values()),4),
   longest=round(peak[0],4),native_xy=peak[1:],layers={k:round(t,4) for k,t in layer.items()}))
 return dict(sha256=hashlib.sha256(f.read_bytes()).hexdigest(),kind=kind,unit='sheet' if sch else 'mm',
  total=round(sum(r['length'] for r in rows),3),by_longest=sorted(rows,key=lambda r:-r['longest']))
if __name__=='__main__':
 for f in sys.argv[1:]:print(json.dumps(report(Path(f)),ensure_ascii=False))
