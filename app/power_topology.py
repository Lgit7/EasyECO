"""Graph-derived power-loop intent and layout scoring.

No device electrical rating or handbook compliance is inferred from names.
Recognition requires actual shared net endpoints, and ambiguity stays blocked.
Distances are native geometry priors, not manufacturer's maxima.
"""
import itertools, math, re
from collections import defaultdict
MM=.0254

def infer(m):
    parts=m['parts']; known=set(m['known']); grounds=set(m.get('ground',[]))
    if not grounds and 'GND' in known: grounds={'GND'}
    circuit=m.get('reference',{}).get('circuit',{})
    def mpn(r):
        return str(next((e.get('attributes',{}).get('Manufacturer Part','') for e in circuit.get(r,[]) if e.get('attributes',{}).get('Manufacturer Part')), ''))
    ns=lambda r:set(parts[r]['pins'].values())&known
    def pin(r,n):
        return next((str(p) for p,v in parts[r]['pins'].items() if v==n and not str(p).startswith('e')),None)
    cap=lambda r:bool(re.fullmatch(r'C\d+',r,re.I)) and len(ns(r))==2
    res=lambda r:bool(re.fullmatch(r'R\d+',r,re.I)) and len(ns(r))==2
    ind=lambda r:bool(re.fullmatch(r'L\d+',r,re.I)) and len(ns(r))==2
    caps=[r for r in parts if cap(r)]
    resistors=[r for r in parts if res(r)]
    def connects(r,a,b):return ns(r)=={a,b}
    def size(r):
        # Prior only: area of actual package geometry, or a stable reference tie-breaker.
        return min((v['box'][2]-v['box'][0])*(v['box'][3]-v['box'][1]) for v in m.get('o',{}).get(r,{0:{'box':(0,0,1,1)}}).values())
    stages=[]; pairs=[]; blockers=[]; roles={}; caution=[]; seen=set(); power_refs=set()
    def pair(a,b,n,role,weight,mandatory=True):
        aa=pin(a,n);bb=pin(b,n)
        if not aa or not bb or a==b:return
        key=(n,tuple(sorted(((a,aa),(b,bb)))))
        if key in seen:return
        seen.add(key);pairs.append(dict(net=n,**{'from':[a,aa],'to':[b,bb]},role=role,weight=weight,mandatory=mandatory))
    from power_device_roles import PROFILE,is_supported,synchronous_pin_roles
    for u in sorted(parts):
        un=ns(u); ug=sorted(un&grounds)
        pins=parts[u]['pins']
        # For the manufacturer's exact verified family, never fall through
        # to the asynchronous guess if the source terminal role / graph fails.
        entries=circuit.get(u,[])
        synchronous=any(is_supported(e.get('attributes',{}).get('Manufacturer Part')) for e in entries)
        rolepins=None
        if synchronous:
            proof=synchronous_pin_roles(entries,pins,grounds,known)
            def blocked(why,count=0):
                blockers.append(dict(kind='engineering_blocker',message='synchronous buck graph: '+why,refs=[u],nets=sorted(un),matches=count))
            if not proof:
                blocked('missing or contradictory manufacturer pin-role / declared return evidence');continue
            rolepins,nn=proof
            g,vin,sw,bs,fb,en=[nn[r] for r in ('GND','IN','LX','BS','FB','EN')]
            def two(r,a,b):
                pp=parts[r]['pins'];return len(pp)==2 and a!=b and set(pp.values())=={a,b}
            ic=[c for c in caps if two(c,vin,g)]
            boots=[c for c in caps if two(c,sw,bs)]
            inds=[];lx_inductors=[r for r in parts if ind(r) and sw in ns(r)]
            for l in sorted(lx_inductors):
                if sw not in ns(l):continue
                out=next(iter(ns(l)-{sw}),None)
                if out is not None and out not in un and out not in grounds and two(l,sw,out):
                    oc=[c for c in caps if two(c,out,g)]
                    hi=[r for r in resistors if two(r,fb,out)]
                    lo=[r for r in resistors if two(r,fb,g)]
                    if oc and len(hi)==len(lo)==1:inds.append((l,out,oc,hi[0],lo[0]))
            # An unexplained extra SW-to-ground two-terminal device is not
            # assumed to be a safe optional rectifier/TVS/snubber.
            conflicting=[r for r in parts if r!=u and two(r,sw,g)]
            if not ic or len(boots)!=1 or len(lx_inductors)!=1 or len(inds)!=1 or conflicting:
                blocked('incomplete or ambiguous exact input/bootstrap/inductor/feedback/return graph',len(inds));continue
            l,out,oc,hi,lo=inds[0]
            # Scope: one internal synchronous controller, one bootstrap
            # capacitor and one inductor. Do not hide an extra switched or
            # bootstrap load behind an otherwise valid pair.
            fb_extras=[r for r in parts if fb in ns(r) and r not in (u,hi,lo) and not (cap(r) and two(r,fb,out))]
            if ({r for r in parts if sw in ns(r)}!={u,l,boots[0]} or
                {r for r in parts if bs in ns(r)}!={u,boots[0]} or fb_extras):
                blocked('unbound extra switching/bootstrap/feedback terminal');continue
            opts=[(l,sw,out,g,oc,None,(boots[0],bs),(vin,ic),(fb,hi,lo))]
        else:
            # Structural candidate requires an IC-like multi-terminal vertex and ground.
            if not re.fullmatch(r'(U|IC)\d+',u,re.I) or len(pins)<5 or len(un)<4 or len(ug)!=1:continue
            g=ug[0]
            opts=[]
            for l in sorted(r for r in parts if ind(r)):
                for sw in sorted(ns(l)&un-grounds):
                    out=next(iter(ns(l)-{sw}),None)
                    oc=[c for c in caps if connects(c,out,g)]
                    if not oc or out in grounds or out in un:continue
                    diode=[r for r in parts if r not in (u,l) and not cap(r) and not res(r) and connects(r,sw,g) and len(parts[r]['pins'])==2 and (r.upper().startswith('D') or re.search(r'^(SS|MBR|B|SR)\d',mpn(r),re.I))]
                    boot=[(c,b) for c in caps for b in sorted(ns(c)-{sw}) if b in un and b not in grounds and b!=sw and connects(c,sw,b)]
                    vin=[(n,[c for c in caps if connects(c,n,g)]) for n in sorted(un-{sw,out,g})]
                    vin=[(n,cs) for n,cs in vin if cs]
                    fb=[]
                    for n in sorted(un-{sw,out,g}):
                        for hi in resistors:
                            if not connects(hi,n,out):continue
                            for lo in resistors:
                                if connects(lo,n,g):fb.append((n,hi,lo))
                    if len(diode)==len(boot)==len(vin)==len(fb)==1:opts.append((l,sw,out,g,oc,diode[0],boot[0],vin[0],fb[0]))
            looks_switch=any(ind(r) and bool(ns(r)&un-grounds) for r in parts)
            if len(opts)!=1:
                if looks_switch and (opts or re.search(r'TPS5450|LM2596|LM267|MP15|XL15',mpn(u),re.I)):
                    blockers.append({'kind':'engineering_blocker','message':'ambiguous/incomplete buck graph; do not guess switch, feedback or capacitor role','refs':[u],'nets':sorted(un),'matches':len(opts)})
                continue
        l,sw,out,g,oc,d,(boot,bs),(vin,ic),(fb,hi,lo)=opts[0]
        ic=sorted(ic,key=lambda r:(size(r),r));oc=sorted(oc,key=lambda r:(size(r),r))
        # For the HF loop use the smallest physical input capacitor as a geometry
        # candidate only, not proof of its effective capacitance/ESR.
        hf=ic[0];of=oc[0]
        pair(u,hf,vin,'input_hf_supply',12);pair(u,hf,g,'input_hf_return',12)
        if not synchronous:
            pair(u,d,sw,'switch_catch',12);pair(u,d,g,'catch_return',12)
        pair(u,boot,bs,'bootstrap',12);pair(u,boot,sw,'bootstrap_switch',12)
        pair(u,l,sw,'switch_inductor',10)
        pair(l,of,out,'output_hf_supply',8);pair(u if synchronous else d,of,g,'output_hf_return',8)
        pair(u,hi,fb,'feedback_upper',10);pair(hi,lo,fb,'feedback_divider',10);pair(u,lo,g,'feedback_return',9)
        pair(hi,of,out,'feedback_pickoff',6,False)
        for c in ic[1:]:
            pair(u,c,vin,'input_bulk_supply',4,False);pair(hf,c,g,'input_bulk_return',3,False)
        for c in oc[1:]:
            pair(l,c,out,'output_bulk_supply',4,False);pair(of,c,g,'output_bulk_return',3,False)
        # Identify input protection series device from actual input rail.
        upstream=[]
        for r in sorted(parts):
            if r in (u,d) or not r.upper().startswith('D') or len(ns(r))!=2 or vin not in ns(r):continue
            n=next(iter(ns(r)-{vin}),None)
            if n and n not in grounds and any(q.upper().startswith(('CN','DC','J','CON')) and n in ns(q) for q in parts):
                upstream.append(r);pair(r,hf,vin,'input_protection_to_filter',4,False)
        enable=[]
        if synchronous and en!=vin:
            enable=[r for r in resistors if two(r,en,vin) or two(r,en,g)]
            for r in enable:pair(u,r,en,'enable_bias',4,False)
        refs=[u,hf]+([] if synchronous else [d])+[boot,l,of,hi,lo]+ic[1:]+oc[1:]+upstream+enable
        refs=list(dict.fromkeys(refs));power_refs.update(refs)
        stage=dict(kind='buck_graph',controller=u,controller_mpn=mpn(u),inductor=l,inductor_mpn=mpn(l),catch_diode=d,catch_mpn=None if synchronous else mpn(d),input_net=vin,switch_net=sw,bootstrap_net=bs,output_net=out,feedback_net=fb,ground_net=g,input_caps=ic,input_hf_candidate=hf,output_caps=oc,output_hf_candidate=of,bootstrap=boot,feedback_resistors=[hi,lo],input_protection=upstream,refs=refs,role_evidence='actual shared PCB pins and matching circuit graph; electrical device details remain to be verified')
        if synchronous:
            stage.update(rectifier_mode='synchronous_internal',controller_pin_roles=rolepins,enable_net=en,
                         enable_bias=enable,manufacturer_pinout_evidence={k:PROFILE[k] for k in
                         ('manufacturer_product','manufacturer_datasheet','pinout_locator')},
                         role_evidence='exact device identity, native source-unit pin labels, manufacturer pin table and actual shared PCB topology; no operating rating claimed')
        stages.append(stage)
        roles.update({u:'switch_controller',l:'power_inductor',**({d:'catch_diode'} if not synchronous else {}),boot:'bootstrap',hi:'feedback_upper',lo:'feedback_lower',**{r:'input_cap' for r in ic},**{r:'output_cap' for r in oc}})
        # No arbitrary net merger: independent rails remain separate.
        if not mpn(l) or re.fullmatch(r'[\d.]+\s*[uµm]?H',mpn(l),re.I):caution.append({'kind':'evidence_blocker','message':'inductor exact MPN/shielding/keepout evidence missing; do not assert magnetic clearance','refs':[l],'nets':[sw,out]})
    for u in sorted(parts):
        # MPN is a candidate filter; actual pins/output repeated and bypass caps
        # must match before any LDO roles are admitted.
        if u in power_refs or not re.search(r'1117',mpn(u),re.I):continue
        nsu=ns(u);gset=nsu&grounds
        if len(gset)!=1:continue
        g=next(iter(gset)); rail=nsu-{g}
        repeated=[n for n in rail if sum(v==n for v in parts[u]['pins'].values())>=2]
        if len(rail)!=2 or len(repeated)!=1:
            blockers.append({'kind':'engineering_blocker','message':'LDO candidate ambiguous input/output pin nets','refs':[u],'nets':sorted(nsu)});continue
        out=repeated[0];vin=next(iter(rail-{out}))
        ic=sorted([c for c in caps if connects(c,vin,g)],key=lambda r:(size(r),r))
        oc=sorted([c for c in caps if connects(c,out,g)],key=lambda r:(size(r),r))
        if not ic or not oc:
            blockers.append({'kind':'engineering_blocker','message':'LDO input/output bypass graph incomplete','refs':[u],'nets':sorted(rail)});continue
        for c in ic:
            pair(u,c,vin,'ldo_input_supply',6);pair(u,c,g,'ldo_input_return',6)
        for c in oc:
            pair(u,c,out,'ldo_output_supply',6);pair(u,c,g,'ldo_output_return',6)
        stages.append(dict(kind='ldo_graph',controller=u,controller_mpn=mpn(u),input_net=vin,output_net=out,ground_net=g,input_caps=ic,output_caps=oc,refs=[u]+ic+oc,role_evidence='same actual input/output/ground nets with repeated output pin; not datasheet validation'))
        # A known synchronous upstream output and downstream input on the
        # exact same net/return can share a physical capacitor bank. Do not
        # invent separate electrical domains or waive any existing loop test.
        shared=[b for b in stages if b.get('rectifier_mode')=='synchronous_internal' and b['output_net']==vin and b['ground_net']==g]
        shared_caps=set()
        if len(shared)==1:
            b=shared[0];shared_caps=set(b['output_caps'])&set(ic)
            if shared_caps:
                stages[-1]['shared_upstream_supply']={'controller':b['controller'],'net':vin,'ground':g,'refs':sorted(shared_caps)}
        roles[u]='ldo';roles.update({r:'ldo_input_cap' for r in ic if r not in shared_caps});roles.update({r:'ldo_output_cap' for r in oc})
    for b in [s for s in stages if s['kind']=='buck_graph']:
        for l in [s for s in stages if s['kind']=='ldo_graph']:
            if b['output_net']!=l['input_net']:
                caution.append({'kind':'evidence_blocker','message':'buck output and LDO input are separate nets; intentional supply source must be confirmed, never merge them automatically','refs':[b['controller'],l['controller']],'nets':[b['output_net'],l['input_net']]})
    return dict(status='ambiguous' if blockers else 'graph_candidates' if stages else 'not_recognized',stages=stages,pairs=pairs,roles=roles,blockers=blockers,cautions=caution)

def merged_pairs(existing,topology):
    rows=[]; seen=set()
    for p in topology.get('pairs',[])+list(existing):
        k=(p['net'],tuple(sorted((tuple(p['from']),tuple(p['to'])))))
        if k in seen:continue
        seen.add(k);rows.append({a:p[a] for a in ('net','from','to')})
    return rows

def pad_xy(m,pos,endpoint):
    ref,pin=endpoint
    x,y,a=pos[ref]
    z=next((p['xy'] for p in m['o'][ref][a]['pads'] if str(p['pin'])==str(pin)),None)
    if z is None:raise ValueError('power role endpoint missing '+str(endpoint))
    return x+z[0],y+z[1]

def footprint_floor(m,p,spacing):
    """Physical lower-bound heuristic of closest legal opposing pad pair."""
    a,b=p['from'],p['to']; best=math.inf; extent=0
    for aa,bb in itertools.product(m['o'][a[0]].values(),m['o'][b[0]].values()):
        ax,ay=next(z['xy'] for z in aa['pads'] if str(z['pin'])==a[1]);bx,by=next(z['xy'] for z in bb['pads'] if str(z['pin'])==b[1])
        A=aa['box'];B=bb['box']
        # Relative pad-center overlap permitted on the free axis.
        best=min(best,abs(A[2]-B[0]+spacing+bx-ax),abs(B[2]-A[0]+spacing+ax-bx),abs(A[3]-B[1]+spacing+by-ay),abs(B[3]-A[1]+spacing+ay-by))
        extent=max(extent,A[2]-A[0],A[3]-A[1],B[2]-B[0],B[3]-B[1])
    return best,extent

def evaluate(m,topology,pos,spacing,paths=None):
    trial={}
    for row in paths or []:
        q=row['pair'];trial[(q['net'],tuple(sorted((tuple(q['from']),tuple(q['to'])))))]=row
    rows=[]
    for p in topology.get('pairs',[]):
        x=pad_xy(m,pos,p['from']);y=pad_xy(m,pos,p['to'])
        lower,extent=footprint_floor(m,p,spacing)
        # Board-specific geometry quality budget, not a datasheet limit. Large
        # bulk caps get more envelope room; the small HF/bootstrap path is tighter.
        role=p['role'];ratio=0.9 if role.startswith(('input_hf','bootstrap','switch_catch','catch_return','feedback_divider')) else 1.35
        if not p['mandatory']:ratio=2.0
        limit=(lower+max(2*spacing,extent*ratio))*MM
        direct=math.dist(x,y)*MM
        q=trial.get((p['net'],tuple(sorted((tuple(p['from']),tuple(p['to']))))),{})
        route=q.get('length_mm') if q.get('status')=='geometry_trial' else None
        status='within_geometry_budget'
        if direct>limit+1e-6:status='placement_span_exceeds_budget'
        elif paths is not None and route is None:status='trial_missing'
        elif route is not None and route>limit*1.5+1e-6:status='trial_detour_exceeds_budget'
        rows.append(dict(p,direct_mm=round(direct,4),floor_mm=round(lower*MM,4),budget_mm=round(limit,4),trial_length_mm=route,status=status,limit_basis='actual allowed footprint poses, body clearance and role-specific envelope; not electrical rating'))
    bad=[r for r in rows if r['mandatory'] and r['status']!='within_geometry_budget']
    score=sum(r['weight']*(r['trial_length_mm'] if r['trial_length_mm'] is not None else r['direct_mm']) for r in rows)
    worst=max((r['direct_mm']/max(.01,r['budget_mm']) for r in rows if r['mandatory']),default=0.)
    return dict(rows=rows,mandatory_failures=bad,weighted_pair_mm=score,worst_budget_ratio=worst,status='retryable_geometry' if bad else 'geometry_screen_pass' if rows else 'not_applicable',physical_claim=False)

def score_placement(m,topology,pos):
    total=0.
    for p in topology.get('pairs',[]):
        if p['from'][0] not in pos or p['to'][0] not in pos:continue
        total+=p['weight']*math.dist(pad_xy(m,pos,p['from']),pad_xy(m,pos,p['to']))
    return total

def cluster_repack(m,frame,base,topology,edge,spacing,style,feedback_refs=()):
    """Rip up and jointly re-seat whole functional groups using actual pad attractions.
    All protected parts are fixed; no unrelated electrical field is changed.
    """
    import skill_layout_stage as S
    if not topology.get('stages'):return base
    stages=topology['stages'];focus=set(feedback_refs)
    # Include controller stages together, not isolated endpoint translations.
    movable={r for r in base if r not in m['fixed'] and r not in m['ports']}
    if not movable:return base
    pos={r:p for r,p in base.items() if r not in movable}
    boxes={r:S.realised(m,r,p)[0] for r,p in pos.items()}
    corridors=[tuple(v['corridor']) for r in m['ports'] if (v:=S.side_opening(m,r,base[r],frame,edge))]
    left,bottom,right,top=frame; W=right-left;H=top-bottom
    byref=defaultdict(list)
    for p in topology['pairs']:
        byref[p['from'][0]].append(p);byref[p['to'][0]].append(p)
    def slot(r,goal,seed):
        best=None
        for angle,v in m['o'][r].items():
            b=v['box'];w=b[2]-b[0];h=b[3]-b[1]
            xx={goal[0]-w/2,left+edge,right-edge-w};yy={goal[1]-h/2,bottom+edge,top-edge-h}
            # Real pad alignments to all previously placed critical mates.
            for pair in byref[r]:
                a,z=(pair['from'],pair['to']) if pair['from'][0]==r else (pair['to'],pair['from'])
                if z[0] not in pos:continue
                tx,ty=pad_xy(m,pos,z)
                dx,dy=next(x['xy'] for x in v['pads'] if str(x['pin'])==a[1])
                xx.add(tx-dx+b[0]);yy.add(ty-dy+b[1])
            for q in boxes.values():
                xx.update((q[0],q[2]+spacing,q[0]-spacing-w,q[2]-w));yy.update((q[1],q[3]+spacing,q[1]-spacing-h,q[3]-h))
            # Stable modest beam candidate set; no one-dimensional nearest-slot early exit.
            xx=sorted(xx,key=lambda x:(abs(x+w/2-goal[0]),x))[:24]
            yy=sorted(yy,key=lambda y:(abs(y+h/2-goal[1]),y))[:24]
            for x,y in itertools.product(xx,yy):
                box=(x,y,x+w,y+h)
                if not S.inside(box,frame,edge) or any(S.gap(box,q)<spacing-1e-6 for q in boxes.values()) or any(S.gap(box,q)<1e-6 for q in corridors):continue
                pp=(x-b[0],y-b[1],angle)
                tmp=dict(pos);tmp[r]=pp
                # Focus only incident pairs; previous pairs are constant.
                score=0.;count=0
                for pair in byref[r]:
                    if pair['from'][0] in tmp and pair['to'][0] in tmp:
                        endpoints={pair['from'][0],pair['to'][0]}
                        weight=pair['weight']
                        if endpoints<=focus:weight*=4
                        elif endpoints&focus:weight*=1.45
                        score+=weight*math.dist(pad_xy(m,tmp,pair['from']),pad_xy(m,tmp,pair['to']))
                        count+=1
                # Weak directional / goal term preserves separate clusters and
                # interface access; actual pad spans dominate a placed pair.
                score+=.65*math.dist(S.center(box),goal)
                # Small secondary row/co-oriented same-footprint bonus from
                # actual local visual transfer (never overrides clearance).
                for group in m.get('visual_constraints',{}).get('alignment_groups',[]):
                    if r not in group['refs']:continue
                    other=[q for q in group['refs'] if q!=r and q in pos]
                    hot=pad_xy(m,tmp,(r,group['power_pin']));ret=pad_xy(m,tmp,(r,group['return_pin']))
                    for q in other:
                        h2=pad_xy(m,tmp,(q,group['power_pin']));r2=pad_xy(m,tmp,(q,group['return_pin']))
                        spread=min(abs(hot[0]-h2[0])+abs(ret[0]-r2[0]),abs(hot[1]-h2[1])+abs(ret[1]-r2[1]))
                        mismatch=0 if (hot[0]-ret[0])*(h2[0]-r2[0])+(hot[1]-ret[1])*(h2[1]-r2[1])>0 else spacing
                        score+=(5.0 if set(group['refs'])&focus else .6)*(spread+mismatch)
                # If no mate placed, preserve intended seed and prefer rotated
                # trial variants to diversify the search; never force a move.
                if not count:score+=.08*abs(((angle-seed+180)%360)-180)
                k=(score,angle,x,y)
                if best is None or k<best[0]:best=(k,pp,box)
        return best
    # Alternative core orientations and anchor positions drive actual distinct
    # placement; feedback shifts start/ordering toward the failed stage.
    seed=style%8
    sorder=sorted(stages,key=lambda s:(not bool(set(s['refs'])&set(feedback_refs)),s['kind']!='buck_graph',s['controller']))
    for i,s in enumerate(sorder):
        u=s['controller']; members=[r for r in s['refs'] if r in movable and r not in pos]
        if not members:continue
        anchor_goals=[(.55,.45),(.52,.57),(.47,.42),(.42,.35),(.57,.65),(.40,.58),(.60,.55),(.50,.42)]
        gx,gy=anchor_goals[seed]
        if i:
            gx,gy=(.78,.73) if seed%2==0 else (.22,.74)
        goal=(left+gx*W,bottom+gy*H)
        order=list(members)
        # controller first; alternative critical followers reverse hot-loop
        # priority when actual feedback gives refs. Keep input HF/diode near it.
        if s['kind']=='buck_graph' and seed%3==1:
            preferred=[u,s['bootstrap'],s['catch_diode'],s['input_hf_candidate'],s['inductor'],s['output_hf_candidate'],*s['feedback_resistors']]
            order=list(dict.fromkeys([r for r in preferred if r in members]+members))
        elif s['kind']=='buck_graph' and seed%3==2:
            preferred=[u,s['inductor'],s['catch_diode'],s['input_hf_candidate'],s['bootstrap'],s['output_hf_candidate'],*s['feedback_resistors']]
            order=list(dict.fromkeys([r for r in preferred if r in members]+members))
        if u in order:order.remove(u);order.insert(0,u)
        # Feedback-targeted actual hot-loop group stays adjacent before
        # ordinary components, while alternative seeds place the L/C4 around U1.
        if s['kind']=='buck_graph' and {u,s['catch_diode']}<=focus:
            preferred=[u,s['catch_diode'],s['input_hf_candidate'],s['bootstrap'],s['inductor'],s['output_hf_candidate'],*s['feedback_resistors']]
            order=list(dict.fromkeys([r for r in preferred if r in order]+order))
        # Move both identified banks together in ordering if either is focused.
        for group in m.get('visual_constraints',{}).get('alignment_groups',[]):
            grp=[r for r in group['refs'] if r in order]
            if len(grp)>1 and set(grp)&focus:
                i=min(order.index(r) for r in grp)
                order=[r for r in order if r not in grp]
                order[i:i]=grp
        for r in order:
            anchors=[]
            for pair in byref[r]:
                endpoint=pair['to'] if pair['from'][0]==r else pair['from']
                if endpoint[0] in pos:anchors.append((pad_xy(m,pos,endpoint),pair['weight']))
            aim=goal if not anchors else tuple(sum(x[j]*w for x,w in anchors)/sum(w for x,w in anchors) for j in (0,1))
            item=slot(r,aim,90*(seed%4))
            if item is None:return None
            _,pos[r],boxes[r]=item
    # Re-seat other non-protected parts only after the functional cores. This
    # prevents an old LED or resistor location from fragmenting the new cluster.
    for r in sorted(movable-set(pos),key=lambda r:-max((v['box'][2]-v['box'][0])*(v['box'][3]-v['box'][1]) for v in m['o'][r].values())):
        anchors=[]
        for n in set(m['parts'][r]['pins'].values())&m['known']-set(m['ground']):
            for q in m['peers'][n]:
                if q in pos:
                    anchors.extend(z['xy'] for z in S.realised(m,q,pos[q])[2] if z['net']==n)
        aim=base[r][:2] if not anchors else tuple(sum(x[j] for x in anchors)/len(anchors) for j in (0,1))
        item=slot(r,aim,0)
        if item is None:return None
        _,pos[r],boxes[r]=item
    if set(pos)!=set(base):return None
    return pos


def feedback_focus(m,items):
    """Exact retryable feedback selects its own endpoints. Shared power/GND net
    is never promoted into unrelated whole-board owners; explicit refs override
    all net fallback for that feedback row.
    """
    refs=set(); rows=[]
    topology=m.get('power_topology',{})
    shared=set(m.get('ground',[]))|set(m.get('supply',[]))
    for st in topology.get('stages',[]):
        for k in ('ground_net','input_net','output_net'):
            if st.get(k):shared.add(st[k])
    for item in items or []:
        if item.get('kind')!='retryable_geometry':continue
        actual=set(item.get('refs',[]))&set(m['parts'])
        if not actual and not item.get('refs'):
            for n in item.get('nets',[]):
                if n in shared:continue
                # Only real non-common endpoint refs are a safe fallback.
                if 1<len(m['peers'].get(n,[]))<=8:actual.update(m['peers'][n])
        refs.update(actual)
        if actual:rows.append({'refs':sorted(actual),'message':str(item.get('message','')),'nets':list(item.get('nets',[])),'metrics':dict(item.get('metrics',{}))})
    return refs,rows

def aligned_bank_variants(m,frame,base,topology,edge,spacing,feedback_refs=(),max_results=4):
    """Generate actual movable, same-footprint, same-terminal-semantic 2+ part
    rows and columns. Move their entire group as one object; keep all other
    parts / actual connector corridors untouched. Rank by pad/electrical facts.
    """
    import skill_layout_stage as S
    groups=m.get('visual_constraints',{}).get('alignment_groups',[])
    protected=set(m['fixed'])|set(m['ports'])
    top=[]; budget=evaluate(m,topology,base,spacing)['rows']
    def score(out):
        bad=0;worst=0.;weighted=0.
        for q in budget:
            d=math.dist(pad_xy(m,out,q['from']),pad_xy(m,out,q['to']))*MM
            weighted+=q['weight']*d
            if q['mandatory']:
                worst=max(worst,d/max(.01,q['budget_mm']));bad+=d>q['budget_mm']+1e-6
        return bad,worst,weighted
    for g in groups:
        refs=list(g['refs'])
        if len(refs)<2 or len(refs)>4 or set(refs)&protected or not set(refs)<=set(base):continue
        if feedback_refs and not set(refs)&set(feedback_refs):continue
        other={r:S.realised(m,r,p)[0] for r,p in base.items() if r not in refs}
        corridors=[tuple(v['corridor']) for r in m['ports'] if (v:=S.side_opening(m,r,base[r],frame,edge))]
        angles=set(m['o'][refs[0]])
        for r in refs[1:]:angles&=set(m['o'][r])
        for a in sorted(angles):
            bs=[m['o'][r][a]['box'] for r in refs]
            # Same physical footprint already verified by transfer constraints.
            # Align true body/pad offsets under exactly same angular pose.
            if any(any(abs(x-y)>.01 for x,y in zip(bs[0],q)) for q in bs[1:]):continue
            b=bs[0];w=b[2]-b[0];h=b[3]-b[1]
            for axis in (0,1):
                W=w*len(refs)+spacing*(len(refs)-1) if axis==0 else w
                H=h*len(refs)+spacing*(len(refs)-1) if axis==1 else h
                aims=[tuple(base[r][:2]) for r in refs]
                anchor=g['anchor']
                if anchor[0] in base:aims.insert(0,pad_xy(m,base,anchor))
                aim=tuple(sum(v[i] for v in aims)/len(aims) for i in (0,1))
                xx={frame[0]+edge,frame[2]-edge-W,aim[0]-W/2};yy={frame[1]+edge,frame[3]-edge-H,aim[1]-H/2}
                for z in other.values():
                    xx.update((z[0],z[2]-W,z[2]+spacing,z[0]-spacing-W));yy.update((z[1],z[3]-H,z[3]+spacing,z[1]-spacing-H))
                # Include nearby exact slots around prior bank positions.
                for r in refs:
                    box=S.realised(m,r,base[r])[0];xx.update((box[0],box[2]-W));yy.update((box[1],box[3]-H))
                xx=sorted(xx,key=lambda x:(abs(x+W/2-aim[0]),x))[:30]
                yy=sorted(yy,key=lambda y:(abs(y+H/2-aim[1]),y))[:30]
                for x,y in itertools.product(xx,yy):
                    z=(x,y,x+W,y+H)
                    if not S.inside(z,frame,edge) or any(S.gap(z,q)<spacing-1e-6 for q in other.values()) or any(S.gap(z,q)<1e-6 for q in corridors):continue
                    for order in (refs,list(reversed(refs))):
                        out=dict(base)
                        for i,r in enumerate(order):
                            out[r]=(x-b[0]+(i*(w+spacing) if axis==0 else 0), y-b[1]+(i*(h+spacing) if axis==1 else 0),a)
                        e=score(out)
                        # Geometry quality mandatory gates precede all bank alignment.
                        top.append((*e,math.dist(S.center(z),aim),tuple(refs),out))
    top.sort(key=lambda z:z[:-1])
    out=[];taken=defaultdict(int)
    for _,_,_,_,refs,p in top:
        if p==base or any(p==q for _,q in out) or taken[refs]>=max(1,max_results//max(1,len(groups))):continue
        taken[refs]+=1;out.append((list(refs),p))
        if len(out)>=max_results:break
    return out
