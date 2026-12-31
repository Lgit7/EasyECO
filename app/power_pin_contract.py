"""Evidence-bound hints and geometry diagnostics for explicit parallel capacitor banks.
No source coordinates, placement rewrite, release decision, electrical rating or CAM claim."""
from collections import defaultdict
from itertools import combinations
import math

def _point(x):
    return isinstance(x,(list,tuple)) and len(x)==2 and all(type(v) in (int,float) and math.isfinite(v) for v in x)

def _pad(choice,pin,net,layer):
    pads=[p for p in choice.get('pads',()) if str(p.get('pin'))==pin]
    if len(pads)!=1:return None
    p=pads[0]
    if p.get('net')!=net or layer not in p.get('layers',()) or not _point(p.get('xy')):return None
    return p['xy']

def contract(m,rules):
    """Derive per-pad polarity from same-project pin/footprint data; ambiguous ownership stays unspecified."""
    g=m.get('power_topology') or {}
    ss=g.get('stages',())
    # Intentionally gated to an unambiguous recognised buck project with explicit power-copper intent.
    if g.get('blockers') or sum(s.get('kind')=='buck_graph' for s in ss)!=1:return None
    plans=defaultdict(list)
    for a in rules.get('power_copper_plan',()):
        if isinstance(a,dict) and a.get('layer') in (1,2):plans[a.get('net')].append(a)
    if not plans:return None
    parts=m.get('parts',{});fp=m.get('visual',{}).get('footprint_bindings',{});own=defaultdict(set)
    for s in ss:
        for key in ('input_caps','output_caps'):
            for r in s.get(key,()):own[r].add((s.get('controller'),key))
    # Exact synchronous output-to-LDO input sharing is one rail and one
    # capacitor bank, not ambiguous independent owners or a made-up net join.
    shared={}
    for s in ss:
        if s.get('kind')!='ldo_graph' or not s.get('shared_upstream_supply'):continue
        x=s['shared_upstream_supply'];up=[z for z in ss if z.get('rectifier_mode')=='synchronous_internal' and z.get('controller')==x['controller']]
        if len(up)!=1 or up[0].get('output_net')!=x['net'] or s.get('input_net')!=x['net'] or up[0].get('ground_net')!=s.get('ground_net') or x['ground']!=s.get('ground_net'):continue
        for r in sorted(set(x['refs'])&set(up[0]['output_caps'])&set(s['input_caps'])):
            if own[r]=={(x['controller'],'output_caps'),(s['controller'],'input_caps')}:
                shared[r]=(x['controller'],s['controller'],'output_caps')
    groups=[]
    for s in ss:
        if s.get('kind') not in ('buck_graph','ldo_graph') or not s.get('controller'):continue
        ground=s.get('ground_net')
        if ground not in m.get('ground',()):continue
        for key,rkey in [('input_caps','input_net'),('output_caps','output_net')]:
            net=s.get(rkey)
            if not net or net==ground or len(plans[net])!=1:continue
            plan=plans[net][0];layer=plan['layer'];anchors={tuple(map(str,q)) for q in plan.get('anchors',()) if isinstance(q,(list,tuple)) and len(q)==2}
            bins=defaultdict(list)
            for r in sorted(set(s.get(key,()))):
                pins=parts.get(r,{}).get('pins',{})
                valid_owner=len(own[r])==1 or r in shared and (s['controller'],key)==(shared[r][0],shared[r][2])
                if not valid_owner or not fp.get(r) or len(pins)!=2 or set(pins.values())!={net,ground}:continue
                p=next(str(i) for i,n in pins.items() if n==net);ret=next(str(i) for i,n in pins.items() if n==ground)
                if (r,p) not in anchors or not m.get('o',{}).get(r):continue
                axes=[]
                for ang,ch in sorted(m['o'][r].items()):
                    a,b=_pad(ch,p,net,layer),_pad(ch,ret,ground,layer)
                    if a is None or b is None:break
                    x,y=a[0]-b[0],a[1]-b[1];mag=math.hypot(x,y)
                    if mag<1.e-6:break
                    axes.append(dict(angle_deg=ang,return_to_rail_unit=[round(x/mag,8),round(y/mag,8)]))
                else:
                    bins[fp[r]].append(dict(ref=r,rail_pin=p,return_pin=ret,orientations=axes))
            for rr in bins.values():
                if 2<=len(rr)<=6:
                    group=dict(owner=s['controller'],function=key,rail=net,ground=ground,layer=layer,members=rr)
                    peers=sorted({shared[v['ref']][1] for v in rr if v['ref'] in shared})
                    if peers:group['shared_supply_consumers']=peers
                    groups.append(group)
    if not groups:return None
    chains=[{k:p[k] for k in ('from','to','net','role','mandatory')} for p in g.get('pairs',()) if all(k in p for k in ('from','to','net','role','mandatory'))]
    return dict(scope='same-source pin and layer evidence; orientation advice is not an electrical or manufacturing verdict',
        groups=groups,pin_chains=chains,
        intent=['Keep package pins unchanged. Avoid placing opposite-polarity terminals in the common rail corridor.',
                'Prefer like rail pads side by side and like return pads side by side if actual keepouts, body clearance and both local paths permit; do not force generic alignment.',
                'Keep the input bypass supply and return with the switching loop; take the output sense from the capacitor side of the inductor, keeping feedback away from hot switch copper.',
                'Check both the routed path and native repoured copper. Schematic pin continuity, a straight chord, or prospective area alone is insufficient.'])

def geometry(plan,pos,pads):
    """Check whether the actual opposite pad's protected envelope intersects a common same-rail chord.
    Negative result is advisory only: a legal wide bank may go around the pad."""
    if not plan:return None
    from shapely.geometry import LineString,box
    def grab(ref,key,net,l):
        matches=[p for p in pads if p.get('ref')==ref and str(p.get('pin'))==key]
        if len(matches)!=1:return None
        p=matches[0]
        b=p.get('box')
        if not (_point(p.get('xy')) and isinstance(b,(list,tuple)) and len(b)==4 and all(type(v) in (int,float) and math.isfinite(v) for v in b) and b[0]<b[2] and b[1]<b[3]):return None
        return p if p.get('net')==net and l in p.get('layers',()) else None
    rows=[];missing=[];expected=0
    for g in plan['groups']:
        ms=g['members'];rail=g['rail'];ground=g['ground'];l=g['layer']
        for u,v in combinations(ms,2):
            expected+=1
            r,t=u['ref'],v['ref']
            def absent(cause):missing.append(dict(owner=g['owner'],rail=rail,members=[r,t],reason=cause))
            pp=[grab(x['ref'],x['rail_pin'],rail,l) for x in (u,v)]
            gg=[grab(x['ref'],x['return_pin'],ground,l) for x in (u,v)]
            if any(q is None for q in pp+gg) or r not in pos or t not in pos:
                absent('missing, ambiguous or incorrect same-revision placed terminals');continue
            a,b=[q['xy'] for q in pp];aa,bb=[q['xy'] for q in gg]
            vectors=[(q[0]-z[0],q[1]-z[1]) for q,z in [(a,aa),(b,bb)]]
            if min(math.hypot(*w) for w in vectors)<=1.e-7 or math.dist(a,b)<=1.e-7 or math.dist(aa,bb)<=1.e-7:
                absent('coincident terminal geometry');continue
            f,s=[(x/math.hypot(x,y),y/math.hypot(x,y)) for x,y in vectors]
            chol=LineString([a,b]);chgr=LineString([aa,bb])
            blocks=lambda chord,others:[p['ref']+'.'+str(p['pin']) for p in others if chord.intersects(box(*p['box']))]
            railhits,ghits=blocks(chol,gg),blocks(chgr,pp)
            rows.append(dict(owner=g['owner'],rail=rail,ground=ground,layer=l,members=[r,t],
                rail_chord_hits_return_pad=railhits,return_chord_hits_rail_pad=ghits,
                polarity_cosine=round(f[0]*s[0]+f[1]*s[1],5),
                pair_axial_offset_mm=round(abs((b[0]-a[0])*f[0]+(b[1]-a[1])*f[1])*.0254,4)))
    return dict(scope='native placed-pad envelopes, no route/plane/DFM claim',pairs=rows,expected_pairs=expected,observed_pairs=len(rows),missing_pairs=len(missing),missing=missing,complete_evidence=expected>0 and expected==len(rows),
                observed_crossed_chords=sum(bool(r['rail_chord_hits_return_pad'])+bool(r['return_chord_hits_rail_pad']) for r in rows))

def rank_prefix(c):
    """Physical/mandatory trial gates remain first. On bound buck banks, actual projected
    disconnected or colliding power domains precede a soft aggregate length advantage."""
    b=c.get('power_bank_preflight',{})
    opt=c.get('power_pin_geometry')
    if opt is None:return (0,0,0,0,0)
    expected=opt.get('expected_pairs');seen=opt.get('observed_pairs');missing=opt.get('missing_pairs')
    valid=(type(expected) is int and expected>0 and type(seen) is int and seen==len(opt.get('pairs',()))
           and type(missing) is int and missing==len(opt.get('missing',())) and expected==seen+missing and seen>=0 and missing>=0)
    incomplete=not(valid and missing==0 and opt.get('complete_evidence') is True)
    return (int(incomplete),missing if valid else 1000000,b.get('unresolved_count',0),b.get('conflicts_count',0),opt.get('observed_crossed_chords',0))

