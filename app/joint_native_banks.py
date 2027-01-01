"""Arbitrate post-route copper candidates. No project writes, repouring or approval."""
from itertools import combinations
import math
from shapely.geometry import Polygon
from shapely.ops import unary_union

DRAFT=object()
class Unsupported(ValueError): pass

def clearance_for_draft(rows,policy_gap):
    from copper_generation_margin import _native_safe_bound
    if not math.isfinite(policy_gap) or policy_gap<=0:raise Unsupported('invalid policy gap')
    bound,_,_=_native_safe_bound(rows)
    c=max(policy_gap,float(bound));r=max([0.]+[(b.get('viaDiameter',b.get('width',0))/2)*.0254 for t,i,b in rows if b and t in ('LINE','VIA') and (t=='VIA' or b.get('layerId') in (1,2))])
    # Round LineString/via buffers have an inscribed polygon boundary. Guard the
    # secant error of Shapely's coarsest supported 8 segments per quadrant, plus grid snap.
    return c+(r+c)*(1/math.cos(math.pi/32)-1)+4*.0254*.0001

def witness_obstacles(pads,rows,net,layer,route,allowed,width,neck,clearance):
    # Distances are to the unchanged same-layer trial centreline, never guessed from pad-span.
    from power_bank_preflight import _physical
    from shapely.geometry import Point,LineString
    radius=max(width*.16,neck/2);hit=[]
    def add(kind,identity,other,d,need):
        if d<need:hit.append(dict(kind=kind,identity=identity,foreign_net=other,
            centreline_gap_mm=round(d,6),required_mm=round(need,6),deficit_mm=round(need-d,6)))
    for sub in _physical(pads).values():
        for p in sub:
            if layer in p['layers'] and p['net']!=net:
                add('pad_bbox_conservative','.'.join(p['key']),p['net'],route.distance(p['geom']),radius+clearance)
    for t,i,b in rows:
        if not b or b.get('netName')==net:continue
        if t=='LINE' and b.get('layerId')==layer:
            ob=LineString([(b['startX']*.0254,b['startY']*.0254),(b['endX']*.0254,b['endY']*.0254)]);r=b['width']*.0254/2
        elif t=='VIA':
            ob=Point(b['centerX']*.0254,b['centerY']*.0254);r=b['viaDiameter']*.0254/2
        else:continue
        add(t,str(i),b.get('netName'),route.distance(ob),r+radius+clearance)
    clipped=route.buffer(radius).difference(allowed)
    hit.sort(key=lambda v:(-v['deficit_mm'],v['kind'],v['identity']))
    return dict(count=len(hit),worst=hit[:20],outside_board_or_keepouts_mm2=clipped.area,
                scope='post-route obstacle feedback; pad extents conservative; not CAM or approval')

def compatible(choices,clearance):
    # Compare true boundaries (including touch); no area threshold permitting a gap violation.
    if not math.isfinite(clearance) or clearance<=0:raise ValueError('invalid required peer clearance')
    out=[]
    for (key,a),(peer,b) in combinations(sorted(choices.items()),2):
        if key[0]==peer[0] or key[1]!=peer[1]:continue
        d=a.distance(b)
        if not math.isfinite(d) or d<clearance:
            out.append(dict(nets=[key[0],peer[0]],layer=key[1],gap_mm=d,required_mm=clearance))
    return out

def geometries(proofs):
    table={}
    for p in proofs:
        key=(p['net'],p['layer']); rings=p['boundaries_mm']; polygons=[Polygon(r) for r in rings]
        if key in table or not polygons or any(not z.is_valid or z.is_empty or z.interiors for z in polygons):
            raise ValueError('ambiguous or invalid peer rail definitions')
        table[key]=unary_union(polygons)
    return table

def certify_roster(board,vis,rows,resolved):
    """Conservative two-layer native copper universe. Unknown constructs disable new promotion.
    Existing component NPTH FILL is allowed ONLY with exact bound native locator guards on both sides.
    Existing pours/regions, copper graphics/text and embedded footprint copper are not assumed absent.
    """
    from native import decode
    if vis['missing_footprints'] or vis['omitted'] or not vis['pads'] or any(not p.get('known') for p in vis['pads']):
        raise Unsupported('unresolved native pad or footprint')
    meta={'META','LAYER','LAYER_PHYS','CANVAS','PREFERENCE','ACTIVE_LAYER','RULE','RULE_SELECTOR','SILK_OPTS',
          'PANELIZE','PAD_NET','NET','PRIMITIVE','ELE_PLACEHOLDER'}
    graphics={'STRING','ATTR','LINE','ARC','POLY','FILL'}
    # Deliberately narrow list of irrelevant layers actually understood by this generator.
    noncopper={3,4,5,6,7,8,9,10,13,48,49,50,51}
    for kind,i,b in rows:
        if not b or kind in meta or kind=='COMPONENT':continue
        l=b.get('layerId')
        if kind=='POLY' and l==11:continue   # region_model separately certifies actual outer boundary/cutouts
        if kind in graphics and l in noncopper:continue
        if kind=='LINE' and l in (1,2) and b.get('width',0)>0:continue
        if kind=='VIA' and b.get('viaType','NORMAL')=='NORMAL' and not b.get('startLayer') and not b.get('endLayer') and 0<b.get('holeDiameter',0)<b.get('viaDiameter',0):continue
        raise Unsupported('unsupported existing native obstacle: '+str(kind))
    fprefs={}
    for ref,uuid in vis['footprint_bindings'].items():fprefs.setdefault(uuid,set()).add(ref)
    guards={(k.get('ref'),k.get('footprint'),k.get('locator_atom_id'),k['layer']) for k in resolved
            if k.get('geometry')=='component_npth_guard' and set(k.get('flags',()))>={'POUR','FILL','TRACK','VIA'}}
    doc=None;seen=set();bound_docs=set()
    with board.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():continue
            hs,raw=line.rstrip('\r\n').split('||',1);h=decode(hs);t=h['type']
            if t=='DOCHEAD':
                head=decode(raw.removesuffix('|'));doc=head.get('uuid') if head.get('docType')=='FOOTPRINT' else None
                if doc in fprefs:
                    if doc in bound_docs:raise Unsupported('duplicated bound footprint document')
                    bound_docs.add(doc)
                continue
            if doc not in fprefs or t in meta:continue
            b=decode(raw.removesuffix('|'));i=h.get('id')
            if not i or (doc,t,i) in seen or not isinstance(b,dict) or not b:raise Unsupported('uncertain live footprint atom identity')
            seen.add((doc,t,i))
            l=b.get('layerId')
            if (t=='PAD' and l in (1,2,12)) or (t in graphics and l in noncopper):continue
            if t=='FILL' and l==12 and all((ref,doc,i,layer) in guards for ref in fprefs[doc] for layer in (1,2)):continue
            raise Unsupported('unsupported embedded footprint obstacle: '+str(t))
    if bound_docs!=set(fprefs):raise Unsupported('missing independently bound footprint document')

def best_combination(base,variants,clearance):
    # Exact finite enumeration of only the requested candidates. For larger simultaneous
    # sets do not claim infeasibility: keep legacy geometry, explicitly record search limit.
    if not variants:return (),{'reason':'no locally valid compact candidates'}
    if not variants.keys()<=base.keys():raise ValueError('foreign rail in candidate set')
    all_trials=dict(base);all_trials.update(variants)
    if not compatible(all_trials,clearance):return tuple(sorted(variants)),{}
    if len(variants)>10:return (),{'reason':'joint search budget exceeded; no feasibility conclusion'}
    keys=sorted(variants);first=None
    for n in range(len(keys),0,-1):
        for subset in combinations(keys,n):
            selected=dict(base);selected.update((k,variants[k]) for k in subset)
            conflicts=compatible(selected,clearance)
            if not conflicts:return subset,{}
            if first is None:first=conflicts
    return (),dict(reason='no jointly legal promotion in tested alternatives',conflicts=first)

class JointBankHold(ValueError):
    """No writable definitions; independent trial output is not a native result."""
    def __init__(self,reason,findings):
        self.findings=findings; super().__init__(reason)

def check_emission(package,spacing,why=''):
    specs,proof=package
    if not specs:return package
    if not math.isfinite(spacing) or spacing<=0:raise ValueError('cannot establish a positive joint clearance')
    conflicts=compatible(geometries(proof),spacing)
    if not conflicts:return package
    findings=[]
    for c in conflicts:
        allrows=[p for p in proof if p['net'] in c['nets'] and p['layer']==c['layer']]
        refs=sorted({a['ref'] for p in allrows for a in p['anchors']})
        details=[]
        for p in allrows:
            per=p.get('peer_bank_trial',{})
            details.append({'net':p['net'],'fallback_strategy':p.get('strategy'),'fit_reason':per.get('local_reason') or per.get('reason'),
                'rejected_alternatives':per.get('conflicts',[]),'actual_witness_obstacles':p.get('bank_realization',{}).get('actual_witness_obstacles')})
        findings.append(dict(kind='retryable_geometry',source_stage='copper',refs=refs,nets=c['nets'],
            message='Same-layer power regions cannot be emitted: move or reroute the conflicting anchors.',
            metrics={**c,'proposal_attempts':details,'context':why,'no_writable_regions':True}))
    raise JointBankHold('Actual proposed power regions violate peer clearance; native write blocked.',findings)

def missing_spacing(proof,why):
    nets=sorted({p['net'] for p in proof});refs=sorted({a['ref'] for p in proof for a in p['anchors']})
    return JointBankHold('Native peer spacing cannot be established; native write blocked.',
        [dict(kind='evidence_blocker',source_stage='copper',refs=refs,nets=nets,
           message='Native peer clearance profile must be verified before copper generation.',
           metrics={'detail':str(why),'no_writable_regions':True})])

def select(base,draft,clearance):
    bs,bp=base;ds,dp=draft
    b=geometries(bp);d=geometries(dp)
    if b.keys()!=d.keys():raise ValueError('changed rail set in joint replay')
    bd={(p['net'],p['layer']):p for p in bp};dd={(p['net'],p['layer']):p for p in dp}
    ids=('anchors','route_polylines','width_mm','min_neck_mm')
    if any(any(bd[k][a]!=dd[k][a] for a in ids) for k in b):raise ValueError('input changed between joint passes')
    variants={k:g for k,g in d.items() if dd[k]['strategy']=='post_route_verified_anchor_bank' and
              dd[k]['bank_realization'].get('accepted') is True and dd[k]['bank_realization'].get('compactness_gain',0)>=.015}
    selected,why=best_combination(b,variants,clearance)
    if not selected:
        base_conflicts=compatible(b,clearance)
        for p in bp:
            k=(p['net'],p['layer']);local=dd[k]['bank_realization'];acc=p['bank_realization']
            other=[r for r in base_conflicts if k[0] in r['nets'] and k[1]==r['layer']]
            pairs=[r for r in why.get('conflicts',[]) if k[0] in r['nets'] and k[1]==r['layer']]
            p['peer_bank_trial']={**why,'local_reason':local.get('reason'),'scope':'geometry only; no release'}
            if acc.get('accepted') is False or other:
                p['bank_realization']=dict(acc,accepted=False,prior_reason=acc.get('reason'),reason='; '.join(v for v in
                    [why.get('reason'),local.get('reason'),'legacy regions conflict' if other else ''] if v),
                    conflicts=(pairs or other or acc.get('conflicts',[])),actual_witness_obstacles=local.get('actual_witness_obstacles'))
        return base
    out=[];proof=[]
    for old in bp:
        k=old['net'],old['layer'];new=k in selected
        p=dict(dd[k] if new else old)
        if not new and p['bank_realization'].get('accepted') is False:
            local=dd[k]['bank_realization'];decision=p['bank_realization']
            why=local.get('reason') or 'not selected in jointly spaced constellation'
            p['bank_realization']=dict(decision,reason=why,prior_reason=decision.get('reason'),actual_witness_obstacles=local.get('actual_witness_obstacles'))
        source=ds if new else bs
        byname={s['name']:s for s in source if (s['net'],s['layer'])==k}
        if len(byname)!=len(p['region_names']) or set(byname)!=set(p['region_names']):raise ValueError('missing/ambiguous peer region spec')
        names=[]
        for prev in p['region_names']:
            row=dict(byname[prev]);name='EasyECO_PWR_'+str(len(out)+1)+'_'+str(k[1]);row.update(name=name,priority=100+len(out));names.append(name);out.append(row)
        p.update(region_names=names,peer_bank_trial={'selected':new,'clearance_mm':clearance,'scope':'actual route and proposed peer boundaries only; native and CAM still required'})
        proof.append(p)
    return out,proof

def verify_saved_peers(proof,pours,to_polygon):
    active=[p.get('peer_bank_trial',{}) for p in proof if p.get('peer_bank_trial',{}).get('selected') is True]
    if not active:return
    clears={p['clearance_mm'] for p in active}
    if len(clears)!=1:raise ValueError('ambiguous joint rail clearance')
    actual={}
    for p in proof:
        key=(p['net'],p['layer']); shapes=[]
        for name in p['region_names']:
            matches=[v for v in pours if (v['net'],v['layer'],v['name'].casefold())==(key[0],key[1],name.casefold())]
            if len(matches)!=1:raise ValueError('unbound saved peer rail')
            v=matches[0]
            if v.get('ignored_paths') or len(v['groups'])!=1 or len(v['groups'][0]['paths'])!=1:
                raise ValueError('unsupported saved peer loops')
            g=to_polygon(v['groups'][0]['paths'][0])
            if g.geom_type!='Polygon' or not g.is_valid or g.is_empty or g.interiors:raise ValueError('invalid saved peer polygon')
            shapes.append(g)
        actual[key]=unary_union(shapes)
    if compatible(actual,clears.pop()):raise ValueError('actual saved peer bank clearance failed')
