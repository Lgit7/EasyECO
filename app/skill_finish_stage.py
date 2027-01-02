"""Evidence-led finish stage. No implicit native writes or release approval."""
from pathlib import Path
import hashlib, json, sys, subprocess, math
from collections import Counter, defaultdict
from itertools import combinations
from transaction import binding
from pcb_review import inspect_project
from native import read


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def skill_dir(context):
    from layout_skill import ROOT as root
    if not (root/'SKILL.md').is_file(): raise ValueError('PCB Skill unavailable')
    return root


def checked(index,context):
    index,files,board,pages=inspect_project(Path(index))
    declared=context.get('index_binding', context.get('design_files'))
    if declared is not None and declared != files: raise ValueError('stale index binding')
    root=skill_dir(context)
    return index,files,board,pages,root


def script(root,name,*args):
    p=root/'scripts'/f'{name}.py'
    try:
        r=subprocess.run([sys.executable,'-B','-X','utf8',str(p),*map(str,args)],cwd=p.parent,capture_output=True,timeout=120)
        try: result=json.loads(r.stdout)
        except ValueError as exc: raise ValueError(r.stderr.decode('utf-8','replace')[-1500:] or str(exc)) from exc
        if not isinstance(result,dict): raise ValueError('invalid report')
        expected=sha(args[0]) if args else None
        claimed=result.get('pcb_hash',result.get('sha256'))
        if claimed is not None and claimed!=expected: raise ValueError('skill evidence PCB fingerprint mismatch')
        return dict(exit=r.returncode,script_sha256=sha(p),result=result)
    except Exception as e: return dict(exit=2,error=str(e))


def inventory(board,root):
    # Actual native geometry through the user's existing Shapely pad/track adapter.
    # All contacts remain review candidates, not a disposition or an approval.
    from shapely import STRtree
    from shapely.geometry import Point
    from pcb_visual import collect_visual
    sys.path.insert(0,str(root/'scripts'))
    try:
        from teardrop_review import rows
        from teardrop_contacts import padgeom,transform,footprints
        from board_preflight import track
        live=rows(board); data=read(board); parts=data['parts']; visual,padlib=collect_visual(board,parts)
        layers={int(json.loads(k)[1]) for k,r in live['LAYER'].items() if r.get('use') is True and r.get('layerType') in ('TOP','BOTTOM','SIGNAL','PLANE','POWER')}
        if not layers: raise ValueError('missing conductor stack')
        from finish_native_compat import mechanical,pad_kind
        mechanics=mechanical(board,parts)
        objects=[]; omitted=[]
        # Actual saved net and actual footprint resolution; every pad checked.
        for ref,c in parts.items():
            if ref in mechanics:continue
            f=c['footprint']; lib=padlib.get(f)
            if not lib:
                f=visual.get('footprint_bindings',{}).get(ref,f); lib=padlib.get(f)
            if not lib:
                omitted.append(['pad_library',ref]); continue
            part=dict(x=c['x'],y=c['y'],angle=c['angle'],layerId=c['layerId'])
            for ident,p in lib.items():
                pin=str(p['num']); net=c['pins'].get(pin,'')
                if not net: continue
                try:
                    kind,ls=pad_kind(p,c['layerId'],layers)
                    g,_=padgeom(p); g=transform(g,part)
                    objects.append((kind,ref+'.'+pin,net,ls,g))
                except Exception as e: omitted.append([ref,pin,str(e)])
        for vid,v in live['VIA'].items():
            try:
                if v.get('viaType','NORMAL')!='NORMAL' or v.get('unusedInnerLayers') or v.get('startLayer') or v.get('endLayer'): raise ValueError('nonthrough via')
                g=Point(v['centerX']*.0254,v['centerY']*.0254).buffer(v['viaDiameter']*.0254/2,quad_segs=48)
                objects.append(('via',vid,v['netName'],layers,g))
            except Exception as e: omitted.append([vid,str(e)])
        tree=STRtree([obj[4] for obj in objects]); candidates=[]; endpoints=defaultdict(list);tracks=[]
        for typ in ('LINE','ARC'):
            for tid,t in live[typ].items():
                net,l=t.get('netName'),t.get('layerId');w=float(t['width'])*.0254
                if not net or l not in layers: continue
                try:
                    xy=[(float(t[k+'X'])*.0254,float(t[k+'Y'])*.0254) for k in ('start','end')]
                    geom=track(t,typ)
                    if math.dist(*xy)<.0001: continue
                    tracks.append((tid,w,l,net,geom,xy))
                    for ix in tree.query(geom.buffer(.002)):
                        kind,target,n,ls,g=objects[ix]
                        if n!=net or l not in ls:continue
                        hits=[p for p in xy if Point(*p).distance(g)<.002]
                        if not hits and geom.intersects(g): hits=[min(xy,key=lambda p:Point(*p).distance(g))]
                        for p in hits:
                            candidates.append(dict(kind=kind,target=target,track=tid,net=net,layer=l,end_mm=p,track_width_mm=w,contact='endpoint' if Point(*p).distance(g)<.002 else 'edge',decision='unreviewed'))
                    for p in xy: endpoints[(l,net,round(p[0],4),round(p[1],4))].append((tid,w))
                except Exception as e: omitted.append([tid,str(e)])
        for (layer,net,x,y),es in endpoints.items():
            for (a,wa),(b,wb) in combinations(es,2):
                if a!=b and abs(wa-wb)>.0001:
                    candidates.append(dict(kind='width',target=b if wa<wb else a,track=a if wa<wb else b,net=net,layer=layer,end_mm=(x,y),track_width_mm=min(wa,wb),wide_mm=max(wa,wb),decision='unreviewed'))
        # Include intersecting unequal-width traces at offset or T contacts,
        # not just rounded endpoint equality. These are candidates for
        # explicit disposition, never presumed taperable.
        tracktree=STRtree([q[4] for q in tracks]);seen_width={(c['track'],c['target']) for c in candidates if c['kind']=='width'}
        for tid,w,l,n,g,xy in tracks:
            for k in tracktree.query(g,predicate='intersects'):
                vid,vw,vl,vn,vg,vxy=tracks[k]
                if not (vl==l and vn==n and vw>w+.0001) or (tid,vid) in seen_width:continue
                p=min(xy,key=lambda p:Point(*p).distance(vg));seen_width.add((tid,vid));candidates.append(dict(kind='width',target=vid,track=tid,net=n,layer=l,end_mm=p,track_width_mm=w,wide_mm=vw,contact='edge_or_T',decision='unreviewed'))
        return dict(excluded_verified_pinless_locators={r:q['uid'] for r,q in mechanics.items()},candidates=candidates,counts=dict(Counter(c['kind'] for c in candidates)),pad_reference_objects=sum(o[0]!='via' for o in objects),omitted=omitted,scope='native_geometry_screen_only_no_authoritative_pad_map_or_disposition')
    finally:sys.path.remove(str(root/'scripts'))


def optimize_silk(index,board,files,stage,root,cam=None,proof=None,*,plan_only=False,previous=(),explicit_handoff=None):
    """One bounded real Designator-only pass on separate copy.

    Conservative Qt text/body envelopes; optional actual same-revision mask
    from internally generated native capture. Native CAM must be re-exported
    before claiming actual manufacturing improvement.
    """
    import os,uuid
    from collections import defaultdict,Counter
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QRectF
    from shapely.geometry import box,Polygon
    from shapely import union_all,affinity
    from itertools import groupby
    from output_paths import copy_project
    from native import records
    from pcb_visual import collect_visual
    from pcb_visual_graphics import instance_transform,geometry_path,pad_shape,hole_shape,text_path
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    app=QApplication.instance() or QApplication([])
    b=read(board);parts=b['parts'];v,_=collect_visual(board,parts)
    from finish_native_compat import mechanical,designator_scope,physical_silk_bounds
    if cam is not None:
        from skill_finish_exec import capture_binding
        capture_binding(index,cam,proof)
    rows=list(records(board,'PCB'))
    mechanics=mechanical(board,parts);hidden,fixed_mechanical_attrs=designator_scope(rows,mechanics)
    bounds=physical_silk_bounds(board,cam)
    def qbox(r,pad=0):return box(r.left()-pad,r.top()-pad,r.right()+pad,r.bottom()+pad)
    envelopes={};obstacles=defaultdict(list)
    for ref,c in parts.items():
        fp=v['footprint_bindings'].get(ref,c.get('footprint'));graphics=v['footprints'].get(fp)
        if not graphics:raise ValueError('missing actual footprint '+ref)
        trans=instance_transform(c);side=3 if c['layerId']==1 else 4;shapes=[]
        for q in graphics:
            if q['category'] not in ('body','silk','hole','mark'):continue
            path=trans.map(geometry_path(q));r=path.boundingRect()
            if not r.isEmpty():shapes.append(qbox(r,q.get('width',0)/2))
        for q in v['pads']:
            if q['ref']!=ref:continue
            for path in (pad_shape(q),hole_shape(q)):
                r=trans.map(path).boundingRect()
                if not r.isEmpty():shapes.append(qbox(r,3))
        if not shapes:raise ValueError('empty layout envelope '+ref)
        e=union_all(shapes).envelope;envelopes[ref]=e;obstacles[side].append(e)
        if ref in mechanics:
            m=mechanics[ref];cx,cy=m['center_mil'];radius=m['diameter_mil']/2
            # Both faces must avoid a through mechanical hole, including where
            # an exported solder-mask has no corresponding artwork. The square
            # conservatively encloses the entire physical drill circle.
            for lid in (3,4):obstacles[lid].append(box(cx-radius,-cy-radius,cx+radius,-cy+radius))
    # Exact current mask, if same-run native capture was obtained. Only used
    # as a placement obstacle; all outputs remain provisional until fresh CAM.
    if cam:
        import zipfile
        sys.path.insert(0,str(root/'scripts'))
        try:
            from teardrop_cam import parse
            with zipfile.ZipFile(cam) as z:
                for side,ext in [(3,'.GTS'),(4,'.GBS')]:
                    names=[n for n in z.namelist() if n.upper().endswith(ext)]
                    if len(names)!=1:raise ValueError('missing actual mask layer')
                    a=Polygon()
                    for dark,group in groupby(parse(z.read(names[0])),key=lambda x:x[0]):
                        g=union_all([g for _,g in group]);a=a.union(g) if dark else a.difference(g)
                    if not a.is_valid:raise ValueError('invalid native mask geometry')
                    obstacles[side].append(affinity.scale(a,1/.0254,-1/.0254,origin=(0,0)))
        finally:sys.path.remove(str(root/'scripts'))
    def text_geom(t):
        r=text_path(t).boundingRect()
        if r.isEmpty():raise ValueError('missing glyph geometry '+t['text'])
        return qbox(r,t.get('stroke_width',0)/2+2)
    attr_records={i:o for typ,i,o in records(board,'PCB') if typ=='ATTR'}
    labels=[t for t in v['texts'] if t.get('source_type')=='ATTR' and t.get('key')=='Designator' and t.get('ref') in envelopes and t['layer'] in (3,4)]
    refs=[t['ref'] for t in labels]
    if len(refs)!=len(set(refs)) or set(refs)!=set(parts)-hidden:raise ValueError('incomplete visible designator coverage')
    fixed=defaultdict(list)
    locked=fixed_mechanical_attrs | {t['id'] for t in labels if attr_records.get(t['id'],{}).get('locked')}
    for t in v['texts']:
        if (t not in labels or t['id'] in locked) and t.get('layer') in (3,4):fixed[t['layer']].append(text_geom(t))
    original={t['id']:text_geom(t) for t in labels};layout={s:union_all(obstacles[s]) for s in (3,4)}
    changes={};placed=defaultdict(list);audit=[];handoff=None;reserved={}
    if cam is not None and proof is not None:
        from finish_reserved_silk import prepare as prepare_slots
        handoff=prepare_slots(index,cam,proof,previous,explicit_handoff)
        if handoff is not None:
            reserved={r:affinity.scale(box(*q),1/.0254,-1/.0254,origin=(0,0)) for r,q in handoff['slots'].items()}
            for ident,q in handoff['moves'].items():
                if ident in locked or q['ref'] not in reserved:raise ValueError('reserved label identity changed')
                changes[ident]=tuple(q['pose']);placed[3].append(reserved[q['ref']])

    # Hardest original label intersections first; prioritize proximity and
    # unambiguous reference ownership, not an arbitrary grid alignment.
    labels.sort(key=lambda t:(not original[t['id']].intersects(layout[t['layer']]),-len(t['text']),t['ref']))
    pending={t['id']:t for t in labels if t['id'] not in locked and t['id'] not in changes}
    for t in labels:
        pending.pop(t['id'],None)
        if handoff is not None and t['id'] in handoff['moves']:
            h=handoff['moves'][t['id']]
            audit.append(dict(ref=t['ref'],provisional_actual_reservation=True,source=h['source'],overlap_bbox_mil2=0.0,gap_mil=min(h['metrics'][k] for k in ('mask_mm','fixed_mm','peer_mm','board_mm','owner_edge_mm'))/.0254,ownership_ambiguous=False))
            continue
        side=t['layer'];ref=t['ref'];own=envelopes[ref];a,bx,c,d=own.bounds;orig=original[t['id']];cx=(a+c)/2;cy=(bx+d)/2;others=fixed[side]+placed[side]+[original[k] for k,q in pending.items() if q['layer']==side]
        if t['id'] in locked:
            audit.append(dict(ref=ref,unresolved='locked native designator; independent review required'));continue
        best=None
        # Evaluate the actual mask and nearby labels only in the reachable window.
        window=own.buffer(480).envelope
        nearby=[q for q in others if q.intersects(window)]
        nearby_parts=[ob for name,ob in envelopes.items() if name!=ref and ob.intersects(window)]
        peer_reserved=[g for name,g in reserved.items() if name!=ref] if side==3 else []
        local=layout[side].intersection(window)
        safe_bounds=bounds.buffer(-6)
        for angle in tuple(dict.fromkeys([t['angle'],0,90])):
            temp=dict(t,x=0,y=0,angle=angle);shape=text_geom(temp);aa,bb,cc,dd=shape.bounds;tw=cc-aa;th=dd-bb
            centers=[]
            for gap in (6,10,16,24,36,50,70):
                # Also approach the four corners of the owner's envelope;
                # cardinal-only search misses legal nearby 45-degree label slots.
                for dx in (-1,1):
                    for dy in (-1,1):
                        centers.append(((a if dx<0 else c)+dx*(gap+tw/2),(bx if dy<0 else d)+dy*(gap+th/2)))
                for frac in (0,.25,.5,.75,1):
                    centers.extend([(a+(c-a)*frac,bx-gap-th/2),(a+(c-a)*frac,d+gap+th/2),(a-gap-tw/2,bx+(d-bx)*frac),(c+gap+tw/2,bx+(d-bx)*frac)])
            if angle==t['angle']:centers.append((orig.centroid.x,orig.centroid.y))
            for x1,y1 in centers:
                dx=x1-shape.centroid.x;dy=y1-shape.centroid.y;g=affinity.translate(shape,dx,dy)
                if not safe_bounds.covers(g) or not window.buffer(-90).covers(g) or any(g.intersects(q) for q in peer_reserved):continue
                ov=g.intersection(local).area+sum(g.intersection(q).area for q in nearby)
                nearest=own.distance(g);mis=min((ob.distance(g) for ob in nearby_parts),default=99999)<nearest
                gap=min([g.distance(local),*(g.distance(q) for q in nearby)]);move=orig.centroid.distance(g.centroid)
                score=(ov>1e-5,ov,mis,gap<6,nearest*2+move*.1+(angle not in (0,90))*15+max(0,6-gap)*4)
                if best is None or score<best[0]:best=(score,dx,-dy,angle,g,gap,mis)
        if best is None:
            placed[side].append(orig);audit.append(dict(ref=ref,unresolved='no inside-outline label placement'));continue
        _,xx,yy,ang,g,gap,mis=best
        # Never swap pad or device ownership. A failed label remains a review
        # candidate rather than being hidden or shrunk.
        if best[0][0]:
            placed[side].append(orig);audit.append(dict(ref=ref,unresolved='no candidate without mask/body/ink envelope collision; unchanged'));continue
        if mis:
            placed[side].append(orig);audit.append(dict(ref=ref,unresolved='candidate nearer another body; original retained'));continue
        placed[side].append(g);changes[t['id']]=(round(xx,6),round(yy,6),ang)
        audit.append(dict(ref=ref,overlap_bbox_mil2=g.intersection(layout[side]).area,gap_mil=gap,ownership_ambiguous=mis))
    ownership=dict(mode='not_selected',reason='real native capture identity unavailable',ownership_verified=False,release_authorized=False)
    if handoff is not None:
        ownership=dict(mode='not_selected',reason='exclusive native glyph reservation candidates retained for fresh actual verification',ownership_verified=False,release_authorized=False)
    elif cam is not None and proof is not None:
        from silk_owner_planning import refine
        legacy=changes
        changes,ownership,_=refine(index,cam,proof,changes)
        if ownership['mode']=='actual_local_stroke_placement_observation':
            ownership['planned_pose_by_id']={k:list(v) for k,v in changes.items()}
            for row in audit:
                ref=row['ref'];t=next(t for t in labels if t['ref']==ref)
                if t['id'] in locked:continue
                if changes.get(t['id'])!=legacy.get(t['id']):
                    pose=changes.get(t['id'],(t['x'],t['y'],t['angle']))
                    g=text_geom(dict(t,x=pose[0],y=pose[1],angle=pose[2]))
                    others=[text_geom(dict(q,x=w[0],y=w[1],angle=w[2]))
                         for q in labels if q['id']!=t['id'] and q['layer']==t['layer']
                         for w in [changes.get(q['id'],(q['x'],q['y'],q['angle']))]]
                    gap=min([g.distance(layout[t['layer']]),*(g.distance(x) for x in others+fixed[t['layer']])])
                    row.update(overlap_bbox_mil2=g.intersection(layout[t['layer']]).area,gap_mil=gap,
                               ownership_ambiguous=ref in ownership['unresolved'])
                    if ref in ownership['unresolved']:row['unresolved']='no clear-owner candidate; native placement retained'
    before=sum(g.intersects(layout[t['layer']]) for t in labels for g in [original[t['id']]])
    if plan_only:
        return dict(changes=changes,audit=audit,hidden_verified_mechanical=sorted(hidden),baseline_envelope_intersections=before,
                    ownership_planning=ownership,reservation_handoff=handoff,scope='read-only proposal; no board or CAM change, no approval')
    if not changes:raise ValueError('no safe silk candidates')
    if stage==index.parent or index.parent in stage.parents:raise ValueError('silk stage inside source')
    dest=stage/('silk-candidate-'+uuid.uuid4().hex)/index.name;copy_project(index.parent,dest.parent)
    if binding(dest)!=files:raise ValueError('silk candidate copy mismatch')
    target=dest.parent/board.relative_to(index.parent);raw=target.read_bytes();lines=raw.decode('utf-8-sig').splitlines(keepends=True);seen=set();in_pcb=False
    for i,line in enumerate(lines):
        if '||' not in line:continue
        h,tail=line.split('||',1);hd=json.loads(h);k=hd.get('id');typ=hd.get('type');end='\r\n' if line.endswith('\r\n') else ('\n' if line.endswith('\n') else '')
        if typ=='DOCHEAD':in_pcb=json.loads(tail.rstrip('|\r\n'))['docType']=='PCB'
        if in_pcb and typ=='ATTR' and k in changes:
            body=json.loads(tail.rstrip('|\r\n'));assert body.get('key')=='Designator' and body.get('valueVisible')
            if body.get('locked') or k in locked:raise ValueError('locked native designator movement')
            if k in seen:raise ValueError('duplicate designator ID')
            seen.add(k);body['x'],body['y'],body['angle']=changes[k];lines[i]=h+'||'+json.dumps(body,ensure_ascii=False,separators=(',',':'))+'|'+end
    if seen!=set(changes):raise ValueError('designator patch coverage mismatch')
    updated=(''.join(lines)).encode('utf8');updated=(b'\xef\xbb\xbf'+updated) if raw.startswith(b'\xef\xbb\xbf') else updated
    target.write_bytes(updated)
    # Native parser and full record byte/order difference protect every other object.
    if read(target)!=b or binding(index)!=files:raise ValueError('silk-only electrical scope mismatch')
    out=dict(candidate_index=str(dest),input_pcb_sha256=sha(board),candidate_pcb_sha256=sha(target),changed_designators=len(changes),baseline_envelope_intersections=before,remaining_envelope_intersections=sum(x.get('overlap_bbox_mil2',1)>0 for x in audit),under6mil_or_unresolved=sum(x.get('gap_mil',0)<6 for x in audit),audit=audit,ownership_planning=ownership,reservation_handoff=handoff,scope='provisional native ATTR geometry only; real CAM re-export and reviewer required')
    return out

def contact_feedback(rows,parts,counts):
    # Only exact known component designator/pin pairs can identify an owner.
    # A via/native track ID, ambiguous dotted name or unrecognized target is
    # still preserved in contact telemetry; never send it as a component ref.
    known=defaultdict(set)
    nets=set()
    for ref,part in parts.items():
        for pin,net in part.get('pins',{}).items():
            known[ref+'.'+str(pin)].add(ref)
            if net:nets.add(net)
    owners=set();used_nets=set();contacts=[]
    for row in rows:
        target=row.get('target');kind=row.get('kind');net=row.get('net')
        if kind in ('SMD','PTH') and isinstance(target,str):
            owner=known.get(target,set())
            if len(owner)==1:owners.update(owner)
        if isinstance(net,str) and net in nets:used_nets.add(net)
        contacts.append({k:row.get(k) for k in ('kind','target','track','net','reason')})
    return sorted(owners),sorted(used_nets),dict(counts=counts,unresolved_contacts=contacts)


def run(index:Path,context:dict)->dict:
    issues=[];evidence={}
    try:
        index,files,board,pages,root=checked(index,context)
        evidence.update(index_binding=files,pcb_sha256=sha(board),skill_sha256=sha(root/'SKILL.md'))
        for name in ('teardrop_review','silk_review','board_preflight','composition','opening_view'):
            from reference_ground import projection_reference
            args=('--ref',projection_reference(context.get('policy',{})),'--layer','2','--signal','1') if name=='composition' else ()
            evidence[name]=script(root,name,board,*args)
            if isinstance(evidence[name].get('result'),dict):
                from local_stage_progress import checkpoint
                checkpoint('finish-script-'+name,(board,evidence['pcb_sha256']))
            if 'error' in evidence[name]:issues.append(name+': '+evidence[name]['error'])
            elif evidence[name]['exit']!=0:issues.append(name+' has review findings or unsupported scope')
        inv=inventory(board,root);evidence['teardrop_candidates']=inv
        if inv['omitted']:issues.append('candidate enumeration incomplete: '+str(len(inv['omitted'])))
        for name in ('silk_review','composition','board_preflight'):
            report=evidence[name].get('result',{})
            if name=='silk_review' and (report.get('omitted') or report.get('unsupported_pads')):issues.append('silk screen has unsupported geometry; real font/CAM review mandatory')
            if name=='composition' and report.get('projection',{}).get('status')!='SCREEN_ONLY':issues.append('actual reference copper projection incomplete or absent')
        native=evidence['teardrop_review'].get('result',{})
        from skill_study_evidence import teardrop_coverage
        evidence['teardrop_coverage']=teardrop_coverage(board,inv,native)
        if native.get('issues'):issues.append('existing native teardrop references or geometry require repair')
        # Actual physical copper and independent visual judgments, not a count
        # or a self-signed acceptance. Try the safe additive subset on a copy.
        issues += ['independent per-contact and actual both-side assembly/ownership review required',
                   'independent blind release reviewer required']
        evidence['manual_actions']=['Unresolved contact rows remain explicitly unresolved; do not promote a planned shape or a zero-count ledger to manufacturing acceptance.',
            'Review actual both-side silky glyphs, board-edge, drill, assembly and real power return paths; never approve by screenshot, count or native DRC alone.']
        if binding(index)!=files:raise ValueError('input changed during finish review')
        candidate=None;feedback=[]
        def fb(kind,message,refs=(),nets=(),metrics=None):
            feedback.append(dict(kind=kind,source_stage='finish',message=message,refs=list(refs),nets=list(nets),metrics=metrics or {}))
        auth=context.get('authorization',{})
        # Explicit optional planning only. Until the independently verified
        # Windows-native transaction exists, never fall through to the older
        # approximate writer when this mode is requested.
        option=context.get('policy',{}).get('actual_cam_silk_only',False)
        if type(option) is not bool:raise ValueError('actual_cam_silk_only must be boolean')
        if option:
            from cam_silk_rework import plan_from_prior
            evidence['actual_cam_silk_only']=plan_from_prior(index,context)
            issues.append('actual CAM unassigned text-section diagnostic only; literal glyph/primitive authority unavailable; no movement or Windows-native writer')
            if binding(index)!=files:raise ValueError('read-only finish plan changed input')
            return dict(status='needs_review',issues=issues,evidence=evidence,index=str(index),diagnostic_safe=False,feedback=[])
        if auth.get('operate_copies') is True and auth.get('native') is True and auth.get('native_offline') is True and auth.get('publish') is False and context.get('stage_dir'):
            try:
                from skill_finish_exec import capture_binding,plan,verify_delta,rebuild_teardrop_copper
                from skill_release_stage import native_export,both_side_legend,milled_legend
                from skill_teardrop_stage import write_candidate
                import uuid
                stage=Path(context['stage_dir']).resolve(strict=True);policy=context.get('policy',{})
                from full_skill_precision_cam import enabled,MODE,pair_inputs
                if context.get('precision_cam_scope') is not None:evidence['precision_cam_scope']=context['precision_cam_scope']
                if context.get('precision_cam_stage_binding') is not None:evidence['precision_cam_stage_binding']=context['precision_cam_stage_binding']
                use_precise=enabled(context,index);precision_before=None
                if use_precise:evidence['precision_cam_required']=MODE
                prior=context.get('previous',[])
                prev=prior[-1] if prior else None
                cam=None;proof=None
                if prev and prev.get('stage')=='copper':
                    pe=prev.get('evidence',{});pc=pe.get('post_gerber',{})
                    if prev.get('output_binding')!=files or pe.get('candidate_binding')!=files:
                        raise ValueError('stale preceding copper candidate')
                    if not use_precise and pc.get('path') and pc.get('sha256'):
                        cam=Path(pc['path']).resolve(strict=True)
                        proof=dict(design_files=files,pcb_sha256=sha(board),gerber_sha256=pc['sha256'])
                        capture_binding(index,cam,proof)
                if cam is None:
                    cam,br,proof,brdir=native_export(index,files,board,pages,stage,**({'precision_policy':policy} if use_precise else {}))
                    if use_precise:
                        precision_before=br.get('precision_cam',{});evidence['precision_cam_before']=precision_before
                        if precision_before.get('status')!='complete':raise ValueError('fresh precise baseline CAM HOLD: '+str(precision_before.get('hold_reason','missing')))
                    capture_binding(index,cam,proof)
                evidence['finish_input_capture']=proof
                common_scope=None
                if use_precise:
                    from finish_common_material import stable_scope
                    common_scope=stable_scope(index,files,stage,context,prev)
                evidence['before_legend']=both_side_legend(cam,root)
                planned,ledger=plan(index,cam,policy,inv,proof)
                evidence['contact_dispositions']=ledger
                silk=optimize_silk(index,board,files,stage,root,cam,proof,previous=prior,explicit_handoff=context.get('finish_silk_handoff'))
                silk['mask_sha256']=sha(cam)
                evidence['silk_candidate']=silk
                ownership=silk.get('ownership_planning',{})
                evidence['silk_ownership_planning']=ownership
                if ownership.get('unresolved'):
                    issues.append('unresolved designator body ownership: '+str(ownership['unresolved']))
                    fb('retryable_geometry','Actual local stroke placement cannot establish enough owner separation; independent glyph/assembly review required.',ownership['unresolved'])
                silk_index=Path(silk['candidate_index'])
                from local_stage_progress import checkpoint,active
                if active():checkpoint('native-silk-candidate',(inspect_project(silk_index)[2],silk['candidate_pcb_sha256']))
                evidence['teardrop_attempts']=[]
                class NativeTearFailure(ValueError):
                    def __init__(self,message,ids=()):
                        super().__init__(message);self.ids=set(ids)
                def verify(working,items,repour=()):
                    w,wb,wboard,wpages=inspect_project(working)
                    ac,report,receipt,artifact=native_export(w,wb,wboard,wpages,stage,**({'precision_policy':policy} if use_precise else {}))
                    actual=report.get('results',{}).get('pcb',{})
                    attempt=dict(candidate=str(w),artifact_dir=str(artifact),planned=len(items),native_drc=actual,flylines=report.get('flylines'),capture=receipt,cache_changes=repour)
                    if use_precise:attempt['precision_cam']=report.get('precision_cam',{})
                    evidence['teardrop_attempts'].append(attempt)
                    if actual.get('state')!='passed' or actual.get('failedItems')!=0 or actual.get('totalCount')!=0 or actual.get('violations')!=[]:
                        # Only real violations identifying planned new tears can
                        # shrink the next attempt. Missing IDs, other errors, or
                        # zero progress are not a retry license.
                        ids={x['id'] for x in items};bad=set()
                        violations=actual.get('violations') or []
                        if actual.get('failedItems')==0 and actual.get('totalCount')==len(violations) and violations:
                            for v in violations:
                                hit=ids.intersection((v.get('obj1'),v.get('obj2')))
                                if not hit:bad.clear();break
                                bad.update(hit)
                        raise NativeTearFailure('fresh native PCB DRC not clean',bad)
                    if report.get('flylines')!=0 or report.get('pad_map_errors') or not report.get('summary',{}).get('unchanged_readback'):
                        raise ValueError('fresh native netlist/geometry readback not clean')
                    if use_precise:
                        precision_after=attempt['precision_cam']
                        if precision_after.get('status')!='complete':raise ValueError('fresh precise finish CAM HOLD: '+str(precision_after.get('hold_reason','missing')))
                        ba,bb,pa,pb,pair=pair_inputs(precision_before,precision_after)
                        comparison=verify_delta(index,w,ba,bb,items,policy,pa,pb,silk_index=silk_index,repour=repour,
                                                **({'derived_pair':pair,'stable_finish_scope':common_scope} if repour else {}))
                        comparison['precision_captures']={'before':precision_before,'after':precision_after}
                        hl0=both_side_legend(Path(precision_before['review_archive']),root);hl1=both_side_legend(Path(precision_after['review_archive']),root)
                        if any(hl1[k]['overlap_mm2']>hl0[k]['overlap_mm2']+1e-7 for k in hl1):raise ValueError('precise FS46 silk candidate worsens real intersections')
                        attempt['precise_finish_legend']=hl1
                    else:
                        comparison=verify_delta(index,w,cam,ac,items,policy,proof,receipt,silk_index=silk_index,repour=repour)
                    after=both_side_legend(ac,root)
                    if silk.get('reservation_handoff') is not None:
                        from finish_reserved_silk import verify as verify_slots
                        attempt['actual_reservation_verification']=verify_slots(w,ac,receipt,silk['reservation_handoff'])
                    legend_cutout=milled_legend(wboard,ac,root)
                    if legend_cutout:attempt['actual_milled_legend']=legend_cutout
                    if any(after[k]['overlap_mm2']>evidence['before_legend'][k]['overlap_mm2']+1e-7 for k in after):
                        raise ValueError('silk candidate worsens actual Gerber mask intersections')
                    tears=script(root,'teardrop_review',wboard,ac)
                    if tears.get('exit')!=0 or tears.get('result',{}).get('cam_checked',0)<len(items):
                        raise ValueError('native TEARDROP actual manufacturing coverage not demonstrated')
                    if ownership.get('targets_adjusted'):
                        from silk_owner_planning import observe,verify_observation
                        if ownership['actual_input_capture']!={k:proof[k] for k in ('design_files','pcb_sha256','gerber_sha256')}:
                            raise ValueError('stale silk ownership planning capture')
                        seen=observe(index,cam,proof)
                        attempt['silk_ownership_actual']=verify_observation(seen,w,ac,receipt,ownership['planned_pose_by_id'],ownership)
                    attempt['verified_physical_subset']=True
                    from local_stage_progress import checkpoint,active
                    if active():checkpoint('finish-physical-legend',(ac,receipt['gerber_sha256']),
                                           (artifact/'capture-receipt.json',sha(artifact/'capture-receipt.json')))
                    return w,wb,wboard,receipt,artifact,comparison,after,tears
                selected=None;remaining=list(planned)
                if planned:
                    # First actually rebuild the affected copper on the new
                    # teardrop candidate. All cache changes must come from
                    # native rebuild; the final exact revision is freshly
                    # opened and compared to the original manufacturing graph.
                    try:
                        full=write_candidate(silk_index,stage/('teardrop-candidate-'+uuid.uuid4().hex),remaining)
                        rebuilt,changes=rebuild_teardrop_copper(full,stage/('teardrop-rebuilt-'+uuid.uuid4().hex),stage)
                        selected=verify(rebuilt,remaining,changes)
                    except Exception as err:evidence['teardrop_repour_rejected']=str(err)
                if selected is None:
                    # If native repour cannot be scoped/proved, try a pure
                    # additive candidate. Remove precisely the new objects
                    # named in real DRC violations, retaining the best proven
                    # subset; do not apply failed output or fabricate coverage.
                    while remaining:
                        try:
                            work=write_candidate(silk_index,stage/('teardrop-subset-'+uuid.uuid4().hex),remaining)
                            selected=verify(work,remaining)
                            break
                        except NativeTearFailure as err:
                            if not err.ids:break
                            next_items=[it for it in remaining if it['id'] not in err.ids]
                            if len(next_items)==len(remaining):break
                            for row in ledger['contact_ledger']:
                                if row.get('id') in err.ids:row.update(decision='unresolved',reason='native DRC identified this added object; repour required or revise local routing')
                            remaining=next_items
                        except Exception as err:evidence['teardrop_trial_rejected']=str(err);break
                    if selected is None:selected=verify(silk_index,[])
                w,wb,wboard,receipt,artifact,comparison,after,tears=selected
                verified=set(item['id'] for item in comparison['teardrop_created'])
                for row in ledger['contact_ledger']:
                    if row.get('id') in verified:row.update(decision='verified_actual_added_copper',reason='fresh native DRC and CAM actual additive shape verified; independent release review pending')
                    elif row['decision']=='planned_not_verified':row.update(decision='unresolved',reason='provisional candidate not independently verified by native/CAM')
                ledger['counts']=dict(Counter(x['decision'] for x in ledger['contact_ledger']))
                evidence['teardrop_created']=comparison['teardrop_created']
                evidence['teardrop_repour']=comparison['teardrop_repour']
                evidence['actual_finish_comparison']=comparison
                evidence['post_finish_legend']=after
                if ownership.get('targets_adjusted'):
                    final_observations=[x['silk_ownership_actual'] for x in evidence['teardrop_attempts'] if
                            x.get('verified_physical_subset') and x.get('capture')==receipt and 'silk_ownership_actual' in x]
                    if len(final_observations)!=1:raise ValueError('missing unique actual silk ownership geometry observation')
                    evidence['silk_ownership_actual']=final_observations[0]
                evidence['post_finish_teardrop_review']=tears
                candidate=dict(candidate_index=str(w),candidate_pcb_sha256=sha(wboard),input_pcb_sha256=sha(board),candidate_binding=wb,native_capture=receipt,artifact_dir=str(artifact))
                if use_precise:
                    candidate['precision_cam']=comparison['precision_captures']['after'];evidence['precision_cam']=candidate['precision_cam']
                evidence['finish_candidate']=candidate
                actual_slots=[q['actual_reservation_verification'] for q in evidence['teardrop_attempts']
                              if q.get('capture')==receipt and 'actual_reservation_verification' in q]
                if silk.get('reservation_handoff') is not None:
                    if len(actual_slots)!=1:raise ValueError('missing unique actual reservation verification')
                    actual_reservation=actual_slots[0];evidence['actual_reservation_verification']=actual_reservation
                    if actual_reservation['actual_outside_mm2']>1e-8:
                        issues.append('actual silk ink remains outside physical board: '+str(actual_reservation['actual_outside_mm2']))
                        fb('retryable_geometry','Reserve a separate owner-clear visible designator slot (never hide or shrink) during layout.',actual_reservation['actual_outside_refs'],(),{'actual_outside_mm2':actual_reservation['actual_outside_mm2']})

                if ledger['counts'].get('unresolved',0):
                    issues.append('unresolved teardrop contacts: '+str(ledger['counts']['unresolved']))
                    rows=[x for x in ledger['contact_ledger'] if x['decision']=='unresolved']
                    refs,nets,metrics=contact_feedback(rows,read(index)['parts'],ledger['counts'])
                    fb('evidence_blocker','Some pad/neck contacts need an independent exact per-contact disposition; no extrapolated teardrop completion.',refs,nets,metrics)
                remaining={k:v['overlap_mm2'] for k,v in after.items() if v['overlap_mm2']>1e-8}
                if remaining:
                    issues.append('actual remaining silkscreen/mask overlap: '+str(remaining))
                    refs=sorted({x['ref'] for x in silk['audit'] if (x.get('overlap_bbox_mil2',0)>0 or x.get('unresolved')) and x.get('ref') in read(index)['parts']})
                    fb('retryable_geometry' if refs else 'engineering_blocker','Actual silk/mask intersections remain after designator-only pass; check fixed package silk if no label overlap.',refs,(),remaining)
                if any(x['decision']=='no_useful_copper' for x in ledger['contact_ledger']):
                    issues.append('fully covered/no useful gain contacts retained as explicit non-added evidence; review independently')
            except Exception as exc:
                issues.append('physical finish repair blocked: '+str(exc))
                fb('evidence_blocker','Physical finish candidate not adopted: '+str(exc))
        else:
            issues.append('native offline finish execution not authorized; no write or generated completion')
            fb('evidence_blocker','Need authorized private native copy/readback for physical finish.')
        pre=evidence['board_preflight'].get('result',{})
        safe=bool(pre and not pre.get('other_net_in_gap') and not pre.get('skipped') and not inv['omitted'] and not native.get('issues'))
        if context.get('native_cam_evidence_mode'):
            safe=bool(safe and candidate and evidence.get('precision_cam',{}).get('status')=='complete')
        if binding(index)!=files:raise ValueError('input changed during finish execution')
        return dict(status='needs_review',issues=issues,evidence=evidence,index=str(index),diagnostic_safe=safe,feedback=feedback,**({'candidate_index':candidate['candidate_index']} if candidate else {}))
    except Exception as e: return dict(status='blocked',issues=issues+[str(e)],evidence=evidence)
