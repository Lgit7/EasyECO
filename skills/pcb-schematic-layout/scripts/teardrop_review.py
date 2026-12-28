"""Read-only native TEARDROP/physical copper coverage. Counts are not eligibility.
check(path,cam=None) retains native-only API. CLI: PCB [GERBER.zip]; exit 0/1/2:
local geometry checked, decision failure, unsupported/missing evidence respectively.
No-CAM API results are explicitly NATIVE_ONLY; not a manufacturing pass.
"""
import json,sys,hashlib,re,zipfile
from collections import Counter,defaultdict
from pathlib import Path
from composition import loop
from teardrop_cam import Copper,need

def sha(p):
    with Path(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(f.read()).hexdigest()

def rows(path):
    live=defaultdict(dict);which=set();on=False
    keep={'LINE','ARC','TEARDROP','VIA','PAD_NET','COMPONENT','ATTR','FILL','LAYER','POUR','POURED'}
    for line in Path(path).read_text('utf-8-sig').splitlines():
        if '||' not in line:continue
        head,body=line.split('||',1);h=json.loads(head);t=h['type'];body=body.rstrip('|')
        if t=='DOCHEAD':
            d=json.loads(body);on=d['docType']=='PCB'
            if on:which.add(d['uuid'])
        elif on and t in keep:
            b=json.loads(body) if body else None
            if b is None:live[t].pop(h['id'],None)
            else:live[t][h['id']]=b
    need(len(which)==1,'require one native PCB');return live

def members(z,live):
    wanted={json.loads(k)[1] for k,b in live['LAYER'].items() if b.get('use') is True and b.get('layerType') in {'TOP','BOTTOM','SIGNAL','PLANE','POWER'}}
    got={}
    for member in z.namelist():
        m=re.search(r'\.(GTL|GBL|G[1-9]\d*)$',member,re.I)
        if not m:continue
        ext=m[1].upper();idx={'GTL':1,'GBL':2}.get(ext)
        if idx is None:idx=14+int(ext[1:])
        need(idx not in got,'ambiguous copper layer '+ext);got[idx]=member
    need(wanted and set(got)==wanted,'native vs CAM copper stack differs: '+str((sorted(wanted), sorted(got))))
    return got

def check(path,cam=None):
    live=rows(path);layers=Counter();bad=[];polys=defaultdict(list);issues=bad
    for i,b in live['TEARDROP'].items():
        l,n=b['layerId'],b.get('netName');layers[l]+=1
        if not n or not any(r in live[t] and live[t][r].get('netName')==n and live[t][r].get('layerId')==l for r in b.get('refs',[]) for t in ('LINE','ARC')):
            bad.append([i,'track reference/net/layer mismatch'])
        g=loop(b['path'],.0254)
        if g is None or g.is_empty or not g.is_valid or g.area<=0:bad.append([i,'unsupported/invalid native path'])
        else:polys[l].append((i,g))
    r={'pcb_hash':sha(path),'total':sum(layers.values()),'layers':layers,'issues':issues,'cam_checked':0,'scope':'NATIVE_ONLY','examined_copper_layers':[]}
    if cam is not None:
        r['cam_hash']=sha(cam)
        with zipfile.ZipFile(cam) as z:
            mm=members(z,live);need(set(layers)<=set(mm),'teardrop on unknown layer')
            for l,f in mm.items():
                try:c=Copper(z.read(f))
                except Exception as e:raise ValueError(f'{f}: {e}') from e
                r['examined_copper_layers'].append(l)
                for i,g in polys[l]:
                    missing=g.difference(c.clip(g)).area/g.area
                    r['cam_checked']+=1
                    if missing>.01:bad.append([i,'uncovered fraction',round(missing,6)])
        r['scope']='COVERAGE_ONLY_NOT_RELEASE'
    return r

if __name__=='__main__':
    try:
        if len(sys.argv) not in (2,3):raise ValueError('Usage: teardrop_review.py PCB [GERBER.zip]')
        r=check(*map(Path,sys.argv[1:]));print(json.dumps(r,ensure_ascii=True));sys.exit(1 if r['issues'] else 0)
    except Exception as e:
        print(json.dumps({'status':'BLOCKED','reason':str(e),'type':type(e).__name__},ensure_ascii=True));sys.exit(2)
