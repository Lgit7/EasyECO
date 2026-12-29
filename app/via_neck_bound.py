"""Two-layer, saved-project/CAM-bound trial only. No native calls/file edits.
Returns revised EPcb bytes and screening diagnostics, NOT manufactured copper.
The calling workflow must re-pour a copy, re-open natively, independently
recapture Gerber/drills, verify geometry/netlist/clearance and remeasure.
"""
from pathlib import Path
import hashlib,sys,math,zipfile
from shapely import union_all
from shapely.geometry import Point,LineString,Polygon,box
from via_neck_trial import candidate,only_enlarge,sha
def _disk(x,y,r):
    return Point(x,y).buffer(r/math.cos(math.pi/384),quad_segs=96)
def _one(xs):
    if len(xs)!=1:raise ValueError('missing or ambiguous actual evidence')
    return xs[0]

def positive(x, label):
    if type(x) not in (int,float) or not math.isfinite(x) or x<=0:raise ValueError('positive finite '+label+' required')
    return x
def layers(x):
    if not isinstance(x,(list,tuple)) or len(x)!=2 or any(type(v) is not int for v in x) or set(x)!={1,2}:raise ValueError('exactly two unique physical copper layers required')
    return tuple(x)
def usable_bounds(area):
    if not isinstance(area,dict) or set(area)!={'layer','bounds_mm'} or type(area['layer']) is not int or area['layer']not in (1,2):raise ValueError('unsupported policy exclusion layer or shape')
    bb=area['bounds_mm']
    if not isinstance(bb,(list,tuple)) or len(bb)!=4 or any(type(v)not in(int,float)or not math.isfinite(v)for v in bb) or bb[0]>=bb[2] or bb[1]>=bb[3]:raise ValueError('unordered or degenerate explicit exclusion bounds')
    return box(*bb)
def policy_values(policy,proof_margin_mm,clearance_margin_mm,allowed_od_mil):
    if not isinstance(policy,dict) or policy.get('ground_nets')!=['GND']:raise ValueError('explicit single GND required')
    cplan=policy['copper_plan']
    if not isinstance(cplan,dict) or cplan.get('net')!='GND':raise ValueError('explicit GND plane required')
    layers(cplan['layers'])
    if not isinstance(cplan['excluded_regions_mm'],list):raise ValueError('explicit exclusions required')
    for a in cplan['excluded_regions_mm']:usable_bounds(a)
    if not isinstance(allowed_od_mil,(list,tuple)) or not 1<=len(allowed_od_mil)<=32:raise ValueError('explicit candidate sizes required')
    for v in allowed_od_mil:positive(v,'fabrication size')
    if list(allowed_od_mil)!=sorted(set(allowed_od_mil)):raise ValueError('unique increasing candidate sizes required')
    return (positive(policy['widths']['GND'],'width')*.0254,positive(policy['clearance_mil'],'copper spacing')*.0254,
            positive(cplan['edge_clearance_mm'],'edge spacing'),positive(proof_margin_mm,'witness margin'),positive(clearance_margin_mm,'additional spacing'))
def unique_names(names):
    folded=[n.replace(chr(92),'/').casefold()for n in names]
    if len(set(folded))!=len(folded) or any('/' in n or n in ('.','..')or not n for n in folded):raise ValueError('unexpected archive nesting or duplicate classified member')

def bound_trial(index,cam,capture,policy,pairs,*,allowed_od_mil,proof_margin_mm,clearance_margin_mm):
    from native import records
    from skill_finish_exec import capture_binding,_target_objects
    from skill_copper_stage import region_model,cam_capture,drill_points,geom_commands,cam_parser
    from layout_skill import SCRIPTS
    from via_neck_flash import flashes
    from ground_corridor import corridor
    if policy.get('ground_nets')!=['GND'] or not pairs:raise ValueError('explicit GND anchors required')
    if not isinstance(pairs,(list,tuple)) or any(not isinstance(p,(list,tuple)) or len(p)!=2 or any(not isinstance(q,str) or not q for q in p) for p in pairs):raise ValueError('explicit pair names required')
    width,clear,edge,_,_=policy_values(policy,proof_margin_mm,clearance_margin_mm,allowed_od_mil)
    pairs=tuple(tuple(p)for p in pairs)
    if len(set(pairs))!=len(pairs) or any(len(p)!=2 or p[0]==p[1] for p in pairs):raise ValueError('ambiguous pairs')
    idx,files,board=capture_binding(index,cam,capture)
    raw=board.read_bytes();physical_sha=sha(raw)
    if physical_sha!=capture['pcb_sha256']:raise ValueError('source drift')
    model,outline=region_model(board);cplan=policy['copper_plan']
    layers(model['copper_layers'])
    # Reject duplicate archive members before *any* independent reader can silently select one.
    with zipfile.ZipFile(cam) as za:unique_names(za.namelist())
    g,copper,ground,_=cam_capture(idx,cam,policy,outline)
    if g['shorts'] or g['splits'] or g['ground_root_count']!=1 or any(a>1e-8 for a in g['orphan_area_mm2'].values()):raise ValueError('prior electrical CAM not clean')
    foreign={l:copper[l].difference(ground[l])for l in (1,2)};excluded={1:[],2:[]}
    for obj in model['objects']:
        if obj['category']!='keepout':continue
        if obj.get('ignored_paths') or not obj.get('groups') or type(obj['layer']) is not int or obj['layer']not in(1,2,12):raise ValueError('unresolved keepout')
        for group in obj['groups']:
            if not group.get('paths'):raise ValueError('empty keepout path')
            for path in group['paths']:
                geom=geom_commands(path)
                for l in ((1,2)if obj['layer']==12 else (obj['layer'],)):excluded[l].append(geom)
    for area in cplan['excluded_regions_mm']:
        excluded[area['layer']].append(usable_bounds(area))
    with zipfile.ZipFile(cam) as z:
        names=z.namelist();pth=_one([n for n in names if n.lower()=='drill_pth_through.drl'])
        drills=[n for n in names if n.lower().endswith(('.drl','.xln'))]
        unknown=[n for n in drills if n!=pth and n.lower() not in ('drill_npth_through.drl','drill_pth_through_via.drl')]
        if unknown:raise ValueError('unmodelled drill file')
        slots=[];holes=drill_points(z.read(pth),slots)
        if slots:raise ValueError('unsupported plated slots')
        for n in drills:
            if n==pth:continue
            if n.lower()=='drill_pth_through_via.drl':
                rawvia=z.read(n)
                if not rawvia.startswith(b';TYPE=PLATED') or b';Layer: PTH_Through_Via\n' not in rawvia.replace(b'\r\n',b'\n'):raise ValueError('unconfirmed supplementary plated via layer')
                added=[];subset=drill_points(rawvia,added)
                if added or len(set(subset))!=len(subset) or not set(subset).issubset(set(holes)):raise ValueError('supplementary drill contains unmodelled physical holes')
                continue
            rawholes=z.read(n)
            if not rawholes.startswith(b';TYPE=NON_PLATED'):raise ValueError('unconfirmed NPTH')
            slots=[];other=drill_points(rawholes.replace(b';TYPE=NON_PLATED',b';TYPE=PLATED',1),slots)
            for l in (1,2):
                excluded[l].extend(_disk(x,y,d/2+edge)for x,y,d in other)
                for a,b,d in slots:excluded[l].append(LineString([a,b]).buffer((d/2+edge)/math.cos(math.pi/384),quad_segs=96))
        blobs={l:z.read(_one([p for p in names if p.lower().endswith(e)]))for l,e in ((1,'.gtl'),(2,'.gbl'))}
        fl={l:flashes(blob,l) for l,blob in blobs.items()}
        parser,_=cam_parser()
        objects={l:[g for dark,g in parser.parse(blob)if dark] for l,blob in blobs.items()}
    sys.path.insert(0,str(SCRIPTS))
    try:_,all_targets=_target_objects(board,SCRIPTS)
    finally:sys.path.remove(str(SCRIPTS))
    targets=[t for t in all_targets if t.get('net')=='GND']
    if any(not t.get('supported')for t in targets):raise ValueError('unsupported grounded anchor')
    rows={i:b for kind,i,b in records(board,'PCB')if kind=='VIA'}
    changes={};newtargets=[];simulated=dict(ground)
    baseline=corridor(ground,targets,holes,pairs,width+proof_margin_mm)
    good=lambda counts:{(x['source'],x['target']) for x in counts['pairs']if x['status']=='planar_width_witness'}
    pre=good(baseline)
    stamp=dict(source_pcb_sha256=physical_sha,source_cam_sha256=capture['gerber_sha256'],prior_witness_count=len(pre),required_width_mm=width,trial_width_mm=width+proof_margin_mm,release_ready=False)
    if len(pre)==len(pairs):return None,dict(stamp,status='existing_witnesses_sufficient')
    for t in targets:
        if t['kind']!='via':newtargets.append(t);continue
        uid=t['id'];row=rows[uid];cx,cy=t['center']
        h=_one([h for h in holes if math.hypot(h[0]-cx,h[1]-cy)<.00003])
        for l in (1,2):
            f=_one([v for v in fl[l]if v[0]=='Via' and math.dist(v[2],(cx,cy))<.00003])
            # Verify the actual dark flash in the SAME tessellation as the
            # full polarity-composed net map. Never widen a mapped net to
            # make another parser's polygon appear to fit.
            exact=_one([g for g in objects[l] if len(g.bounds)==4 and max(abs(u-v)for u,v in zip(g.bounds,f[3].bounds))<.0000001 and g.hausdorff_distance(f[3])<.00015])
            if f[3].hausdorff_distance(t['geometry'])>.0001 or exact.difference(ground[l]).area>1e-10:raise ValueError('source/CAM via flash or net differs')
        blockers={l:union_all(excluded[l]+[_disk(x,y,d/2+clear)for x,y,d in holes if (x,y,d)!=h])for l in (1,2)}
        ds=candidate(row,h,foreign,blockers,outline,allowed_od_mil=allowed_od_mil,width_mm=width,proof_margin_mm=proof_margin_mm,clearance_mm=clear,clearance_margin_mm=clearance_margin_mm,edge_mm=edge,ground_net='GND')
        if ds is None:newtargets.append(t);continue
        # Predict with INSCRIBED copper to avoid artificially widening a neck.
        land=Point(cx,cy).buffer(ds*.0254/2,quad_segs=96)
        changes[uid]=(row,ds);newtargets.append(dict(t,geometry=land,target_geometry=land.buffer(-.002)))
        for l in (1,2):simulated[l]=simulated[l].union(land)
    pred=good(corridor(simulated,newtargets,holes,pairs,width+proof_margin_mm))
    if not changes or not (pred>pre):return None,dict(stamp,status='no_strict_predicted_improvement')
    _,rechecked,_=capture_binding(idx,cam,capture)
    if rechecked!=files:raise ValueError('source changed mid-trial')
    revised=only_enlarge(raw,physical_sha,changes,ground_net='GND')
    return revised,dict(stamp,status='new_candidate_requires_native_rebuild',predicted_witness_count=len(pred),changed_vias={k:[row['viaDiameter'],d]for k,(row,d)in changes.items()},candidate_pcb_sha256=sha(revised))
