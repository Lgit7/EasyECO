"""Verified, repeated passive distribution-bank placement and diagnostics.

A channel is admitted only from actual named power plans, unique real pin
incidence, matched connector mechanics and identical role footprints. It does
not infer supply voltages, currents or component ratings. All geometry is in
native mil unless a field name says mm. No manufacturing claim.
"""
import itertools, math, re
from shapely.geometry import Point, LineString, box as sbox
from shapely import union_all

MM=.0254
OPPOSITE={'top':'bottom','bottom':'top','left':'right','right':'left'}

def infer(m,rules):
    """Recognise a complete passive-distribution graph; otherwise do no re-pack."""
    parts=m['parts']; known=set(m['known']); grounds=set(m.get('ground',[]))
    if len(grounds)!=1:return None
    g=next(iter(grounds)); plans=rules.get('power_copper_plan',[])
    bynet={}
    for p in plans:
        n=p.get('net')
        if p.get('layer')!=1 or n in bynet or n not in known or n==g or not p.get('anchors'):return None
        if not all(isinstance(a,(tuple,list)) and len(a)==2 for a in p['anchors']):return None
        anchors={tuple(map(str,a)) for a in p['anchors']}
        if len(anchors)!=len(p['anchors']) or any(r not in parts or parts[r]['pins'].get(pin)!=n for r,pin in anchors):return None
        bynet[n]=anchors
    if len(bynet)<3:return None
    ports=m['ports']
    if not set(ports)<=set(parts):return None
    def nets(r):
        return set(parts[r]['pins'].values()) if len(parts[r]['pins'])==2 else set()
    def pin(r,n):
        rows=[str(k) for k,v in parts[r]['pins'].items() if v==n]
        return rows[0] if len(rows)==1 else None
    def peers(n):
        return {r for r in parts if n in parts[r]['pins'].values()}
    def role(r,pattern):
        return bool(re.fullmatch(pattern,r,re.I))
    possible=[]
    for r in sorted(ports):
        rule=ports[r];ns=nets(r)
        if rule.get('kind')!='side' or len(rule.get('edges',[]))!=1 or rule['edges'][0] not in OPPOSITE or len(ns)!=2 or g not in ns:continue
        vin=next(iter(ns-{g})); wall=rule['edges'][0]
        if vin not in bynet:continue
        channels=[]; used={r}
        for outlet in sorted(ports):
            ro=ports[outlet];on=nets(outlet)
            if outlet==r or ro.get('kind')!='side' or ro.get('edges')!=[OPPOSITE[wall]] or len(on)!=2 or g not in on:continue
            out=next(iter(on-{g}))
            if out not in bynet or out==vin:continue
            others=peers(out)-{outlet}
            ds=[q for q in others if role(q,r'D\d+') and nets(q)=={vin,out}]
            cs=[q for q in others if role(q,r'C\d+') and nets(q)=={out,g}]
            if len(ds)!=1 or len(cs)!=1:break
            d,c=ds[0],cs[0]
            nodes={'outlet':outlet,'diode':d,'capacitor':c}
            remainder=others-{c,d};aux=None
            if remainder:
                if len(remainder)!=1:break
                led=next(iter(remainder)); lednets=nets(led)
                if not role(led,r'LED\d+') or len(lednets)!=2 or out not in lednets:break
                aux=next(iter(lednets-{out}))
                resistors=peers(aux)-{led}
                if len(resistors)!=1:break
                rs=next(iter(resistors))
                if not role(rs,r'R\d+') or nets(rs)!={aux,g}:break
                nodes.update(led=led,resistor=rs)
            if any(q in used for q in nodes.values()):break
            if not all(pin(q,n) for q,n in [(outlet,out),(outlet,g),(d,vin),(d,out),(c,out),(c,g)]):break
            if bynet[out]!={(d,pin(d,out)),(c,pin(c,out)),(outlet,pin(outlet,out))}:break
            used.update(nodes.values())
            channels.append(dict(output_net=out,aux_net=aux,roles=nodes))
        if len(channels)<2 or used!=set(parts) or len(channels)+1!=len(ports):continue
        # All branches must have distinct output/auxiliary nets and identical
        # role footprints. Do not repack a mixed, active or partially known board.
        outs=[x['output_net'] for x in channels];auxs=[x['aux_net'] for x in channels if x['aux_net']]
        if len(set([g,vin]+outs+auxs))!=2+len(outs)+len(auxs):continue
        if set(bynet)!=set([vin]+outs):continue
        if peers(vin)!={r}|{x['roles']['diode'] for x in channels}:continue
        if bynet[vin]!={(r,pin(r,vin))}|{(x['roles']['diode'],pin(x['roles']['diode'],vin)) for x in channels}:continue
        signatures=[tuple((role,parts[q].get('footprint'),parts[q].get('layerId')) for role,q in sorted(cn['roles'].items())) for cn in channels]
        if any(x!=signatures[0] for x in signatures[1:]):continue
        if not all(parts[q].get('layerId')==1 for q in used):continue
        # Use schematic channel ordering when unique single-sheet positions
        # exist. Layout symmetry alone cannot establish intended port order.
        circuit=m.get('reference',{}).get('circuit',{})
        positions=[circuit.get(cn['roles']['outlet'],[]) for cn in channels]
        order_basis='deterministic rail name (schematic order not established)'
        if all(len(pos)==1 and len(pos[0].get('xy',[]))==2 for pos in positions) and len({pos[0]['sheet'] for pos in positions})==1:
            vals=[tuple(pos[0]['xy']) for pos in positions]
            if len(set(vals))==len(vals):
                sx=max(x for x,y in vals)-min(x for x,y in vals);sy=max(y for x,y in vals)-min(y for x,y in vals)
                channels=[cn for _,cn in sorted(zip(vals,channels),key=lambda z:(-z[0][1],z[0][0]) if sy>=sx else (z[0][0],-z[0][1]))]
                order_basis='actual same-sheet schematic outlet coordinate order'
            else:channels=sorted(channels,key=lambda x:x['output_net'])
        else:channels=sorted(channels,key=lambda x:x['output_net'])
        possible.append(dict(input_port=r,input_net=vin,ground=g,input_edge=wall,output_edge=OPPOSITE[wall],channels=channels,order_basis=order_basis))
    return possible[0] if len(possible)==1 else None


def _basis(graph):
    wall=graph['input_edge']
    # u is horizontal left-to-right for horizontal edges and physical top-to-
    # bottom for vertical edges. v always points upstream toward input.
    return ((1,0),(0,1)) if wall=='top' else ((1,0),(0,-1)) if wall=='bottom' else ((0,-1),(1,0)) if wall=='right' else ((0,-1),(-1,0))

def _project(basis,pt):
    return tuple(sum(x*y for x,y in zip(axis,pt)) for axis in basis)

def _unproject(basis,pt):
    u,v=pt;return tuple(u*a+v*b for a,b in zip(*basis))

def _rect(basis,b):
    p=[_project(basis,q) for q in [(b[0],b[1]),(b[0],b[3]),(b[2],b[1]),(b[2],b[3])]]
    return min(x for x,y in p),min(y for x,y in p),max(x for x,y in p),max(y for x,y in p)

def _union(boxes):
    return min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)

def _pad_position(m,r,net,pos,basis=None):
    from skill_layout_stage import realised
    p=[p for p in realised(m,r,pos[r])[2] if p['net']==net]
    if len(p)!=1:return None
    return _project(basis,p[0]['xy']) if basis else tuple(p[0]['xy'])


def bank_variants(m,frame,edge,spacing,rules,graph=None,limit=9):
    """Generate geometrically legal complete repeated-bank candidates, not traces."""
    from skill_layout_stage import realised,gap,inside,rot,side_opening
    graph=graph or infer(m,rules)
    if not graph or m['fixed']:return []
    # Explicitly preserve board dimensions and component side. This helper
    # deliberately declines fixed port/body constraints rather than moving them.
    basis=_basis(graph);f=_rect(basis,frame);g=graph['ground'];vin=graph['input_net']
    def pointing(r,n,axis,direction):
        out=[]
        for a,o in sorted(m['o'][r].items()):
            pp=o['pads']
            if len(pp)!=2:continue
            pad=[p for p in pp if p['net']==n];other=[p for p in pp if p['net']!=n]
            if len(pad)!=1 or len(other)!=1:continue
            q=_project(basis,pad[0]['xy']);s=_project(basis,other[0]['xy'])
            if (q[axis]-s[axis])*direction>1e-5 and abs(q[1-axis]-s[1-axis])<2:
                out.append((a,q,_rect(basis,o['box'])))
        if len(out)!=1:raise ValueError('unsupported/ambiguous pad direction')
        return out[0]
    def port(r,n,upstream):
        options=[];rule=m['ports'][r]
        for a,o in sorted(m['o'][r].items()):
            dx,dy=_project(basis,rot(*rule['direction'],a))
            if abs(dx)>1e-5 or abs(dy-(1 if upstream else -1))>1e-5:continue
            pp=[p for p in o['pads'] if p['net']==n]
            if len(pp)!=1:continue
            u,v=_project(basis,rot(*rule['front_mil'],a));pad=_project(basis,pp[0]['xy'])
            face=f[3] if upstream else f[1]
            options.append((-pad[0],face-v,a,_rect(basis,o['box'])))
        if len(options)!=1:raise ValueError('ambiguous side connector orientation')
        return options[0]
    def bounds(p,r):
        u,v,a=p;b=_rect(basis,m['o'][r][a]['box'])
        return (u+b[0],v+b[1],u+b[2],v+b[3])
    def legal(trial):
        boxes={r:realised(m,r,p)[0] for r,p in trial.items()};corridors={}
        for r,b in boxes.items():
            if r in m['ports']:
                mech=side_opening(m,r,trial[r],frame,edge)
                if not mech:return False
                margins=[b[0]-frame[0],b[1]-frame[1],frame[2]-b[2],frame[3]-b[3]]
                margins[['left','bottom','right','top'].index(mech['edge'])]=edge
                if min(margins)<edge-1e-6:return False
                corridors[r]=tuple(mech['corridor'])
            elif not inside(b,frame,edge):return False
        return not any(gap(b,boxes[q])<spacing-1e-6 for r,b in boxes.items() for q in boxes if q!=r and r<q) and not any(gap(c,boxes[q])<1e-6 for r,c in corridors.items() for q in boxes if q!=r)
    try:
        source=graph['input_port'];su,sv,sa,sb=port(source,vin,True)
        source_clear=sv+sb[1]-spacing
        choices=[]
        for handed,high,cap_extra in itertools.product((1,-1),(0.,.65,1.),(0.,.35)):
            channels=[];valid=True
            for cn in graph['channels']:
                rr=cn['roles'];out=cn['output_net'];aux=cn['aux_net']
                op=rr['outlet'];pu,pv,pa,pb=port(op,out,False)
                cbottom=pv+pb[3]+spacing
                c=rr['capacitor'];d=rr['diode']
                ca,cp,cb=pointing(c,out,0,-handed)
                da,dp,db=pointing(d,vin,1,1)
                cy=cbottom-cb[1]+cap_extra*spacing
                dy_min=cy+cb[3]+spacing-db[1]
                dy_max=source_clear-db[3]
                if dy_min>dy_max+1e-6:valid=False;break
                dy=dy_min+(dy_max-dy_min)*high
                trial={op:(pu,pv,pa),c:(-cp[0],cy,ca),d:(-dp[0],dy,da)}
                if 'led' in rr:
                    l=rr['led'];r=rr['resistor']
                    la,lp,lb=pointing(l,out,1,1);ra,rp,rb=pointing(r,aux,1,1)
                    cbox=bounds(trial[c],c)
                    xu=cbox[2]+spacing-min(lb[0],rb[0]) if handed==1 else cbox[0]-spacing-max(lb[2],rb[2])
                    # Same actual pad axes and exact relative y across channels.
                    ry=cbottom-rb[1];ly=ry+rb[3]+spacing-lb[1]
                    trial[r]=(xu,ry,ra);trial[l]=(xu,ly,la)
                channels.append(trial)
            if not valid:continue
            bbs=[_union([bounds(p,r) for r,p in t.items()]) for t in channels]
            u0=min(b[0] for b in bbs);u1=max(b[2] for b in bbs)
            width=u1-u0;n=len(channels);available=f[2]-f[0]-2*edge
            lo=width+spacing;hi=(available-width)/(n-1)
            if hi+1e-6<lo:continue
            for ratio in (0.,.55,1.):
                pitch=lo+(hi-lo)*ratio
                base=(f[0]+f[2])/2-(u0+u1+(n-1)*pitch)/2
                for source_bias in (0.,1.):
                    current={}
                    for k,t in enumerate(channels):
                        for r,(u,v,a) in t.items():current[r]=(u+base+k*pitch,v,a)
                    u_anchor=base+(n-1)*pitch/2
                    current[source]=(su+source_bias*u_anchor+(1-source_bias)*(f[0]+f[2])/2,sv,sa)
                    actual={r:(*_unproject(basis,p[:2]),p[2]) for r,p in current.items()}
                    if not legal(actual):continue
                    if any(all(math.dist(actual[r][:2],old[r][:2])<.01 and actual[r][2]==old[r][2] for r in actual) for _,old in choices):continue
                    score=evaluate(m,frame,actual,rules,graph=graph)['penalty_mm']
                    choices.append((score,actual))
        choices.sort(key=lambda v:v[0])
        return [x[1] for x in choices[:limit]]
    except (ValueError,KeyError,TypeError,IndexError,StopIteration):
        return []

def evaluate(m,frame,pos,rules,paths=(),graph=None):
    """Score measured candidate geometry, not estimated ampacity/true ground plane."""
    from skill_layout_stage import realised,side_opening
    graph=graph or infer(m,rules)
    if not graph:return {'status':'not_applicable','penalty_mm':0.}
    basis=_basis(graph);g=graph['ground'];vin=graph['input_net'];source=graph['input_port']
    pads=[p for r in pos for p in realised(m,r,pos[r])[2]]
    boxes={r:realised(m,r,p)[0] for r,p in pos.items()}
    plans={p['net']:p for p in rules['power_copper_plan']}
    clear=float(rules.get('clearance_mil',8));edge=float(rules.get('edge_mm',3))/MM
    board=sbox(*frame);corridors=[sbox(*q['corridor']) for r in m['ports'] if (q:=side_opening(m,r,pos[r],frame,edge))]
    outrows=[];profiles=[];orders=[];all_paths=[];ground_span=0.;alignment=0.;overlap=0.;orientation_mismatch=0.;input_points=[];power_axis_length=0.
    supply_pad=_pad_position(m,source,vin,pos)
    for cn in graph['channels']:
        rr=cn['roles'];n=cn['output_net'];aux=cn['aux_net'];op,c,d=rr['outlet'],rr['capacitor'],rr['diode']
        a=_pad_position(m,op,n,pos);b=_pad_position(m,c,n,pos);u=_pad_position(m,d,n,pos)
        if not all((a,b,u)):return {'status':'missing_physical_channel_endpoints','penalty_mm':1e6}
        an=_project(basis,a);bn=_project(basis,b);un=_project(basis,u)
        orders.append(an[0])
        alignment+=(abs(an[0]-bn[0])+abs(an[0]-un[0]))*MM
        input_pin=_pad_position(m,d,vin,pos)
        if input_pin:input_points.append(input_pin)
        power_axis_length+=(math.dist(u,b)+math.dist(b,a))*MM
        profile={role:(*_project(basis,(pos[r][0]-a[0],pos[r][1]-a[1])),pos[r][2]) for role,r in rr.items()}
        profiles.append(profile)
        width=float(plans[n]['width_mm'])/MM
        route=LineString([u,b,a]);zone=route.buffer(width/2)
        foreign=[sbox(*p['box']).buffer(clear) for p in pads if p['net']!=n and 1 in p['layers']]
        intrude=zone.intersection(union_all(foreign)).area*MM*MM if foreign else 0.
        all_paths.append((n,zone))
        overlap+=intrude
        cg=_pad_position(m,c,g,pos);og=_pad_position(m,op,g,pos)
        gs=math.dist(cg,og)*MM if cg and og else None
        if gs is not None:ground_span+=gs
        # Potential return stitching locations (not vias). Require planned
        # two-layer common ground and real same-net local ground pad. Report
        # uncommitted free radius after pad/edge/mechanical clearance only.
        opportunities=[]
        plan=rules.get('copper_plan') or {}
        groundpad=[p for p in pads if p['ref']==c and p['net']==g and 1 in p['layers']]
        if plan.get('net')==g and set(plan.get('layers',[]))=={1,2} and len(groundpad)==1:
            p=groundpad[0];z=p['box'];x,y=p['xy'];offset=max(clear,4)
            foreign_all=[sbox(*q['box']) for q in pads if q['net']!=g and set(q['layers'])&{1,2}]
            obs=union_all(foreign_all+corridors)
            for pt in [(z[0]-offset,y),(z[2]+offset,y),(x,z[1]-offset),(x,z[3]+offset)]:
                q=Point(*pt)
                if not board.contains(q):continue
                margin=min(q.distance(board.boundary),q.distance(obs)-clear)
                if margin<=0:continue
                opportunities.append(dict(xy_mm=[v*MM for v in pt],free_geometry_radius_mm=margin*MM,state='candidate_only_needs_actual_copper_and_via_rule'))
        outrows.append(dict(net=n,refs=rr,output_pad_u_mm=an[0]*MM,main_axis_deviation_mm=(abs(an[0]-bn[0])+abs(an[0]-un[0]))*MM,foreign_lane_probe_overlap_mm2=intrude,local_cap_to_terminal_ground_span_mm=gs,return_opportunities=opportunities,rail_probe_area_mm2=zone.area*MM*MM))
    spread=0.
    for role,p in profiles[0].items():
        for other in profiles[1:]:
            q=other[role];spread+=math.dist(p[:2],q[:2])*MM
            if (p[2]-q[2])%360:orientation_mismatch+=1
    for (_,a),(_,b) in itertools.combinations(all_paths,2):overlap+=a.intersection(b).area*MM*MM
    inversions=sum(a>b+1e-6 for a,b in itertools.combinations(orders,2)) if graph['order_basis'].startswith('actual') else 0
    detour=0.
    for p in paths:
        pair=p.get('pair',{})
        if p.get('status')!='geometry_trial' or pair.get('net') not in plans:continue
        a=next((q['xy'] for q in pads if [q['ref'],str(q['pin'])]==pair.get('from')),None);b=next((q['xy'] for q in pads if [q['ref'],str(q['pin'])]==pair.get('to')),None)
        if a and b:detour+=max(0,p.get('length_mm',0.)-math.dist(a,b)*MM)
    # Avoid promoting a merely compact HPWL proxy: real route validity and
    # mandatory power constraints remain higher priority in caller ranking.
    # The common fan-out centre imbalance is a geometry prior only.
    srcu=_project(basis,supply_pad)[0] if supply_pad else sum(orders)/len(orders)
    fanout_imbalance=abs(srcu-sum(orders)/len(orders))*MM
    inputs=([supply_pad] if supply_pad else [])+input_points
    fanout_span=sum(max(v)-min(v) for v in zip(*inputs))*MM if len(inputs)>1 else 0.
    penalty=round(2*alignment+spread+3*orientation_mismatch+4*inversions+3*overlap+.25*ground_span+detour+.5*fanout_imbalance+.35*fanout_span+.2*power_axis_length,6)
    return dict(status='geometry_prior_only',graph=graph,channels=outrows,channel_alignment_mm=alignment,repeat_spread_mm=spread,orientation_mismatch=orientation_mismatch,output_order_inversions=inversions,rail_probe_overlap_mm2=overlap,local_ground_span_mm=ground_span,critical_trial_detour_mm=detour,input_fanout_imbalance_mm=fanout_imbalance,input_fanout_span_mm=fanout_span,main_axis_length_mm=power_axis_length,penalty_mm=penalty,limitations=['Probe zone is neither generated nor actual copper.','Return opportunity does not authorize adding vias or assert impedance/ground-plane continuity.','Actual critical route, native DRC, copper, assembly and load verification remain separate.'])


