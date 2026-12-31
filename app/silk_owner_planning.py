"""Provisional native designator ownership-risk refinement.

Exact same-revision exported strokes are spatially partitioned only as a
conservative placement observation, never as literal glyph/ATTR authority.
The older actual_cam_silk_only read-only gate remains independent and closed.
Fresh native artwork and independent visual ownership review are mandatory.
"""
import math
from pathlib import Path
from shapely import affinity, union_all
from shapely.geometry import LineString, Point, Polygon, box

MIL=.0254
CLEARANCE=.15
OWNER_MARGIN=.25
# Native FS45 export quantization is 0.00001 mm. The extra 0.0254 mm
# placement reserve is deliberately much larger; it is not a CAM gate tolerance.
RESERVE=.0254

def fail(condition,message):
    if not condition:raise ValueError(message)

def transform_ink(ink,label,new):
    x,y,angle=new
    return affinity.translate(affinity.rotate(ink,angle-label['angle'],
        origin=(label['x']*MIL,label['y']*MIL)),(x-label['x'])*MIL,(y-label['y'])*MIL)

def ownership_metrics(g,ref,bodies):
    own=bodies[ref];others={r:q for r,q in bodies.items() if r!=ref}
    distance=g.distance(own)
    other=min((g.distance(q) for q in others.values()),default=math.inf)
    center=g.centroid.distance(own.centroid)
    center_other=min((g.centroid.distance(q.centroid) for q in others.values()),default=math.inf)
    gap=other-distance
    return dict(owner_distance_mm=distance,nearest_other_body_mm=other if math.isfinite(other) else None,
        nearest_other_ref=min(others,key=lambda r:(g.distance(others[r]),r)) if others else None,
        owner_advantage_mm=gap if math.isfinite(gap) else None,
        owner_center_distance_mm=center,nearest_other_center_mm=center_other if math.isfinite(center_other) else None,
        clear_owner_separation=bool(distance>=CLEARANCE and gap>=OWNER_MARGIN and center_other-center>=OWNER_MARGIN))

def stroke_windows(labels,strokes,width,*,with_paths=False):
    """Partition complete raw paths into disjoint broad native text windows.
    A nearest anchor, disconnected glyph count, and even this partition
    are *not* proof of literal text identity. Reject incomplete/ambiguous input.
    """
    fail(labels and len(labels)<=512 and math.isfinite(width) and width>0,'unsupported actual text observation')
    windows={}
    for ref,t in labels.items():
        fail(t['ref']==ref and t['text']==ref and t['origin']=='LEFT_BOTTOM' and
            t['font_family']=='default' and t['angle'] in (0,90,180,270) and
            not t.get('mirror') and len(ref)<=24 and
            math.isclose(t['stroke_width']*MIL,width,abs_tol=1e-8,rel_tol=0) and
            0<t['size']<=150,'unsupported native text origin/font/stroke')
        a=Point(t['x']*MIL,t['y']*MIL);s=t['size']*MIL
        # Broad full-character-cell windows; not a font substitution.
        w=box(-width-RESERVE,-width-RESERVE,len(ref)*s+width+RESERVE,s+width+RESERVE)
        windows[ref]=affinity.translate(affinity.rotate(w,t['angle'],origin=(0,0)),a.x,a.y)
    for i,(ref,w) in enumerate(windows.items()):
        fail(not any(w.intersects(q) for q in list(windows.values())[:i]),'ambiguous overlapping native text windows')
    groups={r:[] for r in labels};observed={r:[] for r in labels}
    for path in strokes:
        fail(len(path)>=2,'incomplete actual stroke')
        g=union_all([LineString([(a[0]/100000,a[1]/100000),(b[0]/100000,b[1]/100000)]).buffer(width/2,quad_segs=32) for a,b in zip(path,path[1:])])
        hits=[r for r,w in windows.items() if w.covers(g)]
        fail(len(hits)==1,'unassigned or ambiguous actual exported stroke')
        groups[hits[0]].append(g);observed[hits[0]].append(tuple(path))
    fail(all(groups.values()),'missing local actual text strokes')
    shapes={r:union_all(g) for r,g in groups.items()}
    return (shapes,observed) if with_paths else shapes

def choose_owner_moves(labels,bodies,ink,proposed,mask,fixed,outline):
    """Refine only an ambiguous provisional candidate, preserving good labels.

    Uses actual body rectangles + observed local strokes, not preview font
    dimensions. New geometry is a predicted translation/rotation, not proof
    of the output or a claim about a literal glyph/primitive association.
    """
    fail(set(labels)==set(bodies)==set(ink) and all(g.is_valid and not g.is_empty for g in list(bodies.values())+list(ink.values())),
         'incomplete actual body/local stroke observation')
    fail(all(g.is_valid for g in (mask,fixed,outline)) and not outline.is_empty,
         'invalid actual placement obstacles')
    out=dict(proposed);targets=[];unresolved=[];report={}
    ids={t['id'] for t in labels.values()};fail(set(out)<=ids and len(ids)==len(labels),'invalid designator identity')
    old={r:(t['x'],t['y'],t['angle']) for r,t in labels.items()}
    for r,t in labels.items():
        if t.get('locked'):out.pop(t['id'],None)
    def pred(r,where=None):
        t=labels[r];return transform_ink(ink[r],t,where or out.get(t['id'],old[r]))
    def safe(g,r,reserve=RESERVE):
        # Guard actual both fixed artwork and other provisional labels.
        guard=g.buffer(reserve) if reserve else g
        return (outline.buffer(-CLEARANCE).covers(guard) and
            all(guard.distance(v)>=CLEARANCE-1e-9 for v in (mask,fixed,*bodies.values(),*(pred(k) for k in labels if k!=r))))
    for r,t in sorted(labels.items()):
        g=pred(r);before=ownership_metrics(g,r,bodies)
        if before['clear_owner_separation'] and safe(g,r,reserve=0):
            report[r]={'before':before,'predicted_after':before,'adjusted':False};continue
        if t.get('locked'):
            unresolved.append(r);report[r]={'before':before,'predicted_after':before,'adjusted':False,'reason':'locked native designator'};continue
        own=bodies[r];a,b,c,d=own.bounds;cx,cy=own.centroid.x,own.centroid.y
        # Keep the legacy candidate's orientation, using the *observed* shape.
        # Prefer its aligned coordinate and then center/quarter positions.
        base=out.get(t['id'],old[r]);angle=base[2]
        if angle not in (0,90,180,270):
            unresolved.append(r);report[r]={'before':before,'predicted_after':before,'adjusted':False,'reason':'unsupported planned orientation'};continue
        shape=pred(r,(0,0,angle));aa,bb,cc,dd=shape.bounds
        px,py=g.centroid.x,g.centroid.y
        xs=(min(max(px,a),c),cx,(3*a+c)/4,(a+3*c)/4)
        ys=(min(max(py,b),d),cy,(3*b+d)/4,(b+3*d)/4)
        candidates=[]
        for clearance in (.35,.5,.75,1,1.25,1.5):
            for x in xs:
                candidates.extend(((x,b-clearance-(dd-bb)/2),(x,d+clearance+(dd-bb)/2)))
            for y in ys:
                candidates.extend(((a-clearance-(cc-aa)/2,y),(c+clearance+(cc-aa)/2,y)))
        best=None
        for x,y in candidates:
            x0=round((x-shape.envelope.centroid.x)/MIL,6);y0=round((y-shape.envelope.centroid.y)/MIL,6)
            where=(x0,y0,angle);candidate=pred(r,where);m=ownership_metrics(candidate,r,bodies)
            if not m['clear_owner_separation'] or not safe(candidate,r):continue
            # Close to the body centre, with nearby existing alignment as a
            # tie-breaker, rather than a position between two same-size devices.
            score=(-min(2.0,m['owner_advantage_mm'] if m['owner_advantage_mm'] is not None else 2.0),m['owner_center_distance_mm'],m['owner_distance_mm'],g.centroid.distance(candidate.centroid),x0,y0)
            if best is None or score<best[0]:best=(score,where,m)
        if best is None:
            # Never newly select an ambiguous location. Original native
            # location may itself be imperfect; leave it for independent review.
            out.pop(t['id'],None);unresolved.append(r)
            report[r]={'before':before,'predicted_after':ownership_metrics(pred(r),r,bodies),'adjusted':False,'reason':'no safe clear-owner candidate'}
        else:
            _,out[t['id']],after=best;targets.append(r)
            report[r]={'before':before,'predicted_after':after,'adjusted':True}
    return out,dict(mode='actual_local_stroke_placement_observation',targets_adjusted=targets,unresolved=unresolved,
        ownership_verified=False,release_authorized=False,clearance_mm=CLEARANCE,owner_margin_mm=OWNER_MARGIN,
        placement_reserve_mm=RESERVE,labels=report,
        scope='provisional actual stroke neighborhood geometry; independent literal glyph and fresh manufacturing review required')

def _body_shape(part,vector):
    # Only exact closed straight rectangles from the native actual layer 48.
    p=vector['paths'];fail(len(p)==1,'unsupported footprint body contour')
    commands=p[0];fail(5<=len(commands)<=6 and commands[0][0]=='M' and
        all(c[0]=='L' for c in commands[1:5]) and (len(commands)==5 or commands[-1]==['Z']),
        'unsupported nonrectangular body shape')
    coords=[tuple(c[1:]) for c in commands[:5]]
    fail(all(len(q)==2 and all(math.isfinite(k) for k in q) for q in coords) and coords[0]==coords[-1],
         'open or invalid native body rectangle')
    g=Polygon(coords)
    fail(g.is_valid and g.equals(box(*g.bounds)) and g.area>0 and len(set(coords[:-1]))==4,
         'invalid native body rectangle')
    fail(part['angle'] in (0,90,180,270) and part['layerId']==1,'unsupported body side/rotation')
    return affinity.translate(affinity.rotate(affinity.scale(g,MIL,MIL,origin=(0,0)),part['angle'],origin=(0,0)),
        part['x']*MIL,part['y']*MIL)

def observe(index,cam,proof):
    """Exact current capture and strict native source topology. No writer."""
    from native import records,read
    from pcb_visual import collect_visual
    from skill_finish_exec import capture_binding
    from skill_copper_stage import region_model,cam_parser,drill_points
    import cam_silk_rework as actual
    idx,files,board=capture_binding(index,cam,proof)
    fail(proof.get('flylines')==0 and all(isinstance(proof.get(k),str) and len(proof[k])==64 for k in
        ('pad_map_sha256','netlists_sha256','drc_sha256')),'fresh native capture identity unavailable')
    snapshot=actual.read_snapshot(cam,proof['gerber_sha256']);archive=actual.archive(snapshot)
    model,outline=region_model(board)
    fail(set(model['copper_layers'])=={1,2} and not model.get('milled_cutouts'),'unsupported diagram contour or copper scope')
    outline=actual.rectangle_gko(archive['Gerber_BoardOutlineLayer.GKO'],outline)
    parts=read(board)['parts'];v,_=collect_visual(board,parts)
    fail(parts and not v['omitted'] and not v['missing_footprints'] and len(v['texts'])==len(parts),
         'incomplete native footprint/text scope')
    rec=list(records(board,'PCB'));attrs={};components={};refs=set()
    for typ,i,o in rec:
        if typ=='COMPONENT':
            fail(i not in components,'duplicate component identity');components[i]=o
        if typ=='ATTR' and o.get('key')=='Designator':
            fail(i not in attrs and o.get('value') not in refs,'duplicate native designator identity')
            attrs[i]=o;refs.add(o.get('value'))
    fail(len(attrs)==len(parts)==len(components) and set(parts)==refs,'incomplete component/designator map')
    labels={};bodies={};parents=set()
    for t in v['texts']:
        a=attrs.get(t['id'],{});r=t.get('ref');p=parts.get(r,{});owner=a.get('parentId');c=components.get(owner)
        fail(t['source_type']=='ATTR' and a.get('value')==r and t['text']==r and a.get('layerId')==3 and
            a.get('valueVisible') is True and not a.get('keyVisible') and not a.get('mirror') and
            not a.get('reverse') and not a.get('bold') and not a.get('italic') and
            not a.get('expansion') and c is not None and owner not in parents and
            all(c.get(k)==p.get(k) for k in ('x','y','angle','layerId')),'unbound or unsupported native designator')
        parents.add(owner);labels[r]=dict(t,locked=bool(a.get('locked')))
        fp=v['footprint_bindings'].get(r)
        graphics=v['footprints'].get(fp,[])
        body=[g for g in graphics if g.get('category')=='body']
        fail(len(body)==1 and not any(g.get('kind')=='text' for g in graphics),'unknown actual body or embedded text')
        bodies[r]=_body_shape(p,body[0])
    parser,_=cam_parser();ink=actual.ink_inventory(archive['Gerber_TopSilkscreenLayer.GTO'],parser.parse)
    g,paths=stroke_windows(labels,ink['strokes'],float(ink['width']),with_paths=True)
    fail(ink['text_section'].symmetric_difference(union_all(list(g.values()))).area<1e-8,'incomplete observed actual text inventory')
    mask=actual.compose(archive['Gerber_TopSolderMaskLayer.GTS'],parser.parse)
    bottom=actual.compose(archive['Gerber_BottomSilkscreenLayer.GBO'],parser.parse)
    fail(not mask.is_empty and bottom.is_empty,'unsupported bottom or missing actual top mask')
    fail({k for k in archive if k.startswith('Drill_')}=={'Drill_PTH_Through.DRL'},
        'unsupported additional/nonplated drill scope')
    drilled=drill_points(archive['Drill_PTH_Through.DRL'])
    fail(drilled and len(drilled)==len(set(drilled)) and all(0<diam and math.isfinite(diam) for x,y,diam in drilled),
        'invalid actual drilled holes')
    drills=union_all([Point(x,y).buffer(diam/2,quad_segs=64) for x,y,diam in drilled])
    fail(outline.covers(drills),'actual drill outside board contour')
    capture_binding(idx,cam,proof)
    return dict(labels=labels,bodies=bodies,ink=g,paths=paths,stroke_width=float(ink['width']),mask=mask,drills=drills,fixed=ink['other_artwork'],outline=outline,
                binding=dict(design_files=files,pcb_sha256=proof['pcb_sha256'],gerber_sha256=proof['gerber_sha256']))

def refine(index,cam,proof,proposed):
    try:seen=observe(index,cam,proof)
    except (ValueError,KeyError,TypeError,OSError) as e:
        return proposed,dict(mode='not_selected',reason=str(e),ownership_verified=False,release_authorized=False),None
    output,report=choose_owner_moves(*(seen[k] for k in ('labels','bodies','ink')),proposed,
                                    union_all([seen['mask'],seen['drills']]),seen['fixed'],seen['outline'])
    report['actual_input_capture']=seen['binding']
    return output,report,seen

def verify_stroke_motion(before,after,label,pose):
    # Quantized *observed paths*, not literal glyph attribution. Preserve all
    # complete ordered vertices, including interior strokes. One decimal
    # export tick per component plus tiny numeric reserve, not CAM acceptance.
    x,y,angle=pose;turn=((angle-label['angle'])%360)
    fail(turn in (0,90,180,270) and len(before)==len(after),'actual local stroke path count/orientation differs')
    ax,ay=label['x']*MIL,label['y']*MIL
    for a,b in zip(before,after):
        fail(len(a)==len(b),'actual local stroke vertex count differs')
        for (u,v),(i,j) in zip(a,b):
            u=u/100000-ax;v=v/100000-ay
            u,v={0:(u,v),90:(-v,u),180:(-u,-v),270:(v,-u)}[turn]
            fail(abs(u+x*MIL-i/100000)<=.00001001 and abs(v+y*MIL-j/100000)<=.00001001,
                 'actual local ordered stroke vertex motion differs')
    return True

def verify_observation(seen,index,cam,proof,proposed,planning):
    """Fresh exact current artifact checks, still not literal glyph ownership."""
    final=observe(index,cam,proof)
    fail(set(final['labels'])==set(seen['labels']) and set(final['bodies'])==set(seen['bodies']) and
        all(final['bodies'][r].equals(seen['bodies'][r]) for r in seen['bodies']) and
        final['outline'].equals(seen['outline']) and final['mask'].equals(seen['mask']) and final['drills'].equals(seen['drills']) and
        final['fixed'].equals(seen['fixed']),'protected actual assembly or silk artwork changed')
    fail(final['stroke_width']==seen['stroke_width'],'actual text stroke aperture changed')
    result={}
    for r,t in seen['labels'].items():
        pose=proposed.get(t['id'],(t['x'],t['y'],t['angle']))
        actual=final['labels'][r]
        fail(actual['id']==t['id'] and actual['text']==t['text'] and
             all(abs(actual[k]-v)<1e-5 for k,v in zip(('x','y','angle'),pose)),
             'saved native designator pose changed')
        verify_stroke_motion(seen['paths'][r],final['paths'][r],t,pose)
        expect=transform_ink(seen['ink'][r],t,pose);g=final['ink'][r]
        # Compare only observed local stroke geometry. Actual independent
        # literal text association has not been established by this check.
        fail(expect.hausdorff_distance(g)<=.00003,'actual local stroke motion differs from prediction')
        m=ownership_metrics(g,r,final['bodies']);result[r]=m
        if r in planning['targets_adjusted'] or planning.get('labels',{}).get(r,{}).get('predicted_after',{}).get('clear_owner_separation') and r not in planning.get('unresolved',[]):
            fail(m['clear_owner_separation'] and final['outline'].buffer(-CLEARANCE).covers(g) and
                all(g.distance(u)>=CLEARANCE-1e-9 for u in (final['mask'],final['drills'],final['fixed'],*final['bodies'].values(),*(u for k,u in final['ink'].items() if k!=r))),
                'actual corrected local stroke remains ambiguous or lacks spacing')
    return dict(actual_capture=final['binding'],labels=result,adjusted=planning['targets_adjusted'],
        ownership_verified=False,release_authorized=False,
        scope='fresh actual local stroke motion and body separation only; literal glyph review remains required')

