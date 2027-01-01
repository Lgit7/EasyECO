"""Exact, additive manufacturing-evidence teardrop candidate generator.

Never an approval. Plans from actual physical copper; unsupported contacts stay
explicitly unreviewed. Validate native and CAM readback before adopting output.
"""
from pathlib import Path
from collections import Counter, defaultdict
import hashlib, json, math, sys, zipfile
from shapely import union_all
from shapely.geometry import Point, LineString, Polygon, box
from shapely.strtree import STRtree
from native import records, read
from transaction import binding
from pcb_review import inspect_project
from skill_copper_stage import region_model, cam_capture, geom_commands, drill_points
MM=.0254

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def capture_binding(index,cam,proof):
    idx,files,board,_=inspect_project(index)
    if not isinstance(proof,dict) or proof.get('design_files')!=files or proof.get('pcb_sha256')!=sha(board) or proof.get('gerber_sha256')!=sha(cam):
        raise ValueError('stale or unbound manufacturing capture')
    return idx,files,board

def endpoint(o,k): return tuple(float(o[k+a])*MM for a in ('X','Y'))

_PROFILES=((.90,.18,1.8),(.78,.08,1.5),(.66,.08,1.2),(.54,.08,.9),(.45,.08,.7))

def make_taper(center,other,target,width,target_kind,variant=0,*,max_length_mm=None):
    # Work in source mm. Require an actual wide cross section at the trace
    # endpoint. A narrow/offset/non-centre neck is a disposition, not assumed safe.
    if not isinstance(width,(int,float)) or not math.isfinite(width) or width<=0:
        raise ValueError('invalid track width')
    if type(variant)!=int or variant not in range(len(_PROFILES)):raise ValueError('unknown neck profile')
    shoulder_ratio,min_reach,reach_widths=_PROFILES[variant]
    d=math.dist(center,other)
    if d<width*1.2 or target.is_empty or not target.is_valid or not target.covers(Point(*center)):
        raise ValueError('short or non-centre endpoint')
    ux,uy=((other[i]-center[i])/d for i in range(2))
    vx,vy=-uy,ux
    def pt(a,b=0):return (center[0]+ux*a+vx*b,center[1]+uy*a+vy*b)
    hi=max(2.,math.hypot(target.bounds[2]-target.bounds[0],target.bounds[3]-target.bounds[1])+1.)
    # Conservative symmetric shoulder at the endpoint, tested within
    # target geometry (not its bounding box). Use discrete 0.01 mm step.
    w=width/2
    shoulder=w
    for j in range(1,int(min(3.,hi)*100)+1):
        s=w+j*.01
        if not target.covers(LineString([pt(0,-s),pt(0,s)]).buffer(.002)):
            break
        shoulder=s
    shoulder=w+(shoulder-w)*shoulder_ratio
    if shoulder<1.25*w:raise ValueError('no useful shoulder width')
    # Extent of same pad/via on the outgoing line; leave a real taper
    # outside the pad but do not extend past the existing straight segment.
    cross=target.intersection(LineString([pt(0),pt(d)]))
    extent=max((Point(*center).distance(Point(*xy)) for g in ([cross] if cross.geom_type=='LineString' else getattr(cross,'geoms',[])) if g.geom_type=='LineString' for xy in g.coords),default=0.)
    length=min(d*.85,extent+max(min_reach,width*reach_widths))
    if max_length_mm is not None:
        if type(max_length_mm) not in (int,float) or not 0<max_length_mm<d/2 or not math.isfinite(max_length_mm):raise ValueError("invalid paired-end cap")
        length=min(length,max_length_mm)
    if length<=extent+.04 or length<=width*.7:raise ValueError('insufficient available straight neck')
    # True additive copper polygon with wide shoulder, not a marker or
    # replacement trace; native/CAM proof is still required.
    g=Polygon([pt(0,shoulder),pt(length,w),pt(length,-w),pt(0,-shoulder)])
    if not g.is_valid or g.area<=0:raise ValueError('invalid taper polygon')
    return g

def offset_endpoint_witness(contact,target,center,root=None):
    # Only the actual LINE endpoint already inside supported pad geometry.
    # No inferred support for pad-edge/T junctions, eccentric drill or slots.
    if (not target.get('supported') or contact.get('contact')!='endpoint' or contact.get('kind') not in ('SMD','PTH','via')
        or contact.get('net')!=target.get('net') or contact.get('layer') not in target.get('layers',set())):
        raise ValueError('unsupported off-center pad contact')
    point=Point(*center)
    local=point.buffer(.002)
    if not target['target_geometry'].covers(local):
        raise ValueError('off-center endpoint not inside exact target copper')
    if root is not None:
        if root.geom_type!='Polygon' or root.is_empty or not root.is_valid or not root.covers(local) or not root.covers(Point(*target['center'])):
            raise ValueError('off-center physical contact and pad center not on same CAM copper')
    return math.dist(center,target['center'])

def _rings(g):return [g] if g.geom_type=='Polygon' else list(g.geoms) if g.geom_type=='MultiPolygon' else []
def _clearance(geom,foreign,minimum):return foreign.is_empty or foreign.distance(geom)>=minimum
def _target_objects(board,root):
    from pcb_visual import collect_visual
    from teardrop_contacts import padgeom,transform
    data=read(board);live=list(records(board,'PCB'))
    refs={b['value']:b['parentId'] for t,i,b in live if t=='ATTR' and b.get('key')=='Designator'}
    parts=data['parts'];visual,lib=collect_visual(board,parts)
    if visual['omitted'] or visual['missing_footprints']:raise ValueError('unresolved physical pad geometry')
    from finish_native_compat import pad_kind,mechanical
    mechanics=mechanical(board,parts)
    by=defaultdict(list);objects=[]
    for ref,c in parts.items():
        if ref in mechanics:continue
        fp=visual['footprint_bindings'].get(ref,c['footprint'])
        if fp not in lib or ref not in refs:raise ValueError('missing pad geometry identity '+ref)
        for ident,p in lib[fp].items():
            num=str(p['num']);net=c['pins'].get(num,'')
            # Distinguish real PTH from mechanical unplated holes. Still
            # retain every pad as an obstacle even if it has no known net.
            kind,ls=pad_kind(p,c['layerId'],{1,2})
            supported=not p.get('specialPad') and abs(p.get('padOffsetX',0) or 0)<=.02 and abs(p.get('padOffsetY',0) or 0)<=.02
            if kind=='PTH':
                supported=bool(supported and p.get('plated') in (True,1) and p['hole'].get('holeType')=='ROUND')
            try:
                pg,ctr=padgeom(p);pg=transform(pg,c);ctr=transform(ctr,c)
                # Shrink slightly for small source offset and polygon tessellation;
                # actual net-root CAM checks independently cover full geometry.
                g=pg.buffer(-.002);supported=supported and not g.is_empty
                obj=dict(kind=kind,name=ref+'.'+num,id=refs[ref]+ident,net=net,layers=ls,geometry=pg,target_geometry=g,center=tuple(ctr.coords[0]),supported=supported,reason='unsupported plating, slot, special-pad or offset geometry' if not supported else '')
            except Exception:
                raise ValueError('unsupported physical pad geometry '+ref+'.'+num)
            objects.append(obj);by[(kind,obj['name'])].append(obj)
    for t,i,v in live:
        if t!='VIA':continue
        supported=v.get('viaType','NORMAL')=='NORMAL' and not v.get('unusedInnerLayers') and not v.get('startLayer') and not v.get('endLayer') and not v.get('locked')
        c=(v['centerX']*MM,v['centerY']*MM);pg=Point(*c).buffer(v['viaDiameter']*MM/2,quad_segs=48)
        obj=dict(kind='via',name=i,id=i,net=v.get('netName'),layers={1,2},geometry=pg,target_geometry=pg.buffer(-.002),center=c,supported=bool(supported),reason='unsupported via span or locked via' if not supported else '')
        objects.append(obj);by[('via',i)].append(obj)
    return by,objects

def _plan_profile(index,cam,policy,inventory,proof,variant=0,*,pair_caps=None):
    idx,files,board=capture_binding(index,cam,proof)
    model,outline=region_model(board)
    if set(model['copper_layers'])!={1,2}:raise ValueError('teardrop execution supports two copper layers; unresolved multilayer scope')
    pre,copper,ground,orphan=cam_capture(idx,cam,policy,outline,
        projection_binding={"design_files":proof["design_files"],"gerber_sha256":proof["gerber_sha256"]})
    if pre['shorts'] or pre['splits'] or any(v>.005 for v in pre['orphan_area_mm2'].values()):raise ValueError('baseline copper graph not clean')
    clear=policy.get('clearance_mil',6)*MM
    if not .1<=clear<=1.5:raise ValueError('unsupported clearance rule')
    from layout_skill import SCRIPTS
    sys.path.insert(0,str(SCRIPTS))
    try:
        from board_preflight import track
        by,objects=_target_objects(board,SCRIPTS)
        tracks={i:(t,b,track(b,t)) for t,i,b in records(board,'PCB') if t in ('LINE','ARC')}
    finally:sys.path.remove(str(SCRIPTS))
    # Unknown regions/paths are a real blocker, not a blanket permission to
    # pour under an inductor. Treat conductive prohibitions conservatively.
    exclusion=defaultdict(list)
    for r in model['objects']:
        if r['category']=='keepout' and set(r['prohibit_types'])&{'TRACK','FILL','COPPER','PLANE'}:
            if r.get('ignored_paths'):raise ValueError('complex keepout lacks exact teardrop adapter')
            for q in r['groups']:
                for path in q['paths']:
                    for l in (1,2) if r['layer']==12 else (r['layer'],):
                        exclusion[l].append(geom_commands(path))
    for e in policy.get('copper_plan',{}).get('excluded_regions_mm',[]):
        if e.get('layer') in (1,2) and e.get('bounds_mm'):exclusion[e['layer']].append(box(*e['bounds_mm']))
    # Real non-plated drills, no generic slot approximation. Any unknown
    # NPTH drill syntax or source mismatch halts generation.
    with zipfile.ZipFile(cam) as z:
        for member in z.namelist():
            if 'NPTH' in member.upper() and member.lower().endswith('.drl'):
                data=z.read(member)
                if not data.startswith(b';TYPE=NON_PLATED'):raise ValueError('unknown NPTH plating')
                slots=[];holes=drill_points(data.replace(b';TYPE=NON_PLATED',b';TYPE=PLATED',1),slots)
                for l in (1,2):
                    exclusion[l].extend(Point(x,y).buffer(d/2+.3) for x,y,d in holes)
                    exclusion[l].extend(LineString([a,b]).buffer(d/2+.3) for a,b,d in slots)
    out=[];ledger=[]
    root_polys={l:_rings(g) for l,g in copper.items()}
    prior={('TEARDROP',i):o for t,i,o in records(board,'PCB') if t=='TEARDROP'}
    # Sort by stable native candidate identity. Every contact gets a result,
    # not just selected contacts; unsupported cases never count as accepted.
    def off_center(c):
        if c.get('kind')=='width':return False
        ts=by.get((c.get('kind'),c.get('target')),[])
        try:return len(ts)==1 and math.dist(tuple(c['end_mm']),ts[0]['center'])>.003
        except (ValueError,KeyError,TypeError):return False
    # Existing eligible center contacts retain their previous relative order.
    # New off-center candidates may add evidence but must not crowd out an
    # already valid center taper upon introducing the optional geometry.
    for candidate in sorted(inventory['candidates'],key=off_center):
        c=dict(candidate);entry=dict(c,decision='unresolved',reason='')
        ledger.append(entry)
        try:
            t,b,tg=tracks[c['track']];l=c['layer'];net=c['net'];kind=c['kind'];center=tuple(c['end_mm'])
            if t!='LINE' or b.get('locked') or b.get('netName')!=net or b.get('layerId')!=l:raise ValueError('unsupported/locked straight trace')
            a,z=endpoint(b,'start'),endpoint(b,'end')
            if math.dist(a,center)>.002:a,z=z,a
            if math.dist(a,center)>.002:raise ValueError('non-endpoint contact')
            center=a;w=b['width']*MM
            if kind=='width':
                ot,ob,og=tracks[c['target']]
                if ot!='LINE' or ob.get('locked') or ob.get('netName')!=net or ob.get('layerId')!=l or ob['width']*MM<=w:raise ValueError('unsupported width transition')
                if min(math.dist(center,endpoint(ob,k)) for k in ('start','end'))>.002:raise ValueError('non-endpoint width transition')
                target=dict(id=c['target'],target_geometry=og.buffer(-.002))
            else:
                ts=by.get((kind,c['target']),[])
                if len(ts)!=1:raise ValueError('ambiguous target identity')
                target=ts[0]
                if not target['supported']:raise ValueError(target['reason'])
                if l not in target['layers'] or net!=target['net']:raise ValueError('net/layer contact mismatch')
                if math.dist(center,target['center'])>.003:
                    off=offset_endpoint_witness(c,target,center)
                    c['offset_endpoint_mm']=off;entry['offset_endpoint_mm']=off
            cap=(pair_caps or {}).get(c['track'])
            if cap is not None:
                if kind!='PTH' or not target.get('supported') or math.dist(center,target['center'])>1e-8:
                    raise ValueError('paired-end recovery requires exact PTH center')
                others=[q for q in inventory['candidates'] if q.get('track')==c['track'] and q.get('target')!=c['target']]
                if len(others)!=1 or math.dist(z,tuple(others[0]['end_mm']))>1e-8:raise ValueError('other planned contact is not actual opposite endpoint')
            g=make_taper(center,z,target['target_geometry'],w,kind,variant,max_length_mm=cap)
            if not outline.buffer(-.3).covers(g):raise ValueError('board edge clearance')
            if any(g.intersects(x) for x in exclusion[l]):raise ValueError('keepout / NPTH intersection')
            root=[p for p in root_polys[l] if p.covers(Point(*center))]
            if len(root)!=1:raise ValueError('ambiguous actual copper contact')
            if c.get('offset_endpoint_mm') is not None:
                offset_endpoint_witness(c,target,center,root[0])
            # Compare **whole shape** to actual foreign/unconnected copper.
            # Also protect native other pads/tracks; no board-geometry widening
            # by merely attaching to a distant same-net region.
            foreign=copper[l].difference(root[0])
            if not _clearance(g,foreign,clear):raise ValueError('actual copper clearance')
            gain=g.difference(copper[l]);area=gain.area
            if area<.001:
                entry.update(decision='no_useful_copper',reason='already covered / no positive manufacturing copper gain',expected_add_mm2=area)
                continue
            if area>min(1.5,10*w*w):raise ValueError('oversized added copper')
            if any(o['id']!=target['id'] and l in o['layers'] and o['geometry'].intersects(gain) for o in objects):raise ValueError('other native pad or via intersects added copper')
            if any(i not in (c['track'],target['id']) and tb.get('layerId')==l and shape.intersects(gain) for i,(_,tb,shape) in tracks.items()):raise ValueError('other trace intersects added copper')
            # Prevent overlapping additions even when they belong to same net.
            if any(it['layer']==l and it['gain'].intersects(gain) for it in out):raise ValueError('another contact already covers candidate gain')
            # Stable identity bound to both actual target and exact endpoint.
            ident=hashlib.sha256(json.dumps(['easyeco-finish-neck-v1',c['track'],target['id'],l,*map(lambda v:round(v,6),center)],separators=(',',':')).encode()).hexdigest()[:20]
            if ('TEARDROP',ident) in prior:raise ValueError('existing native teardrop requires separate disposition')
            path=[round(g.exterior.coords[0][0]/MM,6),round(g.exterior.coords[0][1]/MM,6),'L']+[round(v/MM,6) for xy in list(g.exterior.coords)[1:] for v in xy]
            body=dict(partitionId='',groupId=0,netName=net,layerId=l,path=path,refs=[c['track'],target['id']],locked=False)
            out.append(dict(id=ident,body=body,geometry=g,gain=gain,layer=l,net=net,expected_add_mm2=area,kind=kind,candidate_contact=c))
            entry.update(decision='planned_not_verified',reason='eligible additive shape; requires native output + fresh CAM',id=ident,expected_add_mm2=area)
        except (ValueError,KeyError,TypeError,IndexError) as exc:entry['reason']=str(exc)
    if binding(idx)!=files or sha(cam)!=proof['gerber_sha256']:raise ValueError('source/cam changed during contact planning')
    return out,dict(contact_ledger=ledger,counts=dict(Counter(x['decision'] for x in ledger)),candidates_by_class=inventory['counts'],planned_by_class=dict(Counter(x['kind'] for x in out)),omitted=inventory['omitted'],before_cam=pre,scope='provisional contact-ledger; unsupported remains unresolved; no release decision')

def _contact_key(c):
    return (c['kind'],c['target'],c['track'],c['layer'],c['net'],c['contact'],tuple(c['end_mm']))

def compatible_shape(q,reserved,clearance):
    """Within a board with a clean bound graph, retain every prior gain.
    Positive additions cannot overwrite a prior contact, even on the same net;
    foreign new shapes must additionally preserve full design clearance.
    """
    if not math.isfinite(clearance) or clearance<=0:raise ValueError('invalid clearance')
    if (not math.isfinite(q['expected_add_mm2']) or q['expected_add_mm2']<.003 or not q['net']
        or q['layer'] not in (1,2) or q['gain'].is_empty or not q['gain'].is_valid
        or q['geometry'].is_empty or not q['geometry'].is_valid):
        return False
    for old in reserved:
        if old['id']==q['id']:return False
        if old['layer']!=q['layer']:continue
        if q['gain'].intersects(old['gain']):return False
        if old['net']!=q['net'] and q['geometry'].distance(old['geometry'])<clearance:return False
    return True

def plan(index,cam,policy,inventory,proof):
    """Never replace a previously admissible neck. Reserve the normal shape
    first; only unresolved individual contacts may try alternate profiles.
    All profiles traverse the same source/CAM/board/clearance vetoes. This
    function does NOT classify a planned shape as manufactured or verified.
    """
    selected,first=_plan_profile(index,cam,policy,inventory,proof,0)
    rows=first['contact_ledger'];original={_contact_key(c):c for c in rows}
    if len(original)!=len(rows):raise ValueError('ambiguous contact inventory')
    clearance=policy.get('clearance_mil',6)*MM;extra=[]
    for i in range(1,len(_PROFILES)):
        candidates,alt=_plan_profile(index,cam,policy,inventory,proof,i)
        altrows={_contact_key(q):q for q in alt['contact_ledger']}
        if set(altrows)!=set(original):raise ValueError('contact inventory changed between shape trials')
        for q in candidates:
            key=_contact_key(q['candidate_contact']);dst=original[key];src=altrows[key]
            if (dst['decision']!='unresolved' or src.get('id')!=q['id'] or src['decision']!='planned_not_verified'
                or not compatible_shape(q,selected,clearance)):continue
            initial=dst['reason'];dst.update(src,initial_failure=initial,profile=i,profile_factors=list(_PROFILES[i]))
            selected.append(q);extra.append(q['id'])
    from finish_paired_endpoint import recover
    pair_audit=recover(index,cam,policy,inventory,proof,selected,first,_plan_profile,compatible_shape,_contact_key)
    if pair_audit:first['opposing_end_joint_plans']=pair_audit
    first.update(counts=dict(Counter(x['decision'] for x in rows)),planned_by_class=dict(Counter(x['kind'] for x in selected)),
                 adaptive_ids=extra,profile_count=len(_PROFILES))
    return selected,first

def object_sha(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def rebuild_teardrop_copper(index,dest,stage):
    """Native rebuild in a private work copy; transplant only same-ID POURED
    cache data into an unchanged design copy. Never adopt native housekeeping
    changes or new definitions. Actual final native/CAM proof is separate.
    """
    from output_paths import copy_project
    from skill_copper_stage import invoke
    from edit import Document
    import uuid
    idx,old,board,_=inspect_project(index)
    rows={(t,i):o for t,i,o in records(board,'PCB')}
    defs={i:o for (t,i),o in rows.items() if t=='POUR'}
    if not defs:return idx,[]
    cache={i:o for (t,i),o in rows.items() if t=='POURED'}
    parents={json.loads(i)[1] for i in cache if json.loads(i)[0]=='POURED'}
    if parents!=set(defs):raise ValueError('invalid current pour definition/cache relationship')
    work=stage/('teardrop-native-repour-'+uuid.uuid4().hex)
    copy_project(idx.parent,work)
    wi=work/idx.name
    if binding(wi)!=old:raise ValueError('copy changed before native repour')
    op=invoke(wi,'rebuild')
    if op.get('saved') is not True or op.get('rebuilt',0)<=0:raise ValueError('native repour not saved')
    _,wb,wboard,_=inspect_project(wi)
    key=board.relative_to(idx.parent).as_posix()
    if set(old)!=set(wb) or any(old[k]!=wb[k] for k in old if k not in (key,idx.name)):
        raise ValueError('native repour modified protected document')
    result={(t,i):o for t,i,o in records(wboard,'PCB')}
    keep=lambda table:{k:v for k,v in table.items() if k[0] not in ('POURED','PRIMITIVE','META','CANVAS','ACTIVE_LAYER','SILK_OPTS')}
    if keep(result)!=keep(rows):raise ValueError('native rebuild changed protected non-cache objects')
    newer={i:o for (t,i),o in result.items() if t=='POURED'}
    if set(cache)!=set(newer) or any(not newer[k].get('pourFill') for k in newer):raise ValueError('native rebuilt cache missing/extra/empty')
    changes=[dict(id=k,before_sha256=object_sha(v),after_sha256=object_sha(newer[k])) for k,v in cache.items() if v!=newer[k]]
    if not changes:return idx,[]
    copy_project(idx.parent,dest)
    dst=dest/idx.name;_,df,db,_=inspect_project(dst)
    if df!=old:raise ValueError('repour extraction input mismatch')
    doc=Document(db,'PCB');seen=set()
    for n,t,i,o in doc.rows:
        if t!='POURED' or i not in cache or cache[i]==newer[i]:continue
        if o!=cache[i] or i in seen:raise ValueError('ambiguous active cache atom')
        seen.add(i)
        head,body=doc.lines[n].split(b'||',1);suffix=body[len(body.rstrip(b'| \r\n\t')):]
        doc.changes[n]=head+b'||'+json.dumps(newer[i],ensure_ascii=False,separators=(',',':')).encode()+suffix
    if seen!={x['id'] for x in changes}:raise ValueError('cache replacement coverage mismatch')
    doc.save()
    check={(t,i):o for t,i,o in records(db,'PCB')}
    expected=dict(rows) # exact record body equality, including original metadata
    expected.update({('POURED',k):v for k,v in newer.items()})
    if check!=expected or binding(index)!=old:raise ValueError('cache-only extraction differs from native proof')
    return dst,changes

def repour_locality_radius(board,policy):
    """A bounded locality envelope, not a spacing signoff. Saved rule
    quantities are native internal mil values (even if the UI display unit
    is mm). Allow max active clearance + half thermal-spoke width + .025 mm
    native geometry tolerance; independent DRC/physical graph still apply.
    Unknown or excessive bounds are not widened to obtain a pass.
    """
    safe=[policy.get('clearance_mil',6)];gap=[];spoke=[]
    for t,i,o in records(board,'PCB'):
        if t!='RULE' or o.get('ruleState')!='DEFAULT':continue
        kind=json.loads(i)[1];ctx=o['ruleContext']
        if kind=='SAFE':
            for layer in ctx.get('safeSpacing',[]):
                if layer.get('isOpen') is True:safe.extend(v for row in layer['content'] for v in row)
        elif kind=='COPPER':
            for k in ('sglPad','mulPad'):
                for layer in ctx.get(k,{}).get('content',[]):
                    if layer.get('connType')=='DIVERGENCE':gap.append(layer['spoSpac']);spoke.append(layer['spoWidth'])
    if not gap or not spoke or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in safe+gap+spoke):
        raise ValueError('unknown native thermal/clearance support for locality proof')
    radius=(max(safe+gap)+max(spoke)/2)*MM+.025
    if not 0<radius<=.75:raise ValueError('native repour locality envelope unsupported')
    return dict(radius_mm=radius,max_clearance_native_mil=max(safe),max_thermal_gap_native_mil=max(gap),max_thermal_spoke_width_native_mil=max(spoke),basis='max active clearance or thermal gap plus half spoke width and 0.025mm geometry tolerance; not spacing acceptance')

def verify_delta(source,target,before_cam,after_cam,items,policy,before_proof,after_proof,*,silk_index=None,repour=(),derived_pair=None,stable_finish_scope=None):
    _,a_files,a=capture_binding(source,before_cam,before_proof)
    _,b_files,b=capture_binding(target,after_cam,after_proof)
    _,outline=region_model(a)
    # Independently re-read both exact captures. In particular the new
    # rectangular PTH attribution is revision-bound, not a carried forward
    # result from the earlier copper stage.
    p,c0,_,_=cam_capture(source,before_cam,policy,outline,
        projection_binding={"design_files":before_proof["design_files"],"gerber_sha256":before_proof["gerber_sha256"]})
    q,c1,_,_=cam_capture(target,after_cam,policy,outline,
        projection_binding={"design_files":after_proof["design_files"],"gerber_sha256":after_proof["gerber_sha256"]})
    if p['shorts'] or p['splits'] or q['shorts'] or q['splits'] or any(v>.005 for v in q['orphan_area_mm2'].values()):
        raise ValueError('baseline or result copper graph not clean')
    for k in ('probe_pins','components','plated_holes','plated_slots','via_count'):
        if p[k]!=q[k]:raise ValueError('actual pin / drilled object count changed '+k)
    aobj={(t,i):o for t,i,o in records(a,'PCB')};bobj={(t,i):o for t,i,o in records(b,'PCB')}
    if silk_index:
        _,_,silk_board,_=inspect_project(silk_index)
        silkobj={(t,i):o for t,i,o in records(silk_board,'PCB')}
        if set(aobj)!=set(silkobj):raise ValueError('silk scope changed object set')
        for k,v in aobj.items():
            w=silkobj[k]
            if v==w:continue
            if k[0]!='ATTR' or v.get('key')!='Designator' or not v.get('valueVisible') or v.get('locked') or {i:x for i,x in v.items() if i not in ('x','y','angle')}!={i:x for i,x in w.items() if i not in ('x','y','angle')}:
                raise ValueError('silk scope changed non-designator objects')
        aobj=silkobj
    expected={('TEARDROP',x['id']):x['body'] for x in items}
    cache_changes={k[1]:v for k,v in bobj.items() if k[0]=='POURED' and k in aobj and aobj[k]!=v}
    actual_repour=[dict(id=k,before_sha256=object_sha(aobj['POURED',k]),after_sha256=object_sha(v)) for k,v in cache_changes.items()]
    if sorted(actual_repour,key=lambda r:r['id'])!=sorted(repour,key=lambda r:r['id']):raise ValueError('unproved native same-ID copper cache change')
    if {k:v for k,v in bobj.items() if k not in aobj}!=expected or any(bobj.get(k)!=v for k,v in aobj.items() if not (k[0]=='POURED' and k[1] in cache_changes)):
        raise ValueError('non-teardrop native object changed')
    out=[];layers={}
    common_progress_seen=set()
    locality=repour_locality_radius(a,policy) if repour else None
    protected=defaultdict(list)
    if repour:
        from layout_skill import SCRIPTS
        sys.path.insert(0,str(SCRIPTS))
        try:
            from board_preflight import track
            _,objects=_target_objects(a,SCRIPTS)
            for o in objects:
                for layer in o['layers']:protected[layer].append(o['geometry'])
            for (t,i),body in aobj.items():
                if t in ('LINE','ARC','VIA'):
                    if t=='VIA':
                        for layer in (1,2):protected[layer].append(Point(body['centerX']*MM,body['centerY']*MM).buffer(body['viaDiameter']*MM/2))
                    else:protected[body['layerId']].append(track(body,t))
        finally:sys.path.remove(str(SCRIPTS))
    for l in (1,2):
        shapes=[it['geometry'] for it in items if it['layer']==l]
        planned=union_all(shapes);gained=c1[l].difference(c0[l]);lost=c0[l].difference(c1[l])
        # Existing copper is never silently removed. A proved native
        # repour may alter local thermal/clearance copper only inside a small
        # neighborhood of the exact newly added taper shapes.
        local=planned.buffer(locality['radius_mm']) if repour and shapes else planned.buffer(.003)
        outside=gained.difference(local).area if shapes else gained.area
        lost_outside=lost.difference(local).area if repour and shapes else lost.area
        protected_loss=lost.intersection(union_all(protected[l])).area if repour else 0.
        layers[str(l)]=dict(added_mm2=gained.area,removed_mm2=lost.area,unexpected_mm2=outside,removed_outside_local_mm2=lost_outside,removed_trace_pad_via_mm2=protected_loss)
        if (derived_pair is not None and repour and shapes) or lost_outside>.0005 or outside>.0005 or protected_loss>.0005:
            if not (repour and shapes and protected_loss==0.):
                raise ValueError('unexpected copper change outside taper clearance or existing pad/trace/via')
            from finish_repour_proof import prove
            model,frame=region_model(a)
            # Keep original parser/delta for diagnosis. Only a separately
            # conservative upper bound below the ORIGINAL area gate may restate
            # this one layer's exception; every existing per-taper test still runs.
            layers[str(l)]['interval_recheck']=prove(l,local,[it for it in items if it['layer']==l],aobj,policy,model,frame,source,target,before_cam,after_cam,before_proof,after_proof,objects,p,q,derived_pair=derived_pair,
                                                      **({'stable_finish_scope':stable_finish_scope,'all_items':items,'common_progress_seen':common_progress_seen} if stable_finish_scope is not None else {}))
        for it in items:
            if it['layer']!=l:continue
            g=it['geometry'];missing=g.difference(c1[l]).area/g.area
            gain=gained.intersection(g.buffer(.002)).area
            if missing>.01 or gain<.001 or abs(gain-it['expected_add_mm2'])>.003:
                raise ValueError('native/cam teardrop mismatch '+it['id'])
            out.append(dict(id=it['id'],body=it['body'],actual_added_mm2=gain,candidate_contact=it['candidate_contact'],uncovered_fraction=missing))
        from local_stage_progress import checkpoint,active
        if active():
            capture_binding(target,after_cam,after_proof)
            receipt_path=Path(after_cam).parent/'capture-receipt.json'
            checkpoint('finish-layer-'+str(l),(after_cam,after_proof['gerber_sha256']),(receipt_path,sha(receipt_path)))
    if len(out)!=len(items):raise ValueError('manufacturing contact coverage mismatch')
    # Do not label data obtained from a previously bound snapshot with a
    # different final archive SHA if either archive or project has changed.
    capture_binding(source,before_cam,before_proof)
    capture_binding(target,after_cam,after_proof)
    return dict(teardrop_created=out,teardrop_repour=actual_repour,repour_locality=locality,layer_deltas=layers,before_cam=p,after_cam=q,before_binding=a_files,after_binding=b_files,before_gerber_sha256=before_proof["gerber_sha256"],after_gerber_sha256=after_proof["gerber_sha256"],scope='bounded actual copper addition only; independent contact / assembly / analog proof still required')
