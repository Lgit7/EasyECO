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
    root=Path(Path(__file__).resolve().parent.parent/'skills/pcb-schematic-layout').resolve(strict=True)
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
        objects=[]; omitted=[]
        # Actual saved net and actual footprint resolution; every pad checked.
        for ref,c in parts.items():
            f=c['footprint']; lib=padlib.get(f)
            if not lib:
                f=visual.get('footprint_bindings',{}).get(ref,f); lib=padlib.get(f)
            if not lib:
                omitted.append(['pad_library',ref]); continue
            part=dict(x=c['x'],y=c['y'],angle=c['angle'],layerId=c['layerId'])
            for ident,p in lib.items():
                pin=str(p['num']); net=c['pins'].get(pin,''); kind='PTH' if p.get('hole') else 'SMD'
                if not net: continue
                try:
                    g,_=padgeom(p); g=transform(g,part)
                    objects.append((kind,ref+'.'+pin,net,layers if kind=='PTH' else {c['layerId']},g))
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
        return dict(candidates=candidates,counts=dict(Counter(c['kind'] for c in candidates)),pad_reference_objects=sum(o[0]!='via' for o in objects),omitted=omitted,scope='native_geometry_screen_only_no_authoritative_pad_map_or_disposition')
    finally:sys.path.remove(str(root/'scripts'))


def optimize_silk(index,board,files,stage,root,cam=None):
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
    rects=[q['path'] for t,k,q in records(board,'PCB') if t=='POLY' and q.get('layerId')==11 and q.get('polyType')=='BOARD_OUTLINE']
    if len(rects)!=1 or rects[0][0]!='R' or rects[0][5]!=0 or rects[0][6]!=0:raise ValueError('unsupported PCB outline for silk placement')
    _,x,y,w,h,*_=rects[0];bounds=box(x,-y,x+w,-y+h)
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
    labels=[t for t in v['texts'] if t.get('source_type')=='ATTR' and t.get('key')=='Designator' and t.get('ref') in envelopes and t['layer'] in (3,4)]
    if len(labels)!=len(parts) or len({t['ref'] for t in labels})!=len(parts):raise ValueError('incomplete visible designator coverage')
    fixed=defaultdict(list)
    for t in v['texts']:
        if t not in labels and t.get('layer') in (3,4):fixed[t['layer']].append(text_geom(t))
    original={t['id']:text_geom(t) for t in labels};layout={s:union_all(obstacles[s]) for s in (3,4)}
    changes={};placed=defaultdict(list);audit=[]
    # Hardest original label intersections first; prioritize proximity and
    # unambiguous reference ownership, not an arbitrary grid alignment.
    labels.sort(key=lambda t:(not original[t['id']].intersects(layout[t['layer']]),-len(t['text']),t['ref']))
    for t in labels:
        side=t['layer'];ref=t['ref'];own=envelopes[ref];a,bx,c,d=own.bounds;orig=original[t['id']];cx=(a+c)/2;cy=(bx+d)/2;others=fixed[side]+placed[side]
        best=None
        # Evaluate the actual mask and nearby labels only in the reachable window.
        window=own.buffer(480).envelope
        nearby=[q for q in others if q.intersects(window)]
        nearby_parts=[ob for name,ob in envelopes.items() if name!=ref and ob.intersects(window)]
        local=layout[side].intersection(window)
        safe_bounds=bounds.buffer(-6)
        for angle in tuple(dict.fromkeys([t['angle'],0,90])):
            temp=dict(t,x=0,y=0,angle=angle);shape=text_geom(temp);aa,bb,cc,dd=shape.bounds;tw=cc-aa;th=dd-bb
            centers=[]
            for gap in (6,10,16,24,36,50,70):
                for frac in (0,.25,.5,.75,1):
                    centers.extend([(a+(c-a)*frac,bx-gap-th/2),(a+(c-a)*frac,d+gap+th/2),(a-gap-tw/2,bx+(d-bx)*frac),(c+gap+tw/2,bx+(d-bx)*frac)])
            if angle==t['angle']:centers.append((orig.centroid.x,orig.centroid.y))
            for x1,y1 in centers:
                dx=x1-shape.centroid.x;dy=y1-shape.centroid.y;g=affinity.translate(shape,dx,dy)
                if not safe_bounds.covers(g) or not window.buffer(-90).covers(g):continue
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
        if best[0][0] and not best[0][1]<orig.intersection(layout[side]).area:xx,yy,ang,g,gap,mis=t['x'],t['y'],t['angle'],orig,0,True
        placed[side].append(g);changes[t['id']]=(round(xx,6),round(yy,6),ang)
        audit.append(dict(ref=ref,overlap_bbox_mil2=g.intersection(layout[side]).area,gap_mil=gap,ownership_ambiguous=mis))
    before=sum(g.intersects(layout[t['layer']]) for t in labels for g in [original[t['id']]])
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
            if k in seen:raise ValueError('duplicate designator ID')
            seen.add(k);body['x'],body['y'],body['angle']=changes[k];lines[i]=h+'||'+json.dumps(body,ensure_ascii=False,separators=(',',':'))+'|'+end
    if seen!=set(changes):raise ValueError('designator patch coverage mismatch')
    updated=(''.join(lines)).encode('utf8');updated=(b'\xef\xbb\xbf'+updated) if raw.startswith(b'\xef\xbb\xbf') else updated
    target.write_bytes(updated)
    # Native parser and full record byte/order difference protect every other object.
    if read(target)!=b or binding(index)!=files:raise ValueError('silk-only electrical scope mismatch')
    out=dict(candidate_index=str(dest),input_pcb_sha256=sha(board),candidate_pcb_sha256=sha(target),changed_designators=len(changes),baseline_envelope_intersections=before,remaining_envelope_intersections=sum(x.get('overlap_bbox_mil2',1)>0 for x in audit),under6mil_or_unresolved=sum(x.get('gap_mil',0)<6 for x in audit),audit=audit,scope='provisional native ATTR geometry only; real CAM re-export and reviewer required')
    return out

def run(index:Path,context:dict)->dict:
    issues=[];evidence={}
    try:
        index,files,board,pages,root=checked(index,context)
        evidence.update(index_binding=files,pcb_sha256=sha(board),skill_sha256=sha(root/'SKILL.md'))
        for name in ('teardrop_review','silk_review','board_preflight','composition','opening_view'):
            args=('--ref','GND','--layer','2','--signal','1') if name=='composition' else ()
            evidence[name]=script(root,name,board,*args)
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
        if evidence['teardrop_coverage']['active_or_complex_copper_records']:
            issues.append('active/complex copper: isolated via teardrop trial is unsupported; do not call on this completed copper candidate')
        elif evidence['teardrop_coverage']['isolated_via_trial_possible_to_screen']:
            issues.append('bounded +5V/VEE via trial may be screened only on a separately copied pre-pour board; not a full four-class disposition')
        if native.get('issues'):issues.append('existing native teardrop references or geometry require repair')
        if inv['candidates'] and not native.get('total'):issues.append('real candidate contacts exist but native TEARDROP count is zero; no documented native generation API')
        # No guessed polygons, no count-based acceptance. Four-class actual contact ledger mandatory.
        issues += ['teardrop per-contact decisions/API-coordinate alignment and same-revision before/after CAM proof required',
                   'actual manufacturing silk/spacing/assembly view and independent ownership assessment required']
        evidence['manual_actions']=['The independent via trial is a narrow pre-pour experiment only: no active copper, no blanket application after the copper stage. Existing two-layer +5V/VEE, DRC and CAM gates must still pass. Use a manual full four-class ledger for the actual post-pour candidate.','Open an independently copied candidate in native EasyEDA; review every contact/width transition against pad/via geometry before adding genuine teardrops','Rebuild affected copper and save/reopen, export matching native before/after CAM and positional map, then run teardrop_release_gate.py on the complete independently frozen manifest','Review actual both-side font strokes, board-edge crop, mask/drill and assembly clearances plus pad ownership; use local layout/assembly evidence and independent reviewer, never approve by screenshot alone']
        if binding(index)!=files:raise ValueError('input changed during finish review')
        candidate=None
        if context.get('authorization',{}).get('operate_copies') is True and context.get('stage_dir'):
            try:
                prior=context.get('previous',[])
                cam=None
                if prior and prior[-1].get('stage')=='copper':
                    if prior[-1]['output_binding']!=files:raise ValueError('stale copper mask evidence')
                    cam=Path(context['stage_dir']).parent/'03-copper'/'after-copper.zip'
                    if not cam.is_file():raise ValueError('missing same-run mask export')
                candidate=optimize_silk(index,board,files,Path(context['stage_dir']).resolve(strict=True),root,cam)
                if cam:candidate['mask_sha256']=sha(cam)
                evidence['silk_candidate']=candidate
            except Exception as exc:issues.append('bounded silk optimization blocked: '+str(exc))
        pre=evidence['board_preflight'].get('result',{})
        # Read-only diagnostic export may proceed only when available geometry
        # screening has no hard finding and candidate geometry was parseable.
        safe=bool(pre and not pre.get('other_net_in_gap') and not pre.get('skipped') and not inv['omitted'] and not native.get('issues'))
        return dict(status='needs_review',issues=issues,evidence=evidence,index=str(index),diagnostic_safe=safe,**({'candidate_index':candidate['candidate_index']} if candidate else {}))
    except Exception as e: return dict(status='blocked',issues=issues+[str(e)],evidence=evidence)
