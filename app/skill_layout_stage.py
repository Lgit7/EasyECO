"""Read-only source, force staged copies, measure real pad geometry and bounded critical path trials.
Not an EDA DRC, EM, physical-assembly or release certification.
"""
from pathlib import Path
from collections import defaultdict
import hashlib, json, math, re, shutil, itertools
import power_topology as PT
import multichannel_layout as MC
import repeated_star_layout as RS
import differential_cluster_layout as DC
from types import SimpleNamespace

MM=.0254
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dist(a,b): return math.dist(a,b)
def union(bb): return min(x[0] for x in bb),min(x[1] for x in bb),max(x[2] for x in bb),max(x[3] for x in bb)
def shift(b,x,y): return b[0]+x,b[1]+y,b[2]+x,b[3]+y
def center(b): return (b[0]+b[2])/2,(b[1]+b[3])/2
def gap(a,b): return math.hypot(max(0,a[0]-b[2],b[0]-a[2]),max(0,a[1]-b[3],b[1]-a[3]))
def inside(b,f,e=0): return min(b[0]-f[0],b[1]-f[1],f[2]-b[2],f[3]-b[3]) >= e-1e-6
def board_inside(m,b,f,e=0):
    rounded=m.get('rounded_outline')
    if rounded:
        from rounded_outline import box_inside
        if tuple(f)!=tuple(rounded['bounds_mil']):return False
        return box_inside(rounded,b,e)
    return inside(b,f,e)
def rot(x,y,a):
    q=math.radians(a);return (x*math.cos(q)-y*math.sin(q),x*math.sin(q)+y*math.cos(q))
def netvalid(n): return bool(n) and n.upper() not in ('NC','N/C') and not n.startswith('NoNet')
def rect(q,w=0): b=q.boundingRect();return b.left()-w,-b.bottom()-w,b.right()+w,-b.top()+w
def bboxdelta(b,f): return min(b[0]-f[0],b[1]-f[1],f[2]-b[2],f[3]-b[3])
def isport(r): return bool(re.match(r'^(CN|DC|J|H|USB|CON|P|MH|SW|KEY)\d',r,re.I))
def ispassive(r): return bool(re.match(r'^(R|C|L|FB)\d',r,re.I))
def get_board(index):
    from pcb_review import inspect_project
    return Path(inspect_project(index)[2])

def vertical_connector_angles(rule,current,fixed,ref):
    """Explicit mechanically reviewed rotation options, never inferred from connector type."""
    if 'rotation_angles_deg' not in rule:
        if 'vertical_edge' in rule:raise ValueError('vertical connector edge requires explicit allowed rotations '+ref)
        return [current]
    angles=rule['rotation_angles_deg']
    if (not isinstance(angles,list) or not angles or any(type(a) is not int or a not in (0,90,180,270) for a in angles)
        or len(set(angles))!=len(angles) or not isinstance(rule.get('rotation_evidence'),str) or not rule['rotation_evidence'].strip()):
        raise ValueError('vertical connector rotations require explicit discrete evidence '+ref)
    if 'vertical_edge' in rule and (rule['vertical_edge'] not in ('left','right','top','bottom') or not isinstance(rule.get('edge_evidence'),str) or not rule['edge_evidence'].strip()):
        raise ValueError('vertical connector edge requires explicit mechanical evidence '+ref)
    if fixed:
        if current not in angles:raise ValueError('fixed connector rotation contradicts explicit policy '+ref)
        return [current]
    return sorted(angles)


def electrical_identity(parts,footprints):
    return hashlib.sha256(json.dumps({r:{'pins':p['pins'],'footprint':footprints[r]} for r,p in parts.items()},sort_keys=True,ensure_ascii=False).encode('utf8')).hexdigest()

def model(index,context):
    from native import read
    from edit import Document
    from pcb_visual import collect_visual, pad_meta
    from pcb_visual_graphics import instance_transform,geometry_path,pad_shape,hole_shape
    from schematic_plan import reference
    pcb=get_board(index);doc=Document(pcb,'PCB');parts=read(pcb)['parts']
    visual,libs=collect_visual(pcb,parts)
    if visual['missing_footprints']: raise ValueError('missing physical footprints '+str(visual['missing_footprints']))
    from mechanical_locator_geometry import envelopes as locator_envelopes
    raw_rows=[(t,i,o) for _,t,i,o in doc.rows]
    locators=locator_envelopes(index,parts,visual,libs,raw_rows)
    ref=reference(index,parts);rules=context.get('rules',{});policy=context.get('policy',{})
    known={n for p in parts.values() for n in p['pins'].values() if netvalid(n) and n not in ref['blocked']}
    ground=[n for n in policy.get('ground',[]) if n in known]
    if not ground and 'GND' in known: ground=['GND']
    supply=set(ground)|{n for n in known if re.match(r'^(\+|-|V(?:CC|DD|SS|EE|BUS)|[0-9]+V)',n,re.I)}
    peers=defaultdict(list)
    for r,p in parts.items():
        for n in set(p['pins'].values())&known: peers[n].append(r)
    groups={};owner={}
    for g,rs in ref['groups'].items():
        for r in rs:
            if r not in parts: continue
            anchors=[q for q in parts if q!=r and re.match(r'^(U|IC)\d',q)]
            if ispassive(r):
                scored=[(sum(1/max(1,len(peers[n])-1) for n in set(parts[r]['pins'].values())&set(parts[q]['pins'].values())&known-supply),q) for q in anchors]
                best=max(scored,default=(0,g))
                if best[0]>0: g2=best[1]
                else: g2=g
            else:g2=g
            owner[r]=g2;groups.setdefault(g2,[]).append(r)
    for r in parts.keys()-owner.keys(): owner[r]=r;groups[r]=[r]
    links=dict(rules.get('functional_links',{}))
    if links and rules.get('functional_links_binding')!=electrical_identity(parts,visual['footprint_bindings']):raise ValueError('functional link evidence stale binding')
    # Bind simple branch components by unique rail incidence. No arbitrary
    # group leader and no inference when more than one suitable peer exists.
    for r in parts:
        ns=set(parts[r]['pins'].values())&known
        if r in links or len(ns)!=2 or not ns.intersection(ground):continue
        branch=ns-set(ground)
        if len(branch)!=1:continue
        n=next(iter(branch))
        if re.fullmatch(r'R\d+',r) and len(peers[n])==2:
            candidates=[q for q in peers[n] if re.fullmatch(r'LED\d+',q)]
        elif re.fullmatch(r'C\d+',r):
            candidates=[q for q in peers[n] if re.fullmatch(r'D\d+',q) and any([r,str(pin)] in p.get('anchors',[]) and p['net']==n for pin in parts[r]['pins'] for p in rules.get('power_copper_plan',[]))]
        else:continue
        if len(candidates)==1:links[r]=dict(peer=candidates[0],net=n,evidence='unique branch peer on actual bound net')
    for r,link in links.items():
        if r not in parts or link.get('peer') not in parts or link.get('peer')==r or link.get('net') not in set(parts[r]['pins'].values())&set(parts[link['peer']]['pins'].values())&known or not link.get('evidence'):
            raise ValueError('functional link must bind same real net and peer '+r)
    graph=PT.infer(dict(parts=parts,known=known,ground=ground,reference=ref))
    orientations={};fixed={};ports={};missing=[]
    for r,p in parts.items():
        cid=None
        try:cid,c=doc.target(r)
        except ValueError: fixed[r]=(p['x'],p['y'],p['angle'] or 0);c={}
        if c.get('groupId') or any(t=='ATTR' and o and o.get('parentId')==cid and o.get('locked') for _,t,_,o in doc.rows):fixed[r]=(p['x'],p['y'],p['angle'] or 0)
        fp=visual['footprint_bindings'][r]
        if r in locators:
            if r in rules.get('connectors',{}):raise ValueError('mechanical locator cannot also be a connector '+r)
            # The part exists as a fixed, independently proven NPTH body,
            # not a connector or an electrical endpoint.
            fixed[r]=(p['x'],p['y'],p['angle'] or 0)
            hole=locators[r]
            a=p['angle'] or 0
            b=shift(hole['box'],-p['x'],-p['y'])
            orientations[r]={a:dict(box=b,padbox=None,pads=[],stitch_drill_boxes=[],
                 stitch_holes_supported=False,mechanical_locator=True)}
            continue
        rule=rules.get('connectors',{}).get(r)
        if rule:
            if rule.get('footprint')!=fp or not rule.get('evidence') or rule.get('kind') not in ('side','vertical'):
                raise ValueError('connector rule must bind actual footprint and evidence: '+r)
            ports[r]=rule
        elif isport(r): missing.append(r)
        allowed=[p['angle'] or 0]
        if ispassive(r) and r not in fixed: allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        elif rule and rule['kind']=='side' and r not in fixed: allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        elif rule and rule['kind']=='vertical':
            allowed=vertical_connector_angles(rule,p['angle'] or 0,r in fixed,r)
        if (rules.get('rotate_components') or graph['roles'].get(r) in ('switch_controller','catch_diode','ldo')) and r not in fixed and not isport(r):allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        if rules.get('power_copper_plan') and re.fullmatch(r'(?:D|LED)\d+',r) and r not in fixed and not isport(r):
            allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        choices={}
        for a in allowed:
            tr=instance_transform(dict(p,x=0,y=0,angle=a))
            bbs=[];padbbs=[];pads=[];drill_boxes=[];stitch_holes_supported=True
            for pid,pad in libs[fp].items():
                meta=pad_meta(pid,pad,r,p)
                shape=tr.map(pad_shape(meta))
                bb=rect(shape);bbs.append(bb);padbbs.append(bb)
                hole=hole_shape(meta)
                if not hole.isEmpty():
                    hb=rect(tr.map(hole));bbs.append(hb);padbbs.append(hb)
                    drill_boxes.append(hb)
                    if not meta["plated"] or meta["hole"]["type"]!="ROUND" or meta["layer"]!=12:stitch_holes_supported=False
                q=tr.map(__import__('PyQt6.QtCore',fromlist=['QPointF']).QPointF(meta['x'],-meta['y']))
                layers=(1,2) if meta['layer']==12 else (meta['layer'],)
                pads.append(dict(ref=r,pin=meta['pin'],net=meta['net'],xy=(q.x(),-q.y()),box=bb,layers=layers))
            for v in visual['footprints'][fp]:
                if v.get('category') in ('body','silk','hole'):
                    bbs.append(rect(tr.map(geometry_path(v)),v.get('width',0)/2))
                    if v.get("category")=="hole":stitch_holes_supported=False
            if visual.get('native_device_bound_errors',{}).get(fp):
                raise ValueError('unverified native component outline: '+r)
            # Add the local vector extent plus its full half-stroke with the
            # SAME true orientation/mirror and coordinate translation as pads.
            # This affects planning geometry only, never emitted copper or silk.
            for v in visual.get('native_device_bounds',{}).get(fp,()):
                bbs.append(rect(tr.map(geometry_path(v)),v.get('width',0)/2))
            choices[a]=dict(box=union(bbs),padbox=union(padbbs),pads=pads,stitch_drill_boxes=drill_boxes,stitch_holes_supported=stitch_holes_supported)
        orientations[r]=choices
    from rounded_outline import one as board_outline,rounded as rounded_spec
    frame=None;rounded=None
    outline_rows=[(t,i,o) for _,t,i,o in doc.rows]
    spec=board_outline(outline_rows,required=False)
    if spec:
        frame=tuple(spec['bounds_mil'])
        rounded=rounded_spec(outline_rows)
        for r in missing:fixed[r]=(parts[r]['x'],parts[r]['y'],parts[r]['angle'] or 0)
    from edit import geometry
    hasp=any(t=='POUR' and o for _,t,_,o in doc.rows)
    from static_mechanical import objects
    raw_rows=[(t,i,o) for _,t,i,o in doc.rows]
    static,static_boxes=objects(raw_rows,frame)
    from milled_layout import locked_cutouts,protected_boxes
    fixed_mills,mills=locked_cutouts(raw_rows,frame)
    if rounded and mills:
        raise ValueError('combined rounded outer and internal milling unsupported')
    if rounded:
        from rounded_outline import box_inside
        if any(not box_inside(rounded,v['box']) for v in static_boxes):
            raise ValueError('fixed mechanical keepout crosses actual rounded board')
    from mechanical_locator_geometry import boxes as locator_boxes
    static_boxes.extend(locator_boxes(locators,frame,rounded))
    if mills:
        static.update(fixed_mills)
        static_boxes=[*static_boxes,*protected_boxes(mills,frame,policy.get('mechanical_keepouts',[]),rules.get('edge_mm',3))]
    if static and not frame:raise ValueError('fixed mechanical geometry needs rectangular board')
    domain=None
    if len(policy.get("ground_nets",[]))>1:
        if rounded:raise ValueError('rounded outline with multiple electrical domains requires independent geometry support')
        from domain_layout import bind
        domain=bind(index,policy)
        static.update({(t,i):o for _,t,i,o in doc.rows if t=="REGION" and i in domain["ids"]})
    if any(geometry(t,o) and (t!='POURED' or hasp) and (t,i) not in static for _,t,i,o in doc.rows):
        raise ValueError('existing active copper/regions protected: this global placement tool will not move them')
    m=dict(index=index,pcb=pcb,parts=parts,o=orientations,groups=groups,owner=owner,peers=peers,known=known,
                ground=ground,supply=supply,ports=ports,missing=missing,fixed=fixed,frame=frame,reference=ref,visual=visual,links=links,static_mechanical=static_boxes,mechanical_locators=locators)
    if rounded:
        from rounded_outline import fixed_marker_radius
        markers={}
        for r in fixed:
            fp=visual['footprint_bindings'][r]
            radius=fixed_marker_radius(parts[r],libs[fp],visual['footprints'][fp],visual.get('native_device_bounds',{}).get(fp,()))
            if radius is not None:
                markers[r]={'radius_mil':radius,'scope':'fixed empty-net round drilled marker; nominal native silk envelope only, independent legend and assembly checks still required'}
        m['rounded_outline']=rounded
        m['rounded_fixed_markers']=markers
    from static_mechanical import axis_binding,locked_refs
    from external_module_envelope import bind as bind_external_module
    external=rules.get('external_module_envelope')
    if external is not None and domain:raise ValueError('combined assembly envelope and electrical domain layout unsupported')
    m['assembly_envelopes']=bind_external_module(external,parts,visual['footprint_bindings'],locked_refs(raw_rows) if external is not None else set(),frame)
    arule=rules.get('mechanical_axis')
    lockref=locked_refs([(t,i,o) for _,t,i,o in doc.rows]) if arule is not None else set()
    m['mechanical_axis']=axis_binding(arule,parts,visual['footprint_bindings'],lockref,frame)
    from region_preview import collect_regions
    native_regions=collect_regions(raw_rows)
    # This only certifies that offline clearance probes use the actual source
    # pads/holes. It never substitutes for the native acceptance below.
    layer_ok=(native_regions["copper_layers"]==[1,2] and not native_regions["omitted"] and not visual["omitted"])
    if layer_ok and visual["device_fallback"]:
        if rules.get("copper_plan") and not domain and not static_boxes:
            from native_authority import saved_identity
            try:
                layer_ok=(saved_identity(index)[1]==visual["device_fallback"])
            except (ValueError,KeyError,TypeError):
                layer_ok=False
        else:
            layer_ok=False
    m["stitch_layer_geometry"]=bool(layer_ok)
    if domain:
        m["domain_layout"]=domain
        m["domain_clear_mil"]=float(policy.get("clearance_mil",6))
    m['power_topology']=PT.infer(m)
    # Optional integrated reference module. No private source paths/records belong in public reports.
    if context.get('layout_skill',{}).get('root'):
        import topology_reference
        m['reference_profile']=topology_reference.build_profile(context['layout_skill']['root'],parts,policy,context.get('authorization',{}))
        visual_path=policy.get('local_reference_visual_receipt')
        visual_sha=policy.get('local_reference_visual_receipt_sha256')
        if visual_path and visual_sha:
            import topology_visual_reference as V
            m['reference_visual']=V.load_visual_reference(m['reference_profile'],visual_path,visual_sha)
            m['visual_constraints']=V.transfer_constraints(m['reference_profile'],parts,m['reference_visual'])
    return m

def realised(m,r,pos):
    x,y,a=pos;o=m['o'][r][a]
    return shift(o['box'],x,y),shift(o['padbox'],x,y) if o['padbox'] is not None else None,[dict(p,xy=(p['xy'][0]+x,p['xy'][1]+y),box=shift(p['box'],x,y)) for p in o['pads']]
def side_opening(m,r,pos,frame,edge):
    rule=m['ports'].get(r,{})
    if rule.get('kind')!='side': return None
    x,y,a=pos
    front=rule.get('front_mil');direction=rule.get('direction')
    if len(front or [])!=2 or len(direction or [])!=2 or not all(math.isfinite(v) for v in front+direction):raise ValueError('invalid mechanical vector '+r)
    dx,dy=rot(*direction,a);fx,fy=rot(*front,a);fx+=x;fy+=y
    if abs(dx)>=abs(dy) and abs(dy)<1e-5: wall='right' if dx>0 else 'left'; offset=frame[2]-fx if dx>0 else fx-frame[0]; axis=fy
    elif abs(dx)<1e-5:wall='top' if dy>0 else 'bottom';offset=frame[3]-fy if dy>0 else fy-frame[1];axis=fx
    else:return None
    if wall not in rule.get('edges',['left','right','top','bottom']): return None
    if not (-rule.get('overhang_mil',0)-1e-5<=offset<=rule.get('recess_mil',0)+1e-5):return None
    b,pb,_=realised(m,r,pos)
    if not board_inside(m,pb,frame,rule.get('pad_edge_mil',edge)):return None
    if m.get('rounded_outline'):
        # Physical side opening is only supported on one actual flat wall,
        # with the entire tangential housing span away from both curved corners.
        r=m['rounded_outline']['radius_mil']
        if wall in ('left','right') and (b[1]<frame[1]+r+edge or b[3]>frame[3]-r-edge):return None
        if wall in ('top','bottom') and (b[0]<frame[0]+r+edge or b[2]>frame[2]-r-edge):return None
    depth=rule.get('mating_keepout_mil',0)
    if depth<0:raise ValueError('negative mating keepout')
    if wall=='left':corridor=(frame[0],b[1]-edge,max(frame[0]+depth,fx),b[3]+edge)
    elif wall=='right':corridor=(min(frame[2]-depth,fx),b[1]-edge,frame[2],b[3]+edge)
    elif wall=='top':corridor=(b[0]-edge,min(frame[3]-depth,fy),b[2]+edge,frame[3])
    else:corridor=(b[0]-edge,frame[1],b[2]+edge,max(frame[1]+depth,fy))
    return dict(edge=wall,offset_mm=offset*MM,pad_edge_mm=bboxdelta(pb,frame)*MM,corridor=list(corridor),evidence=rule['evidence'])
def choose_frames(m,rules):
    if m['frame']:return [m['frame']]*3
    size=rules.get('board_mm')
    if size:
        w,h=[float(x)/MM for x in size];return [(0,-h,w,0)]*3
    area=sum((b['box'][2]-b['box'][0]+75)*(b['box'][3]-b['box'][1]+75) for b in [next(iter(o.values())) for o in m['o'].values()])
    return [(0,-math.ceil(math.sqrt(area/f)*1.18*MM)/MM,math.ceil(math.sqrt(area*f)*1.18*MM)/MM,0) for f in (1.3,1.65,1.05)]

def pack(m,frame,style,edge,spacing):
    if m.get("domain_layout"):
        from domain_layout import pack as domain_pack
        return domain_pack(m,frame,style,edge,spacing,realised,side_opening,gap,inside)
    left,bottom,right,top=frame;W=right-left;H=top-bottom
    pos=dict(m['fixed']);bounds={r:realised(m,r,p)[0] for r,p in pos.items()};bounds.update({'@'+x.get('kind','npth')+':'+x['id']:tuple(x['box']) for x in m.get('static_mechanical',[])});corridors={}
    from static_mechanical import axis_records
    for axis in axis_records(m.get('mechanical_axis')):bounds['@axis:'+axis['ref']]=tuple(axis['box'])
    for e in m.get('assembly_envelopes',()):bounds['@assembly:'+e['id']]=tuple(e['box'])
    groups=list(m['groups'])
    # Real net graph drives group order. Different seeds change functional adjacency and physical orientation.
    def weight(g,h):
        a=set(m['groups'][g]);b=set(m['groups'][h])
        return sum(1/max(1,len(rs)-1) for n,rs in m['peers'].items() if n not in m['supply'] and a&set(rs) and b&set(rs))
    ordered=[]
    if groups:ordered=[sorted(groups)[(style*max(1,len(groups)//3))%len(groups)]]
    while len(ordered)<len(groups):
        ordered.append(max((g for g in groups if g not in ordered),key=lambda g:(weight(g,ordered[-1]),g)))
    nx=max(1,math.ceil(math.sqrt(len(groups)*W/H)));ny=max(1,math.ceil(len(groups)/nx))
    goals={g:(left+W*((i%nx)+.5)/nx,top-H*((i//nx)+.5)/ny) for i,g in enumerate(ordered)}
    # Power headers: only actual vertical connectors with all connected pins on supply/ground.
    # Preserve original pad order and orientation; group them along one edge if mechanically feasible.
    power=[r for r in m['ports'] if r not in pos and m['ports'][r]['kind']=='vertical' and not m['ports'][r].get('rotation_angles_deg') and set(m['parts'][r]['pins'].values())&m['known'] and (set(m['parts'][r]['pins'].values())&m['known'])<=m['supply']]
    def power_order(r):
        ns=set(m['parts'][r]['pins'].values())&m['known']
        negative=any(n.upper() in ('VEE','VSS') or n.startswith('-') for n in ns)
        return (2 if negative else 0 if ns-set(m['ground']) else 1,r)
    power.sort(key=power_order)
    if len(power)>=2:
        info=[(r,m['parts'][r]['angle'] or 0,m['o'][r][m['parts'][r]['angle'] or 0]) for r in power]
        total=sum(v['box'][2]-v['box'][0] for _,_,v in info)+spacing*(len(info)-1)
        yline=bottom+edge+max(center(v['padbox'])[1]-v['box'][1] for _,_,v in info)
        l=left+(W-total)/2
        row={}
        for r,a,v in info:
            b=v['box'];p=(l-b[0],yline-center(v['padbox'])[1],a);z=realised(m,r,p)[0]
            if not board_inside(m,z,frame,edge) or any(gap(z,q)<spacing-1e-6 for q in bounds.values()):row={};break
            row[r]=(p,z);l+=b[2]-b[0]+spacing
        if len(row)==len(power):
            for r,(p,z) in row.items():pos[r]=p;bounds[r]=z
    def placement_order(r):
        port=m['ports'].get(r,{})
        # A long explicitly rotatable port can be impossible once free space is fragmented.
        # Place mechanically constrained ports before group anchors and small passives.
        if port.get('kind')=='side':return (0,0,ordered.index(m['owner'][r]),r)
        if port.get('kind')=='vertical' and port.get('rotation_angles_deg'):
            span=max(max(v['box'][2]-v['box'][0],v['box'][3]-v['box'][1]) for v in m['o'][r].values())
            return (1,-span,ordered.index(m['owner'][r]),r)
        return (2 if r in ordered else 3,0,ordered.index(m['owner'][r]),r)
    order=sorted((r for r in m['parts'] if r not in pos),key=placement_order)
    # A single-edge socket shares its usable edge with every peer.
    # Reserve distinct landing positions before greedy placement consumes the centre.
    edge_goals={}
    for wall in ('top','bottom','left','right'):
        group=sorted(r for r in order if m['ports'].get(r,{}).get('kind')=='side'
                     and m['ports'][r].get('edges')==[wall])
        if len(group)<2:continue
        if style%2:group.reverse()
        axis=int(wall in ('left','right'))
        lo,hi=frame[axis]+edge,frame[axis+2]-edge
        for j,r in enumerate(group):
            step=(hi-lo)/len(group)
            edge_goals[r]=(axis,lo+(j+.5)*step-(min(.13*step,45) if style%3==2 else 0))
    for r in order:
        goal=goals[m['owner'][r]]
        target=[]
        link=m['links'].get(r)
        if link and link['peer'] in pos:target.extend(p['xy'] for p in realised(m,link['peer'],pos[link['peer']])[2] if p['net']==link['net'])
        for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply']:
            for q in m['peers'][n]:
                if q==r or q not in pos:continue
                target.extend(p['xy'] for p in realised(m,q,pos[q])[2] if p['net']==n)
        if target:
            goal=((goal[0]+2*sum(t[0] for t in target)/len(target))/3,(goal[1]+2*sum(t[1] for t in target)/len(target))/3)
        if r in edge_goals:
            axis,value=edge_goals[r]
            goal=list(goal);goal[axis]=value
        best=None
        for angle,v in m['o'][r].items():
            b=v['box'];rw=b[2]-b[0];rh=b[3]-b[1]
            X={max(left+edge,min(right-edge-rw,goal[0]-rw/2)),left+edge,right-edge-rw};Y={max(bottom+edge,min(top-edge-rh,goal[1]-rh/2)),bottom+edge,top-edge-rh}
            for q in bounds.values():
                X.update([q[0],q[0]-spacing-rw,q[2]+spacing,q[2]-rw]);Y.update([q[1],q[1]-spacing-rh,q[3]+spacing,q[3]-rh])
            for q in corridors.values():
                X.update([q[0]-rw-1,q[2]+1])
                Y.update([q[1]-rh-1,q[3]+1])
            rule=m['ports'].get(r,{})
            if rule.get('kind')=='vertical' and rule.get('vertical_edge'):
                wall=rule['vertical_edge']
                if wall=='left':X={left+edge}
                elif wall=='right':X={right-edge-rw}
                elif wall=='bottom':Y={bottom+edge}
                elif wall=='top':Y={top-edge-rh}
                # Explore different longitudinal placement without changing the allowed wall.
                # Shared style offsets keep opposite long headers on the same longitudinal line.
                if wall in ('left','right'):
                    t=bottom+edge+max(0,H-2*edge-rh)*(.5,.15,.85)[style%3];Y.add(t);goal=(goal[0],t+rh/2)
                else:
                    t=left+edge+max(0,W-2*edge-rw)*(.5,.15,.85)[style%3];X.add(t);goal=(t+rw/2,goal[1])
            if rule.get('kind')=='side':
                fx,fy=rot(*rule['front_mil'],angle);dx,dy=rot(*rule['direction'],angle);over=rule.get('overhang_mil',0)
                if dx<-0.99:X={left-over-fx+b[0]}
                elif dx>0.99:X={right+over-fx+b[0]}
                elif dy<-0.99:Y={bottom-over-fy+b[1]}
                elif dy>0.99:Y={top+over-fy+b[1]}
            for l in sorted(X,key=lambda l:abs(l+rw/2-goal[0])):
                if best and abs(l+rw/2-goal[0])>best[0]:break
                for d in sorted(Y,key=lambda d:abs(d+rh/2-goal[1])):
                    p=(l-b[0],d-b[1],angle);box=(l,d,l+rw,d+rh)
                    base=dist(center(box),goal)
                    if best and base>best[0]:break
                    if rule.get('kind')=='side':
                        mechanical=side_opening(m,r,p,frame,edge)
                        if not mechanical:continue
                        z=mechanical['edge'];margins=[l-left,d-bottom,right-box[2],top-box[3]]
                        margins[['left','bottom','right','top'].index(z)]=edge
                        if min(margins)<edge-1e-6:continue
                    elif not board_inside(m,box,frame,edge):continue
                    if any(gap(box,q)<spacing-1e-6 for q in bounds.values()):continue
                    if any(gap(box,q)<1e-6 for q in corridors.values()):continue
                    if rule.get('kind')=='side' and any(gap(tuple(mechanical['corridor']),q)<1e-6 for q in bounds.values()):continue
                    score=base
                    if target:
                        # Real pad locations; never align by nominal component centers alone.
                        pp=realised(m,r,p)[2]
                        for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply']:
                            own=[t['xy'] for t in pp if t['net']==n]
                            other=[t['xy'] for q in m['peers'][n] if q in pos for t in realised(m,q,pos[q])[2] if t['net']==n]
                            if own and other:score+=.18*min(dist(a,b) for a in own for b in other)
                    if ispassive(r):
                        # Reward alignment only after clearance; never override a large electrical span.
                        aligned=any(m['owner'].get(q)==m['owner'][r] and ispassive(q) and abs(pos[q][2]-angle)%180<1e-6 and min(abs(center(box)[0]-center(v)[0]),abs(center(box)[1]-center(v)[1]))<2 for q,v in bounds.items())
                        if aligned:score-=min(4,score*.03)
                    if best is None or score<best[0]:best=(score,p,box)
        if best is None:raise ValueError('no legal position for '+r)
        _,pos[r],bounds[r]=best
        if m['ports'].get(r,{}).get('kind')=='side':corridors[r]=tuple(side_opening(m,r,pos[r],frame,edge)['corridor'])
    return pos

def branch_bank(m,pos,frame,edge,spacing,plans):
    """Parallel DC outputs: one series diode, local capacitor, optional LED + R.
    Require actual two-pin nets and unique peers. No inference of voltage/current.
    """
    ground=set(m['ground'])
    rails={p['net'] for p in plans if p.get('layer')==1 and p.get('anchors')}
    def nets(r):return set(m['parts'][r]['pins'].values())-{''}
    def pointing(r,n,direction):
        options=[]
        for a,o in m['o'][r].items():
            pp=o['pads']
            if len(pp)!=2:continue
            pad=[p for p in pp if p['net']==n]
            if len(pad)!=1:continue
            u=pad[0]['xy'];v=next(p['xy'] for p in pp if p['net']!=n)
            if (u[direction[0]]-v[direction[0]])*direction[1]>0 and abs(u[1-direction[0]]-v[1-direction[0]])<2:
                options.append((a,u,o['box']))
        if len(options)!=1:raise ValueError('ambiguous orientation')
        return options[0]
    trial=dict(pos);covered=set();banks=[]
    for r in sorted(m['ports']):
        if m['ports'][r].get('edges')!=['bottom']:continue
        out,=nets(r)-ground
        if out not in rails:return None
        peers=set(m['peers'][out])-{r}
        diode,=[u for u in peers if re.fullmatch(r'D\d+',u) and len(nets(u)&rails)==2]
        cap,=[u for u in peers if re.fullmatch(r'C\d+',u) and nets(u)-ground=={out}]
        inp,=nets(diode)-{out}
        if not any(inp in nets(p) and m['ports'][p].get('edges')==['top'] for p in m['ports']):return None
        bb,_,pads=realised(m,r,pos[r]);xp,=[p['xy'][0] for p in pads if p['net']==out]
        ca,cp,cb=pointing(cap,out,(0,-1))
        da,dp,db=pointing(diode,inp,(1,1))
        cy=bb[3]+spacing-cb[1]
        dy=cy+cb[3]+spacing-db[1]
        trial[cap]=(xp-cp[0],cy,ca);trial[diode]=(xp-dp[0],dy,da)
        group={cap,diode}
        if peers-group:
            led,=peers-group
            if not re.fullmatch(r'LED\d+',led):return None
            aux,=nets(led)-{out}
            resistor,=set(m['peers'][aux])-{led}
            if not re.fullmatch(r'R\d+',resistor) or nets(resistor)-ground!={aux}:return None
            la,lp,lb=pointing(led,out,(1,1));ra,rp,rb=pointing(resistor,aux,(1,1))
            cx=trial[cap][0]+cb[2]+spacing-min(lb[0],rb[0])
            ry=bb[3]+spacing-rb[1]
            trial[resistor]=(cx,ry,ra);trial[led]=(cx,ry+rb[3]+spacing-lb[1],la)
            group.update([led,resistor])
        if group & (covered|set(m['fixed'])):return None
        covered.update(group);banks.append(out)
    if len(set(banks))<2:return None
    boxes={r:realised(m,r,p)[0] for r,p in trial.items()}
    for r in covered:
        if not board_inside(m,boxes[r],frame,edge) or any(gap(boxes[r],b)<spacing-1e-6 for k,b in boxes.items() if k!=r):return None
    return trial


def refine(m,frame,pos,pairs,edge,spacing,focus=()):
    """Actual pad-offset local search. Reject overlap and electrical regressions of critical pairs."""
    pos=dict(pos)
    fixed=set(m['fixed'])|set(m['ports'])
    from static_mechanical import axis_body_issue
    boxes={r:realised(m,r,p)[0] for r,p in pos.items()}
    pads={r:realised(m,r,p)[2] for r,p in pos.items()}
    envelope_boxes=[tuple(x['box']) for x in m.get('assembly_envelopes',())]
    protected=[tuple(side_opening(m,r,pos[r],frame,edge)['corridor']) for r in m['ports'] if m['ports'][r]['kind']=='side' and side_opening(m,r,pos[r],frame,edge)]
    def electrical(r,newpads):
        score=0
        nets={p['net'] for p in newpads}&m['known']
        for n in nets:
            actual=[p['xy'] for p in newpads if p['net']==n]+[p['xy'] for q in m['peers'][n] if q!=r for p in pads[q] if p['net']==n]
            if len(actual)>1:score+=sum(max(v)-min(v) for v in zip(*actual))
        critical=[]
        for p in pairs:
            a,b=p['from'],p['to']
            if r not in (a[0],b[0]):continue
            pp=newpads if a[0]==r else pads[a[0]];qq=newpads if b[0]==r else pads[b[0]]
            x=next((x['xy'] for x in pp if x['pin']==a[1]),None);y=next((y['xy'] for y in qq if y['pin']==b[1]),None)
            if x and y:critical.append(dist(x,y))
        return score+(6*sum(critical) if r in focus else 0),critical
    for iteration in range(2):
        order=sorted([r for r in pos if r not in fixed],key=lambda r:(-sum(len(m['peers'][n]) for n in set(m['parts'][r]['pins'].values())&m['known']),r),reverse=bool(iteration))
        for r in order:
            if focus and r not in focus:continue
            oldscore,oldcrit=electrical(r,pads[r]);oldpos=pos[r];best=(oldscore,oldpos,boxes[r],pads[r])
            connected=[p['xy'] for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply'] for q in m['peers'][n] if q!=r for p in pads[q] if p['net']==n]
            if not connected:continue
            aim=(sum(x for x,y in connected)/len(connected),sum(y for x,y in connected)/len(connected))
            # Nearby actual obstacles and electrical anchor, sample bounded set of legal slots.
            neighbors=sorted((q for q in boxes if q!=r),key=lambda q:dist(center(boxes[q]),aim))[:12]
            for a,v in m['o'][r].items():
                b=v['box'];w=b[2]-b[0];h=b[3]-b[1]
                xx={oldpos[0]+b[0],aim[0]-w/2,frame[0]+edge,frame[2]-edge-w}
                yy={oldpos[1]+b[1],aim[1]-h/2,frame[1]+edge,frame[3]-edge-h}
                for q in neighbors:
                    l,d,u,t=boxes[q];xx.update((l,u+spacing,l-spacing-w,u-w));yy.update((d,t+spacing,d-spacing-h,t-h))
                xx=sorted(xx,key=lambda l:abs(l+w/2-aim[0]))[:18];yy=sorted(yy,key=lambda d:abs(d+h/2-aim[1]))[:18]
                for l,d in itertools.product(xx,yy):
                    box=(l,d,l+w,d+h)
                    if not board_inside(m,box,frame,edge) or any(gap(box,q)<spacing-1e-6 for z,q in boxes.items() if z!=r) or any(gap(box,q)<1e-6 for q in protected) or any(gap(box,tuple(z['box']))<spacing-1e-6 for z in m.get('static_mechanical',[])) or any(gap(box,b)<spacing-1e-6 for b in envelope_boxes) or axis_body_issue(m.get('mechanical_axis'),r,box):continue
                    p=(l-b[0],d-b[1],a);_,_,pp=realised(m,r,p);score,crit=electrical(r,pp)
                    if any(v>u+1e-6 for u,v in zip(oldcrit,crit)):continue
                    if score < best[0]-1e-6:best=(score,p,box,pp)
                    elif abs(score-best[0])<=1e-6 and ispassive(r):
                        # Equal electrical score: align same-functional actual same-footprint passives.
                        def alignment(z):return sum(min(abs(center(z)[0]-center(boxes[q])[0]),abs(center(z)[1]-center(boxes[q])[1]))<2 for q in neighbors if ispassive(q) and m['owner'][q]==m['owner'][r] and m['visual']['footprint_bindings'][q]==m['visual']['footprint_bindings'][r])
                        if alignment(box)>alignment(best[2]):best=(score,p,box,pp)
            _,pos[r],boxes[r],pads[r]=best
    return pos

def relocate_endpoint(m,frame,c,pair,edge,spacing):
    """Probe a different channel near the real endpoint, holding all unrelated parts still."""
    pos=c['positions']
    boxes={r:realised(m,r,p)[0] for r,p in pos.items()}
    corridors=[tuple(v['corridor']) for v in c['mechanical'].values()]
    def pin(r,p,num):
        return next((a['xy'] for a in realised(m,r,p)[2] if a['pin']==num and a['net']==pair['net']),None)
    for a,b in [(pair['to'],pair['from']),(pair['from'],pair['to'])]:
        r=a[0]
        if not ispassive(r) or r in m['ports'] or r in m['fixed']:continue
        target=pin(b[0],pos[b[0]],b[1])
        start=pin(r,pos[r],a[1])
        if not target or not start:continue
        peer=boxes[b[0]]
        options=[]
        for angle,v in m['o'][r].items():
            l,d,u,t=v['box']
            offset=pin(r,(0,0,angle),a[1])
            if not offset:continue
            x,y=target[0]-offset[0],target[1]-offset[1]
            for delta in (0,spacing,-spacing,2*spacing,-2*spacing):
                for xx,yy in ((peer[0]-spacing-u,y+delta),(peer[2]+spacing-l,y+delta),
                              (x+delta,peer[1]-spacing-t),(x+delta,peer[3]+spacing-d)):
                    p=(xx,yy,angle)
                    length=dist(pin(r,p,a[1]),target)
                    if length>dist(start,target)+spacing:continue
                    box=shift(v['box'],xx,yy)
                    if not board_inside(m,box,frame,edge) or any(gap(box,q)<spacing-1e-6 for k,q in boxes.items() if k!=r):continue
                    if any(gap(box,q)<1e-6 for q in corridors):continue
                    options.append((length,p))
        # Rotation can trade a longer airwire for an unobstructed routing channel.
        x,y,angle=pos[r]
        for alt in sorted(m['o'][r]):
            if (alt-angle)%360!=180:continue
            p=(x,y,alt)
            bb=realised(m,r,p)[0]
            if board_inside(m,bb,frame,edge) and all(gap(bb,q)>=spacing-1e-6 for k,q in boxes.items() if k!=r):
                options.append((dist(pin(r,p,a[1]),target),p))
        for _,p in sorted(options):
            if math.dist(p[:2],pos[r][:2])<0.01 and p[2]==pos[r][2]:continue
            yield dict(pos,**{r:p})
            break

def critical(m,policy):
    asked=policy.get('critical_pairs',[])
    nets=policy.get('critical_nets',policy.get('priority',[]))
    if any(n not in m['known'] for n in nets):raise ValueError('critical policy includes unknown/blocked net')
    endpoints=defaultdict(list)
    for r,p in m['parts'].items():
        for pin,n in p['pins'].items():
            if n in m['known']:endpoints[n].append([r,str(pin)])
    if asked:
        for v in asked:
            n=v['net']
            if v['from'] not in endpoints[n] or v['to'] not in endpoints[n] or v['from']==v['to']:raise ValueError('critical endpoints not same verified PCB net')
        return asked
    if not nets:
        nets=[n for n,p in endpoints.items() if len(p)==2 and n not in m['supply'] and m['owner'][p[0][0]]!=m['owner'][p[1][0]]]
    output=[]
    for n in nets[:8]:
        p=endpoints[n]
        if len(p)==2:output.append(dict(net=n,**{'from':p[0],'to':p[1]}))
        elif len(p)>2:
            # Explicitly trial one branch; no assertion of entire multi-terminal net.
            output.append(dict(net=n,**{'from':p[0],'to':p[-1]},branch_only=True))
    return output

def probe(pads,frame,pairs,width,clear,keepouts,widths=None,*,net_layers=None,route_layers=None,layer_keepouts=None,rounded_outline=None):
    import shapely
    from shapely.geometry import box,LineString
    from grid_route import search
    from power_corridor import allowed_layers
    layer_keepouts=layer_keepouts or {}
    routes=[];prior=[]
    def finish(a,b,step):
        x,y=a;u,v=b;dx=u-x;dy=v-y;q=min(abs(dx),abs(dy))
        sx=1 if dx>=0 else -1;sy=1 if dy>=0 else -1
        yield [a,(x+sx*q,y+sy*q),b]
        yield [a,(u-sx*q,v-sy*q),b]
    for pair in pairs:
        net=pair['net'];pair_width=float((widths or {}).get(net,width))
        aa=[p for p in pads if [p['ref'],str(p['pin'])]==list(map(str,pair['from'])) and p['net']==net]
        bb=[p for p in pads if [p['ref'],str(p['pin'])]==list(map(str,pair['to'])) and p['net']==net]
        if len(aa)!=1 or len(bb)!=1:routes.append(dict(pair=pair,status='ambiguous_or_missing_endpoint'));continue
        a,b=aa[0],bb[0]
        if rounded_outline:
            from rounded_outline import polygon
            area=polygon(rounded_outline).buffer(-(pair_width/2+clear),join_style=2)
        else:area=box(*frame).buffer(-(pair_width/2+clear))
        if area.is_empty:routes.append(dict(pair=pair,status='not_routed_by_bounded_trial'));continue
        best=None
        for layer in allowed_layers(a,b,net,net_layers,route_layers):
            obstacles=[box(*p['box']) for p in pads if layer in p['layers'] and p['net']!=net]+[box(*k) for k in [*keepouts,*layer_keepouts.get(layer,[])] if k[0]<k[2] and k[1]<k[3]]
            allob=shapely.union_all(obstacles)
            # Keep prior centerlines as obstacles expanded for unequal physical widths.
            other=[g.buffer(w/2) for n,z,g,w in prior if z==layer and n!=net]
            def legal(points):
                points=[tuple(p) for p in points]
                clean=[p for j,p in enumerate(points) if j==0 or p!=points[j-1]]
                if len(clean)<2:return None
                line=LineString(clean)
                if not area.covers(line) or line.distance(allob)<pair_width/2+clear-1e-7 or any(line.distance(s)<pair_width/2+clear-1e-7 for s in other):return None
                return line
            proposals=list(finish(a['xy'],b['xy'],8));tested=0
            for pts in proposals:
                line=legal(pts)
                if line is not None and (best is None or line.length<best[0]):best=(line.length,layer,line)
            if best is None:
                for pts in search(a['xy'],b['xy'],12,area,obstacles,other,pair_width/2+clear,pair_width/2+clear,finish,limit=9500):
                    tested+=1;line=legal(pts)
                    if line is not None:best=(line.length,layer,line);break
                    if tested>12:break
        if best:
            length,layer,line=best;prior.append((net,layer,line,pair_width))
            routes.append(dict(pair=pair,status='geometry_trial',layer=layer,length_mm=length*MM,path_mil=list(line.coords),vias=0))
        else:routes.append(dict(pair=pair,status='not_routed_by_bounded_trial'))
    return routes

def power_bank_prior(m,frame,pos,pads,rules,pairs,quick=False):
    # Explicit per-net policies and physical pads only. This estimate is not
    # proof of a copper zone. Use conservative placed-component bounds for
    # declared component-relative keepouts until native exact resolution.
    plans=rules.get('power_copper_plan',[])
    if not plans:return {'scope':'not_applicable','unresolved_count':0,'conflicts_count':0,'cost_mm':0.,'rails':[]}
    from layout_copper_constraints import explicit_plan,bank_constraints
    plan=explicit_plan(rules);keep=bank_constraints(m,pos,rules,plan)
    from power_bank_preflight import evaluate_bank_geometry
    from copper_generation_margin import generation_edge_mm
    return evaluate_bank_geometry(pads,frame,plans,float(rules.get('clearance_mil',6)),
        rounded_outline=m.get('rounded_outline'),
        edge_clearance_mm=generation_edge_mm(rules),
        keepouts=keep,topology=m.get('power_topology'),ground_nets=m['ground'],
        critical_pairs=pairs,quick=quick,
        planned_ground_layers=plan['layers'] if plan and not m.get('domain_layout') and set(m['ground'])=={plan['net']} else [])


def assess(m,frame,pos,pairs,rules):
    bb={};pads=[];mechanical={};issues=[];edge=rules.get('edge_mm',3)/MM;spacing=rules.get('assembly_gap_mm',1.0)/MM
    marker_checks={}
    for r in m.get('mechanical_locators',{}):
        if r not in pos:raise ValueError('missing fixed mechanical locator '+r)
    if m.get('mechanical_locators') and tuple(frame)!=tuple(m['frame']):raise ValueError('fixed mechanical locator frame changed')
    for r,p in pos.items():
        b,pb,pp=realised(m,r,p);bb[r]=b;pads.extend(pp)
        if m.get("domain_layout") and r not in m.get('mechanical_locators',{}):
            from domain_layout import legal as domain_legal
            if not domain_legal(m["domain_layout"],m["o"][r][p[2]],p,m["domain_clear_mil"]):
                issues.append("actual pad crosses explicit domain "+r)
        mech=side_opening(m,r,p,frame,edge)
        if mech:mechanical[r]=mech
        elif r in m.get('mechanical_locators',{}):
            # Board containment was established from the actual radial body,
            # not the square corners of its conservative routing obstacle.
            if tuple(p)!=tuple(m['fixed'][r]):issues.append('fixed mechanical locator moved '+r)
        elif r in m.get('rounded_fixed_markers',{}):
            from rounded_outline import point_inside
            marker=m['rounded_fixed_markers'][r]
            inside_marker=tuple(p)==tuple(m['fixed'][r]) and point_inside(m['rounded_outline'],p[0],p[1],marker['radius_mil'])
            marker_checks[r]=dict(marker,inside_physical_rounded_outline=inside_marker)
            if not inside_marker:issues.append('actual fixed circular marker crosses rounded edge '+r)
        elif not board_inside(m,b,frame,edge):issues.append('edge/body '+r)
        if pb is not None and m.get('rounded_outline') and not board_inside(m,pb,frame,edge if not mech else m['ports'][r].get('pad_edge_mil',edge)):
            issues.append('actual rounded edge/pad '+r)
        if m['ports'].get(r,{}).get('kind')=='side' and not mech:issues.append('connector opening '+r)
        rule=m['ports'].get(r,{})
        if rule.get('kind')=='vertical' and rule.get('vertical_edge'):
            wall=rule['vertical_edge'];off={'left':b[0]-frame[0],'right':frame[2]-b[2],'top':frame[3]-b[3],'bottom':b[1]-frame[1]}[wall]
            if abs(off-edge)>1e-5:issues.append('explicit vertical connector edge '+r)
        if rule.get('rotation_angles_deg') and p[2] not in rule['rotation_angles_deg']:issues.append('explicit connector rotation '+r)
    from static_mechanical import axis_body_issue
    from external_module_envelope import body_clear as external_clear
    for r,b in bb.items():
        if axis_body_issue(m.get('mechanical_axis'),r,b):issues.append('fixed mechanical axis exclusion '+r)
        for e in m.get('assembly_envelopes',()):
            if not external_clear(b,r,e,spacing):issues.append('external assembly body clearance '+r+' '+e['id'])
        for h in m.get('static_mechanical',[]):
            if h.get('owner_ref')==r:continue
            if gap(b,tuple(h['box']))<spacing-1e-6:issues.append('fixed '+h.get('kind','NPTH')+' mechanical clearance '+r+' '+h['id'])
            if h.get('kind')=='mechanical_locator':
                from mechanical_locator_geometry import expanded_box
                protected=expanded_box(h,float(rules.get('clearance_mil',6)))
                if any(p['ref']==r and gap(p['box'],protected)<1e-8 for p in pads):
                    issues.append('electrical pad crosses verified locator clearance '+r+' '+h['id'])
    for r,q in itertools.combinations(bb,2):
        if gap(bb[r],bb[q])<spacing-1e-6:issues.append('assembly gap '+r+' '+q)
    for r,v in mechanical.items():
        for q,b in bb.items():
            if q!=r and gap(tuple(v['corridor']),b)<1e-6:issues.append('connector clearance '+r+' '+q)
    bynet=defaultdict(list)
    for p in pads:
        if p['net'] in m['known']:bynet[p['net']].append(p['xy'])
    lens={n:sum(max(v)-min(v) for v in zip(*pts))*MM for n,pts in bynet.items()}
    groups={}
    for a,rs in m['groups'].items():
        groups[a]={'refs':rs,'bbox_mm':[v*MM for v in union([bb[r] for r in rs])]}
    passives={}
    for r in pos:
        if not ispassive(r):continue
        a=m['owner'][r]
        shared=set(m['parts'][r]['pins'].values())&set(m['parts'].get(a,{}).get('pins',{}).values())&m['known']-m['supply']
        pp=[p for p in pads if p['ref']==r and p['net'] in shared]
        qq=[p for p in pads if p['ref']==a and p['net'] in shared]
        spans=[dist(p['xy'],q['xy'])*MM for p in pp for q in qq if p['net']==q['net']]
        link=m['links'].get(r)
        owned=m.get('bound_bypass',{}).get(r)
        if not link and owned:
            # Exact current-project critical pair evidence is a distinct
            # ownership basis; do not equate shared rail name with ownership.
            detail=[]
            for pin,q,peerpin,n in owned:
                lp=[p for p in pads if p['ref']==r and p['pin']==pin and p['net']==n]
                lq=[p for p in pads if p['ref']==q and p['pin']==peerpin and p['net']==n]
                if len(lp)!=1 or len(lq)!=1:break
                detail.append(dict(net=n,pin=pin,peer=q,peer_pin=peerpin,length_mm=dist(lp[0]['xy'],lq[0]['xy'])*MM))
            if len(detail)==len(owned):
                primary=next((z for z in detail if z['net'] not in m['ground']),detail[0])
                link=dict(peer=primary['peer'],net=primary['net'],pin=primary['pin'],peer_pin=primary['peer_pin'],
                          evidence='exact explicit critical pin-pair ownership; physical loop remains subject to actual route/CAM',pairs=detail)
        if link:
            q=link['peer'];n=link['net'];lp=[p for p in pads if p['ref']==r and p['net']==n and (not link.get('pin') or p['pin']==link['pin'])];lq=[p for p in pads if p['ref']==q and p['net']==n and (not link.get('peer_pin') or p['pin']==link['peer_pin'])]
            lpdist=min((dist(p['xy'],v['xy'])*MM for p in lp for v in lq),default=None)
        else:lpdist=None
        passives[r]=dict(anchor=a,shared=sorted(shared),nearest_pin_mm=min(spans,default=None),functional_link=link,link_pin_mm=lpdist)
    from power_corridor import layer_keepouts
    track_keepouts=layer_keepouts(m,pos,rules)
    if m.get("domain_layout"):
        for layer in (1,2):track_keepouts[layer]=[ *track_keepouts.get(layer,[]), *m["domain_layout"]["barriers"] ]
    # The probe itself expands ordinary obstacles by route clearance and
    # half width. Supplement that with the native SAFE lower bound at NPTH.
    from mechanical_locator_geometry import clearance_mil
    clear=float(rules.get('clearance_mil',6));static=[]
    for h in m.get('static_mechanical',[]):
        b=h['box']
        if h.get('kind')=='mechanical_locator':
            add=clearance_mil(h,clear)-clear
            b=(b[0]-add,b[1]-add,b[2]+add,b[3]+add)
        static.append(b)
    def try_order(order):
        return probe(pads,frame,order,float(rules.get('width_mil',6)),clear,[v['corridor'] for v in mechanical.values()]+static,widths=rules.get('widths',{}),net_layers=rules.get('net_layers'),route_layers=rules.get('route_layers'),layer_keepouts=track_keepouts,rounded_outline=m.get('rounded_outline'))
    paths=try_order(pairs) if not issues else []
    trials=[paths]
    if paths and any(p['status']!='geometry_trial' for p in paths):
        failed=[p['pair'] for p in paths if p['status']!='geometry_trial']
        # Actual rip-up in memory, route the blocked branch first; no final copper is written.
        retry=try_order(failed+[p for p in pairs if p not in failed])
        trials.append(retry)
        if sum(p['status']=='geometry_trial' for p in retry)>sum(p['status']=='geometry_trial' for p in paths):paths=retry
    from functional import links,report,cost
    from study_rules import weights
    verified=links(m["reference"],m["parts"],[(p["ref"],p["net"],p["box"],str(p["pin"]),p["layers"]) for p in pads])
    bias=weights(lens)
    study_cost=sum(cost(p,{})*MM for p in verified)+sum(v*bias.get(k,1) for k,v in lens.items())
    power=PT.evaluate(m,m['power_topology'],pos,spacing,paths=paths)
    # Penalize wide, crooked current paths, even if a short trace can route them.
    bank_spread=0.
    for rail in rules.get('power_copper_plan',[]):
        wanted={tuple(k) for k in rail.get('anchors',[])}
        xy=[p['xy'] for p in pads if p['net']==rail['net'] and (p['ref'],str(p['pin'])) in wanted]
        if len(xy)>=3 and len(xy)==len(wanted):
            bank_spread+=min(max(v)-min(v) for v in zip(*xy))*MM
    power['anchor_spread_mm']=bank_spread
    bank_prior=power_bank_prior(m,frame,pos,pads,rules,pairs)
    from joint_rail_feedback import layout_objective
    joint=layout_objective(bank_prior,rules.get('power_copper_plan',[]))
    if joint is not None:bank_prior['joint_rail_objective']=joint
    from power_pin_contract import contract as pin_contract, geometry as pin_geometry
    pin_metrics=pin_geometry(pin_contract(m,rules),pos,pads)
    channel=MC.evaluate(m,frame,pos,rules,paths=paths,graph=m.get('multichannel_graph'))
    study_cost+=float(channel.get('penalty_mm',0.))
    repeated=RS.measure(m,pos,m.get('repeated_star_graph'))
    study_cost+=float(repeated.get('penalty_mm',0.))
    ref_eval={}
    if m.get('reference_profile'):
        import topology_reference
        ref_eval=topology_reference.compare_candidate(m['reference_profile'],pads)
        study_cost+=float(ref_eval.get('score',0))
    alignment={}
    if m.get('visual_constraints'):
        import topology_visual_reference as V
        alignment=V.alignment_score(m['visual_constraints'],pads)
        study_cost+=alignment['score']+1000*alignment['missing_groups']
    # Expose the limited basis instead of declaring blanket agreement with
    # EDA from one footprint demonstration. Never substitutes for native DRC.
    annotations={'scope':'conservative placed-device envelope estimate; native per-board spacing remains required','native_device_spacing_verified':False,'reference_stroked_circles':0,'other_local_vectors_unverified':0}
    for fp in m.get('visual',{}).get('footprint_bindings',{}).values():
        for item in m['visual'].get('native_device_bounds',{}).get(fp,()):
            k='reference_stroked_circles' if item.get('clearance_basis')=='stroked_circle_reference_example' else 'other_local_vectors_unverified'
            annotations[k]+=1
    board_area=(frame[2]-frame[0])*(frame[3]-frame[1]);shape_evidence={}
    if m.get('rounded_outline'):
        from rounded_outline import polygon
        board_area=polygon(m['rounded_outline']).area
        shape_evidence={'actual_board_area_mm2':board_area*MM**2,'rounded_outline':m['rounded_outline'],
                        'body_utilisation_scope':'conservative body AABB sum versus inscribed actual rounded material area'}
    return dict(**shape_evidence,**({'rounded_fixed_marker_geometry':marker_checks} if marker_checks else {}),**({'power_pin_geometry':pin_metrics} if pin_metrics else {}),native_device_envelope_evidence=annotations,power_quality=power,visual_alignment=alignment,reference_geometry=ref_eval,power_bank_preflight=bank_prior,multichannel_layout=channel,repeated_star_layout=repeated,study_cost=study_cost,pin_pairs=report(verified,{}),issues=issues,board_mm=[(frame[2]-frame[0])*MM,(frame[3]-frame[1])*MM],positions=pos,hpwl_mm=sum(lens.values()),net_spans_mm=lens,groups=groups,passives=passives,mechanical=mechanical,trial_paths=paths,trial_orders=[[{'pair':p['pair'],'status':p['status']} for p in trial] for trial in trials],body_enclosure_utilisation=sum((b[2]-b[0])*(b[3]-b[1]) for b in bb.values())/board_area)

def save_candidate(m,pos,frame,out):
    from edit import Document
    from local_design import replace
    from schematic_plan import add_frame
    from native import read
    from output_paths import copy_project
    for r in m.get('mechanical_locators',{}):
        if r not in pos or tuple(pos[r])!=tuple(m['fixed'][r]):raise ValueError('mechanical locator candidate pose changed '+r)
    if m.get('mechanical_locators') and tuple(frame)!=tuple(m['frame']):raise ValueError('fixed mechanical locator board frame changed')
    out.mkdir();copy_project(m['index'].parent,out/'Project',symlinks=False)
    index=out/'Project'/m['index'].name;pcb=get_board(index);doc=Document(pcb,'PCB')
    ids={}
    for r in pos:
        if r in m['fixed']:continue
        cid,c=doc.target(r);ids[cid]=(r,c)
    for i,t,id,o in doc.rows:
        key=id if t=='COMPONENT' else o.get('parentId') if o else None
        if key not in ids or t not in ('COMPONENT','ATTR') or o.get('x') is None or o.get('y') is None:continue
        r,c=ids[key];x,y,a=pos[r];delta=a-(c['angle'] or 0)
        if t=='COMPONENT':new=dict(o,x=x,y=y,angle=a)
        else:
            dx,dy=rot(o['x']-c['x'],o['y']-c['y'],delta);new=dict(o,x=x+dx,y=y+dy)
            if o.get('angle') is not None:
                new['angle']=(o['angle']+delta)%360
                if o.get('key')=='Designator':new['angle']%=180
        if new!=o:replace(doc,i,new)
    if doc.changes:doc.save()
    if not m['frame']:add_frame(Document(pcb,'PCB'),frame)
    if m.get('rounded_outline'):
        from rounded_outline import assert_preserved
        assert_preserved(m['pcb'],pcb)
    before=read(m['pcb'])['parts'];after=read(pcb)['parts']
    if before.keys()!=after.keys() or any(dict(before[r],x=after[r]['x'],y=after[r]['y'],angle=after[r]['angle'])!=after[r] for r in before):raise ValueError('saved part identity/pad net changed')
    for r,(x,y,a) in pos.items():
        if any(abs(after[r][k]-v)>1e-5 for k,v in zip(('x','y','angle'),(x,y,a))):raise ValueError('saved geometry differs')
    original={(t,i):o for _,t,i,o in Document(m['pcb'],'PCB').rows}
    saved={(t,i):o for _,t,i,o in Document(pcb,'PCB').rows}
    for k,o in original.items():
        q=saved.get(k)
        if q is None:raise ValueError('original object disappeared '+str(k))
        if k[0] in ('COMPONENT','ATTR'):
            o={z:v for z,v in o.items() if z not in ('x','y','angle')}
            q={z:v for z,v in q.items() if z not in ('x','y','angle')}
        if o!=q:raise ValueError('other object modified '+str(k))
    for k in saved.keys()-original.keys():
        if k[0]!='POLY' or saved[k].get('polyType')!='BOARD_OUTLINE' or m['frame']:raise ValueError('unexpected new object '+str(k))
    for source in m['index'].parent.rglob('*'):
        if source.is_file() and source.resolve()!=m['pcb'].resolve():
            copy=index.parent/source.relative_to(m['index'].parent)
            if not copy.is_file() or sha(source)!=sha(copy):raise ValueError('other project file changed: '+source.name)
    return index,pcb

def run(index:Path,context:dict):
    index=Path(index).resolve();stage=Path(context['stage_dir']).resolve()
    # The input is a staging copy. This module never writes to it.
    if stage==index.parent or index.parent in stage.parents:raise ValueError('stage_dir must be outside input project')
    stage.mkdir(parents=True,exist_ok=True)
    before=sha(get_board(index));issues=[];evidence={};candidates=[]
    rules=dict(context.get('rules',{}));policy=dict(context.get('policy',{}))
    # Match the effective native-route policy, including derived power rail constraints.
    for k in ('widths','net_layers','route_layers'):
        if k in context.get('routing_policy',{}):rules[k]=context['routing_policy'][k]
        elif k in policy:rules[k]=policy[k]
    try:
        from skill_study_evidence import capture,unchanged,layout_reference
        study_profile=capture()
        if context.get('study_snapshot') is not None:unchanged(context['study_snapshot'])
        m=model(index,context);graph=m['power_topology']
        channel_graph=None if m.get("domain_layout") else MC.infer(m,rules);m['multichannel_graph']=channel_graph
        star_graph=None if m.get("domain_layout") else RS.infer(m,rules);m['repeated_star_graph']=star_graph
        differential_graph=None if m.get("domain_layout") else DC.infer(m,rules,policy);m['bound_bypass']=DC.bound_bypass(m,policy)
        base_pairs=critical(m,policy)
        # Exact pin-to-pin supply and return chains, not one arbitrary net span.
        mandatory=dict(graph,pairs=[p for p in graph['pairs'] if p['mandatory']])
        pairs=PT.merged_pairs(base_pairs,mandatory)
        feedback_refs,feedback_targets=PT.feedback_focus(m,context.get('iteration_feedback',[]))
        seed=int(context.get('iteration_index',0))*3
        native_bound=False
        if context.get('native_baseline') and context.get('baseline_index'):
            from native_authority import require_current,saved_identity
            from transaction import binding
            baseline=Path(context['baseline_index']).resolve()
            require_current(baseline,context['native_baseline']['native_authority'])
            native_bound=saved_identity(index)[0]==saved_identity(baseline)[0]
            if not native_bound:raise ValueError('native baseline identity differs')
            if context.get('source_binding'):
                nonpcb=lambda b:{k:v for k,v in b.items() if not str(k).lower().endswith('.epcb2')}
                if nonpcb(binding(index))!=nonpcb(context['source_binding']):raise ValueError('non-PCB source binding changed')
        edge=rules.get('edge_mm',3)/MM;spacing=rules.get('assembly_gap_mm',1.0)/MM
        from task_feedback import progress
        frames=list(choose_frames(m,rules))
        # An explicitly fixed outline or user dimensions remain immutable.
        # A congested free trial may test one modestly roomier aspect ratio
        # only when actual endpoint/assembly feedback authorizes a replan.
        if feedback_refs and not m['frame'] and not rules.get('board_mm'):
            x,y,z,w=frames[-1];factor=1.10
            frames[-1]=(x,w-(w-y)*factor,x+(z-x)*factor,w)
        def placement_key(pos,frame=None):
            q=PT.evaluate(m,graph,pos,spacing)
            alignment=0.;miss=0
            if m.get('visual_constraints'):
                import topology_visual_reference as V
                rows=[z for r,p in pos.items() for z in realised(m,r,p)[2]]
                align=V.alignment_score(m['visual_constraints'],rows)
                alignment=float(align['score']);miss=align['missing_groups']
            row=[z for r,p in pos.items() for z in realised(m,r,p)[2]]
            qp=power_bank_prior(m,frame or m['frame'] or frames[0],pos,row,rules,pairs,quick=True)
            return (len(q['mandatory_failures']),miss,round(alignment,3) if feedback_refs else 0.,q['weighted_pair_mm'],qp.get('unresolved_count',0),qp.get('cost_mm',0),alignment)
        def bank_options(frame,pos,focus):
            # First jointly place a full bank, then the other bank where a
            # legal compositional candidate exists. Actual complete geometry,
            # not just an alignment score, is passed to the route engine.
            outs=[]
            for refs,one in PT.aligned_bank_variants(m,frame,pos,graph,edge,spacing,focus,max_results=4):
                outs.append((one,set(refs)))
                others=set(r for g in m.get('visual_constraints',{}).get('alignment_groups',[]) for r in g['refs'])-set(refs)
                if others:
                    for rr,two in PT.aligned_bank_variants(m,frame,one,graph,edge,spacing,others,max_results=2):
                        outs.append((two,set(refs)|set(rr)))
            return outs
        dot_request=context.get("dot_layout_request")
        dot_plans=None;dot_receipt=None
        if dot_request is not None or context.get("dot_authorized") is True:
            if not callable(dot_request) or context.get("dot_authorized") is not True or context.get("authorization",{}).get("external_ai") is not False:
                raise ValueError("Dot layout requires explicit full-Skill authorization")
            if not native_bound or m["missing"] or m["reference"]["blocked"]:
                raise ValueError("Dot layout requires actual native source and connector/electrical evidence")
            dot_plans,dot_receipt=dot_request(index,m,frames,pairs,rules,context.get("iteration_feedback",[]),context.get("index_binding"))
            if len(dot_plans)!=3:raise ValueError("Dot layout requires three proposals")
            frames=[x["frame"] for x in dot_plans]
        channel_cache={};star_cache={};diff_cache={}
        for j,frame in enumerate(frames):
            progress(f"功能布局 · 评估板框 {j+1}/{len(frames)}")
            try:
                style=j+seed
                if dot_plans is not None:
                    pos=dot_plans[j]["positions"]
                else:
                    bank=None
                    if channel_graph:
                        if frame not in channel_cache:
                            channel_cache[frame]=MC.bank_variants(m,frame,edge,spacing,rules,channel_graph)
                        opts=channel_cache[frame]
                        ordered=opts[(style%len(opts)):]+opts[:(style%len(opts))] if opts else []
                        bank=next((p for p in ordered if all(p!=c['positions'] for c in candidates)),None)
                    if bank is None and star_graph and j<2:
                        if frame not in star_cache:star_cache[frame]=RS.candidates(m,frame,edge,spacing,rules,star_graph)
                        opts=star_cache[frame]
                        ordered=opts[(style%len(opts)):]+opts[:(style%len(opts))] if opts else []
                        bank=next((p for p in ordered if all(p!=c['positions'] for c in candidates)),None)
                    if bank is None and differential_graph and j<2:
                        if frame not in diff_cache:diff_cache[frame]=DC.variants(m,frame,edge,spacing,rules,policy,differential_graph)
                        opts=diff_cache[frame]
                        # Each pitch alternative includes ordinary and exact
                        # bypass variants. Skip in pairs to compare actual pitch
                        # and residual-placement alternatives before feedback.
                        k=(style*6)%len(opts) if opts else 0
                        ordered=opts[k:]+opts[:k]
                        bank=next((p for p in ordered if all(p!=c['positions'] for c in candidates)),None)
                    if bank is not None:pos=bank
                    else:pos=pack(m,frame,style,edge,spacing)
                    if bank is not None or m.get("domain_layout"):pass
                    elif graph['stages']:
                        options=[PT.cluster_repack(m,frame,pos,graph,edge,spacing,style+k,feedback_refs) for k in range(8)]
                        legal=[pos]+[p for p in options if p is not None]
                        # Preserve feasible critical geometry while actually using
                        # feedback-targeted alignment and hot-loop moves.
                        pos=min(legal,key=lambda p:placement_key(p,frame))
                        if feedback_refs:
                            legal.extend(p for p,_ in bank_options(frame,pos,feedback_refs))
                            pos=min(legal,key=lambda p:placement_key(p,frame))
                        # Refinement cannot silently undo requested bank alignment.
                        alt=refine(m,frame,pos,pairs,edge,spacing,{r for q in graph['pairs'] for r in (q['from'][0],q['to'][0])})
                        if placement_key(alt,frame)<placement_key(pos,frame):pos=alt
                    else:pos=refine(m,frame,pos,pairs,edge,spacing)
                metrics=assess(m,frame,pos,pairs,rules)
                # Explicitly predictive; not an added electrical/native hard gate.
                # Keep the source text unchanged and assess actual saved-pose proposal.
                from layout_silk_reservation import assess as silk_slots,focus_refs
                silk_focus=set(m.get('prior_silk_focus',()))|focus_refs(context.get('iteration_feedback',[]))
                try:
                    metrics['silk_reservations']=silk_slots(m,frame,pos,focus=silk_focus)
                except (KeyError,TypeError,ValueError,RuntimeError,AttributeError) as exc:
                    metrics['silk_reservations']={'unsupported':[str(exc)],'blocked':[],
                        'prior_target_misses':[],'prior_target_unknown':sorted(silk_focus),'planning_error':True,'provisional_only':True,'manufacturing_approval':False}
                candidate,pcb=save_candidate(m,pos,frame,stage/f'candidate-{j+1}')
                metrics.update(candidate=str(candidate),pcb_sha256=sha(pcb),frame=frame,layout_seed=style,feedback_refs=sorted(feedback_refs))
                if dot_plans is not None:
                    metrics.update(dot_candidate_name=dot_plans[j]['name'],dot_rationale=dot_plans[j]['rationale'])
                    if "warm_start_change" in dot_plans[j]:
                        metrics["warm_start_change"]=dot_plans[j]["warm_start_change"]
                candidates.append(metrics)
            except (RuntimeError,ValueError) as exc:issues.append('candidate %d: %s'%(j+1,exc))
        if m['missing']:issues.append('unverified connector/structure type '+', '.join(m['missing']))
        if m['visual']['device_fallback'] and not (native_bound and context['native_baseline']['native_authority'].get('exact_embedded_footprint_fallback')==m['visual']['device_fallback'] and saved_identity(index)[1]==m['visual']['device_fallback']):issues.append('device footprint fallback '+','.join(m['visual']['device_fallback']))
        if not m['reference']['passed'] and not native_bound:issues.append('native schematic/PCB evidence unresolved')
        if len(candidates)!=3 or len({json.dumps(c['positions'],sort_keys=True) for c in candidates})!=3:issues.append('three distinct feasible candidates not established')
        if dot_plans is not None and sum(not c['issues'] and bool(c['trial_paths']) and all(p['status']=='geometry_trial' for p in c['trial_paths']) for c in candidates)!=3:
            issues.append('Dot did not establish three independently feasible layouts and critical trials')
        from power_pin_contract import rank_prefix as pin_rank
        from joint_rail_feedback import rank as joint_bank_rank
        from layout_silk_reservation import ranking as silk_rank
        best=min(candidates,key=lambda c:(len(c['issues']),len(c['power_quality']['mandatory_failures']),sum(p['status']!='geometry_trial' for p in c['trial_paths']),pin_rank(c)[:2],joint_bank_rank(c.get('power_bank_preflight',{})),pin_rank(c)[2:],c['power_quality']['weighted_pair_mm'],c.get('power_bank_preflight',{}).get('unresolved_count',0),c.get('power_bank_preflight',{}).get('conflicts_count',0),c.get('multichannel_layout',{}).get('penalty_mm',0.),c.get('power_bank_preflight',{}).get('cost_mm',0.),silk_rank(c)[0],c['study_cost'],c['hpwl_mm'],silk_rank(c)[1])) if candidates else None
        benchmark=None
        benchmark_index=context.get('layout_benchmark') or (index if policy.get('preserve_layout') is True and m['frame'] else None)
        if dot_plans is not None and benchmark_index:
            raise ValueError("Fresh Dot layout cannot be replaced by a preserved/benchmark project")
        if benchmark_index and best:
            benchmark_index=Path(benchmark_index).resolve()
            bm=model(benchmark_index,context)
            if set(bm['parts'])!=set(m['parts']) or any(dict(m['parts'][r],x=bm['parts'][r]['x'],y=bm['parts'][r]['y'],angle=bm['parts'][r]['angle'])!=bm['parts'][r] for r in m['parts']):
                raise ValueError('benchmark is not electrically/footprint/side identical')
            if bm['visual']['footprint_bindings']!=m['visual']['footprint_bindings'] or not bm['frame']:
                raise ValueError('benchmark footprint/frame identity incomplete')
            bp={r:(p['x'],p['y'],p['angle'] or 0) for r,p in bm['parts'].items()}
            benchmark=assess(bm,bm['frame'],bp,pairs,rules)
            benchmark.update(index=str(benchmark_index),pcb_sha256=sha(bm['pcb']))
            better=not benchmark['issues'] and all(p['status']=='geometry_trial' for p in benchmark['trial_paths']) and benchmark['hpwl_mm']<best['hpwl_mm'] and math.prod(benchmark['board_mm'])<=math.prod(best['board_mm'])
            if better or (policy.get('preserve_layout') is True and not benchmark['issues'] and all(p['status']=='geometry_trial' for p in benchmark['trial_paths'])):
                accepted_size=rules.get('board_mm') is None or all(abs(x-y)<.01 for x,y in zip(rules['board_mm'],benchmark['board_mm'])) or rules.get('allow_benchmark_board_mm')==benchmark['board_mm']
                if (context.get('prefer_verified_benchmark') is True or policy.get('preserve_layout') is True) and accepted_size:
                    from output_paths import copy_project
                    target=stage/'benchmark-retained'
                    target.mkdir()
                    copy_project(benchmark_index.parent,target/'Project',symlinks=False)
                    ci=target/'Project'/benchmark_index.name
                    if sha(get_board(ci))!=benchmark['pcb_sha256']:raise ValueError('benchmark staged copy differs')
                    best=dict(benchmark,candidate=str(ci),selection='retained_same_source_benchmark')
                    # Preserve unresolved evidence; selecting an existing candidate is not an approval.
                    candidates.append(best) # selected retained benchmark remains in candidate evidence
                else:issues.append('existing benchmark is better; preserve it, automatic re-layout not recommended')
        if dot_plans is None and best and policy.get('route_engine')=='local' and native_bound and not m['missing'] and not m['reference']['blocked'] and not benchmark_index:
            from local_planner import compare
            def feedback(c):
                # Use actual failed branches first, then the longest routed chains.
                attempts=c.get('route_screen',{}).get('attempts',[])
                last=attempts[-1] if attempts else {}
                failed=[{'net':n,'from':a,'to':b} for n,a,b in last.get('unrouted',[])]
                failed.extend(t['pair'] for t in c['trial_paths'] if t['status']!='geometry_trial')
                chains=sorted(last.get('critical_chains',[]),key=lambda x:x.get('route_length_mm') or 0,reverse=True)
                targets=failed+chains or pairs
                frame=c['frame']
                # Exhaust independent endpoint moves if a joint move fails.
                def proposals():
                    # Local candidate hypotheses only; use explicit, truly
                    # bound pairs and the same standard layout/route gates.
                    from single_driver_fanout import variants as single_driver_variants, stage_rules as driver_stage_rules
                    for joint in single_driver_variants(m,frame,driver_stage_rules(rules,policy)):
                        yield joint,{r for r in joint if joint[r]!=c['positions'][r]}
                    if channel_graph:
                        for joint in MC.bank_variants(m,frame,edge,spacing,rules,channel_graph):
                            yield joint,{r for r in joint if joint[r]!=c['positions'][r]}
                    if star_graph:
                        for joint in RS.candidates(m,frame,edge,spacing,rules,star_graph):
                            yield joint,{r for r in joint if joint[r]!=c['positions'][r]}
                    if differential_graph:
                        for joint in DC.variants(m,frame,edge,spacing,rules,policy,differential_graph):
                            yield joint,{r for r in joint if joint[r]!=c['positions'][r]}
                    if graph['stages']:
                        # Actual prior route failures identify the exact hot
                        # endpoints; do not convert common GND into all refs.
                        power_fail=[z for z in c.get('route_screen',{}).get('power_actual',{}).get('chains',[]) if z.get('status')!='ok']
                        hot={r for z in power_fail for r in (z['from'][0],z['to'][0])}
                        visual_fail={r for g in c.get('visual_alignment',{}).get('groups',[]) if g.get('cost') is None or g.get('alignment_spread_mm',0)>1.0 or g.get('direction_mismatch',0)>1e-9 for r in g['refs']}
                        focus=hot|visual_fail|feedback_refs
                        if focus:
                            bank=bank_options(frame,c['positions'],focus)
                            for pos,refs in sorted(bank,key=lambda z:placement_key(z[0],frame))[:3]:yield pos,refs
                        for k in range(4):
                            joint=PT.cluster_repack(m,frame,c['positions'],graph,edge,spacing,seed+len(candidates)+k,focus)
                            if joint is not None:yield joint,focus
                    for selected in [targets]+[[p] for p in targets]:
                        focus={z[k][0] for z in selected for k in ('from','to')}
                        yield refine(m,frame,c['positions'],selected,edge,spacing,focus),focus
                    for pair in targets:
                        for pos in relocate_endpoint(m,frame,c,pair,edge,spacing):
                            yield pos,{pair['from'][0],pair['to'][0]}
                for pos,focus in proposals():
                    if any(pos==old['positions'] for old in candidates):continue
                    updated=assess(m,frame,pos,pairs,rules)
                    if updated['issues']:continue
                    idx,pcb=save_candidate(m,pos,frame,stage/f'feedback-{len(candidates)+1}')
                    updated.update(candidate=str(idx),pcb_sha256=sha(pcb),feedback_from=c['pcb_sha256'],
                                   frame=frame,focus=sorted(focus),moved=[r for r in pos if pos[r]!=c['positions'][r]])
                    yield updated
            routed=compare(candidates,policy,pairs,context,stage,feedback)
            if routed:best=routed
            else:issues.append('本地试布未找到通过全板几何复核的布局，详见 route_screen')
        stage_feedback=[]
        if dot_plans is not None:
            for c in candidates:
                problems=list(c["issues"])
                failed=[p["pair"] for p in c["trial_paths"] if p["status"]!="geometry_trial"]
                if problems or failed:
                    refs=sorted({r for p in failed for r in (p["from"][0],p["to"][0])})
                    nets=sorted({p["net"] for p in failed})
                    stage_feedback.append(dict(kind="retryable_geometry",source_stage="layout",refs=refs,nets=nets,
                        message="Dot proposal "+c["dot_candidate_name"]+" rejected actual placement/trial geometry: "+"; ".join(problems)[:1600],
                        metrics=dict(candidate_pcb_sha256=c["pcb_sha256"],failed_pairs=failed[:64])))
            if not candidates:
                stage_feedback.append(dict(kind="evidence_blocker",source_stage="layout",refs=[],nets=[],
                    message="No saved candidate; inspect actual layout errors before continuing",metrics={}))
        if best:
            issues+=best['issues']
            if graph['stages'] and best.get('local_plan'):
                # Full native candidate route graph supersedes the earlier
                # same-layer probe, not the actual geometry gate.
                paths=best['route_screen']['attempts'][-1].get('critical_chains',[])
                final_trial=[dict(pair={k:q[k] for k in ('net','from','to')},status='geometry_trial' if q.get('route_length_mm') is not None else 'not_routed',length_mm=q.get('route_length_mm')) for q in paths]
                best['power_quality_actual']=PT.evaluate(m,graph,best['positions'],spacing,paths=final_trial)
                power=best['power_quality_actual']
            else:power=best['power_quality']
            for q in graph['blockers']+graph['cautions']:
                stage_feedback.append(dict(q,source_stage='layout',metrics={}))
            if graph['blockers']:issues.append('power topology unresolved; cannot assert critical circuit')
            if power['mandatory_failures']:
                issues.append('power critical loop quality failed; inspect actual endpoint metrics')
                for q in power['mandatory_failures']:
                    stage_feedback.append(dict(kind='retryable_geometry',source_stage='layout',message=q['role']+': '+q['status'],refs=[q['from'][0],q['to'][0]],nets=[q['net']],metrics={k:q[k] for k in ('direct_mm','budget_mm','trial_length_mm')}))
            if not pairs or (not best.get('local_plan') and any(p['status']!='geometry_trial' for p in best['trial_paths'])):issues.append('critical path trial incomplete')
            if len([r for r,p in best['passives'].items() if not p['shared'] and not p.get('functional_link')]):issues.append('passive functional ownership requires review for '+', '.join(r for r,p in best['passives'].items() if not p['shared'] and not p.get('functional_link')))
        limitations=['Trial is bounded single-layer branch geometry, not a full-net or physical return-path check.','Native DRC, actual reference copper, physical assembly, and final independent visual/DFM review are separate gates.','Bottom side changes require explicit footprint/assembly and routing evidence; this stage keeps existing side.']
        evidence=dict(source_pcb_sha256=before,candidates=candidates,critical_pairs=pairs,selected=best['candidate'] if best else None,blocked_nets=m['reference']['blocked'],known_nets=sorted(m['known']),limitations=limitations,benchmark=benchmark,native_baseline_verified=native_bound,power_topology=graph,iteration_index=context.get('iteration_index',0),feedback_refs=sorted(feedback_refs),feedback_targets=feedback_targets)
        if dot_plans is not None:evidence["dot_plan_receipt"]=dot_receipt
        if m.get('reference_profile'):
            import topology_reference
            topology_reference.verify_profile(m['reference_profile'])
            evidence['topology_reference']=topology_reference.public_summary(m['reference_profile'])
            if m.get('reference_visual'):
                import topology_visual_reference as V
                evidence['visual_reference']=V.public_visual_summary(V.load_visual_reference(m['reference_profile'],policy['local_reference_visual_receipt'],policy['local_reference_visual_receipt_sha256']))
                evidence['visual_alignment_constraints']=m['visual_constraints']
        unchanged(study_profile)
        evidence['study_reference']=layout_reference(study_profile,m,best,context.get('authorization',{}))
        policy_updates=dict(power_topology=graph,critical_nets=list(dict.fromkeys(policy.get('critical_nets',policy.get('priority',[]))+[p['net'] for p in pairs])),critical_pairs=pairs,ground=m['ground'],mechanical_keepouts=[v['corridor'] for v in best['mechanical'].values()] if best else [],route_probe=best['trial_paths'] if best else [])
    except (ValueError,KeyError,TypeError) as exc:
        issues.append(str(exc));best=None;policy_updates={};native_bound=False;stage_feedback=[]
    if sha(get_board(index))!=before:raise ValueError('source was modified')
    diagnostic_safe=bool(best and not best['issues'] and native_bound and not m['missing'] and not m['reference']['blocked'] and pairs and (best.get('local_plan') or all(p['status']=='geometry_trial' for p in best['trial_paths'])))
    result=dict(diagnostic_safe=diagnostic_safe,status=('passed' if not issues else 'needs_review') if best and not best['issues'] else 'blocked',candidate=best['candidate'] if best and not best['issues'] else str(index),issues=issues,evidence=evidence,policy_updates=policy_updates,feedback=stage_feedback)
    (stage/'layout-stage.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    return result
