"""Release gate for a teardrop/power-fill-only revision, not whole-board acceptance.
Read-only; schema and example builder in regression script. Requires separately generated
native pad coordinate and contact inventory, independent envelope and CAM graph evidence.
SHA256 binds bytes (not proof of authorship). Other kinds of edits need separate review.
"""
import sys,json,math,zipfile
from pathlib import Path
from collections import Counter,defaultdict
from shapely import STRtree,union_all
from shapely.geometry import Polygon,LineString,Point
from composition import loop
from teardrop_cam import Copper,need
from teardrop_review import sha,rows,members
from teardrop_contacts import compare_contacts,footprints

def obj(p): return json.loads(Path(p).read_text('utf-8-sig'))
def changed(a,b):
    return {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
def byid(rows_,kind):
    out={}
    for v in rows_:
        i=v[kind];need(i not in out,'duplicate '+kind+' '+str(i));out[i]=v
    return out

def inputs(m,where):
    p={}
    for k,x in m['files'].items():
        f=Path(x['path']);f=f if f.is_absolute() else where/f
        need(sha(f)==x['sha256'],'stale evidence/hash mismatch: '+k);p[k]=f
    return p

def decimalsafe(x):
    return isinstance(x,(int,float)) and math.isfinite(x)

def calibration(targets,api):
    pads={(r['ref'],str(p['pin'])):p for r in api for p in r['pads']}; us=[x for x in targets if x['kind']=='PAD']
    total=sum(len(r['pads']) for r in api)
    need(total==len(pads)==len(us) and {(x['ref'],str(x['pin'])) for x in us}==set(pads),'pad map identity/count mismatch')
    maxerr=0.
    for x in us:
        p=pads[x['ref'],str(x['pin'])]
        need((p['net'] or '')==(x['net'] or ''),'pad net mismatch '+x['id'])
        d=math.dist(x['xy_mm'],[p['x']*.0254,p['y']*.0254]);need(math.isfinite(d) and d<=.002,'pad frame/mirror mismatch '+x['ref']+'.'+str(x['pin']))
        maxerr=max(d,maxerr)
    return maxerr

def allwidth(rows_,layers):
    # Check actual same-net touching unequal-width lines AND arcs. Supported geometry
    # delegated to the skill's existing board_preflight.track (mm). 1 um width bucket.
    from board_preflight import track
    ss=[(i,b,track(b,k)) for k in ('LINE','ARC') for i,b in rows_[k].items() if b.get('netName') and b['layerId'] in layers and math.hypot(b['startX']-b['endX'],b['startY']-b['endY'])>1e-8]
    tree=STRtree([o[2] for o in ss]);found=set()
    for i,a,p in ss:
        for j in tree.query(p,predicate='intersects'):
            k,b,_=ss[j]
            if a['netName']==b['netName'] and a['layerId']==b['layerId'] and (b['width']-a['width'])*.0254>=.001:found.add((i,k))
    return found

def decisions(ledger,targets,base,final,api,layers):
    by=byid(targets,'id');need(set(x['kind'] for x in targets)<={'PAD','VIA'},'unknown target type')
    maxerr=calibration(targets,api); vv={x['id'] for x in targets if x['kind']=='VIA'}
    need(vv==set(base['VIA']),'via inventory vs native mismatch')
    for i in vv:
        p=base['VIA'][i];x=by[i];need(math.dist(x['xy_mm'],[p['centerX']*.0254,p['centerY']*.0254])<.002 and x['net']==p['netName'],'via position/net mismatch')
    for board in (base,final):
        nn={a[1]+a[3] for k in board['PAD_NET'] for a in [json.loads(k)]}
        need(nn=={x['id'] for x in targets if x['kind']=='PAD'},'native pad IDs vs inventory')
    classes={k:Counter() for k in ('via','PTH','SMD','width')};hits=Counter();want={};pairs=set();retained=set()
    old=base['TEARDROP'];new=final['TEARDROP']
    for i,b in old.items():need(i in new and new[i]==b,'changed/deleted existing tear outside additive gate: '+i)
    for b in ledger:
        k=b['kind'].removesuffix('-edge');need(k in classes,'unknown contact class');reason=b['decision'];need(isinstance(reason,str) and reason.strip() and reason.lower() not in ('todo','skip','n/a','waived','--','tbd','unknown'),'missing exclusion reason')
        i,j=b['line'],b['target'];tr=base['LINE'].get(i,base['ARC'].get(i));need(tr and tr['netName']==b['net'] and tr['layerId']==b['layer'],'invalid contact track')
        if k=='width':pairs.add((i,j))
        else:
            need(j in by and by[j]['net']==b['net'] and (by[j]['kind']=='VIA')==(k=='via'),'invalid target/net')
            hits[j]+=1
            if k in ('SMD','PTH'):need((b['ref'],str(b['pin']))==(by[j]['ref'],str(by[j]['pin'])),'pad identity mismatch')
        if reason=='add':
            tid=b['teardrop_id'];need(tid not in want and tid in new and tid not in old,'eligible '+k+' contact has no unique new native teardrop: '+i)
            t=new[tid];need(set(t['refs'])=={i,j} and t['netName']==b['net'] and t['layerId']==b['layer'],'eligible contact refs disagree')
            want[tid]=b;classes[k]['added']+=1
        elif 'existing referenced' in reason:
            q=[tid for tid,t in old.items() if set(t['refs'])=={i,j} and t['layerId']==b['layer'] and t['netName']==b['net']]
            need(len(q)==1,'retained native reference unresolved');retained.add(q[0]);classes[k]['present']+=1
        else:classes[k]['excluded_with_reason']+=1
    need(set(new)-set(old)==set(want),'unaccounted new native teardrop')
    need(retained==set(old),'existing native teardrop not assigned a contact')
    for i,x in by.items():need(x['connections']==hits[i] and x.get('individual_review'),'contact inventory incomplete: '+i)
    need(allwidth(base,layers)==pairs,'width-transition inventory incomplete')
    return want,classes,maxerr

def envelope(a,b,report):
    req=changed(a['FILL'],b['FILL'])
    if req:
        recorded=report.get('changeEnvelopeCorrection',{}).get('exactNewFILL')
        # If all changes are additions use the historical field, else require
        # an explicit reviewed old/new union including modified and removed fills.
        declared=report.get('reviewedChangedFILL',recorded if req==set(b['FILL'])-set(a['FILL']) else None)
        need(declared is not None and set(declared)==req,'missing FILL IDs in change envelope')
    return req

def to_poly(rows_):
    need(isinstance(rows_,list) and bool(rows_),'invalid native fill path');rings=[loop(q,.0254) for q in rows_]
    need(all(x is not None and x.is_valid and not x.is_empty for x in rings),'unknown FILL geometry')
    return rings[0].difference(union_all(rings[1:]))

def measure(a,b,oldcam,newcam,want):
    affected=changed(a['FILL'],b['FILL']); fill=defaultdict(list)
    for k in affected:
        # Baseline copper is subtracted separately; candidate same-net fill cannot
        # be credited to the teardrop itself. Removed fill has no added geometry.
        if k in b['FILL']:
            v=b['FILL'][k];fill[v['layerId'],v['netName']].append(to_poly(v['path']))
    layerchecks={};sumarea=0.;minimum=None;counts=Counter()
    with zipfile.ZipFile(oldcam) as za,zipfile.ZipFile(newcam) as zb:
        aa,bb=members(za,a),members(zb,b);need(aa.keys()==bb.keys(),'changed layer stack')
        for l,f in bb.items():
            before,after=Copper(za.read(aa[l])),Copper(zb.read(f));layerchecks[l]=0
            for i,v in b['TEARDROP'].items():
                if v['layerId']!=l:continue
                p=loop(v['path'],.0254);need(p is not None and p.is_valid and p.area>0,'invalid native tear '+i)
                cc=after.clip(p);need(p.difference(cc).area/p.area<.01,'CAM tear not covered '+i)
                layerchecks[l]+=1
                if i not in want:continue
                area=p.difference(before.clip(p)).difference(union_all(fill[l,v['netName']]))
                actual=cc.intersection(area).area
                need(area.area>.0001 and actual/area.area>.995 and p.difference(cc).area<.00008,'new teardrop without independently visible shoulder: '+i)
                sumarea+=actual;minimum=actual if minimum is None else min(minimum,actual);counts[want[i]['kind']]+=1
    return {'cam_layer_checked':layerchecks,'confirmed_added_by_class':dict(counts),'sum_visible_mm2':sumarea,'min_visible_mm2':minimum}

def run(index):
    m=obj(index);p=inputs(m,Path(index).resolve().parent)
    for s in ('baseline','candidate'):
        man=obj(p[s+'_manifest'])
        need(man['sourcePCB_SHA256']==man['savedSHA256']==sha(p[s+'_pcb']) and man['GerberSHA256']==sha(p[s+'_cam']),'different or not reopened revision: '+s)
        if s=='candidate':need(all(man[k]==0 for k in ('ERC','DRC','flylines')),'native ERC/DRC/unrouted not clear')
    a,b=rows(p['baseline_pcb']),rows(p['candidate_pcb'])
    for typ in ('LINE','ARC','VIA','COMPONENT','PAD_NET','POUR'):
        need(not changed(a[typ],b[typ]),'outside teardrop/additive-FILL-only scope: '+typ)
    report=obj(p['independent_review'])
    need(report['PCB_SHA256']==sha(p['candidate_pcb']) and report['Gerber_SHA256']==sha(p['candidate_cam']), 'independent review is stale')
    env=envelope(a,b,report)
    need(report.get('issues')==[],'independent review issues')
    graph=report['copperGraph'];need(all(graph[k] in ([],{}) for k in ('physicalPadMiss','ambiguous','crossNetRoots','splitNets','noCopperPTH','unanchoredPhysicalCopperIslands')),'independent CAM connectivity')
    pads=obj(p['api_pad_map']); targets=obj(p['target_index'])
    with zipfile.ZipFile(p['candidate_cam']) as z:ly=set(members(z,b))
    ledger=obj(p['contact_ledger']);want,classes,err=decisions(ledger,targets,a,b,pads,ly)
    need(footprints(p['baseline_pcb'])==footprints(p['candidate_pcb']),'changed footprint pad geometry outside gate')
    geometrical=compare_contacts(p['candidate_pcb'],b,targets,pads,ledger,ly)
    proof=measure(a,b,p['baseline_cam'],p['candidate_cam'],want)
    return {'status':'PASS_TEARDROP_EVIDENCE_ONLY','candidate_pcb':sha(p['candidate_pcb']),'candidate_cam':sha(p['candidate_cam']),'changed_fill_ids':sorted(env),'classified':classes,'max_index_centroid_to_api_mm':err,**geometrical,**proof}

if __name__=='__main__':
    try:
        if len(sys.argv)!=2:raise ValueError('Usage: teardrop_release_gate.py MANIFEST.json')
        print(json.dumps(run(Path(sys.argv[1])),ensure_ascii=True));sys.exit(0)
    except Exception as e:
        print(json.dumps({'status':'BLOCKED','reason':str(e),'type':type(e).__name__},ensure_ascii=True));sys.exit(2)
