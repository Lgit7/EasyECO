"""Planning-only label reservations from real visible source attributes.
No glyph ownership claims, no font shrink/hide, no PCB or CAM writes."""
from collections import defaultdict
import math
from shapely import affinity
from shapely.geometry import box,Point,LineString
from shapely.ops import unary_union
MM=.0254
CLEAR=.1524
ADVANTAGE=.10
MAX_OWNER_DISTANCE=1.2
MIN_OWNER_DISTANCE=.15
MASK_GUARD=.15  # planning estimate, cannot claim actual opening
def rects(v):
    """Conservative path bounds; curved arcs use complete circle."""
    pts=[]
    for path in v['paths']:
        for c in path:
            k=c[0]
            if k in ('M','L'):pts.append(tuple(c[1:3]))
            elif k=='Z':continue
            elif k=='R':
                _,x,y,w,h,*_=c;pts.extend(((x,y),(x+w,y-h)))
            elif k in ('CIRCLE','A'):
                x,y,r=c[1:4];pts.extend(((x-r,y-r),(x+r,y+r)))
            else:raise ValueError('unknown footprint geometry '+str(k))
    if not pts:return None
    a,b=min(x for x,y in pts),min(y for x,y in pts);u,v1=max(x for x,y in pts),max(y for x,y in pts)
    w=float(v.get('width') or 0)/2 if v.get('mode')=='stroke' else 0.
    g=box((a-w)*MM,(b-w)*MM,(u+w)*MM,(v1+w)*MM)
    return g if g.area else None
def silhouette(v):
    if v.get('mode')!='stroke':return rects(v)
    out=[]
    for path in v['paths']:
        if all(c[0] in ('M','L','Z') for c in path):
            pts=[tuple(x*MM for x in c[1:3]) for c in path if c[0]!='Z']
            if len(pts)<2:continue
            if path[-1][0]=='Z' and pts[-1]!=pts[0]:pts.append(pts[0])
            out.append(LineString(pts).buffer(float(v['width'])*MM/2))
        else:
            z=rects(dict(v,paths=[path]))
            if z is not None:out.append(z)
    return unary_union(out) if out else None
def footprint(g,part,pose):
    if part['layerId']==2:g=affinity.scale(g,xfact=1,yfact=-1,origin=(0,0))
    return affinity.translate(affinity.rotate(g,pose[2],origin=(0,0)),pose[0]*MM,pose[1]*MM)
def pad_rect(p):
    s=p['shape']
    if s['type']=='POLYGON':
        v=rects(dict(paths=s['paths'],mode='solid'))
        if v is None:raise ValueError('empty pad geometry')
        return v
    w,h=s['width']*MM,s['height']*MM
    return affinity.translate(affinity.rotate(box(-w/2,-h/2,w/2,h/2),p['angle'],origin=(0,0)),p['x']*MM,p['y']*MM)
def text_size(t):
    # Default EDA font is nominal, not a measured native glyph. A 45mil
    # 3-character 6mil-stroke reference has a 2.5 x 1.2mm reservation.
    # Actual glyph evidence must still be obtained from native Gerber.
    if (t.get('font_family')!='default' or t.get('origin')!='LEFT_BOTTOM' or
        t.get('mirror') or not t['text'].isascii() or not t['text'].isalnum() or
        not 0<t['size']<=150 or not 0<t['stroke_width']<=t['size']):
        return None
    h=t['size']*MM;stroke=t['stroke_width']*MM
    return (max(1.7,math.ceil((len(t['text'])*.66*h+stroke+.05)*10)/10),math.ceil((.90*h+stroke)*10)/10)
def inventory(m):
    vis=m['visual'];parts=m['parts'];mechanical=set(m.get('mechanical_locators',{}));out={};unknown=[]
    labels=defaultdict(list)
    for t in vis['texts']:
        if t.get('key')=='Designator' and t.get('ref') in parts and t['ref']==t['text']:
            labels[t['ref']].append(t)
        else:unknown.append('other native text '+str(t.get('id')))
    for ref,part in parts.items():
        if ref in mechanical:
            if labels.get(ref):unknown.append('visible mechanical text '+ref)
            continue
        ts=labels.get(ref,[])
        if not ts:unknown.append('nonmechanical designator not visible '+ref);continue
        if len(ts)!=1:unknown.append('ambiguous native designator '+ref);continue
        t=ts[0];dims=text_size(t)
        if dims is None or t['layer'] not in (3,4) or part['layerId']!=t['layer']-2:
            unknown.append('unsupported visible font/side '+ref);continue
        out[ref]=dict(ref=ref,layer=t['layer'],text=t['text'],nominal_height_mil=t['size'],
                       stroke_mil=t['stroke_width'],font=t['font_family'],reservation_mm=list(dims),
                       source_designator_id=t['id'])
    return dict(requirements=out,unsupported=unknown,mechanical_invisible=sorted(mechanical-set(labels)),
        scope='nominal planning rectangle only; actual source visibility/font untouched; independent fresh CAM required')
def planning_geometry(m,pos):
    vis=m['visual'];parts=m['parts'];body={};obs={3:[],4:[]};unknown=[];mechanical=set(m.get('mechanical_locators',{}))
    for ref,p in parts.items():
        if ref in mechanical:continue
        fp=vis['footprint_bindings'].get(ref);vs=vis['footprints'].get(fp,[])
        gs=[]
        for g in vs:
            if g.get('category') not in ('body','silk'):continue
            if g.get('kind')=='text':unknown.append('embedded footprint text '+ref);continue
            try:z=silhouette(g)
            except ValueError as exc:unknown.append(str(exc)+' '+ref);continue
            if z is None:continue
            z=footprint(z,p,pos[ref])
            if g['category']=='body':
                gs.append(z)
            else:
                l=g.get('layer')
                if l not in (3,4):unknown.append('unsupported silk layer '+ref);continue
                if p['layerId']==2:l=7-l
                obs[l].append(z)
        if gs:body[ref]=unary_union(gs).envelope
        else:unknown.append('actual body envelope unavailable '+ref)
    for pad in vis.get('pads',[]):
        ref=pad['ref']
        if ref in mechanical:continue
        try:g=pad_rect(pad)
        except (ValueError,KeyError) as exc:unknown.append('pad reservation unavailable '+ref);continue
        if ref:
            if ref not in parts:unknown.append('unbound pad '+ref);continue
            g=footprint(g,parts[ref],pos[ref])
        # pad_meta already binds layer to physical sides.
        for l in (3,4):
            if pad['layer'] in (12,l-2):obs[l].append(g.buffer(MASK_GUARD))
    for via in vis.get('vias',[]):
        g=Point(via['x']*MM,via['y']*MM).buffer(via['diameter']*MM/2+MASK_GUARD)
        for l in (3,4):obs[l].append(g)
    for ref in mechanical:
        h=m['mechanical_locators'][ref]
        a,b,c,d=h['box'];g=box(a*MM,b*MM,c*MM,d*MM)
        for l in (3,4):obs[l].append(g)
    for v in vis.get('board_graphics',[]):
        if v.get('category')!='silk':continue
        try:g=silhouette(v)
        except ValueError as exc:unknown.append(str(exc));continue
        if g is not None and v['layer'] in (3,4):obs[v['layer']].append(g)
    return body,obs,unknown
def slots(body,obs,outline,requirements):
    """Find non-overlapping independent rectangles. Misses are heuristics.
    Do not count conservative failure as actual native design or release failure."""
    out={};blocked=[];options={}
    area=outline.buffer(-CLEAR)
    for ref,t in requirements.items():
        side=t['layer'];owner=body.get(ref)
        if owner is None:blocked.append(dict(ref=ref,state='unsupported_body'));continue
        a,b,c,d=owner.bounds;cx,cy=(a+c)/2,(b+d)/2;others={r:g for r,g in body.items() if r!=ref}
        other_geo=unary_union(list(others.values()))
        obstacle=unary_union(obs[side]);fit=[]
        for angle in (0,90):
            w,h=t['reservation_mm'] if angle==0 else tuple(reversed(t['reservation_mm']))
            # Include aligned and fractional placements over a near-body interval.
            for dist in (.16,.26,.40,.60,.80,1.0,1.2):
                xs=sorted(set([cx,a,c,cx-w/4,cx+w/4,a+w/2,c-w/2]))
                ys=sorted(set([cy,b,d,cy-h/4,cy+h/4,b+h/2,d-h/2]))
                for x,y in [(x,y) for x in xs for y in (b-dist-h/2,d+dist+h/2)]+[(x,y) for y in ys for x in (a-dist-w/2,c+dist+w/2)]:
                    g=box(x-w/2,y-h/2,x+w/2,y+h/2)
                    od=g.distance(owner)
                    if not MIN_OWNER_DISTANCE-1e-8<=od<=MAX_OWNER_DISTANCE+1e-8:continue
                    if not area.covers(g) or (not obstacle.is_empty and g.distance(obstacle)<CLEAR-1e-8):continue
                    if others and (g.distance(other_geo)<od+ADVANTAGE-1e-8 or
                        min(g.centroid.distance(k.centroid) for k in others.values())<g.centroid.distance(owner.centroid)+ADVANTAGE-1e-8):continue
                    fit.append((od,g.centroid.distance(owner.centroid),angle,g))
        # Fewest slots first. No exhaustive claim of nonexistence.
        options[ref]=sorted(fit,key=lambda z:(z[0],z[1],z[2],z[3].bounds))
    occupied={3:[],4:[]}
    for ref in sorted(options,key=lambda r:(len(options[r]),r)):
        t=requirements[ref];side=t['layer'];choice=next((z for z in options[ref] if all(z[3].distance(v)>=CLEAR-1e-8 for v in occupied[side])),None)
        if choice is None:
            owner=body[ref];near=sorted((g.distance(owner),r) for r,g in body.items() if r!=ref)[:4]
            blocked.append(dict(ref=ref,state='no_slot_in_bounded_conservative_search',independent_slot_count=len(options[ref]),
                required_rectangle_mm=t['reservation_mm'],adjacent_bodies=[dict(ref=r,body_gap_mm=round(d,4)) for d,r in near],
                needed='create owner-clear space by layout change; keep original visible labels; native CAM still required'))
        else:
            _,_,angle,g=choice;occupied[side].append(g)
            out[ref]=dict(layer=side,rectangle_mm=list(g.bounds),angle_deg=angle,owner_gap_mm=round(g.distance(body[ref]),4),independent_slot_count=len(options[ref]))
    return dict(reservations=out,blocked=blocked,requested_count=len(requirements),reserved_count=len(out),
                provisional_only=True,manufacturing_approval=False,required_clearance_mm=CLEAR)
def focus_refs(feedback):
    # Only the already-recorded stage feedback's named components, not
    # guessed "bad" labels, elevate a planning miss in ranking.
    refs=set()
    for row in (feedback or []):
        if not isinstance(row,dict):continue
        msg=str(row.get('message','')).lower()
        if row.get('source_stage') in ('finish','audit','release') and any(k in msg for k in ('silk','designator','legend','丝印','位号')):
            rr=row.get('refs',[])
            if isinstance(rr,list):refs.update(r for r in rr if isinstance(r,str))
    return refs
def prior_focus(seed):
    # The caller first validates the existing prior seed's immutable binding.
    # Actual overlapping preview windows are only placement hypotheses, not
    # literal glyph attribution or a reason to mark any item accepted.
    q=(seed or {}).get('prior_actual_route_and_rejection',{}).get('actual_copper_and_held_finish',{}).get('independent_standalone_finish',{}).get('label_diagnostic',{})
    out=set()
    for row in q.get('preview_window_suspects',[]):
        if isinstance(row,dict) and isinstance(row.get('ref'),str) and type(row.get('overlap_mm2')) in (float,int) and math.isfinite(row['overlap_mm2']) and row['overlap_mm2']>0:
            out.add(row['ref'])
    return out
def assess(m,frame,pos,focus=()):
    inv=inventory(m);body,obs,unknown=planning_geometry(m,pos)
    if m.get('rounded_outline'):
        from rounded_outline import polygon
        outline=polygon(m['rounded_outline'],MM)
    else:outline=box(*(x*MM for x in frame))
    r=slots(body,obs,outline,inv['requirements']);r.update(unsupported=inv['unsupported']+unknown,mechanical_invisible=inv['mechanical_invisible'],
         scope='bounded nominal reservation geometry, actual body/expected pad mask/fixed silk; not native font/opening or release proof')
    wanted=(set(focus)&set(m['parts']))-set(m.get('mechanical_locators',{}))
    r['prior_known_targets']=sorted(wanted&set(inv['requirements']))
    r['prior_target_unknown']=sorted(wanted-set(inv['requirements']))
    r['prior_target_misses']=sorted({x['ref'] for x in r['blocked']}&set(r['prior_known_targets']))
    return r
def ranking(row):
    # Unknown font/geometry is not accepted as zero deficit.
    report=row.get('silk_reservations')
    if not report or report.get('planning_error') or (report.get('unsupported') and 'requested_count' not in report):
        # No trustworthy assessment to rank at all; sorting only, not a gate.
        return (math.inf,math.inf)
    unresolved=set(report.get('prior_target_misses',[]))|set(report.get('prior_target_unknown',[]))
    unsupported=report.get('unsupported',[])
    if unsupported:
        # Missing font/obstacle geometry can invalidate even a putative
        # reservation on a known target. Do not give it a fictitious benefit.
        unresolved.update(report.get('prior_known_targets',[]))
    return len(unresolved),len(report['blocked'])+len(unsupported)
