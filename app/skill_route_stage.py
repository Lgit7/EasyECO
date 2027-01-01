"""Full-board staged routing, independent candidate only. No copper/DRC/release claims."""
import collections, hashlib, heapq, json, math, os, pathlib, sys, tempfile, traceback, uuid
from types import SimpleNamespace
from pathlib import Path
APP=Path(__file__).resolve().parent

sys.path.insert(0,str(APP))
from native import records,read,decode
from pcb_review import inspect_project
from transaction import binding
from output_paths import copy_project
from edit import Document,geometry
from skill_plan import skills
from pcb_visual import collect_visual
from schematic_plan import reference
from skill_router import engine
from trace_finish import corners,chamfer,bind_pth_corner,_pad_at_xy
sys.path.insert(0,str(APP.parent/'skills'/'pcb'/'scripts'/'routing'))
import dsn_rewrite,ses_import,route_accept
from shapely.geometry import Point,LineString,Polygon,box
from shapely.ops import unary_union
from shapely import affinity
MM=.0254
LAYER=('TopLayer','BottomLayer')

def save(path, obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),'utf8')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def finite(x): return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def len_track(t): return math.hypot(t['x2']-t['x1'],t['y2']-t['y1'])
def line(t): return LineString([(t['x1'],t['y1']),(t['x2'],t['y2'])])

def board_model(index,domain_policy=None):
    idx,files,pcb,pages=inspect_project(index)
    doc=Document(pcb,'PCB')
    active_pours=any(t=='POUR' and o for _,t,i,o in doc.rows)
    from static_mechanical import objects
    raw_rows=[(t,i,o) for _,t,i,o in doc.rows]
    statics,static_boxes=objects(raw_rows)
    from milled_layout import locked_cutouts,frame_validate
    fixed_mills,mills=locked_cutouts(raw_rows,require_frame=False)
    statics.update(fixed_mills)
    domain=None
    if domain_policy and len(domain_policy.get("ground_nets",[]))>1:
        from domain_layout import bind
        domain=bind(idx,domain_policy)
        statics.update({(t,i):o for _,t,i,o in doc.rows if t=="REGION" and i in domain["ids"]})
    if any(geometry(t,o) and (t!='POURED' or active_pours) and (t,i) not in statics for _,t,i,o in doc.rows):
        raise ValueError('only unrouted candidate accepted; protected existing copper must not be erased')
    parts=read(pcb)['parts']; vis,libs=collect_visual(pcb,parts); g,_,_=skills()
    if vis['missing_footprints']: raise ValueError('missing footprint')
    from mechanical_locator_geometry import envelopes as locator_envelopes
    locators=locator_envelopes(idx,parts,vis,libs,raw_rows)
    from physical_pad_binding import bind_route_atoms
    repeated=bind_route_atoms(pcb,parts,vis)
    refs=[]
    for r,p in parts.items():
        for pid,pad in libs[vis['footprint_bindings'][r]].items():
            if pad.get('specialPad') or pad['defaultPad']['padType'] not in ('RECT','OVAL','ELLIPSE'):raise ValueError('unsupported pad geometry '+r)
            x,y=g.rot(pad['centerX'],pad['centerY']*(-1 if p['layerId']==2 else 1),p['angle'])
            x+=p['x'];y+=p['y'];d=pad['defaultPad'];angle=(p['angle'] or 0)+(pad.get('padAngle',0) or 0)*(1 if p['layerId']==1 else -1)
            a,b,c,e=g.bbox_of(g.rect_poly(x,y,d['width'],d['height'],angle)); extra=math.hypot(pad.get('padOffsetX') or 0,pad.get('padOffsetY') or 0);a-=extra;b-=extra;c+=extra;e+=extra
            n=p['pins'].get(str(pad.get('num')),'')
            ls=LAYER if pad.get('layerId')==12 else (LAYER[p['layerId']-1],)
            base_shape=box(-d['width']*MM/2,-d['height']*MM/2,d['width']*MM/2,d['height']*MM/2) if d['padType']!='ELLIPSE' else affinity.scale(Point(0,0).buffer(1),d['width']*MM/2,d['height']*MM/2)
            shape=affinity.translate(affinity.rotate(base_shape,angle,origin=(0,0)),x*MM,y*MM)
            if extra:shape=shape.buffer(extra*MM)
            atom=repeated.get((r,pid));logical_pin=str(pad.get('num'));physical_pin=logical_pin
            if atom:
                if atom["logical_pin"]!=logical_pin or atom["net"]!=n or ls!=("TopLayer",) or math.dist(atom["xy_native"],(x,y))*MM>=.004:
                    raise ValueError("repeated physical route atom changed during compilation")
                physical_pin=atom["physical_pin"]
            ref=dict(net=n,des=r,num=physical_pin,layers=ls,pad_shape=shape,poly=[(a*MM,b*MM),(c*MM,b*MM),(c*MM,e*MM),(a*MM,e*MM)],center=(x*MM,y*MM),bbox=(a,b,c,e))
            if atom:ref.update(logical_num=logical_pin,physical_pad_uuid=pid,physical_atom_receipt=atom)
            if not vis['omitted']:
                proof=bind_pth_corner(ref,vis['footprint_bindings'][r],pid,pad)
                if proof is not None:ref['pth_corner']=proof
            refs.append(ref)
    from rounded_outline import one as board_outline,rounded as rounded_spec
    spec=board_outline(raw_rows)
    bounds=tuple(spec['bounds_mil']);rounded=rounded_spec(raw_rows)
    if rounded and (mills or domain):raise ValueError('combined rounded outline/milling/electrical domain unsupported')
    statics,static_boxes=objects(raw_rows,bounds)
    from mechanical_locator_geometry import boxes as locator_boxes
    static_boxes.extend(locator_boxes(locators,bounds,rounded))
    frame_validate(mills,bounds)
    if domain:
        clear=float(domain_policy.get("clearance_mil",6))
        for r in refs:
            z=domain["zones"].get(domain["owners"].get(r["net"]))
            if not z or min(r["bbox"][0]-z[0],r["bbox"][1]-z[1],z[2]-r["bbox"][2],z[3]-r["bbox"][3])<clear-1e-6:
                raise ValueError("actual route pad crosses explicit domain "+r["des"])
    if len({(p["des"],p["num"]) for p in refs})!=len(refs):raise ValueError("unbound duplicate physical route endpoint")
    if sum("physical_pad_uuid" in p for p in refs)!=len(repeated):raise ValueError("repeated physical route atom coverage mismatch")
    counts=collections.Counter(p['net'] for p in refs)
    nets=sorted(n for n,c in counts.items() if n and c>1 and n.upper() not in ('NC','N/C') and not n.startswith('NoNet'))
    ref=reference(idx,parts)
    result=dict(idx=idx,pcb=pcb,parts=parts,files=files,refs=refs,bounds=bounds,static_mechanical=static_boxes,mechanical_locators=locators,milled_cutouts=mills,nets=nets,counts=counts,source_verified=ref['passed'],blocked=ref['blocked'],fallback=vis['device_fallback'])
    if rounded:result['rounded_outline']=rounded
    return result

def normalize_policy(raw, m):
    allowed={'route_paths','route_engine','critical_nets','critical_pairs','priority','widths','width_mil','clearance_mil','route_layers','ground','ground_nets','zones','reserved_corridors','mechanical_keepouts','net_layers','route_probe','edge_mil','max_short_segments','max_detour_ratio','max_critical_length_mm','max_critical_vias','defer_ground','allow_unverified_source_preview'}
    # Context policy may have additional layout fields, but unknown route constraints are never silently applied.
    unknown={k for k in raw if k not in allowed}
    if unknown:raise ValueError('unsupported routing policy fields: '+str(sorted(unknown)))
    p=dict(raw); nets=set(m['nets'])
    mode=p.get("route_engine","specified" if "route_paths" in p else "freerouting")
    if mode not in ("specified","hybrid","freerouting") or ("route_paths" in p)!=(mode!="freerouting"):
        raise ValueError("指定路径与布线模式不一致")
    p["route_engine"]=mode
    p.setdefault('critical_nets',[]); p.setdefault('priority',[]); p.setdefault('widths',{}); p.setdefault('width_mil',6);p.setdefault('clearance_mil',6);p.setdefault('route_layers',[1,2]);p.setdefault('ground_nets',p.get('ground',['GND']));p.setdefault('edge_mil',16);p.setdefault('net_layers',{});p.setdefault('critical_pairs',[]);p.setdefault('zones',[]);p.setdefault('reserved_corridors',[]);p.setdefault('mechanical_keepouts',[]);p.setdefault('defer_ground',False)
    if not p['critical_nets'] or not set(p['critical_nets'])<=nets:raise ValueError('critical nets must be actual multi-pad nets; explicit critical set required')
    if p['route_layers']!=[1,2]:raise ValueError('only explicit two-layer routing currently supported')
    if p['defer_ground']:raise ValueError('deferring ground needs real plane, not implemented in this routing stage')
    for k in ('priority','ground_nets'):
        if not set(p[k])<=nets:raise ValueError('unknown net in '+k)
    if not set(p['widths'])<=nets or not set(p['net_layers'])<=nets:raise ValueError('unknown width/layer net')
    if any(not finite(v) or v<=0 for v in [p['width_mil'],p['clearance_mil'],p['edge_mil'],*p['widths'].values()]):raise ValueError('invalid numeric rule')
    if any(not ls or not set(ls)<={1,2} for ls in p['net_layers'].values()):raise ValueError('invalid net layer restriction')
    if any(not finite(p[k]) or p[k]<0 for k in ('max_short_segments','max_detour_ratio','max_critical_length_mm','max_critical_vias') if k in p):raise ValueError('invalid metric limit')
    if set(m['blocked'])&nets:raise ValueError('conflicting nets require correction before routing: '+str(m['blocked']))
    if not m['source_verified'] and not p.get('allow_unverified_source_preview'):raise ValueError('schematic crosscheck unresolved; only explicitly requested diagnostic preview can route')
    rects=[]
    for k in ('reserved_corridors','mechanical_keepouts','zones'):
        for entry in p[k]:
            if not isinstance(entry,dict) or set(entry)-{'rect_mm','layers','kind','nets','label'}:raise ValueError('unsupported '+k+' geometry; use rect_mm/layers/kind/nets/label')
            d=dict(entry); coords=d.get('rect_mm',[]);ls=d.get('layers',[1,2]); kind=d.get('kind','keepout' if k!='zones' else None)
            if len(coords)!=4 or not all(finite(v) for v in coords) or coords[0]>=coords[2] or coords[1]>=coords[3] or not ls or not set(ls)<={1,2}:raise ValueError('invalid rect/layer')
            if kind not in ('keepout','allowed_zone'):raise ValueError('unknown zone constraint')
            if kind=='allowed_zone' and (not d.get('nets') or not set(d['nets'])<=nets):raise ValueError('allowed_zone requires known nets')
            if kind=='keepout' and d.get('nets'):raise ValueError('net-specific keepout not supported; cannot silently ignore')
            rects.append(dict(d,kind=kind,layers=ls))
    from static_mechanical import route_keepouts
    fixed=m.get('static_mechanical',[])
    rects.extend(route_keepouts([q for q in fixed if q.get('kind')!='mechanical_locator']))
    from mechanical_locator_geometry import route_obstacles
    locator_masks=route_obstacles(fixed,p['clearance_mil'])
    for item in locator_masks:
        region=box(*item['rect_mm'])
        if any(box(*(v*MM for v in r['bbox'])).intersects(region) for r in m['refs']):
            raise ValueError('actual electrical pad enters fixed mechanical locator clearance '+item['label'])
    rects.extend(locator_masks)
    if m.get('milled_cutouts'):
        from milled_layout import protected_boxes,validate_route_pads
        fixed=protected_boxes(m['milled_cutouts'],m['bounds'],p['mechanical_keepouts'],p['edge_mil']*MM)
        validate_route_pads(m['refs'],fixed)
        # The same explicit both-layer rectangle is already in rects; route
        # solver and physical track/via metrics enforce it without duplicate geometry.
    if m.get('rounded_outline'):
        from rounded_outline import corner_keepouts,box_inside
        rounded=m['rounded_outline']
        # Electrical pads must keep the requested route edge; non-electrical
        # mechanical atoms still must lie within real board material.
        if any(not box_inside(rounded,r['bbox'],p['edge_mil'] if r['net'] else 0.) for r in m['refs']):
            raise ValueError('actual electrical pad or mechanical hole crosses rounded board edge')
        if any(not box_inside(rounded,q['box']) for q in m.get('static_mechanical',[]) if q.get('kind')!='mechanical_locator'):
            raise ValueError('fixed mechanical keepout crosses rounded board edge')
        rects.extend(corner_keepouts(rounded,p['edge_mil']*MM))
    p['rectangles']=rects
    for pair in p['critical_pairs']:
        if set(pair)!={'net','from','to'} or pair['net'] not in p['critical_nets']:raise ValueError('critical pair invalid')
        if any(len(pair[q])!=2 or not any(r['des']==pair[q][0] and r['num']==str(pair[q][1]) and r['net']==pair['net'] for r in m['refs']) for q in ('from','to')):raise ValueError('critical pair endpoint does not exist on named net')
    return p

def build_dsn(m,p,selected,protected=(),margin_mil=.1):
    nets=collections.defaultdict(list); pins=[]; stacks=[]; refs=m['refs']; alias={n:'N'+str(k) for k,n in enumerate(m['nets'])};selected=list(dict.fromkeys(selected))
    for k,r in enumerate(refs):
        a,b,c,d=r['bbox'];cx,cy=(a+c)/2,(b+d)/2;dx,dy=(c-a)/2,(d-b)/2
        shapes=' '.join(f'(shape (rect {l} {-dx:.5f} {-dy:.5f} {dx:.5f} {dy:.5f}))' for l in r['layers'])
        stacks.append(f'(padstack ps{k} {shapes} (attach off))');pins.append(f'(pin ps{k} p{k} {cx:.5f} {cy:.5f})');nets[r['net']].append(f'board-p{k}')
    width=p['width_mil'];clear=p['clearance_mil'];x,y,u,v=m['bounds'];edge=p['edge_mil'];x+=edge;y+=edge;u-=edge;v-=edge
    if x>=u or y>=v:raise ValueError('edge clearance leaves no board')
    network=[];widths={}
    for n in selected:
        key=alias[n];network.append(f"(net {key} (pins {' '.join(nets[n])}))");network.append(f"(class c{key} '{key}'\n(circuit\n(use_via via_main)\n)\n(rule\n(width {width})\n(clearance {clear})\n)\n)");widths[key]=p['widths'].get(n,width)*MM
    keep=[]
    for rect in p['rectangles']:
        if rect['kind']!='keepout':continue
        a,b,c,d=[n/MM for n in rect['rect_mm']]
        for l in rect['layers']:keep.append(f'(keepout "" (rect {LAYER[l-1]} {a:.6f} {b:.6f} {c:.6f} {d:.6f}))')
    wiring=[]
    if protected:
        tracks,vias=protected
        for t in tracks:
            key=alias[t['net']]
            wiring.append(f"(wire (path {t['layer']} {t['w']/MM:.6f} {t['x1']/MM:.6f} {t['y1']/MM:.6f} {t['x2']/MM:.6f} {t['y2']/MM:.6f}) (net {key}) (type protect))")
        for o in vias:wiring.append(f"(via via_main {o['x']/MM:.6f} {o['y']/MM:.6f} (net {alias[o['net']]}) (type protect))")
    raw=f'''(pcb EasyECO (parser (host_cad EasyEDA) (host_version 3)) (resolution mil 1000)
(structure (layer TopLayer (type signal)) (layer BottomLayer (type signal))
(boundary (path signal 0 {x} {y} {u} {y} {u} {v} {x} {v} {x} {y})) (via via_main) (rule (width {width}) (clear {clear})) {' '.join(keep)})
(placement (component board (place board 0 0 front 0)))
(library (image board {' '.join(pins)}) {' '.join(stacks)}
(padstack via_main (shape (circle TopLayer 24)) (shape (circle BottomLayer 24)) (attach off)))
(network {' '.join(network)}) (wiring {' '.join(wiring)}))'''
    text,report=dsn_rewrite.rewrite(raw,dict(dsn_rewrite.DEFAULT_CONFIG,widths=widths,default_width=width*MM,clearance=(clear+margin_mil)*MM),len(selected),False)
    # Layer and allowed-zone policies are enforced independently on the actual returned geometry.
    return text,{v:k for k,v in alias.items()}

def validated_route_width_scale(text,meta):
    """Verify the unit actually declared in the routed part of this SES.
    The upstream parser reports the first declaration, commonly from placement.
    Never apply a grid from a label, a quoted string, or a different section.
    """
    import re
    token=re.compile(r'"(?:[^"\\]|\\.)*"|;[^\r\n]*|\(|\)|[^();\s"]+')
    stack=[];units=[];routes=0;route_units=[];at_root=0;malformed=False;roots=0;end=0
    for it in token.finditer(text):
        if text[end:it.start()].strip():malformed=True
        end=it.end();s=it.group(0)
        if s.startswith(";"):continue
        if s=="(":
            if not stack:roots+=1
            elif not stack[-1] or stack[-1][0]=="resolution":malformed=True
            stack.append([]);continue
        if s==")":
            if not stack:return {}
            n=stack.pop();tag=n[0] if n else None;ancestry=tuple(x[0] if x else None for x in stack)
            if not stack:at_root+=int(tag=="session")
            if tag=="routes" and ancestry==("session",):routes+=1
            if tag=="resolution":
                if len(n)!=3 or not n[1].isascii() or not n[2].isascii() or not n[2].isdecimal():
                    malformed=True;continue
                key=(n[1].lower(),int(n[2]))
                if key[1]<=0:raise ValueError("invalid SES physical resolution")
                units.append(key)
                if ancestry==("session","routes"):route_units.append(key)
            continue
        if not stack:malformed=True
        elif len(stack[-1])<4:stack[-1].append(s)
    if text[end:].strip():malformed=True
    if len(set(units))>1:raise ValueError("inconsistent SES physical resolutions in exported file")
    if stack or roots!=1 or at_root!=1 or malformed or routes!=1 or route_units!=[("mil",1000)] or not units:return {}
    return meta

def restored_ses_width(raw, requested, meta):
    """Round the requested minimum OUTWARD to this SES's verified mil/1000 grid.
    Never reduce wider routed copper or apply an unknown importer's resolution.
    Independent post-import and saved-board geometry checks are still mandatory.
    """
    if any(type(x) not in (float,int) or not math.isfinite(x) or x<=0 for x in (raw, requested)):
        raise ValueError("invalid physical trace width")
    unchanged=max(raw,requested)
    if type(meta) is not dict or meta.get("unit")!="mil" or meta.get("denominator")!=1000 or meta.get("mm_per_count")!=.0254/1000:
        return unchanged
    step=meta["mm_per_count"]
    # Preserve intentional off-grid imported widths, as well as wider on-grid routes.
    if abs(raw/step-round(raw/step))>1e-7:return unchanged
    ticks=math.ceil(math.nextafter(requested/step,-math.inf))
    return max(unchanged,ticks*step)

def solver(m,p,selected,stage,protected=(),margin_mil=.1):
    text,alias=build_dsn(m,p,selected,protected,margin_mil)
    (stage/'input.dsn').write_text(text,'ascii')
    session=engine(text);(stage/'result.ses').write_text(session,'utf8'); tracks,vias,meta=ses_import.parse_ses(session)
    meta=validated_route_width_scale(session,meta)
    for o in tracks+vias:
        if o['net'] not in alias or alias[o['net']] not in selected: raise ValueError('unexpected routed net')
        o['net']=alias[o['net']]
    for v in vias:
        if v['padstack'].strip('"')!='via_main': raise ValueError('unexpected via template')
        v['pad']=24*MM
    for t in tracks:t['w']=restored_ses_width(t['w'],p['widths'].get(t['net'],p['width_mil'])*MM,meta)
    return tracks,vias

def geometry_equal(old,new,allowed_nets):
    # Protected copper, including exact widths, must remain geometric equivalent
    for n in allowed_nets:
        for l in LAYER:
            a=[line(t).buffer(t['w']/2) for t in old[0] if t['net']==n and t['layer']==l]
            b=[line(t).buffer(t['w']/2) for t in new[0] if t['net']==n and t['layer']==l]
            if bool(a)!=bool(b):return False
            if a and unary_union(a).hausdorff_distance(unary_union(b))>0.00008:return False
        a=sorted((round(v['x'],4),round(v['y'],4),round(v['pad'],5)) for v in old[1] if v['net']==n)
        b=sorted((round(v['x'],4),round(v['y'],4),round(v['pad'],5)) for v in new[1] if v['net']==n)
        if a!=b:return False
    return True

def mst(pts):
    if len(pts)<2:return 0
    used={0};total=0
    while len(used)<len(pts):
        d,j=min((math.dist(pts[i],pts[j]),j) for i in used for j in range(len(pts)) if j not in used);used.add(j);total+=d
    return total

def pair_distance(tracks,vias,pads,net,start,end):
    # Endpoint graph, T junctions explicitly split and pad copper acts as zero-length contact.
    ts=[t for t in tracks if t['net']==net];vs=[v for v in vias if v['net']==net];ps=[p for p in pads if p['net']==net]
    ad=collections.defaultdict(list); eps=0.00015
    def node(l,x,y):return(l,round(x,4),round(y,4))
    def add(a,b,d):
        ad[a].append((d,b));ad[b].append((d,a))
    ends=collections.defaultdict(set)
    for t in ts:
        l=t['layer'];ends[l].update([(t['x1'],t['y1']),(t['x2'],t['y2'])])
    for v in vs:
        for l in LAYER:ends[l].add((v['x'],v['y']))
        add(node(LAYER[0],v['x'],v['y']),node(LAYER[1],v['x'],v['y']),0)
    for t in ts:
        l=t['layer'];seg=line(t)
        if seg.length<1e-10:continue
        pts=[(seg.project(Point(x,y)),node(l,x,y)) for x,y in ends[l] if seg.distance(Point(x,y))<=eps]
        pts.sort()
        for (a,u),(b,v) in zip(pts,pts[1:]):add(u,v,b-a)
    for p in ps:
        pn=('pad',p['des'],p['num']);poly=Polygon(p['poly'])
        for t in ts:
            l=t['layer']
            if l not in p['layers']:continue
            for x,y in ((t['x1'],t['y1']),(t['x2'],t['y2'])):
                if poly.distance(Point(x,y))<=t['w']/2+eps:add(pn,node(l,x,y),0)
        for v in vs:
            if poly.distance(Point(v['x'],v['y']))<=v['pad']/2+eps:
                for l in p['layers']:add(pn,node(l,v['x'],v['y']),0)
    a=('pad',start[0],str(start[1]));b=('pad',end[0],str(end[1]))
    pq=[(0,a)];dist={a:0}
    while pq:
        d,u=heapq.heappop(pq)
        if d!=dist[u]:continue
        if u==b:return d
        for w,v in ad[u]:
            n=d+w
            if n<dist.get(v,math.inf):dist[v]=n;heapq.heappush(pq,(n,v))
    return None

def physical_pair_gaps(m):
    groups=collections.defaultdict(list)
    for r in m['refs']:groups[r['des']].append(r)
    result=[]
    for ref,rr in groups.items():
        if len(rr)!=2 or ref not in m.get('parts',{}):continue
        layer=LAYER[m['parts'][ref]['layerId']-1]
        if not all(layer in r['layers'] for r in rr):continue
        shapes=[r.get('pad_shape',Polygon(r['poly'])) for r in rr]
        joined=shapes[0].union(shapes[1]);gap=joined.convex_hull.difference(joined)
        if not gap.is_empty and gap.area>1e-6:result.append((ref,layer,{r['net'] for r in rr if r['net']},gap))
    return result

def actual_gap_check(m,tracks):
    result=[]
    for ref,layer,own,gap in physical_pair_gaps(m):
        for t in tracks:
            if t['layer']==layer and t['net'] not in own and gap.intersection(line(t).buffer(t['w']/2)).area>1e-6:
                result.append(dict(ref=ref,net=t['net'],layer=layer,segment=t,gap_bbox_mm=list(gap.bounds)))
    return result

def native_preflight(pcb):
    from layout_skill import SCRIPTS as root
    sys.path.insert(0,str(root))
    import board_preflight
    return board_preflight.run(pcb,None,None)

def add_gap_keepouts(p,m,refs):
    p=dict(p);new=[]
    for ref,layer,own,gap in physical_pair_gaps(m):
        if ref not in refs:continue
        # Whole conservative inter-pad corridor. No exceptions for any routed net,
        # avoiding an unsupported net-specific DSN keepout implementation.
        new.append(dict(kind='keepout',rect_mm=list(gap.bounds),layers=[LAYER.index(layer)+1],label='physical inter-pad gap '+ref))
    p['rectangles']=[*p['rectangles'],*new]
    if not new:raise ValueError('no physical gap could be derived for flagged refs')
    return p

def metrics(m,p,tracks,vias,selected):
    pads=m['refs'];clear=p['clearance_mil']*MM
    board=SimpleNamespace(tracks=tracks,vias=vias,all_pads=lambda:pads,layers={'copper':LAYER},rules={'via_pad':24*MM,'clearance':clear})
    con=route_accept.connectivity(board);viol,worst,pairs=route_accept.clearance_violations(board,report=100)
    fail=[n for n in selected if con.get(n,(0,))[0]!=1 or con[n][1]!=m['counts'][n] or not con[n][2]]
    lengths=collections.defaultdict(float); counts=collections.Counter();short=collections.Counter();layerlength=collections.defaultdict(float); non45=0
    for t in tracks:
        d=len_track(t);lengths[t['net']]+=d;layerlength[t['layer']]+=d
        if d<.10:short[t['net']]+=1
        if d>.10:
            theta=math.degrees(math.atan2(t['y2']-t['y1'],t['x2']-t['x1']))
            if abs(theta-round(theta/45)*45)>0.15:non45+=1
    for v in vias:counts[v['net']]+=1
    netstats={}
    for n in selected:
        low=mst([r['center'] for r in pads if r['net']==n])
        netstats[n]=dict(length_mm=lengths[n],via_count=counts[n],short_segments=short[n],pad_center_mst_mm=low,length_over_mst=lengths[n]/low if low else None)
    errors=[];bad_layers=[];bad_regions=[];bad_edges=[]
    a,b,c,d=m['bounds']; margin=p['edge_mil']*MM; board_edge=box(a*MM+margin,b*MM+margin,c*MM-margin,d*MM-margin)
    rounded=m.get('rounded_outline')
    if rounded:
        from rounded_outline import whole_shape_inside,box_inside
        for r in pads:
            if not box_inside(rounded,r['bbox'],p['edge_mil'] if r['net'] else 0.):
                bad_edges.append(dict(net=r['net'],kind='pad',ref=r['des'],pin=r['num']))
    for t in tracks:
        lid=LAYER.index(t['layer'])+1
        if lid not in p['net_layers'].get(t['net'],[1,2]):bad_layers.append(t)
        shape=line(t).buffer(t['w']/2)
        if rounded:
            if not whole_shape_inside(rounded,line(t),margin+t['w']/2):bad_edges.append(dict(net=t['net'],kind='track'))
        elif not board_edge.buffer(.00001).covers(shape):bad_edges.append(dict(net=t['net'],kind='track'))
        for r in p['rectangles']:
            if lid not in r['layers']:continue
            region=box(*r['rect_mm'])
            hit=(line(t).distance(region)<=t['w']/2+1e-9 if r.get('label','').startswith('mechanical-locator:') else shape.intersects(region))
            if r['kind']=='keepout' and hit:bad_regions.append(dict(net=t['net'],kind='track',region=r))
            if r['kind']=='allowed_zone' and t['net'] in r['nets'] and not region.buffer(0.00001).covers(shape):bad_regions.append(dict(net=t['net'],kind='track',region=r))
    for v in vias:
        if set(p['net_layers'].get(v['net'],[1,2]))!={1,2}:bad_layers.append(v)
        shape=Point(v['x'],v['y']).buffer(v['pad']/2)
        if rounded:
            if not whole_shape_inside(rounded,Point(v['x'],v['y']),margin+v['pad']/2):bad_edges.append(dict(net=v['net'],kind='via'))
        elif not board_edge.buffer(.00001).covers(shape):bad_edges.append(dict(net=v['net'],kind='via'))
        for r in p['rectangles']:
            region=box(*r['rect_mm'])
            hit=(Point(v['x'],v['y']).distance(region)<=v['pad']/2+1e-9 if r.get('label','').startswith('mechanical-locator:') else shape.intersects(region))
            if r['kind']=='keepout' and hit:bad_regions.append(dict(net=v['net'],kind='via',region=r))
            if r['kind']=='allowed_zone' and v['net'] in r['nets'] and not region.buffer(.00001).covers(shape):bad_regions.append(dict(net=v['net'],kind='via',region=r))
    terminal_hits=[];rangles=list(corners(tracks,vias,pads,terminal_hits));chain=[]
    for pair in p['critical_pairs']:
        if pair['net'] in selected:chain.append(dict(pair,route_length_mm=pair_distance(tracks,vias,pads,pair['net'],pair['from'],pair['to'])))
    critical=[n for n in p['critical_nets'] if n in selected];critlen=sum(lengths[n] for n in critical);critvias=sum(counts[n] for n in critical)
    gaps=actual_gap_check(m,tracks)
    if gaps:errors.append('foreign tracks cross physical two-pad gap')
    if fail:errors.append('incomplete nets')
    if viol:errors.append('cross-net clearance violation')
    if bad_layers:errors.append('actual path uses forbidden layer')
    if bad_regions:errors.append('actual copper crosses prohibited zone or leaves allowed zone')
    if bad_edges:errors.append('actual track/via copper violates board-edge rule')
    if any(t['w']+1e-8 < p['widths'].get(t['net'],p['width_mil'])*MM for t in tracks):errors.append('width below policy')
    if rangles:errors.append('unresolved right-angle candidates')
    if non45:errors.append('non-45-degree segments >0.1mm')
    if any(c['route_length_mm'] is None for c in chain):errors.append('critical chain geometry graph unresolved')
    if 'max_short_segments' in p and sum(short.values())>p['max_short_segments']:errors.append('short fragment budget exceeded')
    if 'max_detour_ratio' in p and any(a['length_over_mst'] is not None and a['length_over_mst']>p['max_detour_ratio'] for a in netstats.values()):errors.append('detour budget exceeded')
    if 'max_critical_length_mm' in p and critlen>p['max_critical_length_mm']:errors.append('critical length budget exceeded')
    if 'max_critical_vias' in p and critvias>p['max_critical_vias']:errors.append('critical via budget exceeded')
    return dict(errors=errors,selected=selected,unconnected=fail,netstats=netstats,total_length_mm=sum(lengths.values()),critical_length_mm=critlen,critical_vias=critvias,critical_chains=chain,segments=len(tracks),vias=len(vias),short_segments=sum(short.values()),short_threshold_mm=.10,non45_segments=non45,right_angles=len(rangles),right_angle_records=rangles,pth_terminal_turns=terminal_hits,gap_violations=gaps,clearance_violations=viol,min_clearance_mm=worst[0][0] if worst else None,worst_clearance_pairs=worst,edge_violations=bad_edges,layer_length_mm=dict(layerlength),layer_violations=bad_layers,region_violations=bad_regions,reference_plane='not created, not proven; bottom length is proxy only',pad_model='bounding rectangles; use native and CAM for actual geometry',connectivity=con)

def collapse_micro_stubs(tracks,vias,protected=(),pads=()):
    """Remove only a numerically tiny right-angle stub; retain all contacts and revalidate."""
    protected=set(protected);fixes=[]
    for _ in range(50):
        choice=next(((site,a,b) for site,a,b in corners(tracks,vias,pads) if site[0] not in protected and min(a[4],b[4])<.001),None)
        if choice is None:break
        (net,layer,_,_),a,b=choice;short=min((a,b),key=lambda r:r[4]);i=short[0];t=tracks[i]
        pa=(t['x1'],t['y1']);pb=(t['x2'],t['y2']);dist=math.dist(pa,pb)
        if not 0<dist<.001:break
        # Never relocate or erase a physical pad endpoint at either end of
        # a micro-stub. This conservative mutation guard grants no exemption.
        if any(_pad_at_xy(pad,q) for pad in pads for q in (pa,pb)):break
        via_sites=[q for q in (pa,pb) if any(v['net']==net and math.dist(q,(v['x'],v['y']))<1e-6 for v in vias)]
        if len(via_sites)>1:break
        def degree(q):return sum(math.dist(q,(u[f'x{k}'],u[f'y{k}']))<1e-6 for j,u in enumerate(tracks) if j!=i and u['net']==net and u['layer']==layer for k in (1,2))
        keep=via_sites[0] if via_sites else max((pa,pb),key=degree);drop=pb if keep==pa else pa
        changed=0
        for j,u in enumerate(tracks):
            if j==i or u['net']!=net or u['layer']!=layer:continue
            for k in (1,2):
                if math.dist(drop,(u[f'x{k}'],u[f'y{k}']))<1e-6:
                    u[f'x{k}'],u[f'y{k}']=keep;changed+=1
        tracks.pop(i);fixes.append(dict(net=net,layer=layer,old=[pa,pb],new=keep,removed_mm=dist,moved_endpoints=changed))
    return fixes

def append_candidate(m,out,tracks,vias):
    copy_project(m['idx'].parent,out/'project');idx=out/'project'/m['idx'].name;pcb=inspect_project(idx)[2]
    doc=Document(pcb,'PCB');doc.prepare_append();ticket=max(decode(l.split(b'||',1)[0].decode('utf-8-sig')).get('ticket',0) for l in doc.lines if l.strip())
    def add(kind,net,**kw):
        nonlocal ticket
        ticket+=1;h=dict(type=kind,ticket=ticket,id=uuid.uuid4().hex[:16]);o=dict(partitionId='',groupId=0,netName=net,locked=False,zIndex=-1,**kw)
        doc.lines.append((json.dumps(h)+'||'+json.dumps(o)+'|\n').encode())
    for t in tracks:add('LINE',t['net'],layerId=LAYER.index(t['layer'])+1,width=t['w']/MM,startX=t['x1']/MM,startY=t['y1']/MM,endX=t['x2']/MM,endY=t['y2']/MM)
    for v in vias:add('VIA',v['net'],centerX=v['x']/MM,centerY=v['y']/MM,viaDiameter=24,holeDiameter=12,viaType='NORMAL',ruleName='',unusedInnerLayers=[],topSolderExpansion=None,bottomSolderExpansion=None)
    pcb.write_bytes(b''.join(doc.lines))
    if read(pcb)['parts']!=m['parts']:raise ValueError('part/pad mapping changed')
    rows=list(records(pcb,'PCB'));actual_t=[];actual_v=[]
    for t,i,o in rows:
        if t=='LINE' and o:actual_t.append(dict(net=o['netName'],layer=LAYER[o['layerId']-1],w=o['width']*MM,x1=o['startX']*MM,y1=o['startY']*MM,x2=o['endX']*MM,y2=o['endY']*MM))
        if t=='VIA' and o:actual_v.append(dict(net=o['netName'],x=o['centerX']*MM,y=o['centerY']*MM,pad=o['viaDiameter']*MM))
    if len(actual_t)!=len(tracks) or len(actual_v)!=len(vias):raise ValueError('route readback cardinality mismatch')
    before=collections.Counter(json.dumps([t,i,o],sort_keys=True) for t,i,o in records(m['pcb'],'PCB'))
    after=collections.Counter(json.dumps([t,i,o],sort_keys=True) for t,i,o in rows if t not in ('LINE','VIA'))
    if before!=after:raise ValueError('nonrouting object changed')
    if binding(m['idx'])!=m['files']:raise ValueError('input project changed')
    return idx,actual_t,actual_v

def layout_feedback(m,attempts,selected):
    hits={};nets=collections.defaultdict(set)
    for a in attempts:
        name=a.get('name','unknown')
        for g in a.get('gap_violations',[]):
            ref,net=g['ref'],g['net'];key=(ref,net,g.get('layer',''))
            h=hits.setdefault(key,dict(ref=ref,net=net,layer=g.get('layer'),gap_bbox_mm=g.get('gap_bbox_mm'),attempts=[]))
            if name not in h['attempts']:h['attempts'].append(name)
        for g in a.get('preflight',{}).get('other_net_in_gap',[]):
            ref,net=g['ref'],g['net'];key=(ref,net,'TopLayer')
            h=hits.setdefault(key,dict(ref=ref,net=net,layer='TopLayer',gap_bbox_mm=None,attempts=[]))
            if name not in h['attempts']:h['attempts'].append(name)
        for n in a.get('unconnected',[]):nets[n].add(name)
        for g in a.get('critical_metrics',{}).get('unconnected',[]):nets[g].add(name)
    for h in hits.values():
        comp=m['parts'].get(h['ref'],{})
        h['component_xy_mm']=[comp['x']*MM,comp['y']*MM] if comp else None
        if h['gap_bbox_mm'] is None:
            h['gap_bbox_mm']=next((list(g.bounds) for r,l,_,g in physical_pair_gaps(m) if r==h['ref'] and l==h['layer']),None)
        h['affected_network_pad_endpoints']=[dict(ref=r['des'],pin=r['num'],xy_mm=list(r['center']),layers=list(r['layers'])) for r in m['refs'] if r['net']==h['net']]
    incomplete=[dict(net=n,attempts=sorted(names),pad_endpoints=[dict(ref=r['des'],pin=r['num'],xy_mm=list(r['center']),layers=list(r['layers'])) for r in m['refs'] if r['net']==n]) for n,names in sorted(nets.items())]
    actions=[]
    if hits:actions.append('move or align implicated two-pad components to create an alternate route channel outside their inter-pad corridor; do not route unrelated copper across the soldering gap')
    if nets:actions.append('group unconnected-net endpoint refs and increase adjacent route-channel width using requested trace width plus clearance; preserve connector and critical chain constraints')
    if hits or nets:actions.append('choose one independent larger or differently oriented legal layout candidate; compare real route metrics again, retain old attempt and reject incomplete geometry')
    return dict(recommended_stage='layout' if not selected else None,retry_required=bool(not selected and (hits or nets)),gap_hits=list(hits.values()),unconnected_nets=incomplete,actions=actions,maximum_additional_layout_attempts=1,selected_candidate=selected is not None,coordinate_frame='absolute native PCB mm; y negative below origin')

def route_candidate(index, output_dir, raw_policy, *, native_authority_context=None,critical_only=False,full_board=False,route_api_config_sha256=None,dot_route_plan=None,dot_authorized=False):
    if type(dot_authorized) is not bool or (dot_route_plan is not None)!=dot_authorized:
        raise ValueError("Dot full path planning requires current authorization and reviewed concrete paths")
    if dot_authorized and (not full_board or critical_only or route_api_config_sha256 is not None
                           or raw_policy.get("route_engine")!="specified"
                           or "route_paths" in raw_policy or "route_paths_pcb_sha256" in raw_policy):
        raise ValueError("Dot specified mode excludes API, predefined, traditional, hybrid, local or partial routing")
    m=board_model(index,(native_authority_context or {}).get("policy"))
    m['native_authority']=None
    if native_authority_context is not None:
        from native_authority import require_current,saved_identity
        base=Path(native_authority_context['baseline_index']); baseline_files=binding(base)
        if baseline_files!=native_authority_context['source_binding']:raise ValueError('fresh native authority baseline binding mismatch')
        proof=require_current(base,native_authority_context['native_baseline']['native_authority'])
        if saved_identity(base)[0]!=saved_identity(m['idx'])[0]:raise ValueError('candidate changed true identity/pin map after native authority')
        if {k:v for k,v in baseline_files.items() if not k.endswith('.epcb2')}!={k:v for k,v in m['files'].items() if not k.endswith('.epcb2')}:raise ValueError('source schematic/project binding changed')
        m['native_authority']=proof
        m['source_verified']=True
        m['fallback']=[]
    out=Path(output_dir).resolve()
    from output_paths import allowed_destination
    if out.exists() or not allowed_destination(m['idx'].parent,out):raise ValueError('independent output required')
    raw_policy=dict(raw_policy)
    route_evidence=None
    dot_evidence=None
    if dot_authorized:
        from directed_paths import validate_dot_route_plan
        want=list(raw_policy.get("critical_nets",[]))
        if not set(want)<=set(m["nets"]):raise ValueError("unknown requested critical network")
        proposed_policy=normalize_policy(dict(raw_policy,critical_nets=list(m["nets"]),route_paths=[]),m)
        paths,receipt,payload=validate_dot_route_plan(m,proposed_policy,dot_route_plan)
        raw_policy.update(route_paths=paths,route_paths_pcb_sha256=payload["pcb_sha256"])
        dot_evidence=dict(origin="authorized_dot",pcb_sha256=payload["pcb_sha256"],
                          layout_binding_sha256=payload["layout_binding_sha256"],
                          route_geometry_sha256=payload["route_geometry_sha256"],
                          route_paths=paths,requested_critical_nets=want,dot_receipt=receipt)
    if full_board:
        from full_route_intent import validate as validate_full_route,api_config_hash
        raw_policy=validate_full_route(raw_policy,api_fingerprint=route_api_config_sha256)
        mode=raw_policy['route_engine']
        # Full pure/direct routing must explicitly cover all multi-pad nets. The
        # former critical subset is recorded, not silently left unrouted.
        requested_critical=list(raw_policy.get('critical_nets',[]))
        if mode=="local":
            raise ValueError("本地路径需由完整流程绑定到当前布局")
        if mode=="specified":
            if not set(requested_critical)<=set(m['nets']):
                raise ValueError("unknown requested critical network")
            raw_policy["critical_nets"]=list(m["nets"])
        if route_api_config_sha256:
            import ai_service
            from directed_paths import propose
            config=ai_service.load()
            if api_config_hash(config)!=route_api_config_sha256:raise ValueError("API profile changed after authorization")
            approved_binding=sha(m['pcb'])
            planned=propose(m,normalize_policy(dict(raw_policy,route_paths=[]),m),approved_config=config)
            if binding(m['idx'])!=m['files'] or sha(m['pcb'])!=approved_binding:raise ValueError("PCB changed during route planning")
            raw_policy["route_paths"]=planned
            route_evidence=dict(origin="authorized_api",pcb_sha256=approved_binding,api_profile_sha256=route_api_config_sha256,
                                route_paths=planned,requested_critical_nets=requested_critical)
        elif mode!="freerouting":
            approved_binding=raw_policy.pop("route_paths_pcb_sha256").lower()
            if sha(m['pcb']).lower()!=approved_binding:
                raise ValueError("指定路径的 PCB 哈希与实际布局候选不符；布局变化后须重新生成路径。当前候选 SHA256="+sha(m['pcb']))
            route_evidence=dot_evidence if dot_evidence is not None else dict(origin="explicit_paths",pcb_sha256=approved_binding,
                                route_paths=raw_policy["route_paths"],requested_critical_nets=requested_critical)
        else:
            route_evidence=dict(origin="explicit_traditional",pcb_sha256=sha(m['pcb']),requested_critical_nets=requested_critical)
    elif route_api_config_sha256:
        raise ValueError("API route planning authorization is only valid for full Skill mode")
    p=normalize_policy(raw_policy,m)
    if dot_authorized and (binding(m["idx"])!=m["files"] or sha(m["pcb"])!=dot_evidence["pcb_sha256"]):
        raise ValueError("actual layout changed before Dot path execution")
    out.mkdir(parents=True)
    if route_evidence is not None:save(out/"route-plan.json",route_evidence)
    temp=out/'tmp';temp.mkdir()
    for n in ('TEMP','TMP','TMPDIR'):os.environ[n]=str(temp)
    tempfile.tempdir=str(temp)
    ordered=sorted(m['nets'],key=lambda n:(p['priority'].index(n) if n in p['priority'] else len(p['priority']),n))
    crit=[n for n in ordered if n in p['critical_nets']];rest=[n for n in ordered if n not in crit]
    attempts=[]
    original_p=p
    directed=p['route_engine']!='freerouting'
    pending=[]
    if critical_only and rest and p["route_engine"]=="specified":
        pending=rest
        rest=[]
        ordered=crit
    if directed and rest and p['route_engine']=='specified':
        raise ValueError('指定路径模式不调用自动布线，尚未覆盖网络 '+', '.join(rest))
    names=('critical-first-directed',) if directed else ('critical-first','critical-first-margin','all-at-once','critical-first-pad-gap')
    for name in names:
        p=original_p
        if name=='critical-first-pad-gap':
            refs={g['ref'] for a in attempts for g in a.get('gap_violations',[])}|{g['ref'] for a in attempts for g in a.get('preflight',{}).get('other_net_in_gap',[])}
            if not refs or any(a['name'].startswith('critical-first') and not a['errors'] for a in attempts):continue
            p=add_gap_keepouts(original_p,m,refs)
        folder=out/name;folder.mkdir()
        try:
            if name.startswith('critical-first'):
                s=folder/'critical';s.mkdir()
                if directed:
                    from directed_paths import compile_paths
                    tc,vc=compile_paths(m,p)
                    if dot_authorized:
                        from directed_paths import dot_compiled_inventory
                        dot_compiled_inventory(tc,vc)
                else:
                    tc,vc=solver(m,p,crit,s)
                    chamfer(tc,vc,m['refs'],p['clearance_mil']*MM)
                crit_check=metrics(m,p,tc,vc,crit);save(s/'metrics.json',crit_check)
                if crit_check['errors']:
                    evidence=dict(name=name,errors=crit_check['errors'],gap_violations=crit_check.get('gap_violations',[]),critical_metrics=crit_check)
                    save(folder/'failed.json',evidence);attempts.append(evidence);continue
                s2=folder/'ordinary';s2.mkdir()
                all_t,all_v=(tc,vc) if directed and not rest else solver(m,p,ordered,s2,(tc,vc),margin_mil=1.25 if name.endswith(('margin','pad-gap')) else .1)
                echo=([t for t in all_t if t['net'] in crit],[v for v in all_v if v['net'] in crit])
                echo_exact=geometry_equal((tc,vc),echo,crit)
                # Preserve original critical copper, not router's changed echo; validate merged physical copper independently.
                if not all(any(t['net']==n for t in echo[0]) for n in crit):raise ValueError('critical copper not echoed at all')
                # Freeze critical copper and independently finalize ordinary nets; clearance recheck all afterward.
                ordinary=[t for t in all_t if t['net'] not in crit];vv=[v for v in all_v if v['net'] not in crit]
                combined=[dict(t) for t in tc]+ordinary
                if ordinary:chamfer(combined,vc+vv,m['refs'],p['clearance_mil']*MM)
                tracks=tc+[t for t in combined if t['net'] not in crit];vias=vc+vv
            else:
                tracks,vias=solver(m,p,ordered,folder);chamfer(tracks,vias,m['refs'],p['clearance_mil']*MM)
            micro_fixes=collapse_micro_stubs(tracks,vias,crit if name.startswith('critical-first') else (),m['refs'])
            if dot_authorized and (binding(m["idx"])!=m["files"] or sha(m["pcb"])!=dot_evidence["pcb_sha256"]):
                raise ValueError("actual layout changed while executing Dot paths")
            idx,t,v=append_candidate(m,folder,tracks,vias)
            stats=metrics(m,p,t,v,ordered);stats.update(micro_stub_fixes=micro_fixes,name=name,project=str(idx),pcb_sha256=sha(inspect_project(idx)[2]),protected_critical=name.startswith('critical-first'),critical_first_selected=name.startswith('critical-first'))
            stats["routing_engine"]=p["route_engine"]
            if directed:
                def exact(rows,fields):
                    return sorted(tuple(round(x[k],8) if isinstance(x[k],(int,float)) else x[k] for k in fields) for x in rows if x["net"] in crit)
                for src,dst,keys in ((tc,t,("net","layer","w","x1","y1","x2","y2")),(vc,v,("net","x","y","pad"))):
                    if exact(src,keys)!=exact(dst,keys):stats["errors"].append("requested path differs on readback")
            if dot_authorized and (binding(m["idx"])!=m["files"] or sha(m["pcb"])!=dot_evidence["pcb_sha256"]):
                stats["errors"].append("actual layout changed while reading back Dot paths")
            stats['preflight']=native_preflight(inspect_project(idx)[2])
            if stats['preflight']['other_net_in_gap']:stats['errors'].append('installed PCB skill board_preflight detected foreign tracks in two-pad gap')
            stats['applied_keepouts']=p['rectangles']
            if name.startswith('critical-first'):
                stats['router_margin_mil']=1.25 if name.endswith(('margin','pad-gap')) else .1
                stats['protected_echo_exact']=echo_exact
                stats['protected_original_merged_exact']=geometry_equal((tc,vc),(t,v),crit)
                if not stats['protected_original_merged_exact']:stats['errors'].append('original critical copper changed in final PCB readback')
            save(folder/'metrics.json',stats);attempts.append(stats)
        except (Exception,SystemExit) as e:
            evidence=dict(name=name,errors=[str(e)],traceback=traceback.format_exc());save(folder/'failed.json',evidence);attempts.append(evidence)
    valid=[a for a in attempts if a['name'].startswith('critical-first') and not a['errors']]
    chosen=min(valid,key=lambda a:(a['critical_vias'],a['critical_length_mm'],a['vias'],a['short_segments'],a['total_length_mm'])) if valid else None
    issues=[]
    if dot_authorized and (binding(m["idx"])!=m["files"] or sha(m["pcb"])!=dot_evidence["pcb_sha256"]):
        chosen=None
        issues.append("actual layout changed before final Dot path selection")

    if not chosen:issues.append('no acceptable critical-first candidate; all-at-once is comparison only')
    if full_board and directed and not chosen:
        # Keep explicit compile/path/layer errors visible rather than only an
        # aggregate 'no candidate' message. Never turn an error into a fallback.
        issues.extend(str(e) for attempt in attempts for e in attempt.get("errors",[]))

    if not m['source_verified']:issues.append('schematic crosscheck unresolved; diagnostic only')
    if m['fallback']:issues.append('footprint fallback must be resolved: '+str(m['fallback']))
    limitations=['actual ground plane and return path not verified; copper stage required','native DRC, CAM and visual review still required','per-net layers and allowed zones are post-route enforced; infeasible result blocks','critical pair graph lengths are screening estimates, not field-solved parasitics']
    report=dict(status=('passed' if m['source_verified'] and not m['fallback'] else 'needs_review') if chosen else 'blocked',issues=issues,candidate=chosen['project'] if chosen else None,source_binding=m['files'],source_unchanged=binding(m['idx'])==m['files'],evidence=dict(attempts=attempts,layout_feedback=layout_feedback(m,attempts,chosen),policy=original_p,native_authority=m['native_authority'],selected=chosen['name'] if chosen else None,limitations=limitations,selection_reason='critical-first must pass; all-at-once comparison not promoted'))
    if pending:
        report["unrouted_by_design"]=pending
        if chosen:report["status"]="needs_review"
        report["issues"].append("仅生成关键网，普通网络未试布 "+", ".join(pending))
    if route_evidence is not None:
        report["evidence"]["route_plan"]=route_evidence
    save(out/'routing-report.json',report)
    return report

def run(index:Path, context:dict)->dict:
    try:
        stage=Path(context['stage_dir']).resolve()
        permission=context.get("route_api_config_sha256")
        dot_plan=context.get("dot_route_plan")
        dot_authorized=context.get("dot_authorized",False)
        if type(dot_authorized) is not bool or (dot_plan is not None)!=dot_authorized or (
                dot_authorized and (context.get("authorization",{}).get("external_ai") is not True or permission is not None)):
            raise ValueError("Dot full path planning lacks current explicit authorization or valid independent review")
        if permission and context.get("authorization",{}).get("external_ai") is not True:
            raise ValueError("route API is not explicitly authorized")
        policy=dict(context.get('routing_policy',context.get('policy',{})))
        if dot_authorized and (policy.get("route_engine")!="specified" or
                "route_paths" in policy or "route_paths_pcb_sha256" in policy):
            raise ValueError("Dot paths cannot fall back to local/traditional, hybrid or predefined paths")
        if policy.get('route_engine')=='local':
            from full_route_intent import validate
            validate(policy,api_fingerprint=permission)
            ev=context['previous'][-1]['evidence']
            winner=next(c for c in ev['candidates'] if c['candidate']==ev['selected'])
            plan=winner.get('local_plan')
            if not plan:
                from local_planner import solve
                m=board_model(index,context.get("policy"))
                if not ev.get('native_baseline_verified') or sha(m['pcb'])!=winner['pcb_sha256']:raise ValueError('local candidate unbound')
                m['source_verified']=True
                result=solve(m,policy)
                if not result['paths']:return dict(status='blocked',issues=['本地规划未布通'],evidence=result)
                plan=dict(route_paths_pcb_sha256=winner['pcb_sha256'],route_paths=result['paths'])
            policy.update(plan,route_engine='specified')
        report=route_candidate(index,stage/'routing_candidates',policy,
            native_authority_context=context if all(k in context for k in ('native_baseline','baseline_index','source_binding')) else None,
            full_board=True,route_api_config_sha256=permission,dot_route_plan=dot_plan,dot_authorized=dot_authorized)
        if dot_authorized and report.get('status')=='passed' and len(context.get('policy',{}).get('power_copper_plan',[]))>1:
            from joint_rail_feedback import measured_route
            lay=context['previous'][-1]
            ev=lay['evidence']
            selected=[x for x in ev['candidates'] if x['candidate']==ev['selected']]
            evidence=report['evidence']; win=[a for a in evidence['attempts'] if a['name']==evidence['selected']]
            layout_sha=sha(inspect_project(index)[2])
            board=inspect_project(Path(report['candidate']))[2];routed_sha=sha(board)
            if (lay['stage']!='layout' or lay['output_binding']!=binding(index)
                    or len(selected)!=1 or selected[0]['pcb_sha256']!=layout_sha
                    or len(win)!=1 or win[0]['errors'] or win[0]['pcb_sha256']!=routed_sha):
                raise ValueError('multi-rail geometry not bound to actual selected saved layout and route')
            prior=selected[0]['power_bank_preflight']
            evidence['joint_route_bank_readback']=measured_route(prior,records(board,'PCB'),float(evidence['policy']['clearance_mil'])*MM,layout_sha,routed_sha)
            if not evidence['joint_route_bank_readback']:raise ValueError('multi-rail planning evidence missing')
            save(stage/'routing_candidates'/'routing-report.json',report)
        if context.get("routing_policy",{}).get("route_engine")=="local":
            report["evidence"]["planner"]="local_grid"
            save(stage/'routing_candidates'/'routing-report.json',report)
        return report
    except (Exception,SystemExit) as e:return dict(status='blocked',issues=[str(e)],evidence={'traceback':traceback.format_exc()})

if __name__=='__main__':
    print(json.dumps(route_candidate(Path(sys.argv[1]),Path(sys.argv[2]),json.loads(Path(sys.argv[3]).read_text('utf8'))),ensure_ascii=False))
