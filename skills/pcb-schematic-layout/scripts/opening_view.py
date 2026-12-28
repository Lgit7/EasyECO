from pathlib import Path
import sys,json
def check(path):
 active=False;layers={};current=None;count=0
 for line in path.read_text('utf-8-sig').splitlines():
  if '||' not in line:continue
  head,data=line.split('||',1)
  header=json.loads(head);k=header['type']
  if k=='DOCHEAD':
   active=json.loads(data.rstrip('|'))['docType']=='PCB'
   count+=int(active)
  if active and k in ('ACTIVE_LAYER','LAYER') and len(data)>2:
   v=json.loads(data.rstrip('|'));i=v.get('layerId')
   if k=='LAYER' and i is None:
    try:key=json.loads(header.get('id',''))
    except (ValueError,TypeError):key=None
    if isinstance(key,list) and len(key)==2 and key[0]=='LAYER':i=key[1]
   if type(i)!=int:raise ValueError('unresolved PCB layer identity')
   if k=='ACTIVE_LAYER':current=i
   else:layers[i]=v.get('show')
 if count!=1:raise ValueError('Expected one PCB document')
 return dict(file=str(path),active=current,top=layers.get(1),legend=layers.get(3),outline=layers.get(11),multilayer=layers.get(12),
  review=current!=1 or any(layers.get(i)!=True for i in [1,3,11,12]))
if __name__=='__main__':
 for f in sys.argv[1:]:print(json.dumps(check(Path(f)),ensure_ascii=False))
