"""Controlled saved-state repour proof for a narrow selected dual-CAM scope.

This is not primitive equality or new manufacturing tolerance. The one-time
official rebuild may change micro-geometry only when every actual saved
copper atom and its entire native definition/cache are independently mapped.
The original physical and area gates remain. No approval or edit authority.
"""
import math,json,zipfile
from pathlib import Path
from collections import Counter
from decimal import Decimal
from shapely import union_all
from shapely.geometry import Polygon,Point,LineString
from finish_repour_proof import require,hard_graph,exact_edge_lower,policy_scope,bound_drc,EPS,sha
from finish_gerber_bounds import read_ops,compare,shape,linear_contour
from power_repour_binding import (native_pairs,segments,same_stroke,same_region,unique_owners,
                                 prove_neck,rounded_native_plan,near,reverse_seg)
from derived_gerber_fs46 import exact_members,LAYER_NAMES

# Native retained fixed POUR source coordinates are serialized to four
# decimal places in mil, independently of the FS46 1nm coordinate lattice.
# Bound each corresponding source support to half a native grid (centre
# component / actual line normal displacement) and joined vertices to the
# diagonal of one grid cell. Require actual radii unchanged within the
# existing numerical geometry reserve. Then compute, not set, the sweep
# bound from the actual centres/radii/end-angle displacement.
GRID=.0001*.0254
STEP=1e-6

def line_normal(a,b):
    def d(p,q,x):
        v=(q[0]-p[0],q[1]-p[1])
        return abs(v[0]*(x[1]-p[1])-v[1]*(x[0]-p[0]))/math.hypot(*v)
    p,q=a[1:3];x,y=b[1:3]
    return max(d(p,q,x),d(p,q,y),d(x,y,p),d(x,y,q))

def phase(a,c):
    return math.atan2(a[1]-c[1],a[0]-c[0])

def unwrap(x):
    return (x+math.pi)%(2*math.pi)-math.pi

def native_segment_bound(a,b):
    require(a[0]==b[0] and a[0] in ('L','CW','CCW'),'changed paired native segment kind')
    endpoints=max(math.dist(p,q) for p,q in zip(a[1:3],b[1:3]))
    require(endpoints+EPS<=math.sqrt(2)*GRID,'native joined vertex displaced beyond one grid-cell diagonal')
    if a[0]=='L':
        n=line_normal(a,b)
        require(n+EPS<=GRID/2,'native line support displaced beyond half-grid serialization')
        return endpoints+EPS
    ca,cb=a[3],b[3];ra,rb=a[5],b[5]
    require(max(abs(x-y) for x,y in zip(ca,cb))+EPS<=GRID/2 and abs(ra-rb)<=EPS,
            'native circle support/radius changed outside serialization scope')
    start=unwrap(phase(b[1],cb)-phase(a[1],ca))
    end=start+b[4]-a[4]
    require(abs(start)<math.pi/2 and abs(end)<math.pi/2 and
            abs(unwrap(phase(b[2],cb)-phase(a[2],ca))-end)<1e-9,'changed native arc sweep/orientation')
    return math.dist(ca,cb)+abs(ra-rb)+max(ra,rb)*max(abs(start),abs(end))+EPS

def raw_stroke_bound(a,b):
    require(a[0]==b[0] and a[-1]==b[-1],'changed actual raw stroke type/aperture')
    if a[0]=='L':return max(math.dist(p,q) for p,q in zip(a[1:3],b[1:3]))+EPS
    require(a[0] in ('CW','CCW'),'unsupported actual paired stroke')
    # The Gerber arc may be anywhere within its true endpoint-radius
    # annulus at every angle. Cross extrema are a conservative radial error.
    ca,cb=a[3],b[3];A=[math.dist(x,ca) for x in a[1:3]];B=[math.dist(x,cb) for x in b[1:3]]
    sign=1 if a[0]=='CCW' else -1
    def sweep(z,c):
        require(z[1]!=z[2],'full circle raw stroke not supported')
        return sign*((sign*(phase(z[2],c)-phase(z[1],c)))%(2*math.pi))
    start=unwrap(phase(b[1],cb)-phase(a[1],ca))
    end=start+sweep(b,cb)-sweep(a,ca)
    require(abs(start)<math.pi/2 and abs(end)<math.pi/2 and
            abs(unwrap(phase(b[2],cb)-phase(a[2],ca))-end)<1e-9,'changed raw arc sweep/orientation')
    return math.dist(ca,cb)+max(abs(max(A)-min(B)),abs(max(B)-min(A)))+max(A+B)*max(abs(start),abs(end))+EPS

def cut_points(raw):
    e=set(zip(raw,raw[1:]));return {p for a,b in e if (b,a) in e for p in (a,b)}

def ring_matches(ring,seg,cuts):
    k=('region',(tuple(ring),))
    if same_region(k,seg,STEP):return True
    # Strict linear_contour separately validates exact paired horizontal /
    # vertical cuts, closed disjoint cycles, winding and no crossings.
    # The exporter may insert a cut endpoint in a tessellated chord instead
    # of the analytic arc. Such a point is not a new analytic vertex. It
    # must lie between its neighbours within one lattice-cell diagonal,
    # and never be a genuine native segment endpoint. Only exclude it
    # from the identity matching; ALL actual original vertices stay in
    # manufacture geometry and the displacement calculation.
    p=list(ring[:-1]);removed=set()
    for i,x in enumerate(p):
        if x not in cuts or any(near(x,y,STEP*.55) for q in seg for y in q[1:3]):continue
        A,B=p[i-1],p[(i+1)%len(p)]
        if A==B:continue
        l=LineString([A,B]);u=l.project(Point(x),normalized=True)
        if 0<u<1 and l.distance(Point(x))+EPS<=math.sqrt(2)*STEP:removed.add(i)
    if not removed:return False
    keep=[x for i,x in enumerate(p) if i not in removed]
    if len(keep)<3:return False
    # Recheck each omitted sequence against the final surviving chord.
    n=len(p)
    for i in removed:
        prev=(i-1)%n
        while prev in removed:prev=(prev-1)%n
        nxt=(i+1)%n
        while nxt in removed:nxt=(nxt+1)%n
        l=LineString([p[prev],p[nxt]]);u=l.project(Point(p[i]),normalized=True)
        if not 0<u<1 or l.distance(Point(p[i]))+EPS>math.sqrt(2)*STEP:return False
        succ=(i+1)%n
        if succ in removed and l.project(Point(p[succ]),normalized=True)<=u:return False
    return same_region(('region',(tuple(keep+[keep[0]]),)),seg,STEP)

def cache_geometry(model,scopes,layer):
    result={}
    for (net,L),row in scopes.items():
        if L!=layer:continue
        parent=row['parent'];pour=row['pour']
        require(pour.get('pourType',{}).get('pourType')=='SOLID' and pour.get('keepIsland') is False,'unsupported controlled cache mode')
        fineness=pour['pourType']['fineness']*.0254
        require(.04<=fineness<=1,'unknown native outline brush')
        cc=[q for q in model['objects'] if q['category']=='cached' and q['parent_id']==parent and q['net']==net and q['layer']==layer]
        require(len(cc)==1,'missing actual same-ID cache')
        strokes={};regions={}
        for j,g in enumerate(cc[0]['groups']):
            require(g['mode'] in ('solid','stroke') and g['paths'] and
                    (g['width']==0 if g['mode']=='solid' else .04<=g['width']*.0254<=1),'unknown cache group')
            solid=g['mode']=='solid';w=fineness if solid else g['width']*.0254
            rr={}
            for k,p in enumerate(g['paths']):
                seg=segments(p,solid)
                if solid:rr[k]=seg
                for i,v in enumerate(seg):strokes[(j,k,i)]=(v,w)
            if solid:regions[j]=rr
        require(bool(strokes) and bool(regions),'missing actual cache primitive inventory')
        result[net]=dict(parent=parent,strokes=strokes,regions=regions)
    return result

def map_copper(ops,root,geometry):
    raw=[k for s,k in ops if s=='Copper'];counts=Counter(raw)
    require(bool(raw) and len(raw)==len(counts),'duplicate actual copper atom')
    owners=unique_owners(counts,root)
    expected={(n,*k):(seg,w) for n,c in geometry.items() for k,(seg,w) in c['strokes'].items()}
    region_expected={(n,j):paths for n,c in geometry.items() for j,paths in c['regions'].items()}
    result={};seen=set();seen_r=set()
    for a in raw:
        key=owners[a];n=next(iter(key))[1]
        require(n in geometry,'unapproved actual copper owner')
        require(len([k for k in root if next(iter(k))[1]==n])==1,'not an entire unique rooted cache')
        if a[0]!='region':
            matches=[k for k,(seg,w) in expected.items() if k[0]==n and same_stroke(a,seg,w,STEP)]
            require(len(matches)==1 and matches[0] not in seen,'actual cache stroke not uniquely owned')
            k=matches[0];seen.add(k);result[('stroke',*k)]=a
            continue
        require(len(a[1])==1,'unknown multiple actual region contours')
        poly=linear_contour(a[1][0]);rings=[tuple(poly.exterior.coords)]+[tuple(h.coords) for h in poly.interiors]
        cuts=cut_points(a[1][0])
        # linear_contour reconstructs integer coordinate values; floats used
        # in raw read_ops and ring coordinates are the same FS46 lattice.
        ring_candidates=[]
        for k,paths in region_expected.items():
            if k[0]!=n or len(paths)!=len(rings):continue
            ids=[]
            for r in rings:
                match=[i for i,seg in paths.items() if ring_matches(r,seg,cuts)]
                if len(match)!=1:break
                ids.append(match[0])
            if len(ids)==len(paths) and len(set(ids))==len(ids):ring_candidates.append((k,ids))
        require(len(ring_candidates)==1 and ring_candidates[0][0] not in seen_r,'actual filled contour group not uniquely owned by same-ID cache')
        k,ids=ring_candidates[0];seen_r.add(k);result[('region',*k)]=(a,tuple(ids))
    require(seen==set(expected) and seen_r==set(region_expected),'missing actual native cache atom')
    return result

def pair_cache_bounds(g0,g1,m0,m1):
    require(g0.keys()==g1.keys() and m0.keys()==m1.keys(),'rebuild changed complete cache topology')
    bounds={};native_max=raw_max=0.
    for n,c in g0.items():
        d=g1[n];require(c['parent']==d['parent'] and c['strokes'].keys()==d['strokes'].keys() and
                         c['regions'].keys()==d['regions'].keys(),'changed native parent/group identity')
        for k,(a,w) in c['strokes'].items():
            b,z=d['strokes'][k];require(w==z,'native cache stroke width changed')
            v=native_segment_bound(a,b);bounds[(n,*k)]=v;native_max=max(native_max,v)
    rows=[]
    for key,a in m0.items():
        b=m1[key]
        if key[0]=='stroke':
            v=raw_stroke_bound(a,b)
            # Already uniquely bound actual raw strokes to both true CAD
            # segments by endpoint/width/centre/arc direction. Rather than
            # a global arbitrary buffer, compute a conservative raw-native
            # sweep bound on each individual paired atom; no effect on
            # independent area, graph, clearance or protected copper.
            aa,ww=g0[key[1]]['strokes'][key[2:]]
            bb,zz=g1[key[1]]['strokes'][key[2:]]
            # Raw arc centres are formed from rounded start + I/J. Endpoint
            # rounding and radial annulus uncertainty are accounted below.
            if a[0]=='L':
                budget=bounds[key[1:]]+2*STEP*math.sqrt(2)*.55+EPS
            else:
                def orient(raw,native):
                    candidates=[q for q in (native,reverse_seg(native))
                                if q[0]==raw[0] and near(q[1],raw[1],STEP*.55) and near(q[2],raw[2],STEP*.55)]
                    require(len(candidates)==1,'ambiguous actual raw/native arc orientation')
                    return candidates[0]
                aaa,bbb=orient(a,aa),orient(b,bb)
                require((aaa==aa)==(bbb==bb),'paired raw/native arc direction changed')
                def err(raw,native):
                    c=raw[3];d=native[3];r=native[5]
                    phase0=unwrap(phase(raw[1],c)-phase(native[1],d))
                    sign=1 if raw[0]=='CCW' else -1
                    span=sign*((sign*(phase(raw[2],c)-phase(raw[1],c)))%(2*math.pi))
                    phase1=phase0+span-native[4]
                    require(abs(phase0)<math.pi/2 and abs(phase1)<math.pi/2,'raw/native arc phase mismatch')
                    radii=[math.dist(x,c) for x in raw[1:3]]
                    return math.dist(c,d)+max(abs(x-r) for x in radii)+max([r]+radii)*max(abs(phase0),abs(phase1))+EPS
                budget=bounds[key[1:]]+err(a,aaa)+err(b,bbb)+EPS
            require(v<=budget+EPS,'raw stroke moves beyond actual source + Gerber projection bound')
        else:
            a,ids=a;b,ids2=b
            require(ids==ids2 and len(a[1])==len(b[1])==1 and len(a[1][0])==len(b[1][0]),
                    'changed complete filled-region correspondence')
            # Both actual cut-in/holes regions have matching native paths
            # and equal whole raw vertex count/order. Linear interpolation
            # of every edge between paired vertices bounds its entire
            # motion by max vertex distance. A point outside all swept
            # strips cannot change boundary winding, so this also bounds
            # the change of the filled region. True raw contours preserved.
            v=max(math.dist(p,q) for p,q in zip(a[1][0],b[1][0]))+EPS
            n,j=key[1:]
            budget=max(w for k,w in bounds.items() if k[0]==n and k[1]==j)+2*STEP*math.sqrt(2)*.55+2*STEP*math.sqrt(2)+EPS
            require(v<=budget,'actual filled region boundary not within derived source/sampler/bridge bound')
        raw_max=max(raw_max,v)
        rows.append(dict(owner=key[1],kind=key[0],actual_bound_mm=v,source_projection_bound_mm=budget))
    return dict(pair_count=len(rows),actual_raw_displacement_upper_mm=raw_max,native_curve_displacement_upper_mm=native_max,
                largest_bound_by_kind={k:max((r['actual_bound_mm'] for r in rows if r['kind']==k),default=0.) for k in ('stroke','region')},
                source_grid_mm=GRID,raw_coordinate_step_mm=STEP)

def compare_inventory(a,b,precision):
    # Same-precision original non-copper layers, machining, probes, README
    # and all command/active aperture topology remain exactly unchanged.
    # Only copper coordinate values may differ. Their rigorous geometry
    # proof is separate and FS46-bound, FS45 remains actual independent
    # existing-Skill compatibility export of this exact saved revision.
    from full_skill_precision_cam import words
    from copper_initial_stability import drill_semantics
    proof={}
    with zipfile.ZipFile(a) as x,zipfile.ZipFile(b) as y:
        A=x.namelist();B=y.namelist()
        require(exact_members(A) and exact_members(B) and set(A)==set(B) and not x.testzip() and not y.testzip(),'controlled archive inventory changed')
        for n in sorted(A):
            u,v=x.read(n),y.read(n)
            if n in LAYER_NAMES:
                p,q=words(u,precision),words(v,precision)
                if p==q:proof[n]=dict(meaningful_commands=len(p),equal=True);continue
                require(n in ('Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL') and len(p)==len(q),'non-copper or changed command topology')
                scope=False;diffs=[]
                for i,(r,s) in enumerate(zip(p,q)):
                    if r[0]=='literal':
                        require(r==s,'changed raw Gerber literal')
                        if r[1]=='G04 Copper Start*':scope=True
                        if r[1]=='G04 Copper End*':scope=False
                    if r!=s:
                        require(scope and r[:2]==s[:2] and r[0]=='draw' and len(r)==len(s)==3 and len(r[2])==len(s[2]),'changed non-copper command, aperture or coordinate structure')
                        diffs.append(max(abs(x-y) for x,y in zip(r[2],s[2])))
                require(not scope and diffs,'invalid changed copper scope')
                proof[n]=dict(meaningful_commands=len(p),equal=False,changed_coordinate_commands=len(diffs),max_coordinate_component_delta_mm=str(max(diffs)))
            elif n=='Drill_PTH_Through.DRL':
                require(drill_semantics(u)==drill_semantics(v),'changed physical drill commands')
                proof[n]=dict(semantic_lines=len(drill_semantics(u)),equal=True)
            else:
                require(u==v,'changed physical probe or auxiliary member')
                proof[n]=dict(byte_identical=True)
    return proof

def power_binding(source,policy,outline,scopes,model,roots,objects,layer,net):
    from power_copper import power_specs,digest
    from skill_copper_stage import geom_commands
    plans=policy.get('power_copper_plan')
    require(isinstance(plans,list) and len(plans)==1 and plans[0]['net']==net and plans[0]['layer']==layer,'changed copper not explicit power plan')
    pl=plans[0];aa=pl.get('anchors')
    require(isinstance(aa,list) and len(aa)>=2 and all(isinstance(a,list) and len(a)==2 and all(isinstance(v,str) and v for v in a) for a in aa) and len({tuple(a) for a in aa})==len(aa),'ambiguous actual power anchors')
    keys=frozenset((a+'.'+b,net) for a,b in aa)
    require([k for k in roots[0] if next(iter(k))[1]==net]==[keys],'actual complete anchored power root differs')
    sp,pf=power_specs(source,policy,outline,[])
    require(len(sp)==len(pf)==1 and pf[0]['strategy']=='routed_corridor' and sp[0]['net']==net and sp[0]['layer']==layer and sp[0]['name'].casefold()==scopes[net,layer]['pour']['name'].casefold() and {(v['ref']+'.'+v['pin'],net) for v in pf[0]['anchors']}==set(keys),'not actual authorized routed power corridor')
    defs=[v for v in model['objects'] if v['category']=='pour' and v['id']==scopes[net,layer]['parent']]
    require(len(defs)==1 and len(defs[0]['groups'])==1 and len(defs[0]['groups'][0]['paths'])==1 and
            rounded_native_plan(sp[0]['path']).equals(geom_commands(defs[0]['groups'][0]['paths'][0])),'native fixed power domain differs')
    return dict(net=net,layer=layer,parent=scopes[net,layer]['parent'],plan_sha256=digest(pl),anchors=sorted(n for n,_ in keys),
                actual_minimum_width=prove_neck(keys,(roots[0][keys],roots[2][keys]),objects,pf[0]['route_polylines'],pl['min_neck_mm']))

def check_edge(bound,edge):
    require(isinstance(bound,Decimal) and bound.is_finite() and bound>=Decimal(str(edge)),
            'actual manufacturing edge below original minimum')


def check_layer_area(metrics,per):
    def valid(value):
        return type(value) in (float,int) and math.isfinite(value) and 0<=value and value+5e-7<=.0005
    require(all(valid(metrics[k]) for k in ('uncoupled_gain_upper','uncoupled_loss_upper')),
            'zero-locality original .0005 layer area exceeded')
    for k in ('gain_upper_mm2','loss_upper_mm2'):
        require(all(valid(r[k]) for r in per),'individual root layer area exceeded')
        require(valid(sum(r[k] for r in per)),'combined root area exceeded')


def physical_root_identity(root):
    # A true physical root is the complete terminal/net set from hard_graph.
    # Do not depend on frozenset iteration or infer the net from one arbitrary
    # member without checking the entire identity.
    require(isinstance(root,frozenset) and bool(root) and
            all(type(v) is tuple and len(v)==2 and all(type(x) is str and x.strip() for x in v) for v in root),
            'unknown actual physical root identity')
    nets={n for _,n in root};names=tuple(sorted(name for name,_ in root))
    require(len(nets)==1 and len(set(names))==len(names),'ambiguous actual physical root identity')
    return next(iter(nets)),names


def canonical_per_root(rows):
    """Canonical serialization of already-proved physical root metrics only.

    No numerical recomputation, tolerance or area-budget change. A repeated
    root/terminal is not an ordering issue and must fail independently.
    """
    require(isinstance(rows,list) and bool(rows),'missing actual physical root rows')
    entries=[];seen=set();anchors_seen=set()
    for row in rows:
        require(isinstance(row,dict) and type(row.get('net')) is str and row['net'].strip()
                and isinstance(row.get('anchors'),list) and bool(row['anchors'])
                and all(type(x) is str and x.strip() for x in row['anchors']),
                'unknown physical root report identity')
        anchors=tuple(sorted(row['anchors']));key=(row['net'],anchors)
        require(len(set(anchors))==len(anchors) and key not in seen and not anchors_seen.intersection(anchors),
                'duplicate physical root or terminal identity')
        seen.add(key);anchors_seen.update(anchors)
        entries.append((key,dict(row,anchors=list(anchors))))
    return [row for _,row in sorted(entries,key=lambda v:v[0])]


def prove_stability(a,b,policy):
    # a,b are the actual independent saved-stage sides returned by
    # capture_side or verify_side, never caller-supplied nominal geometry.
    from full_skill_precision_cam import bound47,owned_cam
    from skill_finish_exec import capture_binding,_target_objects
    from skill_copper_stage import cam_capture,region_model
    from transaction import binding
    from pcb_review import inspect_project
    from native import records,read
    from layout_skill import SCRIPTS
    from copper_initial_stability import snapshot
    import sys
    side=[]
    for q in (a,b):
        m=bound47(q['meta']);rr=Path(m['raw_receipt']);raw=Path(m['raw_archive'])
        r=json.loads(rr.read_bytes())
        bound_drc(q['legacy'],q['receipt']);bound_drc(raw,r)
        require(Path(q['index']).resolve()==Path(r['new_index']).resolve() and binding(q['index'])==q['files']==r['design_files'],
                'actual side native capture/revision changed')
        require(owned_cam(q['index'],q['legacy'],q['receipt'],raw,r,rr,m['derived_dir'],m['derivation_receipt_sha256'],policy,require_same_session=True)==m['physical'],
                'actual same-revision dual CAM evidence changed')
        side.append(m)
        from local_stage_progress import checkpoint
        checkpoint('controlled-side',(rr,m['raw_receipt_sha256']),(m['review_archive'],m['derived_archive_sha256']))
    require(a['index']!=b['index'] and a['folder']!=b['folder'],'controlled rebuild cannot reuse an actual capture')
    board0=inspect_project(a['index'])[2];board1=inspect_project(b['index'])[2]
    fa,ia,ha=snapshot(board0);fb,ib,hb=snapshot(board1)
    require(fa==fb and ia==ib and read(a['index'])['parts']==read(b['index'])['parts'],'controlled rebuild changed fixed native noncache state')
    aobj={(t,i):v for t,i,v in records(board0,'PCB')}
    scopes,models=native_pairs(a['index'],b['index'],aobj)
    ground=policy.get('ground',policy.get('ground_nets'))
    require(isinstance(ground,list) and len(ground)==1 and ground==policy.get('ground_nets'),'ambiguous actual ground scope')
    ground=ground[0];model0,outline=region_model(board0);_,outline1=region_model(board1)
    require(outline.equals(outline1),'physical board outline changed')
    clear,edge=policy_scope(aobj,policy,model0)
    sys.path.insert(0,str(SCRIPTS))
    try:
        from board_preflight import track
        _,objects=_target_objects(board0,SCRIPTS)
        protected={l:[o['geometry'] for o in objects if l in o['layers']]+
                   [track(v,t) for (t,i),v in aobj.items() if t in ('LINE','ARC') and v['layerId']==l]
                   for l in (1,2)}
    finally:sys.path.remove(str(SCRIPTS))
    require(len(objects)>0 and all(o['kind']=='PTH' and o['supported'] and o['layers']=={1,2} for o in objects),
            'not exact two-layer PTH scope')
    anchors=[(o['name'],o['net'],Point(*o['center'])) for o in objects]
    legacy=compare_inventory(a['legacy'],b['legacy'],5)
    precise=compare_inventory(side[0]['review_archive'],side[1]['review_archive'],6)
    # Independent raw physical copper and all manufactured anchors; actual
    # protected loss remains exactly zero. Precise derived geometry verified
    # equal to its raw original by owned_cam, not a replaced native receipt.
    cc=[cam_capture(q['index'],m['review_archive'],policy,outline,include_nets=True) for q,m in zip((a,b),side)]
    require(all(v[0]['probe_pins']==len(objects) and not v[0]['shorts'] and not v[0]['splits'] and v[0]['via_count']==0 and all(x==0 for x in v[0]['orphan_area_mm2'].values()) for v in cc),'actual whole graph incomplete')
    report={}
    with zipfile.ZipFile(side[0]['review_archive']) as x,zipfile.ZipFile(side[1]['review_archive']) as y:
        G=x.read('Gerber_BoardOutlineLayer.GKO')
        edge_ops=read_ops(G.replace(b'G04 Rect Start*',b'G04 Track Start*').replace(b'G04 Rect End*',b'G04 Track End*'))
        for l,n in ((1,'Gerber_TopLayer.GTL'),(2,'Gerber_BottomLayer.GBL')):
            A=x.read(n);B=y.read(n);aa=read_ops(A,tagged=True);bb=read_ops(B,tagged=True)
            require(Counter(k for z,k in aa if z!='Copper')==Counter(k for z,k in bb if z!='Copper') and
                    not any(z=='TearDrop' for z,_ in aa+bb),'non-cache artwork changed in initial rebuild')
            metrics,core=compare(A,B,Polygon())
            check_layer_area(metrics,[])
            bound=min(exact_edge_lower(aa,edge_ops,outline),exact_edge_lower(bb,edge_ops,outline))
            check_edge(bound,edge)
            roots=hard_graph(core,anchors,clear,edge,outline,exact_edge=float(bound))
            per=[]
            for k in roots[0]:
                a0,a1,b0,b1=[v[k] for v in roots]
                g=b1.difference(a0).area;loss=a1.difference(b0).area
                net,root_anchors=physical_root_identity(k)
                per.append(dict(net=net,anchors=list(root_anchors),gain_upper_mm2=g,loss_upper_mm2=loss))
            check_layer_area(metrics,per)
            # Original computations and checks above are unchanged. Sort
            # only the resulting evidence for deterministic later re-read.
            per=canonical_per_root(per)
            loss=cc[0][1][l].difference(cc[1][1][l]).intersection(union_all(protected[l])).area
            require(loss==0.,'actual protected copper loss')
            g0,g1=[cache_geometry(m,scopes,l) for m in models]
            m0,m1=map_copper(aa,roots[1],g0),map_copper(bb,roots[3],g1)
            pairing=pair_cache_bounds(g0,g1,m0,m1)
            # Every truly changed actual copper primitive belongs to a
            # single authorized source cache with actual changed native
            # bytes. No arbitrary signal net or different layer.
            change=[k for k in m0 if m0[k]!=m1[k]]
            for key in change:
                require(scopes[key[1],l]['changed'],'changed CAM without changed same-ID native cache')
            non_gnd=set(g0)-{ground}
            require(len(non_gnd)<=1 and ground in g0,'unknown non-ground or missing reference cache')
            power=[power_binding(a['index'],policy,outline,scopes,models[0],roots,objects,l,net) for net in sorted(non_gnd)]
            report[str(l)]=dict(metrics=metrics,per_root=per,exact_edge_lower_mm=str(bound),required_edge_mm=edge,
                                required_foreign_clearance_mm=clear,protected_loss_mm2=loss,root_count=len(roots[0]),physical_anchors=len(anchors),
                                native_geometry_pairing=pairing,all_actual_changed_atoms=len(change),
                                changed_owners=dict(Counter(k[1] for k in change)),power=power)
            checkpoint('controlled-layer-'+str(l),*((m['review_archive'],m['derived_archive_sha256']) for m in side))
    require(all(binding(q['index'])==q['files'] and sha(m['review_archive'])==m['derived_archive_sha256'] for q,m in zip((a,b),side)),'controlled evidence changed')
    return dict(proof_kind='controlled genuine same-ID saved-state repour; NOT exact/idempotent manufacturing artwork',
                raw_legacy_command_comparison=legacy,derived_fs46_command_comparison=precise,independent_actual_layers=report,
                exact_artwork_equal=False,zero_locality_mm2=0.,original_area_budget_mm2=.0005,reserve_mm2=5e-7,
                actual_both_native_caches=[ha,hb],manufacturing_approval=False)

