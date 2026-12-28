"""Locally bound topology-based sample guidance (not electrical/manufacturing signoff).
Only read the user's installed Skill index and hash-bound archives. Never extract/run
archive content. The full profile is PRIVATE; use public_summary on external boundaries.
"""
from pathlib import Path
from collections import defaultdict, Counter
import hashlib, json, io, zipfile, math, os, re
MM=.0254
SCHEMA='local-topology-reference-v1'
def sha(b): return hashlib.sha256(b).hexdigest()
def read_json(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def role_ref(ref,prefix):return bool(re.fullmatch(prefix+r'\d+',ref,re.I))
def pins(parts):
    out=defaultdict(list)
    for ref,part in parts.items():
        for p,n in part.get('pins',{}).items():
            if n and n.upper() not in ('NC','N/C'):out[n].append((ref,str(p)))
    return dict(out)
def classify(parts,policy=None):
    """Infer role from terminal topology, not arbitrary names. Ambiguity stays explicit."""
    policy=policy or {}
    ns=pins(parts); ground=set(policy.get('ground_nets',[])) | {'GND','PGND','AGND','DGND'}
    if isinstance(policy.get('ground'),list):ground.update(policy['ground'])
    ground &= set(ns)
    pairs=[];roles=[]; clusters=[]
    def shunts(net):
        return [(r,p) for r,p in ns.get(net,[]) if role_ref(r,'C') and len(parts[r]['pins'])==2 and bool(set(parts[r]['pins'].values()) & ground)]
    def control(net):
        return [(r,p) for r,p in ns.get(net,[]) if role_ref(r,'(?:U|IC)') and len(parts[r]['pins'])>=4]
    def pair(role,net,a,b):
        row=dict(role=role,net=net,from_=list(a),to=list(b))
        if a!=b and row not in pairs:pairs.append(row)
    def add(role,net,anchor,reason):
        row=dict(role=role,net=net,anchor=list(anchor),reason=reason)
        if row not in roles:roles.append(row)
    for lr,lp in parts.items():
        if not role_ref(lr,'L'):continue
        pp=[(str(p),n) for p,n in lp.get('pins',{}).items() if n]
        if len(pp)!=2 or pp[0][1]==pp[1][1] or any(n in ground for _,n in pp):continue
        sides=[(p,n,control(n),shunts(n)) for p,n in pp]
        cand=[i for i,(_,_,u,c) in enumerate(sides) if u and not c and sides[1-i][3]]
        if len(cand)!=1:continue
        i=cand[0];sp,sn,controllers,_=sides[i];rp,rn,_,caps=sides[1-i]
        # Only unique controller: several unrelated ICs on a net are ambiguous.
        anchors={r for r,p in controllers}
        if len(anchors)!=1:continue
        u=next(iter(anchors)); add('switch_candidate',sn,(lr,sp),'inductor terminal and controller with no grounded bypass; opposite terminal shunted to return; verify actual IC pin function')
        add('inductor_rail',rn,(lr,rp),'other inductor terminal with grounded storage/filter capacitors; polarity and load must be verified')
        clusters.append(dict(inductor=lr,controller=u,switch_net=sn,rail_net=rn))
        for a in controllers:pair('switch_controller_inductor',sn,a,(lr,sp))
        for a in caps:pair('rail_inductor_capacitor',rn,(lr,rp),a)
        # A two-terminal rectifier between SW and return; functional pin identity still provisional.
        for r,p in ns[sn]:
            if r!=lr and len(parts[r]['pins'])==2 and (role_ref(r,'D') or role_ref(r,'U')) and set(parts[r]['pins'].values())&ground:
                for a in controllers:pair('switch_return_device',sn,a,(r,p))
        for pi,n in parts[u]['pins'].items():
            if not n or n in ground or n in (sn,rn):continue
            for cr,cp in shunts(n):
                if n==sn:continue
                add('controller_bypass_candidate',n,(u,str(pi)),'controller pin and capacitor sharing a return terminal; distinguish supply from compensation by pin function')
                pair('controller_bypass',n,(u,str(pi)),(cr,cp))
            for cr,cp in ns.get(n,[]):
                if role_ref(cr,'C') and len(parts[cr]['pins'])==2 and sn in parts[cr]['pins'].values():
                    pair('switch_bridge_capacitor',n,(u,str(pi)),(cr,cp))
    # Explicit critical-pair policy adds real endpoints only, no copied sample network labels.
    for p in policy.get('critical_pairs',[]):
        a=tuple(map(str,p.get('from',[])));b=tuple(map(str,p.get('to',[])));net=p.get('net')
        if len(a)!=2 or len(b)!=2 or a not in ns.get(net,[]) or b not in ns.get(net,[]):continue
        if not any(x['net']==net and {tuple(x['from_']),tuple(x['to'])}=={a,b} for x in pairs):
            pair('policy_critical_pair',net,a,b)
    for n in ground:add('return',n,('',''),'configured or conventional return; no implicit merging of separate grounds')
    return dict(roles=roles,role_pairs=pairs,clusters=clusters)
def pcb_rows(raw):
    out=[];doc=None
    for line in raw.decode('utf-8-sig').splitlines():
        if not line.strip():continue
        a=json.loads(line)
        if a[0]=='DOCTYPE':doc=a[1]
        if doc=='PCB':out.append(a)
    if not out:raise ValueError('no supported PCB document')
    return out
def point(a,x,y):
    angle=math.radians(a[6])
    if a[3]==2:y=-y
    return (a[4]+x*math.cos(angle)-y*math.sin(angle),a[5]+x*math.sin(angle)+y*math.cos(angle))
def parse_sample(z,doc):
    raw=z.read(doc);rows=pcb_rows(raw)
    ref={};foot={};cs={}
    for a in rows:
        if a[0]=='COMPONENT':cs[a[1]]=a
        if a[0]=='ATTR' and a[7]=='Designator' and a[3]:ref[a[3]]=str(a[8])
        if a[0]=='ATTR' and a[7]=='Footprint' and a[3]:foot[a[3]]=str(a[8])
    duplicates=Counter(ref.values())
    parts={r:dict(pins={},origin_mil=cs[i][4:6],angle=cs[i][6],layer=cs[i][3]) for i,r in ref.items() if i in cs and duplicates[r]==1}
    padrows=[];lib={}
    for a in rows:
        if a[0]!='PAD_NET' or not a[2] or a[1] not in ref:continue
        i=a[1];r=ref[i];pi=str(a[2]);n=a[3]
        if r not in parts:continue
        old=parts[r]['pins'].get(pi)
        if old and old!=n:raise ValueError('ambiguous sample terminal')
        parts[r]['pins'][pi]=n
        fp=foot.get(i)
        if fp not in lib:
            f='FOOTPRINT/'+str(fp)+'.efoo'
            lib[fp]={}
            if f in z.namelist():
                for line in z.read(f).decode('utf-8-sig').splitlines():
                    if line.strip():
                        p=json.loads(line)
                        if p[0]=='PAD':lib[fp][p[1]]=p
        p=lib[fp].get(a[4])
        if p and str(p[5])==pi and cs[i][3] in (1,2):
            padrows.append(dict(ref=r,pin=pi,net=n,xy=list(point(cs[i],p[6],p[7])),layer=p[4]))
    # Native region geometry, not asserted manufacturing copper. Unsupported paths retain count, no area claim.
    copper_layers={1,2,15,16}
    pours=[a for a in rows if a[0]=='POUR' and a[4] in copper_layers and a[3]]
    cache=Counter(a[2] for a in rows if a[0]=='POURED' and len(a)>2)
    fills=[a for a in rows if a[0]=='FILL' and a[4] in copper_layers and a[3]]
    regions=[dict(layer=a[3],flags=a[5],kind=('no_pour_only' if a[5]==[7] else 'explicit_flags_require_verification'),path=a[6]) for a in rows if a[0]=='REGION']
    def net_copper(n):
        q=[p for p in pours if p[3]==n];ff=[p for p in fills if p[3]==n]
        tr=[a for a in rows if a[0]=='LINE' and a[3]==n and a[4] in copper_layers]
        return dict(pour_count=len(q),cache_count=sum(cache[p[1]] for p in q),fill_count=len(ff),pour_geometry=[dict(id=p[1],layer=p[4],path=p[8]) for p in q],fill_geometry=[dict(id=p[1],layer=p[4],path=p[7]) for p in ff],line_count=len(tr),line_mm=round(sum(math.hypot(a[5]-a[7],a[6]-a[8])*MM for a in tr),3),vias=sum(1 for a in rows if a[0]=='VIA' and len(a)>3 and a[3]==n))
    top=classify(parts)
    obs=[]
    for r in top['roles']:
        obs.append(dict(role=r['role'],net=r['net'],anchor=r['anchor'],copper=net_copper(r['net'])))
    return dict(board_sha256=sha(raw),topology=top,measurements=pair_metrics(top['role_pairs'],padrows),copper=obs,regions=regions,pour_count=len(pours),cached_pour_count=sum(cache[p[1]] for p in pours),copper_fill_count=len(fills),footprint_pad_count=len(padrows))
def pair_metrics(pairs,pad_rows):
    p=defaultdict(list)
    for q in pad_rows:
        if not isinstance(q,dict):continue
        xy=q.get('xy')
        if isinstance(xy,(list,tuple)) and len(xy)==2 and all(isinstance(x,(int,float)) and math.isfinite(x) for x in xy):
            p[q.get('ref'),str(q.get('pin')),q.get('net')].append(xy)
    out=[]
    for q in pairs:
        a=p.get((*q['from_'],q['net']),[]);b=p.get((*q['to'],q['net']),[])
        # Repeated physical pads are not silently reduced to nearest: ambiguity remains explicit.
        dist=math.dist(a[0],b[0])*MM if len(a)==len(b)==1 else None
        out.append(dict(q,distance_mm=round(dist,3) if dist is not None else None))
    return out
def read_archive(root,row):
    p=(root/row['file']).resolve(strict=True)
    if not p.is_relative_to(root) or p.stat().st_size>80*1024**2:raise ValueError('outside/big sample')
    raw=p.read_bytes()
    if sha(raw)!=row['hash']:raise ValueError('source hash differs from installed index')
    member=row.get('member')
    if member and p.suffix.lower()=='.zip':
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entry=z.getinfo(member)
            if entry.file_size>80*1024**2:raise ValueError('member too large')
            raw=z.read(entry)
    return p,raw
def discover_root(skill_root,sample_root=None):
    if sample_root is not None:return Path(sample_root).resolve(strict=True)
    if os.environ.get('PCB_STUDY_DIR'):return Path(os.environ['PCB_STUDY_DIR']).resolve(strict=True)
    guide=Path(skill_root)/'references/design-cases/local-guide.md'
    text=guide.read_text(encoding='utf-8-sig')
    # Root comes from installed private guide, not bundled code nor a third-party archive.
    match=re.search(r'((?:[A-Za-z]:[/\\])[^\\n（，。]+?)(?=（可用 PCB_STUDY_DIR)',text)
    if not match:raise ValueError('local guide has no sample root')
    return Path(match.group(1).strip()).resolve(strict=True)
def build_profile(skill_root,parts,policy,authorization,sample_root=None):
    target=classify(parts,policy)
    result=dict(protocol=SCHEMA,status='local_reference_not_authorized',visual_reviewed=False,**target,samples=[],copper_roles=[],missing_evidence=[])
    if authorization.get('external_ai') is not False or authorization.get('operate_copies') is not True:
        return result
    if not target['clusters']:
        result['status']='no_verified_switching_topology_candidate'
        return result
    try:
        skill=Path(skill_root).resolve(strict=True);root=discover_root(skill,sample_root)
        d=skill/'references/design-cases';idx=read_json(d/'local.json');cases=read_json(d/'local-cases.json')
        result['private_index_binding']={str(d/n):sha((d/n).read_bytes()) for n in ('local.json','local-cases.json','local-guide.md')}
        # Report unindexed files, but never silently treat them as trusted designs.
        known={r['file'] for r in idx}
        inventory=[p.name for p in root.iterdir() if p.is_file() and p.suffix.casefold() in ('.zip','.epro','.epro2','.eprj2','.eprj3')]
        result['private_inventory']={'root':str(root),'indexed_count':len(known),'unindexed_files':sorted(set(inventory)-known)}

        tags=set()
        for row in cases:
            if row[0]=='charge':tags.update(row[3].split())
        if not tags:raise ValueError('charge case index missing')
        errors=[]
        for row in idx:
            docs=row.get('docs',[])
            if not any(x.get('tag') in tags for x in docs):continue
            try:
                p,raw=read_archive(root,row)
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    for doc in docs:
                        if doc.get('type')!='PCB' or doc.get('id') not in z.namelist():continue
                        b=parse_sample(z,doc['id'])
                        if not b['topology']['clusters']:continue
                        map_file=d/'local-maps'/(doc['tag']+'.png')
                        image_sha=sha(map_file.read_bytes()) if map_file.is_file() else None
                        b.update(source_file=str(p),source_sha256=row['hash'],source_member=row.get('member'),document=doc['id'],tag=doc['tag'],map_path=str(map_file) if image_sha else None,map_sha256=image_sha,visual_reviewed=False,scope='native source data and local structure map availability, not visual or CAM acceptance')
                        result['samples'].append(b)
            except (ValueError,OSError,KeyError,TypeError,zipfile.BadZipFile):
                errors.append('stale_missing_or_unsupported_sample')
        # Same document hash from repackaged references is not independent evidence.
        result['samples']=list({s['board_sha256']:s for s in result['samples']}.values())
        result['missing_evidence']=errors
        if result['private_inventory']['unindexed_files']:
            result['missing_evidence'].append('unindexed_local_sources_require_reindex_review')
    except (ValueError,OSError,KeyError,TypeError,zipfile.BadZipFile):
        result['status']='local_reference_unavailable';return result
    if not result['samples']:
        result['status']='no_topology_matched_sample'
        return result
    result['status']='local_topology_source_compared_visual_unreviewed'
    # Distances obtained from like terminal roles, not net-name medians. Store
    # every supporting comparison; best ranking only, no electrical limit.
    for q in result['role_pairs']:
        obs=[m['distance_mm'] for s in result['samples'] for m in s['measurements'] if m['role']==q['role'] and m['distance_mm'] is not None]
        if obs:
            q['reference_mm']=round(min(obs),3)
            q['reference_observations']=len(obs)
            q['reference_kind']='matching terminal topology; shortest observed, ranking only'
    for r in result['roles']:
        if r['role'] not in ('switch_candidate','inductor_rail','controller_bypass_candidate','return'):continue
        obs=[c for s in result['samples'] for c in s['copper'] if c['role']==r['role']]
        actual=[c for c in obs if c['copper']['pour_count'] or c['copper']['fill_count']]
        # Require actual native region, do not mistake mask fill or cached ID for a conductive path.
        if actual:
            result['copper_roles'].append(dict(net=r['net'],role=r['role'],observation_count=len(obs),local_region_observations=len(actual),strategy=('compact local switch region only at required terminals; minimize area, verify return and sensitive spacing' if r['role']=='switch_candidate' else 'local power/return copper sized by actual current, thermal stackup and connectivity'),reason='matching circuit terminal topology had explicit same-net native copper region; no copied polygon or numeric width',requires_target_engineering=True))
    return result
def verify_profile(profile):
    """Recheck only previously selected bound source files, after the design stage."""
    for path,digest in profile.get('private_index_binding',{}).items():
        if sha(Path(path).read_bytes())!=digest:raise ValueError('local Skill sample index changed')
    for s in profile.get('samples',[]):
        if sha(Path(s['source_file']).read_bytes())!=s['source_sha256']:raise ValueError('local sample source changed')
        if s.get('map_sha256') and sha(Path(s['map_path']).read_bytes())!=s['map_sha256']:raise ValueError('local sample map changed')
    return True
def public_summary(profile):
    return dict(status=profile['status'],visual_reviewed=False,matched_sample_count=len(profile.get('samples',[])),map_count=sum(bool(s.get('map_sha256')) for s in profile.get('samples',[])),role_pair_count=len(profile.get('role_pairs',[])),role_matched_count=sum('reference_mm' in p for p in profile.get('role_pairs',[])),copper_roles=[{k:v for k,v in r.items() if k not in ('source','hash')} for r in profile.get('copper_roles',[])],scope='functional role analogies only; native signoff separate')
def compare_candidate(profile,pad_rows):
    # Soft cost only; missing endpoints do not turn into zero-distance success.
    rows=pair_metrics(profile.get('role_pairs',[]),pad_rows)
    matched=[p for p in rows if p.get('reference_mm') is not None and p['distance_mm'] is not None]
    score=sum(max(0,p['distance_mm']-p['reference_mm']) for p in matched)
    missing=sum(p['distance_mm'] is None for p in rows)
    return dict(status=profile['status'],visual_reviewed=False,score=round(score,6),pairs=rows,matched_count=len(matched),missing_terminal_count=missing,scope='candidate pad distances only, no claim of routing/DRC/thermal/copper acceptance')
