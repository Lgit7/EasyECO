"""Evidence-limited fallback for coarse Gerber tessellation false positives.
No authority to release a board. Never used to excuse actual clearance, changed
non-GND manufacturing primitives, width/anchor loss, missing data or topology.
"""
import math,json,hashlib,re,zipfile
from collections import Counter
from pathlib import Path
from shapely import union_all
from shapely.geometry import Point,Polygon,box
from finish_gerber_bounds import compare,read_ops,shape,EPS
MM=.0254
def require(v,s):
    if not v:raise ValueError('bounded CAM proof: '+s)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rawsha(b):return hashlib.sha256(b).hexdigest()
def canonical(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def rootmap(g,anchors):
    polys=[g] if g.geom_type=='Polygon' else list(g.geoms) if g.geom_type=='MultiPolygon' else []
    require(polys and len(polys)<=256,'unknown or excessive copper graph')
    groups={};seen=set()
    for q in polys:
        ids=frozenset((name,net) for name,net,pt in anchors if q.contains(pt))
        require(ids and len({net for _,net in ids})==1 and ids not in groups,'new island, mixed or missing terminal')
        require(not (seen&ids),'ambiguous duplicate terminal');seen|=ids;groups[ids]=q
    require(seen=={(name,net) for name,net,pt in anchors},'missing physical terminal')
    return groups
def stable_holes(p,q):
    A=[Polygon(x) for x in p.interiors];B=[Polygon(x) for x in q.interiors]
    require(len(A)==len(B),'hole topology count changed')
    # An old hole can shrink or grow locally, but not close, merge or move
    # to a different location. Symmetric 1:1 overlap required.
    matches=[[j for j,b in enumerate(B) if a.intersects(b) and not a.touches(b)] for a in A]
    require(all(len(x)==1 for x in matches) and len({x[0] for x in matches})==len(B),'hole topology correspondence')
def hard_graph(core,anchors,required,edge,outline,*,exact_edge=None):
    roots=[rootmap(q,anchors) for q in core];base=roots[0]
    require(all(v.keys()==base.keys() for v in roots),'connected terminal partition changed')
    for k in base:
        for x in roots[1:]:stable_holes(base[k],x[k])
    for ix in (1,3):
        rv=list(roots[ix].items())
        for j,(k,g) in enumerate(rv):
            require(outline.contains(g) and (exact_edge is not None and exact_edge>=edge or not g.dwithin(outline.boundary,edge+1e-8)),'actual edge clearance')
            for k2,h in rv[:j]:
                if next(iter(k))[1]!=next(iter(k2))[1]:
                    require(not g.dwithin(h,required+1e-8),'actual foreign-net spacing')
    return roots
def policy_scope(aobj,policy,model):
    template=aobj.get(('RULE_TEMPLATE','RULE_TEMPLATE'),{})
    require(template.get('name')=='JLCPCB Capability(Two Layers Board)','unsupported rule template')
    rules=[[t,i,v] for (t,i),v in sorted(aobj.items()) if t in ('RULE','RULE_TEMPLATE')]
    # This code recognizes an audited exported rule preset/version, not a board
    # project hash. Unknown presets, overrides or directions require new QA.
    # Original rule tables in internal mil. Public EasyEDA Pro FAQ (2026-01-16)
    # labels 0..7 as copper conductor categories; last five are non-conductor
    # keepout/hole/graphics/edge classes. Edge/drill are checked separately.
    require(canonical(rules)=='6d716285e2427bb07081fb1114eecfc460b08a05428fd17746a58026a378f3a4','unrecognized native rule preset')
    require(set(a for a,b in aobj)<={'PAD_NET','D3_ATTRIBUTE','PREFERENCE','ATTR','PANELIZE','RULE','SILK_OPTS','POUR','LAYER_PHYS','NET','COMPONENT','LAYER','META','ACTIVE_LAYER','POURED','PRIMITIVE','POLY','RULE_TEMPLATE','LINE','CANVAS','TEARDROP'},'out-of-scope primitive or regional rule selector')
    for (t,i),o in aobj.items():
        if t=='NET':require(set(o)=={'netType','specialColor','retLine','differentialName','isPositiveNet','equalLengthGroupName'} and not any(o.get(f) for f in ('netType','differentialName','isPositiveNet','equalLengthGroupName')),'net override')
    require(not any(policy.get(k) for k in ('mechanical_keepouts','zones','reserved_corridors','rectangles','keepout_plan')),'unmodelled policy keepout/region')
    plan=policy.get('copper_plan',{}); require(isinstance(plan,dict) and set(plan)<=set(('net','layers','edge_clearance_mm','excluded_regions_mm','rationale')) and plan.get('layers')==[1,2] and plan.get('net') in policy.get('ground_nets',[]) and plan.get('excluded_regions_mm')==[] and type(plan.get('edge_clearance_mm')) in (int,float) and 0<plan['edge_clearance_mm']<=2,'missing/unknown bound two-layer pour specification')
    require(all(o.get('category') in ('pour','cached') for o in model['objects']) and set(model['copper_layers'])=={1,2},'keepout or unsupported layer')
    defaults=[v for t,i,v in rules if t=='RULE' and json.loads(i)[1]=='SAFE' and v.get('ruleState')=='DEFAULT']
    require(len(defaults)==1,'ambiguous clearance')
    m=defaults[0]['ruleContext']['safeSpacing'][0]['content']
    require([len(r) for r in m]==[1,2,3,4,5,6,7,8,9,10,11,11,12],'unsupported rule shape')
    mr=max(x for r in m[:8] for x in r)*MM
    clearance=max(mr,float(policy['clearance_mil'])*MM)
    edge=max(max(m[11][:8])*MM,float(policy.get('edge_mil',16))*MM,float(plan['edge_clearance_mm']))
    require(0<clearance<=1 and 0<edge<=2,'invalid design limits')
    return clearance,edge
def bound_drc(after,post):
    directory=Path(after).parent
    require(post==json.loads((directory/'capture-receipt.json').read_bytes()),'fresh after receipt identity')
    for name,fld in [('native-drc.json','drc_sha256'),('native-netlists.json','netlists_sha256'),('native-component-pad-map.json','pad_map_sha256')]:
        require(sha(directory/name)==post.get(fld),'capture record mismatch')
    report=json.loads((directory/'native-drc.json').read_bytes());d=report['results']['pcb']
    require(d.get('state')=='passed' and d.get('failedItems')==d.get('totalCount')==0 and d.get('violations')==[] and d.get('groups') and all(v.get('count')==0 for v in d['groups']),'native PCB findings')
    require(report['design_files']==post['design_files']==report['reopened_files'] and not report['changed_on_open'] and report['summary']['unchanged_readback'] is True and report['readback']==dict(pcb_equal=True,schematic_equal=True,bom_equal=True) and report['flylines']==0 and report['pad_map_errors']==[],'unbound or incomplete fresh readback')
# Exact axis-aligned manufacturing edge proof. Bounds in Gerber integer
# coordinates; widths are exact decimal aperture definitions, not binary epsilons.
# Circle strokes use a conservative complete annulus (ceil integer radius) even
# for small sweep arcs. Equality at a true .5000000 mm straight boundary is legal.
from decimal import Decimal
def dec(x):return Decimal(str(x))
def ticks(pt):
    return tuple(int(round(v*1000000)) for v in pt)
def exact_edge_lower(ops,edge_ops,outline):
    E=[(ticks(q[1]),ticks(q[2])) for q in edge_ops]
    require(len(E)==4 and all(a!=b and (a[0]==b[0] or a[1]==b[1]) for a,b in E) and all(E[i][1]==E[(i+1)%4][0] for i in range(4)),'non-simple board rectangle')
    split=list(zip(*(a for a,b in E)));xmin,ymin=min(split[0]),min(split[1]);xmax,ymax=max(split[0]),max(split[1])
    require(set(a for a,b in E)=={(x,y) for x in (xmin,xmax) for y in (ymin,ymax)} and tuple([ticks(outline.bounds[:2]),ticks(outline.bounds[2:])])==((xmin,ymin),(xmax,ymax)),'different physical board frame')
    vals=[]
    for section,k in ops:
        mode=k[0]
        if mode=='region':pts=[ticks(p) for ring in k[1] for p in ring];dx=dy=Decimal(0)
        elif mode=='R':pts=[ticks(k[1])];dx=dec(k[2])*500000;dy=dec(k[3])*500000
        elif mode=='C':pts=[ticks(k[1])];dx=dy=dec(k[2])*500000
        elif mode=='L':pts=list(map(ticks,k[1:3]));dx=dy=dec(k[3])*500000
        elif mode in ('CW','CCW'):
            a,b,c=map(ticks,k[1:4]);r2=max(sum((v-w)**2 for v,w in zip(p,c)) for p in (a,b))
            rr=math.isqrt(r2);rr+=int(rr*rr!=r2);pts=[c];dx=dy=dec(k[4])*500000+rr
        else:raise ValueError('unhandled board edge primitive')
        xx,yy=zip(*pts);vals.append(min(min(xx)-xmin-dx,xmax-max(xx)-dx,min(yy)-ymin-dy,ymax-max(yy)-dy))
    require(vals,'missing manufacturing geometry');return min(vals)/Decimal(1000000)
def check_tear_ops(tops,items,coordinate_step=.00001):
    def vertices(k):
        require(k[0]=='region' and len(k[1])==1 and len(k[1][0])==5 and k[1][0][0]==k[1][0][-1],'non-quadrilateral manufacturing tear')
        return list(k[1][0])[:-1]
    def matched(a,b):
        return any(all(math.dist(a[j],b[(shift+sign*j)%4])<=coordinate_step*.713 for j in range(4)) for shift in range(4) for sign in (1,-1))
    require(len(tops)==len(items) and len(set(x['id'] for x in items))==len(items),'unexpected manufacturing tear count')
    cand=[list(it['geometry'].exterior.coords)[:-1] for it in items];seen=set()
    for t in tops:
        q=vertices(t);matches=[i for i,v in enumerate(cand) if len(v)==4 and matched(q,v)]
        require(len(matches)==1 and matches[0] not in seen,'tear not matched 1:1 to planned native corners');seen.add(matches[0])
def prove(layer,local,items,aobj,policy,model,outline,source,target,before,after,pre,post,objects,baseline_report,result_report,*,derived_pair=None,stable_finish_scope=None,all_items=None,common_progress_seen=None):
    from skill_finish_exec import capture_binding
    capture_binding(source,before,pre);capture_binding(target,after,post)
    raw_before,raw_after=before,after
    derivatives=[]
    if derived_pair is None:
        bound_drc(after,post)
    else:
        from derived_gerber_fs46 import verify as verify_derivative
        from skill_copper_stage import cam_capture
        require(isinstance(derived_pair,dict) and set(derived_pair)=={'before','after'},'explicit derivative pair required')
        for side,ix,arc,r in [('before',source,before,pre),('after',target,after,post)]:
            d=derived_pair[side];require(set(d)=={'raw_receipt_sha256','derived_dir','derivation_receipt_sha256'},'ambiguous derived identity')
            rp=Path(arc).parent/'capture-receipt.json'
            require(json.loads(rp.read_bytes())==r,'caller and raw export authority differ')
            zp,proof=verify_derivative(ix,arc,rp,d['raw_receipt_sha256'],d['derived_dir'],d['derivation_receipt_sha256'])
            pr,c0,g0,o0,n0=cam_capture(ix,arc,policy,outline,include_nets=True)
            qr,c1,g1,o1,n1=cam_capture(ix,zp,policy,outline,include_nets=True)
            require(pr==qr and n0.keys()==n1.keys() and all(c0[k].equals(c1[k]) for k in c0) and all(n0[k].equals(n1[k]) for k in n0),'independent CAM raw/derived graph equivalence')
            derivatives.append(dict(side=side,root_receipt=d['raw_receipt_sha256'],derived_receipt=d['derivation_receipt_sha256'],raw_gerber_sha256=proof['raw_archive_sha256'],derived_gerber_sha256=proof['derived_archive_sha256']))
            if side=='before':before=zp
            else:after=zp
    require(layer in (1,2) and items and all(q['layer']==layer for q in items),'invalid planned locality')
    require(not baseline_report['shorts'] and not result_report['shorts'] and not baseline_report['splits'] and not result_report['splits'] and baseline_report['via_count']==result_report['via_count']==0 and all(not x for rep in (baseline_report,result_report) for x in rep['orphan_area_mm2'].values()),'baseline/result graph incomplete')
    net=policy.get('ground',policy.get('ground_nets'));require(isinstance(net,list) and len(net)==1 and policy.get('ground_nets')==net and net[0],'ambiguous plane root')
    clear,edge=policy_scope(aobj,policy,model)
    require(outline.equals(box(*outline.bounds)),'non-rectangular outline')
    anchors=[(o['name'],o['net'],Point(*o['center'])) for o in objects if layer in o['layers']]
    require(len(anchors)==len(objects)==baseline_report['probe_pins']==result_report['probe_pins'] and len(set(n for n,_,_ in anchors))==len(anchors) and all(o['kind']=='PTH' and o['supported'] and o['layers']=={1,2} for o in objects),'not an all-PTH single-owner anchored graph')
    with zipfile.ZipFile(before) as old,zipfile.ZipFile(after) as new:
        for a in (old,new):
            n=a.namelist();require(len(n)==len(set(n)) and sum(v.lower().endswith('.drl') for v in n)==1 and 'Drill_PTH_Through.DRL' in n,'unsupported drill/ambiguous archive')
        def edge_ops(z):
            data=z.read('Gerber_BoardOutlineLayer.GKO')
            require(b'G04 Layer: BoardOutlineLayer*' in data and data.count(b'G04 Rect Start*')==1 and data.count(b'G04 Rect End*')==1,'unknown machining outline')
            ops=read_ops(data.replace(b'G04 Rect Start*',b'G04 Track Start*').replace(b'G04 Rect End*',b'G04 Track End*'))
            require(len(ops)==4 and all(q[0]=='L' for q in ops),'unsupported outline machining')
            return ops
        edge_old,edge_new=edge_ops(old),edge_ops(new);require(edge_old==edge_new,'changed drawing command or active aperture of board edge')
        # CAM graph already checks plated holes against source. Here additionally
        # require every drill machining command be byte-identical across captures.
        require([x for x in old.read('Drill_PTH_Through.DRL').splitlines() if not x.startswith(b';')]==[x for x in new.read('Drill_PTH_Through.DRL').splitlines() if not x.startswith(b';')],'changed drill coordinates or sizes')
        require(old.read('FlyingProbeTesting.json')==new.read('FlyingProbeTesting.json'),'changed anchor identity')
        fname={1:'Gerber_TopLayer.GTL',2:'Gerber_BottomLayer.GBL'}[layer];a=old.read(fname);b=new.read(fname)
    step=.000001 if b'%FSLAX46Y46*%' in a and b'%FSLAX46Y46*%' in b else .00001
    require((b'%FSLAX46Y46*%' in a)==(b'%FSLAX46Y46*%' in b),'mixed capture precision')
    ao,bo=read_ops(a,tagged=True),read_ops(b,tagged=True)
    for name in ('Track','Pad'):
        require(Counter(k for s,k in ao if s==name)==Counter(k for s,k in bo if s==name),'changed immutable '+name)
    require(not any(s=='TearDrop' for s,_ in ao),'existing apertures outside current scope')
    check_tear_ops([k for s,k in bo if s=='TearDrop'],items,coordinate_step=step)
    metrics,c=compare(a,b,local)
    # 5e-7 mm² additive guard is reserved for floating-point overlay; this is
    # subtracted from (never added to) the original 5e-4 mm² locality budget.
    for k in ('uncoupled_gain_upper','uncoupled_loss_upper'):
        require(metrics[k]+5e-7<=.0005,'outside area exceeds unchanged limit: '+k)
    exact_bound=min(exact_edge_lower(ao,edge_old,outline),exact_edge_lower(bo,edge_new,outline)); require(exact_bound>=dec(edge),'actual exact manufacturing edge clearance')
    roots=hard_graph(c,anchors,clear,edge,outline,exact_edge=float(exact_bound))
    ca=Counter(k for s,k in ao if s=='Copper');cb=Counter(k for s,k in bo if s=='Copper')
    ground_only=True
    for i,diff in [(1,ca-cb),(3,cb-ca)]:
        gps=[g for key,g in roots[i].items() if next(iter(key))[1]==net[0]]
        require(len(gps)==1,'no unique anchored ground support'); ground=gps[0]; ground_guard=ground.buffer(EPS*2,quad_segs=1)
        from shapely import prepare
        prepare(ground_guard)
        for k in diff:
            _,hi=shape(k)
            if not ground_guard.covers(hi):ground_only=False
    power_binding=None
    if not ground_only:
        # Only an actual, explicitly planned same-ID power native cache can
        # justify a prior non-ground rejection. Ground-only legacy behavior
        # and both-direction strict remote displacement below are unchanged.
        from power_repour_binding import bind_changed_power
        power_binding=bind_changed_power(source,target,aobj,policy,outline,layer,roots,ao,bo,local,items,objects,net[0],step)
        require(bool(power_binding['power_corridor_proof']),'no proved authorized power corridor')
    # An additional one-coordinate drift veto, NOT a substitute for the area,
    # clearance, feature, graph or source tests. Finite sagitta and annulus
    # uncertainty are INCLUDED in these before/after outer and inner envelopes.
    old_remote=[after_hi.difference(local).difference(before_lo.buffer(step*.999,quad_segs=16))
                for after_hi,before_lo in [(c[3],c[0]),(c[1],c[2])]]
    common_proof=None
    if not all(q.is_empty for q in old_remote):
        require(stable_finish_scope is not None and derived_pair is not None and all_items is not None,
                'real remote edge moved beyond 1 Gerber step')
        from finish_common_material import prove_common
        common_proof=prove_common(source,target,aobj,policy,outline,layer,roots,ao,bo,local,items,all_items,objects,net[0],
                                  raw_before,raw_after,pre,post,before,after,derived_pair,stable_finish_scope,step,clear,edge,exact_bound,common_progress_seen)
        common_proof['original_independent_whole_enclosure_remote_residual']=[
            dict(is_empty=q.is_empty,area_mm2=q.area) for q in old_remote]
    require(sha(raw_before)==pre['gerber_sha256'] and sha(raw_after)==post['gerber_sha256'],'raw capture changed during proof')
    if derivatives:require([sha(before),sha(after)]==[d['derived_gerber_sha256'] for d in derivatives],'derived capture changed during proof')
    report=dict(**metrics,roundoff_reserve_mm2=5e-7,coordinate_step_mm=step,derivatives=derivatives,required_copper_clearance_mm=clear,required_edge_clearance_mm=edge,exact_edge_lower_mm=str(exact_bound),net_roots=len(roots[0]),owned_anchors=len(anchors),power_repour_binding=power_binding,level='precision-bounded finish CAM delta only; not manufacturing acceptance')
    if common_proof is not None:report['strict_exact_common_material_proof']=common_proof
    return report
