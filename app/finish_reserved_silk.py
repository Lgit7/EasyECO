"""Bridge selected *provisional* layout reservations to actual finish geometry.
No manufacturing approval. A slot never proves native ink; it is rechecked
against actual same-input CAM and subsequently against fresh output CAM.
"""
import math,json,hashlib
from collections import defaultdict
from pathlib import Path
from shapely import union_all,affinity
from shapely.geometry import box,Point,LineString
from skill_finish_exec import capture_binding
from pcb_review import inspect_project
from native import records,read
from cam_silk_rework import archive,read_snapshot,ink_inventory,compose,_text_strokes,_unchanged_export_metadata
from rounded_outline import one,verify_gko,assert_preserved
from skill_copper_stage import region_model,cam_parser
from fixed_silk_identity import fixed_signature
from finish_native_compat import mechanical,designator_scope
MM=.0254
CLEAR=.1524
OWNER=.10
def need(ok,msg):
    if not ok:raise ValueError("silk reservation: "+msg)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def report_chain(previous,explicit,files):
    if explicit is not None:
        declared=explicit.get('reports')
        need(isinstance(declared,list) and len(declared)==3,'three exact report bindings required')
        previous=[]
        for x in declared:
            p=Path(x['path']);raw=p.read_bytes()
            need(hashlib.sha256(raw).hexdigest()==x['sha256'],'stale stage report')
            previous.append(json.loads(raw.decode('utf-8-sig')))
    else:
        if [q.get('stage') for q in previous[-3:]]!=['layout','route','copper']:return None
        previous=previous[-3:]
    need([q.get('stage') for q in previous]==['layout','route','copper'],'invalid stage chain')
    l,r,c=previous
    need(l['output_binding']==r['input_binding'] and r['output_binding']==c['input_binding'] and c['output_binding']==files
         and c['evidence']['candidate_binding']==files,'stage chain does not bind current finish input')
    ev=l['evidence'];rows=[x for x in ev['candidates'] if x['candidate']==ev['selected']]
    need(len(rows)==1 and l['candidate']==ev['selected'],'selected layout candidate identity differs')
    selected=rows[0];report=selected.get('silk_reservations')
    if report is None:return None
    need(report.get('provisional_only') is True and report.get('manufacturing_approval') is False,'invalid nominal reservation report')
    li,lf,lb,_=inspect_project(Path(ev['selected']))
    need(lf==l['output_binding'] and sha(lb)==selected['pcb_sha256'],'selected layout binding differs')
    return li,lb,selected,report

def slot_shapes(report,labels,mechanical_refs,outline):
    out={}
    for ref,s in report['reservations'].items():
        rect=s.get('rectangle_mm')
        need(ref in labels and ref not in mechanical_refs and s.get('layer')==3 and s.get('angle_deg') in (0,90)
             and isinstance(rect,list) and len(rect)==4 and all(type(v) in (int,float) and math.isfinite(v) for v in rect)
             and rect[2]>rect[0] and rect[3]>rect[1],'unknown, hidden or mechanical slot owner / coordinates')
        g=box(*rect)
        need(not g.buffer(-CLEAR).is_empty and outline.buffer(-CLEAR).covers(g),'slot too small or breaches real rounded board')
        need(all(not g.intersects(q) for q in out.values()),'overlapping exclusive reservations')
        out[ref]=g
    return out

def capture(index,cam,proof):
    index,files,board=capture_binding(index,cam,proof);parts=read(board)['parts'];rr=list(records(board,'PCB'))
    from pcb_visual import collect_visual
    vis,_=collect_visual(board,parts);locs=mechanical(board,parts);hidden,locked=designator_scope(rr,locs)
    need(not vis['omitted'] and not vis['missing_footprints'],'missing footprint graphics')
    attrs={i:q for t,i,q in rr if t=='ATTR' and q.get('key')=='Designator'}
    comps={i:q for t,i,q in rr if t=='COMPONENT'}
    labels={}
    for t in vis['texts']:
        ref=t.get('ref');at=attrs.get(t['id'],{});c=comps.get(at.get('parentId'));p=parts.get(ref,{})
        need(ref in parts and ref not in hidden and ref not in labels and t.get('source_type')=='ATTR' and
             t.get('text')==ref and at.get('value')==ref and at.get('key')=='Designator' and
             at.get('valueVisible') is True and at.get('keyVisible') is False and at.get('layerId')==3
             and c is not None and all(c.get(k)==p.get(k) for k in ('x','y','angle','layerId'))
             and not any(at.get(k) for k in ('bold','italic','mirror','reverse','expansion'))
             and t.get('origin')=='LEFT_BOTTOM' and t.get('font_family')=='default'
             and t['angle'] in (0,90,180,270) and 0<t['size']<=150,'unbound/unsupported visible glyph')
        labels[ref]=dict(t,locked=bool(at.get('locked') or t['id'] in locked))
    need(set(labels)==set(parts)-hidden and len(attrs)==len(parts),'incomplete visible/hidden ownership')
    z=archive(read_snapshot(cam,proof['gerber_sha256']));parser,_=cam_parser()
    model,outline=region_model(board);need(set(model['copper_layers'])=={1,2} and not model.get('milled_cutouts'),'unsupported physical board scope')
    spec=one(rr)
    if spec['radius_mil']:verify_gko(spec,z['Gerber_BoardOutlineLayer.GKO'])
    else:
        from cam_silk_rework import rectangle_gko
        outline=rectangle_gko(z['Gerber_BoardOutlineLayer.GKO'],outline)
    ink=ink_inventory(z['Gerber_TopSilkscreenLayer.GTO'],parser.parse);w=float(ink['width'])
    mask=compose(z['Gerber_TopSolderMaskLayer.GTS'],parser.parse)
    need(not mask.is_empty and compose(z['Gerber_BottomSilkscreenLayer.GBO'],parser.parse).is_empty,'unmodeled bottom silk or top mask')
    paths=[union_all([LineString([(a[0]/1e5,a[1]/1e5),(b[0]/1e5,b[1]/1e5)]).buffer(w/2,quad_segs=32)
                   for a,b in zip(q,q[1:])]) for q in ink['strokes']]
    need(ink['text_section'].symmetric_difference(union_all(paths)).area<1e-8,'incomplete actual text-section')
    windows={}
    for r,t in labels.items():
        need(math.isclose(t['stroke_width']*MM,w,abs_tol=1e-8,rel_tol=0),'mixed actual glyph aperture')
        size=t['size']*MM
        windows[r]=affinity.translate(affinity.rotate(box(-w-.1,-w-.1,len(r)*size+w+.1,size+w+.1),t['angle'],origin=(0,0)),t['x']*MM,t['y']*MM)
    groups=defaultdict(list)
    for i,g in enumerate(paths):
        refs=tuple(sorted(r for r,q in windows.items() if q.covers(g)))
        need(refs,'unassigned actual stroke')
        groups[refs].append(i)
    return dict(index=index,files=files,board=board,parts=parts,visual=vis,locs=locs,labels=labels,
                hidden=hidden,ink=ink,outline=outline,mask=mask,paths=paths,groups=groups,windows=windows,
                proof=proof,fixed_hash=fixed_signature(z['Gerber_TopSilkscreenLayer.GTO'],ink['other_artwork']))

def normalized(path,t):
    a=math.radians(t['angle']);co=math.cos(a);si=math.sin(a);x=t['x']*MM*1e5;y=t['y']*MM*1e5
    return tuple((co*(u-x)+si*(v-y),-si*(u-x)+co*(v-y)) for u,v in path)
def same_path(a,b):
    return len(a)==len(b) and all(math.dist(x,y)<=2.05 for x,y in zip(a,b))
def unique_matches(templates,paths):
    result=[]
    for temp in templates:
        ix=[i for i,q in enumerate(paths) if same_path(temp,q)]
        need(len(ix)==1,'ambiguous actual normalized stroke')
        result.append(ix[0])
    need(result and len(set(result))==len(result),'empty/duplicate literal stroke identity')
    return result
def glyph_ids(seen,ref,reference=None):
    own=seen['groups'].get((ref,),[])
    if own and not any(ref in k and len(k)!=1 for k in seen['groups']):return own
    need(reference is not None,'ambiguous current label windows')
    old=reference['labels'].get(ref);cur=seen['labels'][ref]
    props=('id','ref','text','origin','size','font_family','stroke_width','mirror','layer','source_type','key')
    need(old is not None and all(old[k]==cur[k] for k in props)
         and reference['ink']['width']==seen['ink']['width']
         and reference['parts'][ref]['footprint']==seen['parts'][ref]['footprint']
         and reference['parts'][ref]['pins']==seen['parts'][ref]['pins'],'different literal/source glyph reference')
    need(not any(ref in k and len(k)!=1 for k in reference['groups']),'ambiguous prior actual glyph reference')
    templates=[normalized(reference['ink']['strokes'][i],old) for i in reference['groups'].get((ref,),[])]
    found=unique_matches(templates,[normalized(q,cur) for q in seen['ink']['strokes']])
    need(set(own)<=set(found) and all(seen['windows'][ref].covers(seen['paths'][i]) for i in found),'incomplete matched native glyph')
    return found
def bodies(seen):
    from PyQt6.QtWidgets import QApplication
    from pcb_visual_graphics import instance_transform,geometry_path
    import os
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen');app=QApplication.instance() or QApplication([])
    result={};v=seen['visual']
    for ref,p in seen['parts'].items():
        if ref in seen['locs']:
            q=seen['locs'][ref];cx,cy=q['center_mil'];rad=q['diameter_mil']/2
            result[ref]=box((cx-rad)*MM,(cy-rad)*MM,(cx+rad)*MM,(cy+rad)*MM);continue
        need(p['layerId']==1,'unsupported component side')
        g=[]
        for q in v['footprints'][v['footprint_bindings'][ref]]:
            if q['category']!='body':continue
            z=instance_transform(p).map(geometry_path(q)).boundingRect()
            if not z.isEmpty():g.append(box(z.left()*MM,-z.bottom()*MM,z.right()*MM,-z.top()*MM))
        need(g,'missing actual component body geometry')
        result[ref]=union_all(g).envelope
    return result
def metrics(g,ref,body,peers,seen):
    own=body[ref];other=union_all([v for k,v in body.items() if k!=ref]);centers=union_all([v.centroid for k,v in body.items() if k!=ref])
    return dict(mask_mm=seen['mask'].distance(g),fixed_mm=seen['ink']['other_artwork'].distance(g),
        peer_mm=peers.distance(g),board_mm=seen['outline'].boundary.distance(g) if seen['outline'].covers(g) else -g.difference(seen['outline']).area,
        owner_edge_mm=own.distance(g),other_edge_mm=other.distance(g),owner_center_mm=g.centroid.distance(own.centroid),other_center_mm=g.centroid.distance(centers))
def admissible(q):
    return (min(q[k] for k in ('mask_mm','fixed_mm','peer_mm','board_mm','owner_edge_mm'))>=CLEAR-1e-8
      and q['owner_edge_mm']<=1.2 and q['other_edge_mm']>=q['owner_edge_mm']+OWNER and q['other_center_mm']>=q['owner_center_mm']+OWNER)
def prepare(index,cam,proof,previous=(),explicit=None):
    _,files,board=capture_binding(index,cam,proof)
    chain=report_chain(previous,explicit,files)
    if chain is None:return None
    li,lb,selected,report=chain
    s=capture(index,cam,proof)
    need(read(lb)['parts']==s['parts'],'component/footprint changed after selected layout')
    assert_preserved(lb,board)
    for t in ('COMPONENT','ATTR'):
        a={k:v for tag,k,v in records(lb,'PCB') if tag==t}
        b={k:v for tag,k,v in records(board,'PCB') if tag==t}
        need(a==b,'native source label/instance altered after layout')
    slots=slot_shapes(report,s['labels'],set(s['locs']),s['outline']);body=bodies(s)
    prior=(explicit or {}).get('glyph_reference')
    prev=None
    if prior:
        pp=prior['proof']
        need(pp.get('flylines')==0 and all(isinstance(pp.get(k),str) and len(pp[k])==64 for k in ('netlists_sha256','pad_map_sha256','drc_sha256')),'incomplete prior own actual glyph capture')
        prev=capture(prior['index'],prior['cam'],pp)
    moves={};aud=[];paths=list(s['paths']);known={}
    for ref,slot in slots.items():
        row=dict(ref=ref,rectangle_mm=list(slot.bounds));aud.append(row);t=s['labels'][ref]
        if t['locked']:row['hold']='locked native label';continue
        try:ids=glyph_ids(s,ref,prev)
        except ValueError as e:row['hold']=str(e);continue
        old=union_all([s['paths'][i] for i in ids]);outside=old.difference(s['outline']).area;hit=old.intersection(s['mask']).area
        if outside<1e-8 and hit<1e-8:row['hold']='no demonstrated mask or edge defect';continue
        known[ref]=(row,t,ids,old,outside,hit)
    for ref in sorted(known,key=lambda r:(-known[r][4],-known[r][5],r)):
        row,t,ids,old,outside,hit=known[ref];slot=slots[ref]
        peers=union_all([g for i,g in enumerate(paths) if i not in ids])
        other_slots=union_all([g for r,g in slots.items() if r!=ref])
        own=body[ref];other=union_all([g for r,g in body.items() if r!=ref]);centers=union_all([g.centroid for r,g in body.items() if r!=ref])
        origin=(t['x']*MM,t['y']*MM)
        def shape(angle):return affinity.rotate(old,angle-t['angle'],origin=origin)
        def screen(g):
            if not other_slots.is_empty and other_slots.intersects(g):return None
            q=metrics(g,ref,body,peers,s)
            return q if admissible(q) else None
        angle=report['reservations'][ref]['angle_deg'];g0=shape(angle);aa,bb,cc,dd=slot.buffer(-CLEAR).bounds;x0,y0,x1,y1=g0.bounds
        candidates=[]
        for dx in range(math.ceil((aa-x0)/MM),math.floor((cc-x1)/MM)+1):
            for dy in range(math.ceil((bb-y0)/MM),math.floor((dd-y1)/MM)+1):
                g=affinity.translate(g0,dx*MM,dy*MM)
                if not slot.buffer(-CLEAR).covers(g) or peers.intersection(slot).area>1e-8:continue
                q=screen(g)
                if q:candidates.append((g.centroid.distance(slot.centroid),(dx,dy,angle),g,q))
        source='selected nominal slot'
        if not candidates:
            from shapely import prepare as prep
            stat=union_all([s['mask'],s['ink']['other_artwork'],*body.values(),peers]).buffer(CLEAR);inside=s['outline'].buffer(-CLEAR)
            prep(stat);prep(inside);a,b,c,d=own.bounds
            for angle in tuple(dict.fromkeys((t['angle'],0,90))):
                g0=shape(angle);cx,cy=g0.centroid.x,g0.centroid.y;ext=1.2+max(g0.bounds[2]-g0.bounds[0],g0.bounds[3]-g0.bounds[1])/2
                def grid(l,h,ctr):return range(math.floor((l-ext-ctr)/MM/5)*5,math.ceil((h+ext-ctr)/MM/5)*5+1,5)
                for dx in grid(a,c,cx):
                    for dy in grid(b,d,cy):
                        p=Point(cx+dx*MM,cy+dy*MM)
                        if p.distance(own)>ext or p.distance(centers)<p.distance(own.centroid)+OWNER:continue
                        g=affinity.translate(g0,dx*MM,dy*MM)
                        if not inside.covers(g) or stat.intersects(g):continue
                        reserve=g.buffer(CLEAR+.0001).envelope
                        if (not other_slots.is_empty and other_slots.intersects(reserve)) or peers.intersection(reserve).area>1e-8:continue
                        q=screen(g)
                        if q:candidates.append((q['owner_edge_mm']+.12*g.centroid.distance(old.centroid),(dx,dy,angle),g,q))
            source='actual bounded owner-clear alternate'
        if not candidates:row['hold']='no actual owner-clear slot or bounded alternate';continue
        _,(dx,dy,angle),g,q=min(candidates,key=lambda a:(a[0],a[1]))
        if source!='selected nominal slot':slot=g.buffer(CLEAR+.0001).envelope;slots[ref]=slot
        row.update(candidate=True,source=source,metrics=q,old_outside_mm2=outside,old_overlap_mm2=hit,active_slot_mm=list(slot.bounds))
        al=math.radians(angle-t['angle']);co=math.cos(al);si=math.sin(al);ax,ay=(v*1e5 for v in origin)
        def transform(stroke):return [(round(ax+co*(x-ax)-si*(y-ay)+dx*2540),round(ay+si*(x-ax)+co*(y-ay)+dy*2540)) for x,y in stroke]
        expected=[transform(s['ink']['strokes'][i]) for i in ids]
        moves[t['id']]=dict(ref=ref,pose=[round(t['x']+dx,6),round(t['y']+dy,6),angle],old_xy=[t['x'],t['y']],delta_mil=[dx,dy],
                            expected_strokes=expected,slot_mm=list(slot.bounds),old_outside_mm2=outside,metrics=q,source=source)
        for i in ids:paths[i]=affinity.translate(affinity.rotate(s['paths'][i],angle-t['angle'],origin=origin),dx*MM,dy*MM)
    return dict(schema='reserved-silk-handoff-v1',input_pcb_sha256=proof['pcb_sha256'],input_cam_sha256=proof['gerber_sha256'],
        slots={k:list(v.bounds) for k,v in slots.items()},moves=moves,audit=aud,
        initial_outside_mm2=s['ink']['whole'].difference(s['outline']).area,
        old_fixed_ink_sha256=s['fixed_hash'],old_fixed_ink_area=s['ink']['other_artwork'].area,manufacturing_approval=False,
        blocked_refs=[k['ref'] for k in report.get('blocked',[])],
        scope='selected slot geometry plus actual current glyph/owner/mask/edge screen; pending fresh output')

def verify(index,cam,proof,plan):
    s=capture(index,cam,proof);body=bodies(s);claimed=set();out=[]
    for i,q in plan['moves'].items():
        t=s['labels'].get(q['ref']);need(t and t['id']==i and [t['x'],t['y'],t['angle']]==q['pose'],'reserved actual native pose changed')
        ids=unique_matches(q['expected_strokes'],s['ink']['strokes'])
        need(not claimed.intersection(ids),'overlapping selected glyph primitive identities');claimed.update(ids)
        g=union_all([s['paths'][j] for j in ids]);slot=box(*q['slot_mm'])
        peers=union_all([a for j,a in enumerate(s['paths']) if j not in ids])
        need(slot.buffer(-CLEAR).covers(g) and admissible(metrics(g,q['ref'],body,peers,s)),'actual reserved ink violates slot, owner, mask or clearance')
        need(peers.intersection(slot).area<1e-8,'different actual text invaded reserved slot')
        out.append(dict(ref=q['ref'],actual_strokes=len(ids),actual=metrics(g,q['ref'],body,peers,s)))
    outside=s['ink']['whole'].difference(s['outline']).area
    need(outside<=plan['initial_outside_mm2']-sum(x['old_outside_mm2'] for x in plan['moves'].values())+1e-5,'actual outside ink was not reduced by selected glyph')
    need(s['fixed_hash']==plan['old_fixed_ink_sha256'] and abs(s['ink']['other_artwork'].area-plan['old_fixed_ink_area'])<1e-7,'fixed footprint ink commands changed')
    return dict(moves_verified=out,actual_outside_mm2=outside,actual_outside_refs=sorted({r for rs,ids in s['groups'].items() if union_all([s['paths'][i] for i in ids]).difference(s['outline']).area>1e-8 for r in rs}),manufacturing_approval=False)
