"""Explicit power-pour and component-relative prohibition policy.

No current rating, thermal/EMI or vendor recommendation is inferred; every
plan is bounded to real native networks and candidate geometry.
"""
import math,json,hashlib
from collections import defaultdict
from shapely.geometry import Point,box,LineString,Polygon
from shapely.affinity import rotate,translate,scale
from shapely.ops import unary_union
from native import records,read
from pcb_review import inspect_project
from pcb_visual import collect_visual
from region_preview import collect_regions,path_commands
MM=.0254
FLAGS={'TRACK':5,'VIA':3,'POUR':7,'FILL':6}
NATIVE_FLAGS={'TRACK':'TRACK','VIA':'VIA','POUR':'COPPER','FILL':'FILL'}
EPS=.005
def fail(msg):raise ValueError(msg)
def finite(x):return type(x) in (float,int) and math.isfinite(x)
def text(x):return isinstance(x,str) and bool(x.strip())
def digest(o):return hashlib.sha256(json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def check_keepout_plan(policy):
    raw=policy.get('keepout_plan',[])
    if not isinstance(raw,list):fail('keepout_plan must be a list')
    seen=set()
    for p in raw:
        if not isinstance(p,dict) or set(p)!={'ref','layers','flags','margin_mm','rationale','evidence'}:fail('keepout_plan requires ref/layers/flags/margin_mm/rationale/evidence')
        if not all(text(p[k]) for k in ('ref','rationale','evidence')):fail('keepout rationale or evidence missing')
        ls=p['layers'];fs=p['flags'];m=p['margin_mm']
        if not isinstance(ls,list) or not ls or any(type(l)!=int or l not in (1,2) for l in ls) or len(set(ls))!=len(ls):fail('unsupported keepout layers')
        if not isinstance(fs,list) or not fs or any(not isinstance(f,str) or f not in FLAGS for f in fs) or len(set(fs))!=len(fs):fail('unsupported keepout flags')
        if not finite(m) or not 0<=m<=3:fail('keepout margin outside supported geometry')
        for l in ls:
            if (p['ref'],l) in seen:fail('duplicate keepout ref/layer')
            seen.add((p['ref'],l))
    return raw
def resolve_keepouts(index,policy):
    raw=check_keepout_plan(policy)
    if not raw:return []
    _,_,board,_=inspect_project(index)
    from skill_copper_stage import geom_commands,region_model
    rm,outline=region_model(board);active=set(rm['copper_layers'])
    parts=read(index)['parts'];vis,_=collect_visual(board,parts)
    if vis['omitted'] or vis['missing_footprints']:fail('keepout body/footprint geometry unavailable')
    out=[]
    for p in raw:
        ref=p['ref'];part=parts.get(ref);fp=vis['footprint_bindings'].get(ref)
        if not part or not fp or not set(p['layers'])<=active:fail('keepout unknown component, footprint or layer: '+ref)
        shapes=[]
        for v in vis['footprints'][fp]:
            if v.get('category')!='body':continue
            for cmds in v['paths']:
                # body outline closed by documented footprint polygon; no uncertain arc approximation
                if v.get('source_type') not in ('POLY','FILL') or any(c[0] not in ('M','L','Z','R') for c in cmds):fail('unsupported body construction '+ref)
                if cmds[0][0]!='R' and cmds[-1][0]!='Z' and cmds[-1][1:]!=cmds[0][1:]:fail('open body outline '+ref)
                shapes.append(geom_commands(cmds))
        if not shapes:fail('native component body absent: '+ref)
        geom=unary_union(shapes)
        if part['layerId']==2:geom=scale(geom,xfact=1,yfact=-1,origin=(0,0))
        geom=rotate(geom,part['angle'],origin=(0,0))
        geom=translate(geom,part['x']*MM,part['y']*MM)
        region=box(*geom.bounds).buffer(p['margin_mm'],join_style=2)
        if not outline.covers(region):fail('keepout extends beyond board '+ref)
        for layer in p['layers']:
            # A complete footprint-area prohibition cannot silently forbid its
            # own required same-side pad entry/exit. Need explicit gap polygon.
            if layer==part['layerId'] and set(p['flags'])&{'TRACK','VIA','POUR','FILL'}:
                fail('same-side whole body prohibition requires explicit pad-entry exception geometry: '+ref)
            out.append(dict(ref=ref,layer=layer,layers=[layer],flags=p['flags'],bounds_mm=list(region.bounds),
                            rationale=p['rationale'],evidence=p['evidence'],footprint=fp,
                            geometry='conservative world bbox from native component layer48'))
    return out
def derive_route_keepouts(index,policy):
    out=[]
    for r in resolve_keepouts(index,policy):
        fs=set(r['flags'])
        if bool('TRACK' in fs)!=bool('VIA' in fs):fail('router cannot distinguish track-only/via-only; unsupported policy for '+r['ref'])
        if {'TRACK','VIA'}<=fs:
            out.append(dict(rect_mm=r['bounds_mm'],layers=r['layers'],kind='keepout',label='native body keepout '+r['ref']))
    return out

def rect_path(bounds):
    a,b,c,d=bounds
    return [a/MM,b/MM,'L',c/MM,b/MM,c/MM,d/MM,a/MM,d/MM,a/MM,b/MM]
def keepout_native_specs(resolved):
    return [dict(ref=r['ref'],layer=r['layer'],flags=r['flags'],apiFlags=[FLAGS[f] for f in r['flags']],
                 bounds_mm=r['bounds_mm'],name='EasyECO_KEEP_'+r['ref']+'_'+str(r['layer']),path=rect_path(r['bounds_mm'])) for r in resolved]
def native_keepout_violations(index,resolved):
    _,_,board,_=inspect_project(index)
    rows=list(records(board,'PCB'))
    violations=[]
    for r in resolved:
        region=box(*r['bounds_mm']);layer=r['layer'];flags=set(r['flags'])
        for t,i,o in rows:
            if t=='LINE' and o.get('layerId')==layer and 'TRACK' in flags:
                g=LineString([(o['startX']*MM,o['startY']*MM),(o['endX']*MM,o['endY']*MM)]).buffer(o['width']*MM/2)
            elif t=='VIA' and 'VIA' in flags:
                g=Point(o['centerX']*MM,o['centerY']*MM).buffer(o['viaDiameter']*MM/2)
            elif t=='ARC' and o.get('layerId')==layer and 'TRACK' in flags:
                # Reject rather than silently ignore untested arc track shapes.
                fail('unsupported native ARC for keepout contact check')
            elif t in ('FILL','POLY','TEARDROP') and o.get('layerId')==layer and 'FILL' in flags:
                from skill_copper_stage import geom_commands
                raw=o.get('path')
                if t=='FILL':g=unary_union([geom_commands(path_commands(z)) for z in raw])
                elif t=='TEARDROP':g=geom_commands(path_commands(raw))
                else:fail('unsupported existing conductive POLY for fill keepout')
            else:continue
            if g.intersection(region).area>1e-7:
                violations.append(dict(ref=r['ref'],layer=layer,flags=sorted(flags),type=t,id=i,net=o.get('netName'),overlap_mm2=g.intersection(region).area))
    return violations
def read_created_keepouts(index, specs, ids, previous):
    from skill_copper_stage import geom_commands
    _,_,board,_=inspect_project(index);rows={i:o for t,i,o in records(board,'PCB') if t=='REGION'}
    if len(ids)!=len(specs) or len(set(ids))!=len(ids) or set(rows)!=set(previous)|set(ids) or set(previous)&set(ids):fail('native keepout ID/count changed')
    if any(rows[i]!=p for i,p in previous.items()):fail('existing REGION changed')
    view=collect_regions(records(board,'PCB'))
    objs={o['id']:o for o in view['objects'] if o['category']=='keepout'}
    out=[]
    for s,i in zip(specs,ids):
        v=objs.get(i)
        if not v or v['layer']!=s['layer'] or set(v['prohibit_types'])!={NATIVE_FLAGS[f] for f in s['flags']} or v['ignored_paths']:fail('native keepout flags/layer mismatch '+i)
        g=geom_commands(v['groups'][0]['paths'][0]);b=box(*s['bounds_mm'])
        if g.symmetric_difference(b).area>1e-5:fail('native keepout bounds changed')
        out.append(dict(id=i,ref=s['ref'],layer=s['layer'],flags=s['flags'],bounds_mm=s['bounds_mm'],native_sha256=digest(rows[i])))
    return out
def main_path_lines(lines,centres):
    """Use connected, noded lines to identify explicit main-current subgraph.
    Route endpoint snapping is bounded to 0.025 mm; no gap synthesis."""
    import heapq
    noded=unary_union(lines)
    geoms=[noded] if noded.geom_type=='LineString' else list(noded.geoms) if noded.geom_type=='MultiLineString' else []
    adj=defaultdict(dict)
    for g in geoms:
        coords=list(g.coords)
        for a,b in zip(coords,coords[1:]):
            aa=tuple(round(v,6) for v in a);bb=tuple(round(v,6) for v in b)
            if aa==bb:continue
            w=math.dist(aa,bb);adj[aa][bb]=w;adj[bb][aa]=w
    if not adj:fail('empty main current path')
    nodes=[]
    for c in centres:
        n=min(adj,key=lambda a:math.dist(a,c['xy']))
        if math.dist(n,c['xy'])>=.025:fail('main current pad anchor has no exact route endpoint: '+c['ref']+'.'+c['pin'])
        nodes.append(n)
    root=nodes[0];dist={root:0};prev={};pq=[(0,root)]
    while pq:
        d,a=heapq.heappop(pq)
        if d!=dist[a]:continue
        for b,w in adj[a].items():
            nd=d+w
            if nd<dist.get(b,float('inf')):
                dist[b]=nd;prev[b]=a;heapq.heappush(pq,(nd,b))
    edges=set()
    for n in nodes[1:]:
        if n not in dist:fail('main current anchors not joined by same-layer route')
        while n!=root:
            a=prev[n];edges.add(tuple(sorted((a,n))));n=a
    if not edges:fail('empty main power edge set')
    return [LineString(e) for e in sorted(edges)]

def power_specs(index,policy,outline,keepouts):
    from joint_native_banks import DRAFT,Unsupported,certify_roster,select,check_emission,missing_spacing,clearance_for_draft
    raw=policy.get('power_copper_plan',[])
    if not isinstance(raw,list) or len(raw)<2:return _power_specs(index,policy,outline,keepouts)
    _,_,board,_=inspect_project(index)
    stamp=hashlib.sha256(board.read_bytes()).digest()
    base=_power_specs(index,policy,outline,keepouts)
    native_rows=list(records(board,'PCB'))
    try:spacing=clearance_for_draft(native_rows,float(policy.get('clearance_mil',6))*MM)
    except (ValueError,TypeError,KeyError) as e:raise missing_spacing(base[1],e) from e
    try:
        from reference_ground import _names
        refs=_names(policy,'ground_nets') or _names(policy,'ground') or ['GND']
        if len(set(refs))!=1:raise Unsupported('multiple return domains require separate arbitration')
        if any(not q.get('anchors') for q in raw):raise Unsupported('explicit anchor set required for each peer rail')
        vis,_=collect_visual(board,read(index)['parts'])
        certify_roster(board,vis,native_rows,keepouts)
    except (Unsupported,ValueError) as e:
        for p in base[1]:p['peer_bank_trial']={'reason':str(e),'scope':'not promoted'}
        from peer_generation_margin import annotate_unmodified
        return annotate_unmodified(check_emission(base,spacing,str(e)),spacing,str(e))
    try:
        draft=_power_specs(index,dict(policy,clearance_mil=spacing/MM),outline,keepouts,joint=DRAFT)
    except (ValueError,RuntimeError) as e:
        if stamp!=hashlib.sha256(board.read_bytes()).digest():raise ValueError('routed input changed during joint bank trial')
        for p in base[1]:p['peer_bank_trial']={'reason':'post-route draft rejected: '+str(e),'scope':'no new promotion'}
        from peer_generation_margin import annotate_unmodified
        return annotate_unmodified(check_emission(base,spacing,str(e)),spacing,str(e))
    if stamp!=hashlib.sha256(board.read_bytes()).digest():raise ValueError('routed input changed during joint bank trial')
    selected=check_emission(select(base,draft,spacing),spacing,'post-route arbitration')
    from peer_generation_margin import apply_margin,annotate_unmodified
    from rounded_outline import rounded
    try:adjusted=apply_margin(selected,spacing,vis,native_rows,outline,policy,keepouts,rounded(native_rows))
    except (ValueError,KeyError,TypeError,RuntimeError) as e:
        adjusted=annotate_unmodified(selected,spacing,'optional margin computation declined: '+str(e))
    if stamp!=hashlib.sha256(board.read_bytes()).digest():raise ValueError('routed input changed during soft peer margin trial')
    return check_emission(adjusted,spacing,'soft peer margin arbitration; original hard clearance unchanged')

def _power_specs(index,policy,outline,keepouts,*,joint=None):
    """Explicit same-net corridor polygons from real routed centre lines.
    No whole SW fill, no guesses from unnamed nets or power names.
    """
    raw=policy.get('power_copper_plan',[])
    if not isinstance(raw,list):fail('power_copper_plan must be a list')
    if not raw:return [],[]
    _,_,board,_=inspect_project(index);rows=list(records(board,'PCB'))
    parts=read(index)['parts'];vis,_=collect_visual(board,parts)
    if vis['missing_footprints'] or vis['omitted']:fail('power pad geometry unavailable')
    model=collect_regions(rows);ls=set(model['copper_layers'])
    from rounded_outline import rounded as rounded_spec
    rounded=rounded_spec(rows)
    # Recompute physical anchor-bank candidates from the actual selected layout;
    # these are preferences only, never native or CAM proof. Existing workflow
    # remains the fallback and all later evidence is preserved.
    bank_report=None;bank_error=None
    try:
        from power_bank_realization import prepared_bank_report
        bank_report=prepared_bank_report(vis,outline,policy,keepouts,**({'rounded_outline':rounded} if rounded else {}))
    except (ValueError,KeyError,TypeError,ImportError,RuntimeError) as exc:
        bank_error=str(exc)
    seen=set();out=[];proof=[]
    for item in raw:
        if not isinstance(item,dict) or not {'net','layer','width_mm','min_neck_mm','rationale'}<=set(item) or set(item)-{'net','layer','width_mm','min_neck_mm','rationale','anchors'}:fail('power plan requires net/layer/width_mm/min_neck_mm/rationale and optional explicit anchors')
        net,l,w,n=item['net'],item['layer'],item['width_mm'],item['min_neck_mm']
        from reference_ground import declared_references
        if not text(net) or net in declared_references(policy) or type(l)!=int or l not in (1,2) or l not in ls or not text(item['rationale']) or not finite(w) or not finite(n) or not .3<=n<=w<=5:fail('invalid power corridor')
        if (net,l) in seen:fail('duplicate power corridor net/layer')
        seen.add((net,l))
        # For known switch candidates the explicit generic widening is blocked.
        topology=policy.get('power_topology',{})
        if isinstance(topology,dict):
            sensitive={v for row in topology.get('stages',[]) if isinstance(row,dict) for k,v in row.items() if k in ('switch_net','bootstrap_net','feedback_net') and isinstance(v,str)}|set(topology.get('switch_nets',[]))
            if net in sensitive:fail('switch/bootstrap/feedback copper requires dedicated review: '+net)
        if net.upper() in ('SW','LX','PH','PHASE','SW_NODE','BOOT','BST','FB'):fail('sensitive/switch copper requires dedicated review')
        lines=[LineString([(o['startX']*MM,o['startY']*MM),(o['endX']*MM,o['endY']*MM)]) for t,i,o in rows if t=='LINE' and o.get('netName')==net and o.get('layerId')==l]
        if not lines or any(g.length<1e-7 for g in lines):fail('no verified same-layer routed corridor: '+net)
        if any(t=='ARC' and o.get('netName')==net and o.get('layerId')==l for t,i,o in rows):fail('power ARC unsupported')
        centres=[]
        for p in vis['pads']:
            if not p.get('known') or p.get('net')!=net or p['layer'] not in (l,12):continue
            q=p['instance'];x,y=p['x'],p['y']
            if q['layer']==2:y=-y
            a=math.radians(q['angle'])
            x0=(q['x']+x*math.cos(a)-y*math.sin(a))*MM;y0=(q['y']+x*math.sin(a)+y*math.cos(a))*MM
            centres.append(dict(ref=p['ref'],pin=p['pin'],xy=[x0,y0],through=p["layer"]==12))
        if 'anchors' in item:
            aa=item['anchors']
            if not isinstance(aa,list) or len(aa)<2 or any(not isinstance(a,list) or len(a)!=2 or not all(text(x) for x in a) for a in aa) or len({tuple(a) for a in aa})!=len(aa):fail('malformed main current anchors '+net)
            wanted={tuple(a) for a in aa}
            centres=[c for c in centres if (c['ref'],c['pin']) in wanted]
            if {(c['ref'],c['pin']) for c in centres}!=wanted:fail('main current anchor not on actual target net/layer '+net)
            lines=main_path_lines(lines,centres)
        if len(centres)<2:fail('fewer than 2 native physical pad endpoints: '+net)
        if any(not any(g.distance(Point(c['xy']))<.025 for g in lines) for c in centres):
            fail('not all same-layer power pad endpoints mapped on route centreline: '+net)
        route=unary_union(lines)
        # Preserve the original internal cutout/keepout clearances. Apply
        # the positive generation guard only at the physical outer boundary.
        from copper_generation_margin import outer_generation_region
        allowed=outline.buffer(-policy.get('copper_plan',{}).get('edge_clearance_mm',.5),join_style=2)
        if policy.get('copper_plan') is not None:
            outer_guard=outer_generation_region(outline,policy,rounded_outline=rounded)
            if not outer_guard.covers(route) or any(not outer_guard.covers(Point(*c['xy'])) for c in centres):
                fail('positive outer copper generation guard excludes a main current anchor or route; layout re-plan needed: '+net)
            allowed=allowed.intersection(outer_guard)
        for k in keepouts:
            if k['layer']==l and 'POUR' in k['flags']:allowed=allowed.difference(box(*k['bounds_mm']))
        for e in policy.get('copper_plan',{}).get('excluded_regions_mm',[]):
            if e['layer']==l:allowed=allowed.difference(box(*e['bounds_mm']))
        from rail_bank import envelope
        g,strategy=None,None
        bank_evidence={'accepted':False,'reason':bank_error or 'no prospective bank report'}
        if bank_report:
            try:
                from power_bank_realization import foreign_route_guard,promote_bank
                q=next((x for x in bank_report['rails'] if (x['net'],x['layer'])==(net,l)),None)
                conflicts=[x for x in bank_report['conflicts'] if x['layer']==l and net in x['nets']]
                if conflicts and joint is None:
                    bank_evidence={'accepted':False,'reason':'prospective conflicting rail banks','conflicts':conflicts}
                else:
                    guard=foreign_route_guard(rows,net,l,float(policy.get('clearance_mil',6))*MM)
                    g,bank_evidence=promote_bank(q,centres,route,allowed,guard,w,n)
                    if joint is not None and conflicts and (g is not None or bank_evidence.get('reason')=='actual main-route footprint is not inside prospective bank'):
                        g=None;bank_evidence={'accepted':False,'reason':'prospective peer conflict; exact post-route re-fit required'}
                    if g is not None:strategy='prospective_anchor_bank'
                    elif (len(raw)==1 or joint is not None) and item.get('anchors') and q and (q.get('status')=='unresolved' or (q.get('status')=='geometry_supported_prospective' and (bank_evidence.get('reason')=='prospective bank conflicts with actual foreign route copper and clearance' or (joint is not None and (q.get('strategy')=='span_corridor' or bank_evidence.get('reason')=='prospective peer conflict; exact post-route re-fit required'))))) and all(pad.get('known') for pad in vis['pads']):
                        from power_bank_realization import native_pad_rectangles
                        from power_witness_bank import fit_native_pad_row_bank,physical_domain
                        pads=native_pad_rectangles(vis);clear=float(policy.get('clearance_mil',6))
                        tentative,post=fit_native_pad_row_bank(q,centres,route,allowed,guard,w,n,
                            pad_rows=pads,clearance_mil=clear,single_explicit_rail=True if joint is None else joint)
                        decision=dict(post,prior_reason=bank_evidence.get('reason'))
                        if joint is not None and tentative is None:
                            from joint_native_banks import witness_obstacles
                            decision['actual_witness_obstacles']=witness_obstacles(pads,rows,net,l,route,allowed,w,n,clear*MM)
                        if tentative is not None:
                            from shapely import wkb
                            domain=physical_domain(pads,net,l,clear,allowed,guard)
                            encoded=domain.wkb_hex
                            decoded=wkb.loads(bytes.fromhex(encoded))
                            if (not decision.get('accepted') or not decoded.is_valid or decoded.is_empty
                                    or not decoded.equals_exact(domain,0.) or not decoded.covers(tentative)):
                                raise ValueError('cannot bind full original physical mask to tentative rail bank')
                            decision['physical_domain_wkb']=encoded
                            # These five fields become visible as a single successful
                            # promotion, only after the independently recovered mask is valid.
                            g,strategy,original_domain,bank_evidence=tentative,'post_route_verified_anchor_bank',decoded,decision
                        else:bank_evidence=decision
            except (ValueError,KeyError,TypeError,RuntimeError,AttributeError) as exc:
                # No partially populated candidate may reach serialization.
                g,strategy=None,None
                bank_evidence={'accepted':False,'reason':str(exc)}
        if g is None:g,strategy=envelope(route,centres,w,allowed)
        pieces=[g] if g.geom_type=='Polygon' else list(g.geoms) if g.geom_type=='MultiPolygon' else []
        if not pieces or any(p.area<.05 or p.interiors or not p.is_valid for p in pieces):fail('power corridor requires simple non-hole polygons '+net)
        from native_region_quantization import serializable_region
        specs=[]; generated=[]; precision=[]
        allowed_rail=allowed.difference(guard) if strategy=='prospective_anchor_bank' else allowed
        if strategy=='post_route_verified_anchor_bank':allowed_rail=original_domain
        for i,p in enumerate(pieces):
            p,audit=serializable_region(p,allowed_rail,route,centres)
            if strategy=='post_route_verified_anchor_bank':
                from power_witness_bank import verify_observed_shape
                # Check actual serializer precision even when serializable_region
                # returned its original polygon and no correction was necessary.
                p=Polygon([(round(x/MM,4)*MM,round(y/MM,4)*MM) for x,y in p.exterior.coords])
                verify_observed_shape(p,original_domain,route,centres,w,n)
            generated.append(p)
            if audit:precision.append(audit)
            coords=list(p.exterior.coords)
            name='EasyECO_PWR_'+str(len(out)+1)+'_'+str(l)
            path=[coords[0][0]/MM,coords[0][1]/MM,'L']+[v/MM for pt in coords[1:] for v in pt]
            row=dict(net=net,layer=l,path=path,name=name,priority=100+len(out),lineWidth=10)
            specs.append(row);out.append(row)
        proof.append(dict(item,anchors=centres,strategy=strategy,bank_realization=bank_evidence,boundaries_mm=[list(p.exterior.coords) for p in generated],requested_area_mm2=sum(p.area for p in generated),native_grid_corrections=precision,
                          region_names=[s['name'] for s in specs],route_length_mm=sum(p.length for p in lines),
                          route_polylines=[list(p.coords) for p in lines],scope='geometry trial; current/copper thickness/thermal unverified'))
    return out,proof

def sampled_neck(geom,polylines,limit=2500):
    """Conservative local normal cross-section over real copper, not DRC/thermal.
    Includes pad entries, reports sampled location and connected-CAM width."""
    segs=[(a,b,math.dist(a,b)) for path in polylines for a,b in zip(path,path[1:]) if math.dist(a,b)>1e-7]
    if not segs or geom.is_empty:return None
    step=max(.10,sum(x[2] for x in segs)/limit)
    area_bounds=geom.bounds;span=max(area_bounds[2]-area_bounds[0],area_bounds[3]-area_bounds[1],1)+1
    worst=None;k=0
    for a,b,L in segs:
        dx=(b[0]-a[0])/L;dy=(b[1]-a[1])/L
        count=max(1,math.ceil(L/step))
        for i in range(count):
            t=(i+.5)/count;cx=a[0]+t*(b[0]-a[0]);cy=a[1]+t*(b[1]-a[1]);pt=Point(cx,cy)
            section=LineString([(cx-dy*span,cy+dx*span),(cx+dy*span,cy-dx*span)])
            cut=geom.intersection(section)
            pieces=[cut] if cut.geom_type=='LineString' else [q for q in getattr(cut,'geoms',[]) if q.geom_type=='LineString']
            vals=[q.length for q in pieces if q.distance(pt)<1e-5]
            w=max(vals,default=0)
            k+=1
            if worst is None or w<worst['width_mm']:
                worst=dict(width_mm=w,xy_mm=[cx,cy],segment=[a,b])
    return dict(worst,sample_step_mm=step,sample_count=k,method='normal cross-section sampled along actual primary route')

def assess_power(proof, net_before, net_after):
    """Erode actual connected net copper for a minimum-width corridor check.
    Conservative: every physical terminal must touch the same eroded component.
    This does not assert copper thickness, current or temperature compliance."""
    out=[]
    for p in proof:
        key=(p['net'],p['layer']);a=net_before.get(key,Polygon());g=net_after.get(key,Polygon());added=g.difference(a).area
        n=p['min_neck_mm'];core=g.buffer(-n/2)
        # Actual eroded copper root criterion; bisection estimates a
        # conservative connected-width bound (not certified current capacity).
        lo=0.;hi=n
        def connects(w):
            q=g.buffer(-w/2)
            qq=[q] if q.geom_type=='Polygon' else list(q.geoms) if q.geom_type=='MultiPolygon' else []
            return any(all(z.distance(Point(a['xy']))<=w/2+.015 for a in p['anchors']) for z in qq)
        for _ in range(10):
            mid=(lo+hi)/2
            if connects(mid):lo=mid
            else:hi=mid
        neck=sampled_neck(g,p.get('route_polylines',[]))
        planned=unary_union([LineString(q) for q in p.get('route_polylines',[])])
        # No invented geometry when using test-only abstract fixtures.
        planned=planned.buffer(p['width_mm']/2,cap_style=3,join_style=2) if not planned.is_empty and 'width_mm' in p else g
        if p.get('boundaries_mm'):planned=unary_union([Polygon(r) for r in p['boundaries_mm']])
        outside=g.difference(a).difference(planned.buffer(.01)).area
        lost=a.difference(g).area
        pieces=[core] if core.geom_type=='Polygon' else list(core.geoms) if core.geom_type=='MultiPolygon' else []
        matched=[]
        for z in pieces:
            if all(z.distance(Point(a['xy']))<=n/2+.015 for a in p['anchors']):matched.append(z)
        out.append(dict(net=p['net'],layer=p['layer'],added_mm2=added,removed_mm2=a.difference(g).area,
                        total_area_mm2=g.area,trial_min_neck_mm=n,neck_supported=bool(matched),added_supported=added>.005,added_outside_mm2=outside,
                        anchors=p['anchors'],neck_connected_lower_bound_mm=lo,sampled_cross_section=neck,status='geometry_supported' if matched and added>.005 and outside<=.005 and lost<=.005 else 'retryable_geometry',
                        caveat='erosion indicator only; no load-current, thickness or thermal claim'))
    return out

def write_native_keepouts(candidate,specs):
    """Append only documented PROHIBIT records on a copied project, then
    require native editor save/reopen and post-CAM evidence.
    Beta create() returned a primitiveId exception on the installed build.
    """
    import uuid
    from edit import Document
    from native import decode
    _,_,pcb,_=inspect_project(candidate)
    doc=Document(pcb,'PCB')
    before={(t,i):o for t,i,o in records(pcb,'PCB')}
    heads=[]
    ids=set();tickets=[]
    for raw in doc.lines:
        if not raw.strip():continue
        h,b=raw.split(b'||',1)
        h=decode(h.decode('utf-8-sig'));tickets.append(h.get('ticket',0));ids.add(h.get('id'))
        if h['type']=='DOCHEAD':heads.append(decode(b.rstrip(b'|\r\n').decode('utf8')))
    if not heads or heads[-1]['docType']!='PCB':fail('main PCB not last document')
    ticket=max(tickets);doc.prepare_append();add={};new=[]
    for spec in specs:
        ident=uuid.uuid4().hex[:16]
        if ident in ids:fail('native keepout ID collision')
        ids.add(ident);ticket+=1
        h=dict(type='REGION',ticket=ticket,id=ident)
        o=dict(partitionId='',groupId=0,layerId=spec['layer'],width=.2,prohibitType=[NATIVE_FLAGS[f] for f in spec['flags']],
               path=[spec['path']],locked=False,zIndex=-1,regionType='PROHIBIT',name='')
        doc.lines.append((json.dumps(h,separators=(',',':'))+'||'+json.dumps(o,separators=(',',':'))+'|\n').encode())
        new.append(ident);add[('REGION',ident)]=o
    pcb.write_bytes(b''.join(doc.lines))
    after={(t,i):o for t,i,o in records(pcb,'PCB')}
    if after!={**before,**add}:fail('additive REGION roundtrip mismatch')
    return new

def draft_policy(index,topology,policy):
    """Diagnostic reviewer suggestions only; no default permission/ampacity claim."""
    if not isinstance(topology,dict):return dict(power=[],keepouts=[],blockers=['missing power topology'])
    known={n for p in read(index)['parts'].values() for n in p['pins'].values() if n}
    stages=topology.get('stages',[])
    power=[];keepouts=[];seen=set()
    for row in stages:
        for k in ('input_net','output_net'):
            n=row.get(k)
            from reference_ground import declared_references
            if n and n in known and n not in seen and n not in declared_references(policy):
                seen.add(n)
                power.append(dict(net=n,role=k,component=row.get('controller'),requires=['explicit layer and local copper region','continuous/peak load','copper thickness','neck and layer transition target']))
        if row.get('kind')=='buck_graph' and row.get('inductor'):
            keepouts.append(dict(ref=row['inductor'],requires=['vendor shield/construction and keepout requirements or explicit user diagnostic restriction','layer/flags/margin','pad entry and return-path analysis']))
    blocks=[]
    if power and not policy.get('power_copper_plan'):blocks.append('power rails need explicit local copper policy; GND-only is not full Skill')
    if keepouts and not policy.get('keepout_plan'):blocks.append('inductor keepout evidence/policy not specified; do not assume full-layer copper removal')
    return dict(power=power,keepouts=keepouts,blockers=blocks,scope='read-only proposal; no authority, no electrical acceptance')
