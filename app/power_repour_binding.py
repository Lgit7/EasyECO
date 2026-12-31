"""Narrow proof of same-net repoured power atoms from unchanged native POUR.
Not a general non-GND allowance. Genuine physical, per-net and global strict
bounds remain in the existing finish verifier. Unknown native projection
syntax/export mapping is HOLD, not an approximation waiver.
"""
import math,json
from collections import Counter
from shapely import union_all
from shapely.geometry import Point
from finish_repour_proof import require,EPS
MM=.0254
def mm(x):return (x[0]*MM,x[1]*MM)
def near(a,b,eps):
    return len(a)==len(b)==2 and max(abs(x-y) for x,y in zip(a,b))<=eps
def segments(path,closed):
    require(path and path[0][0]=='M' and len(path[0])==3,'unknown native power cache start')
    start=point=mm(path[0][1:]);out=[]
    for i,q in enumerate(path[1:],1):
        if q[0]=='Z':
            require(closed and i==len(path)-1 and near(start,point,1e-9),'unclosed native power cache contour')
            continue
        if q[0]=='L' and len(q)==3:
            end=mm(q[1:]);require(math.dist(point,end)>1e-9,'degenerate native power cache line');out.append(('L',point,end))
        elif q[0]=='A' and len(q)==8:
            _,x,y,r,a,sweep,ex,ey=q;end=(ex*MM,ey*MM);cen=(x*MM,y*MM);radius=r*MM
            require(radius>0 and 0<abs(sweep)<330 and abs(math.dist(cen,point)-radius)<1e-8 and abs(math.dist(cen,end)-radius)<1e-8,'unsupported native power cache arc')
            expect=(cen[0]+radius*math.cos(math.radians(a+sweep)),cen[1]+radius*math.sin(math.radians(a+sweep)))
            require(near(expect,end,1e-8),'native power cache arc endpoint mismatch')
            out.append(('CCW' if sweep>0 else 'CW',point,end,cen,math.radians(sweep),radius))
        else:raise ValueError('unsupported native power cache primitive')
        point=end
    require(out and (not closed or path[-1]==['Z'] and near(point,start,1e-9)),'native power cache closure absent')
    return out
def same_stroke(gerber,seg,width,step):
    if gerber[0] not in ('L','CW','CCW'):return False
    a,b=seg[1:3];c,d=gerber[1:3];direct=near(a,c,step*.55) and near(b,d,step*.55);reverse=near(a,d,step*.55) and near(b,c,step*.55)
    if not (direct or reverse):return False
    if abs(gerber[-1]-width)>step*.55:return False
    if seg[0]=='L':return gerber[0]=='L'
    if gerber[0]=='L':return False
    if not near(seg[3],gerber[3],step*1.05):return False
    return direct and gerber[0]==seg[0] or reverse and gerber[0]!=seg[0]
def reverse_seg(q):
    if q[0]=='L':return ('L',q[2],q[1])
    return ('CCW' if q[0]=='CW' else 'CW',q[2],q[1],q[3],-q[4],q[5])
def segment_parameter(q,pt,step):
    a,b=q[1:3];tol=step*math.sqrt(2)*.55
    if q[0]=='L':
        v=(b[0]-a[0],b[1]-a[1]);d=v[0]**2+v[1]**2
        t=((pt[0]-a[0])*v[0]+(pt[1]-a[1])*v[1])/d
        if not 0<t<1 or abs(v[0]*(pt[1]-a[1])-v[1]*(pt[0]-a[0]))/math.sqrt(d)>tol:return None
        return t
    c,angle,r=q[3:6]
    if abs(math.dist(pt,c)-r)>tol:return None
    a0=math.atan2(a[1]-c[1],a[0]-c[0]);aa=math.atan2(pt[1]-c[1],pt[0]-c[0]);u=(((aa-a0) if angle>0 else (a0-aa))%(2*math.pi))/abs(angle)
    if not 0<u<1:return None
    return u
def same_region(k,native,step):
    if k[0]!='region' or len(k[1])!=1 or len(k[1][0])<4 or k[1][0][0]!=k[1][0][-1]:return False
    ring=list(k[1][0][:-1])
    for gs in (native,[reverse_seg(q) for q in reversed(native)]):
        for offset,pt in enumerate(ring):
            if not near(pt,gs[0][1],step*.55):continue
            pts=ring[offset:]+ring[:offset]+[pt];i=1;ok=True
            for seg in gs:
                t0=0.
                while i<len(pts) and not near(pts[i],seg[2],step*.55):
                    t=segment_parameter(seg,pts[i],step)
                    if t is None or t<=t0 or seg[0]!='L' and abs(seg[4])*(t-t0)>math.radians(30):ok=False;break
                    t0=t;i+=1
                if not ok or i>=len(pts) or seg[0]!='L' and abs(seg[4])*(1-t0)>math.radians(30):ok=False;break
                i+=1
            if ok and i==len(pts):return True
    return False
def cache_witness(gerber_ops,cache,pour,step):
    # Known exporter: each positive solid cache contour yields one region
    # and contour strokes at the native pour fineness; stroke cache paths
    # use their own native width. Require exact region/edge multiset and
    # every real atom uniquely mapped, not just location in the power root.
    require(pour.get('pourType',{}).get('pourType')=='SOLID' and pour.get('keepIsland') is False,'unsupported native power pour mode')
    fineness=pour['pourType'].get('fineness');require(type(fineness) in (int,float) and .04<=fineness*MM<=1,'invalid native power outline brush')
    expected=[]
    require(cache.get('category')=='cached' and cache.get('groups'),'missing exact native power cache groups')
    for group in cache['groups']:
        require(group.get('mode') in ('solid','stroke') and len(group.get('paths',[]))==1,'unsupported multi-contour native power cache')
        if group['mode']=='solid':
            require(group.get('width')==0,'mixed native fill/stroke parameters')
            seg=segments(group['paths'][0],True);expected.append(('region',seg))
            expected.extend(('stroke',q,fineness*MM) for q in seg)
        else:
            width=group.get('width');require(type(width) in (int,float) and .04<=width*MM<=1,'invalid native cache stroke width')
            expected.extend(('stroke',q,width*MM) for q in segments(group['paths'][0],False))
    actual=list(gerber_ops);require(len(actual)==len(expected),'power cache/Gerber primitive inventory differs')
    used=set()
    for atom in actual:
        matches=[i for i,p in enumerate(expected) if (same_region(atom,p[1],step) if p[0]=='region' else same_stroke(atom,p[1],p[2],step))]
        require(len(matches)==1 and matches[0] not in used,'changed power CAM primitive not uniquely emitted by its same-ID native cache')
        used.add(matches[0])
    require(len(used)==len(expected),'native power cache primitive missing in actual export')
    return dict(actual_atoms=len(actual),native_cache_atoms=len(expected),filled_groups=sum(x[0]=='region' for x in expected),native_geometry_bound='all solid contours via monotonic exact source segment/analytic arc points; all stroke endpoints, direction, center and active width; no manufactured clearance threshold changed')

def native_pairs(source,target,aobj):
    from pcb_review import inspect_project
    from native import records
    from skill_finish_exec import object_sha
    from skill_copper_stage import region_model
    boards=[inspect_project(index)[2] for index in (source,target)]
    tables=[]
    for b in boards:
        rows=list(records(b,'PCB'));q={(t,i):o for t,i,o in rows}
        require(len(q)==len(rows),'ambiguous native same-ID pour records');tables.append(q)
    old,new=tables
    old_defs={i:o for (t,i),o in old.items() if t=='POUR'};new_defs={i:o for (t,i),o in new.items() if t=='POUR'}
    require(old_defs==new_defs and old_defs and all(aobj.get(('POUR',i))==o for i,o in old_defs.items()),'fixed native POUR definitions changed')
    cache_tables=[]
    for table in tables:
        caches={}
        for (t,i),o in table.items():
            if t!='POURED':continue
            k=json.loads(i);require(isinstance(k,list) and len(k)==2 and k[0]=='POURED' and k[1] in old_defs and k[1] not in caches,'unknown native POURED parent')
            require(set(o)=={'pourFill'} and isinstance(o['pourFill'],list) and o['pourFill'],'empty or unsupported native cache')
            caches[k[1]]=dict(id=i,body=o,sha256=object_sha(o))
        require(set(caches)==set(old_defs),'native definition/cache inventory differs')
        cache_tables.append(caches)
    oldc,newc=cache_tables;scope={}
    for id,pour in old_defs.items():
        key=(pour.get('netName'),pour.get('layerId'))
        require(key[0] and key[1] in (1,2) and key not in scope,'ambiguous multiple native pours for same root/layer')
        v=[oldc[id],newc[id]]
        require(aobj.get(('POURED',v[0]['id']))==v[0]['body'],'source and bound native cache differ')
        scope[key]=dict(parent=id,pour=pour,cache=v,changed=v[0]['sha256']!=v[1]['sha256'])
    return scope,[region_model(b)[0] for b in boards]
def unique_owners(ops,root):
    from finish_gerber_bounds import shape
    from shapely import prepare
    guards={k:v.buffer(EPS*2,quad_segs=1) for k,v in root.items()}
    for g in guards.values():prepare(g)
    owners={}
    for key in ops:
        _,hi=shape(key)
        own=[k for k,g in guards.items() if g.covers(hi)]
        require(len(own)==1,'changed or candidate Copper atom does not belong to one anchored root')
        owners[key]=own[0]
    return owners
def rounded_native_plan(path):
    from skill_copper_stage import path_commands,geom_commands
    commands=path_commands(path)
    require(all(c[0] in ('M','L','Z') for c in commands),'nonlinear generated power corridor unsupported')
    return geom_commands([[c[0],*[round(v,4) for v in c[1:]]] if c[0]!='Z' else ['Z'] for c in commands])
def prove_neck(plan_root,root_shapes,objects,route_rows,minimum):
    from finish_gerber_bounds import stroke
    pts={o['name']:Point(*o['center']) for o in objects}
    anchors=[pts[name] for name,net in plan_root]
    route_segments=[(a,b) for p in route_rows for a,b in zip(p,p[1:]) if math.dist(a,b)>1e-9]
    require(route_segments and anchors and .3<=minimum<=5,'explicit real current route absent')
    # Lower envelopes are guaranteed existing copper. A circumscribed
    # regular-polygon radius n/2 sweep entirely in the lower envelope proves
    # a continuous full-width course along the actual immutable route, not
    # merely a sampled point or an optimistic eroded blob.
    witness=union_all([stroke(tuple(a),tuple(b),minimum+EPS*4,True) for a,b in route_segments])
    from shapely.ops import unary_union
    from shapely.geometry import LineString
    course=unary_union([LineString([a,b]) for a,b in route_segments])
    require(all(course.distance(q)<1e-8 for q in anchors),'real power anchors absent from same-layer centreline')
    result=[]
    for root in root_shapes:
        require(root.covers(witness),'actual power lower copper does not sustain required full-width route')
        radius=(minimum/2+EPS)/math.cos(math.pi/(2*128))
        core=root.buffer(-radius,quad_segs=128)
        pieces=[core] if core.geom_type=='Polygon' else list(core.geoms) if core.geom_type=='MultiPolygon' else []
        ok=[q for q in pieces if all(q.covers(x) for x in anchors)]
        require(len(ok)==1,'actual conservative lower-width core does not connect all declared anchors')
        result.append(dict(connected_all_anchors=True,minimum_width_proven_mm=minimum,core_components=len(pieces),anchor_core_area_mm2=ok[0].area,route_witness_area_mm2=witness.area))
    return result
def bind_changed_power(source,target,aobj,policy,outline,layer,roots,ao,bo,local,items,objects,ground,step):
    from skill_finish_exec import repour_locality_radius
    from pcb_review import inspect_project
    from skill_copper_stage import geom_commands
    from power_copper import power_specs,digest
    scopes,models=native_pairs(source,target,aobj)
    raw=[Counter(k for s,k in v if s=='Copper') for v in (ao,bo)]
    changes=[raw[0]-raw[1],raw[1]-raw[0]]
    owners=[unique_owners(d,roots[i]) for i,d in zip((1,3),changes)]
    all_owners={next(iter(k))[1] for vs in owners for k in vs.values()}
    # Every changed Copper source (including old GND-only case) must have
    # the actual uniquely bound native same-ID changed cache on this layer.
    for net in all_owners:
        row=scopes.get((net,layer));require(row and row['changed'],'changed Copper without its unique native same-ID repour cache')
        require(all(len([k for k in root if next(iter(k))[1]==net])==1 for root in roots),'changed native pour not a unique anchored net root')
    powers=all_owners-{ground}
    proof={};per_root=[]
    # Retain original total area upper bound, and additionally check each
    # actual physical root independently; never add independent layer/root
    # budgets in order to bypass the unchanged total guard.
    totals=[0.,0.]
    for k in roots[0]:
        n=next(iter(k))[1];a0,a1,b0,b1=[v[k] for v in roots]
        ga=b1.difference(a0).difference(local).area;lo=a1.difference(b0).difference(local).area
        require(ga+5e-7<=.0005 and lo+5e-7<=.0005,'per-root outside taper clearance exceeds original area budget')
        totals[0]+=ga;totals[1]+=lo
        per_root.append(dict(net=n,anchors=sorted(name for name,net in k),outside_gain_upper_mm2=ga,outside_loss_upper_mm2=lo))
    require(all(v+5e-7<=.0005 for v in totals),'sum of per-root outside bounds exceeds original area budget')
    if powers:
        # Only one explicit, confirmed routed corridor is supported by this
        # narrow adapter. Fixed/compact/multinet other designs retain HOLD.
        plans=policy.get('power_copper_plan')
        require(len(powers)==1 and isinstance(plans,list) and len(plans)==1 and isinstance(plans[0],dict),'unrecognized non-ground repour scope')
        pl=plans[0];net=next(iter(powers));require(pl.get('net')==net and pl.get('layer')==layer and net!=ground,'unapproved power net or layer changed')
        aa=pl.get('anchors');require(isinstance(aa,list) and len(aa)>=2 and all(isinstance(a,list) and len(a)==2 and all(isinstance(v,str) and v for v in a) for a in aa) and len({tuple(a) for a in aa})==len(aa),'missing explicit actual power anchors')
        keys=frozenset((a+'.'+b,net) for a,b in aa);actual_keys=[k for k in roots[0] if next(iter(k))[1]==net]
        require(actual_keys==[keys] and all(any(o['name']==n and o['net']==net and o['kind']=='PTH' and o['supported'] and layer in o['layers'] for o in objects) for n,_ in keys),'explicit plan is not the complete actual anchored PTH power root')
        row=scopes[net,layer];specs,plans_proof=power_specs(source,policy,outline,[])
        require(len(specs)==len(plans_proof)==1,'not a unique actual native corridor plan')
        spec,pr=specs[0],plans_proof[0]
        require(pr['strategy']=='routed_corridor' and spec['net']==net and spec['layer']==layer and spec['name'].casefold()==row['pour']['name'].casefold() and {(v['ref']+'.'+v['pin'],net) for v in pr['anchors']}==set(keys),'unproved native power corridor or fixed-bank strategy')
        defs=[v for v in models[0]['objects'] if v['category']=='pour' and v['id']==row['parent']]
        require(len(defs)==1 and len(defs[0]['groups'])==1 and len(defs[0]['groups'][0]['paths'])==1 and rounded_native_plan(spec['path']).equals(geom_commands(defs[0]['groups'][0]['paths'][0])),'actual fixed native power polygon not exact authorized corridor after 4-place native serialization')
        from finish_gerber_bounds import shape
        from shapely import prepare
        cache_evidence=[]
        for seq,i,native in zip(raw,(1,3),models):
            gr=roots[i][keys].buffer(EPS*2,quad_segs=1);prepare(gr)
            atoms=[k for k,count in seq.items() if gr.covers(shape(k)[1]) for _ in range(count)]
            cc=[o for o in native['objects'] if o['category']=='cached' and o['parent_id']==row['parent'] and o.get('net')==net and o.get('layer')==layer]
            require(len(cc)==1,'actual power cache does not bind same native parent')
            cache_evidence.append(cache_witness(atoms,cc[0],row['pour'],step))
        a0,a1,b0,b1=[r[keys] for r in roots]
        same_shapes=[x['geometry'] for x in items if x['net']==net and x['layer']==layer]
        require(bool(same_shapes),'no declared same-net power taper locality')
        radius=repour_locality_radius(inspect_project(source)[2],policy)['radius_mm']
        same=union_all(same_shapes).buffer(radius)
        add=b1.difference(a0);loss=a1.difference(b0)
        gain_out=add.difference(same).area;loss_out=loss.difference(same).area
        require(gain_out+5e-7<=.0005 and loss_out+5e-7<=.0005,'actual power change outside own authorized taper locality')
        neck=prove_neck(keys,(a0,b0),objects,pr['route_polylines'],pl['min_neck_mm'])
        proof=dict(net=net,layer=layer,actual_native_pour_id=row['parent'],before_cache_sha256=row['cache'][0]['sha256'],after_cache_sha256=row['cache'][1]['sha256'],bound_power_plan_sha256=digest(pl),anchors=sorted([name for name,_ in keys]),before_after_cache_geometry=cache_evidence,actual_generated_native_corridor_exact=True,curve_and_stroke_ownership='unique physical rooted CAD/CAM atoms, not net label alone',power_gain_upper_mm2=add.area,power_loss_upper_mm2=loss.area,power_own_locality_gain_upper_mm2=gain_out,power_own_locality_loss_upper_mm2=loss_out,actual_min_width_before_after=neck,scope='same exact native routed copper corridor; original geometric width proof only, no bank/thermal/load approval')
    return dict(changed_owners=[dict(sorted(Counter(next(iter(k))[1] for a,k in o.items() for _ in range(changes[i][a])).items())) for i,o in enumerate(owners)],same_id_native_cache_parents={n:scopes[n,layer]['parent'] for n in sorted(all_owners)},power_corridor_proof=proof,each_root_outside=per_root,total_root_outside_gain_upper_mm2=totals[0],total_root_outside_loss_upper_mm2=totals[1])
