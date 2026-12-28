"""Read-only EasyEDA native SVG screen for pin/body, ground and label collisions."""
from pathlib import Path
import re,sys,json,hashlib,math
from xml.etree import ElementTree as ET
from shapely.geometry import LineString,Point,box
from cluster_review import parse
def screen(f,svg):
 c,a,*_=parse(f)
 names={i:a[i].get('Designator') or i for i in c}
 ground={i for i in c if a[i].get('Global Net Name')=='GND' or a[i].get('Name')=='GND'}
 def num(s):return [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?',s)]
 rect={};bars=[];symbols=[];dots=[];labels=[];skipped=[]
 for e in ET.parse(svg).iter():
  k=e.tag.split('}')[-1];v=e.attrib;owner=v.get('id','').split('-')[0]
  if k=='rect' and owner in c:
   x,y,w,h=[float(v[z]) for z in ['x','y','width','height']]
   rect.setdefault(owner,[]).append(box(x,y,x+w,y+h))
  if k=='polyline' and owner in ground:
   t=num(v['points']);symbols.append((owner,LineString(list(zip(t[::2],t[1::2])))))
  if v.get('c_partid')=='part_pin' and owner in c:
   for p in e:
    if p.get('class')!='pin-bar':continue
    d=p.get('d','');t=num(d)
    if len(t)!=3 or not re.search('[hv]',d):skipped.append(v['id']);continue
    x,y,l=t;bars.append((owner,v['id'],LineString([(x,y),(x+l,y) if 'h' in d else (x,y+l)])))
  if k=='circle' and float(v.get('r',0))>=2.4 and 'CC0000' in v.get('style','').upper():
   dots.append(Point(float(v['cx']),float(v['cy'])))
  if k=='text' and v.get('text-anchor')=='start':
   t=''.join(e.itertext()).strip()
   if not re.fullmatch('[A-Za-z0-9_+.-]+',t):continue
   m=re.search('font-size:([0-9.]+)',v.get('style',''))
   if not m or 'x' not in v:continue
   x,y=float(v['x']),float(v['y']);fs=float(m[1])
   w=sum(.65 if z.isupper() else .56 for z in t)*fs
   labels.append((t,box(x,y-fs,x+w,y)))
 gaps=[];hits=[];crowded=[]
 for i,key,line in bars:
  if i not in rect:continue
  d=min(line.distance(r) for r in rect[i])
  if d>0.1:gaps.append([names[i],key,round(d,2)])
 for i,line in symbols:
  for j,rs in rect.items():
   if i!=j and any(line.distance(r)<1 for r in rs):hits.append([i,names[j]])
  for j,key,bar in bars:
   if i!=j and line.distance(bar)<1:hits.append([i,names[j]])
 for t,r in labels:
  for p in dots:
   if p.distance(r)<2.5:crowded.append([t,p.x,p.y])
 return dict(svg_sha256=hashlib.sha256(svg.read_bytes()).hexdigest(),sheet_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),rectangles=len(rect),ground_symbols=len(ground),ground_lines=len(symbols),pins=len(bars),dots=len(dots),pin_gaps=gaps,ground_hits=hits,label_dot=crowded,skipped=skipped)
if __name__=='__main__':print(json.dumps(screen(*map(Path,sys.argv[1:])),ensure_ascii=False))
