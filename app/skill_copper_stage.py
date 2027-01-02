"""Native copper stage: create/rebuild only in an isolated candidate.
A successful API call is not a manufacturing or electrical pass.
"""
import base64,hashlib,json,math,os,stat,zipfile,time
from pathlib import Path
from collections import Counter
from native import records,read,decode
from joint_native_banks import JointBankHold
from native_drc import cli,uuid,CODE
from pcb_review import inspect_project
from transaction import binding
from output_paths import copy_project,plain,allowed_destination
from region_preview import collect_regions,path_commands
MM=.0254
JS=CODE.split("for (const id of pages)")[0]+"""
await open(board);
const ed=eda.pcb_PrimitivePour, doc=eda.pcb_Document;
const format=async()=> {
 const file=await eda.pcb_ManufactureData.getGerberFile('CopperEvidence');
 if(!file || !file.size) throw Error('Gerber missing');
 const arr=new Uint8Array(await file.arrayBuffer());
 let chars='';for(let i=0;i<arr.length;i+=8192) chars+=String.fromCharCode(...arr.slice(i,i+8192));
 return {name:file.name,size:file.size,base64:btoa(chars)};
};
const state=async()=> (await ed.getAll()).map(p=>({id:p.getState_PrimitiveId(),layer:p.getState_Layer(),net:p.getState_Net(),islands:p.getState_PreserveSilos()}));
const before=await state();
const created=[],keepoutCreated=[];
if(__CLI__.args.action!=='inspect'){
 for(const p of (__CLI__.args.keepouts||[])){
  const poly=eda.pcb_MathPolygon.createPolygon(p.path);
  if(!poly)throw Error('no native keepout polygon');
  const item=await eda.pcb_PrimitiveRegion.create(p.layer,poly,p.apiFlags,p.name,8,false);
  if(!item)throw Error('native keepout creation refused');
  keepoutCreated.push(item.getState_PrimitiveId());
 }
}
if(__CLI__.args.action==='create'||__CLI__.args.action==='augment'){
 if(__CLI__.args.action==='create'&&before.length)throw Error('Existing pour definitions: creation refused');
 for(const p of __CLI__.args.regions){
  const poly=eda.pcb_MathPolygon.createPolygon(p.path);
  if(!poly)throw Error('no native polygon');
  const item=await ed.create(p.net,p.layer,poly,'solid',false,p.name,p.priority,p.lineWidth,false);
  if(!item)throw Error('create failed');
  created.push(item.getState_PrimitiveId());
 }
}
if(__CLI__.args.action!=='inspect'){
 const rebuilt=await ed.rebuildAllCopperRegions();
 if(!Array.isArray(rebuilt)||!rebuilt.length)throw Error('no copper rebuilt');
 const saved=await doc.save();
 if(saved!==true)throw Error('save did not return true');
 return {before,after:await state(),created,keepoutCreated,rebuilt:rebuilt.length,saved};
}
return {before,after:before,manufacture:await format(),drc:await eda.pcb_Drc.checkDetailed({includeGroups:true}),rats:await doc.getRatlines(),netlist:await eda.pcb_Net.getNetlist('JLCEDA')};
"""
def sha(b):return hashlib.sha256(b).hexdigest()
def _invoke_copper(sid, a):
 # Only this package's fixed typed EDA program is executable. The payload remains
 # JSON data even if a name contains quotes, escapes or JavaScript-like text.
 payload=json.dumps(a,allow_nan=False)
 def overflow_source():
  data="const __easyeco_copper_args = JSON.parse("+json.dumps(payload,ensure_ascii=True)+");\n"
  return data+JS.replace("__CLI__.args","__easyeco_copper_args")
 return cli("invoke","--session",sid,"--timeout","120000","--args",payload,"--code",JS,
            overflow_source=overflow_source)


def invoke(index,action,regions=(),keepouts=()):
 idx,_,board,_=inspect_project(index)
 s=cli("open","--path",str(idx),"--mode","offline","--headless")
 sid=str(s["sessionId"])
 try:
  if Path(s["path"]).resolve()!=idx.resolve() or s.get("headless") is not True:
   raise ValueError("unexpected native session")
  a=dict(board=uuid(board,"PCB"),action=action,regions=regions,keepouts=keepouts)
  # use native typed API in the isolated offline opened copy, no GUI and no debug JS
  return _invoke_copper(sid,a)
 finally:cli("session","close","--session",sid)

def geom_commands(cmds,*,board_outline=False):
 from shapely.geometry import Polygon,box,Point,LineString
 if len(cmds)==1 and cmds[0][0]=="R":
  _,x,y,w,h,r=cmds[0]
  if r:
   if not board_outline:raise ValueError("rounded region needs its own exact contour proof")
   from rounded_outline import parse,polygon
   return polygon(parse(["R",x,y,w,h,0,r]),MM)
  return box(x*MM,(y-h)*MM,(x+w)*MM,y*MM)
 if len(cmds)==1 and cmds[0][0]=="CIRCLE":
  _,x,y,r=cmds[0];return Point(x*MM,y*MM).buffer(r*MM,quad_segs=48)
 points=[]
 for cmd in cmds:
  if cmd[0] in ("M","L"):points.append(tuple(v*MM for v in cmd[1:]))
  elif cmd[0]=="A":
   _,x,y,r,a,d,ex,ey=cmd
   n=max(8,math.ceil(abs(d)/1.5))
   points.extend(((x+r*math.cos(math.radians(a+d*i/n)))*MM,(y+r*math.sin(math.radians(a+d*i/n)))*MM) for i in range(1,n+1))
  elif cmd[0]=="Z":pass
  else:raise ValueError("unknown geometry path")
 p=Polygon(points)
 if not p.is_valid or p.is_empty:raise ValueError("invalid native region geometry")
 return p
def _fixed_straight_region(cmds):
 # The preview polygon for A/CIRCLE is an inscribed approximation; it
 # can hide a true native extremum outside the positive generation guard.
 # Require exact straight contour primitives for unchanged fixed pours.
 # Curves and future commands need explicit re-planning, not a tolerance.
 rectangle=(len(cmds)==1 and len(cmds[0])==6 and cmds[0][0]=="R" and cmds[0][-1]==0)
 polygon=(len(cmds)>=4 and len(cmds[0])==3 and cmds[0][0]=="M"
          and cmds[-1]==["Z"] and all(len(c)==3 and c[0]=="L" for c in cmds[1:-1]))
 if not (rectangle or polygon):
  raise ValueError("fixed existing copper curve or unsupported contour lacks exact positive outer generation margin proof; explicit re-plan required")
 return geom_commands(cmds)

def region_model(board):
 rows=list(records(board,"PCB"));m=collect_regions(rows)
 if m["omitted"]:raise ValueError("unresolved native copper/outline objects: "+str(m["omitted"])[:400])
 if len(m["outlines"])!=1:raise ValueError("exactly one verified board outline required")
 from milled_cutout import native_cutouts,physical_outline
 from rounded_outline import rounded as rounded_spec,polygon
 rounded=rounded_spec(rows)
 outer=polygon(rounded,MM) if rounded else geom_commands(m["outlines"][0]["commands"])
 cuts=native_cutouts(rows)
 if rounded:
  if cuts:raise ValueError("combined rounded outside and internal milling unsupported")
  m["rounded_outline"]=rounded
 if cuts:m["milled_cutouts"]=cuts
 return m,physical_outline(outer,cuts)
def _legacy_plan_regions(index,policy):
 from shapely.geometry import box
 from shapely.ops import unary_union
 _,_,board,_=inspect_project(index)
 m,outline=region_model(board)
 existing=[p for p in m["objects"] if p["category"]=="pour"]
 rows=list(records(board,"PCB"))
 active_layers=set(m["copper_layers"])
 parts=read(index)["parts"]
 if len(policy.get("ground_nets",[]))>1:
  if m.get("rounded_outline"):raise ValueError("combined rounded board and multi-domain copper unsupported")
  from domain_copper import build
  domains,refs,barriers,regions,ids=build(index,policy,m,outline,geom_commands)
  m["domain_plan"]={"ground_nets":sorted(domains),"net_reference":refs,"native_barrier_ids":ids}
  return "create",regions,m
 if existing:
  if any(not p["net"] or p["layer"] not in active_layers or p["locked"] for p in existing):
   raise ValueError("locked/unknown native copper definition")
  if any(p["ignored_paths"] for p in existing):raise ValueError("multiple contour definitions not verified")
  if policy.get("copper_plan") is not None:
   from copper_generation_margin import outer_generation_region
   fixed_guard=outer_generation_region(outline,policy,rounded_outline=m.get("rounded_outline"))
   for item in existing:
    groups=item.get("groups")
    if (not groups or any(not g.get("paths") or len(g["paths"])!=1 for g in groups)
        or any(not fixed_guard.covers(_fixed_straight_region(g["paths"][0])) for g in groups)):
     raise ValueError("fixed existing copper definition cannot preserve the positive outer generation margin; explicit re-plan required")
  return "rebuild",[],m
 plan=policy.get("copper_plan")
 if not isinstance(plan,dict) or set(plan)!={"net","layers","edge_clearance_mm","excluded_regions_mm","rationale"}:
  raise ValueError("new copper requires explicit local design policy (net/layers/edge/exclusions/rationale)")
 net=plan["net"];layers=plan["layers"];edge=plan["edge_clearance_mm"];ex=plan["excluded_regions_mm"]
 from reference_ground import single_reference
 single_reference(policy,parts,plane_net=net,require_actual=True)
 if not isinstance(layers,list) or not layers or len(set(layers))!=len(layers) or not set(layers)<=active_layers or any(type(x) is not int or x not in (1,2) for x in layers):
  raise ValueError("automatic creation requires verified reference on active surface copper only")
 if type(edge) not in (int,float) or not math.isfinite(edge) or edge<.3 or edge>3 or not isinstance(ex,list) or not isinstance(plan['rationale'],str) or not plan['rationale'].strip():
  raise ValueError("unsafe/unknown board margin or exclusions")
 # Known existing prohibitions always preserved. For new automatic creation,
 # unsupported slots, nonrectangular geometry, plane or solid fill are blockers.
 if any(o["category"]=="fill" for o in m["objects"]):raise ValueError("existing copper/keepout/slot requires explicit polygon plan review")
 # Exact locked milled contours are accepted only when region_model has verified
 # native geometry; actual strict GKO and clear copper are required after repour.
 static=[o for o in m["objects"] if o["category"]=="keepout"]
 if static:
  from mechanical_copper import require_existing_keepouts
  # Native keeps the proven locked both-layer washer keepouts; CAM verifies actual exclusion.
  require_existing_keepouts(rows,outline,static)
 outer=box(*outline.bounds)
 if not outline.equals(outer) and not m.get("milled_cutouts") and not m.get("rounded_outline"):
  raise ValueError("automatic creation only supports exact rectangle or verified rounded R")
 # Keep the locked native internal cutout; the editor must clip copper on rebuild.
 # Explicit per-layer rectangular cutout exclusions must contain the full
 # opening plus the edge margin, and strict post-export CAM verifies them.
 # Inset the physical outer boundary by the generation guard, without
 # changing exclusions or the original strict requested edge threshold.
 from copper_generation_margin import outer_generation_region
 region=outer_generation_region(outline,policy,rounded_outline=m.get("rounded_outline"))
 if region.is_empty:raise ValueError("no valid copper area")
 result=[]
 for layer in layers:
  reg=region;rects=[]
  for e in ex:
   if not isinstance(e,dict) or set(e)!={"layer","bounds_mm","reason"} or e["layer"] not in layers or not isinstance(e["reason"],str) or not e['reason'].strip():raise ValueError("unverified exclusion")
   xy=e["bounds_mm"]
   if len(xy)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in xy) or not xy[0]<xy[2] or not xy[1]<xy[3]:raise ValueError("bad exclusion polygon")
   if e["layer"]==layer:
    rects.append(box(*xy));reg=reg.difference(rects[-1])
  if m.get("milled_cutouts"):
   from milled_cutout import require_clearance_exclusions,split_hole_polygon
   require_clearance_exclusions(m["milled_cutouts"],rects,edge)
  geoms=[reg] if reg.geom_type=="Polygon" else list(reg.geoms) if reg.geom_type=="MultiPolygon" else []
  if m.get("milled_cutouts") and any(g.interiors for g in geoms):
   geoms=[q for g in geoms for q in (split_hole_polygon(g,rects) if g.interiors else [g])]
  for k,g in enumerate(geoms):
   if g.area<4 or g.interiors:raise ValueError("hole/tiny region needs explicit complex polygon review")
   name=f"EasyECO_{net}_{layer}_{k+1}"
   if m.get("rounded_outline"):
    from rounded_outline import shape_to_native_grid
    path=shape_to_native_grid(g)
   elif net=="GND" and not rects and not m.get("milled_cutouts") and g.equals(region):
    # The observed saved POUR definitions use four decimal places in
    # native mil. Send exactly those inward-grid corners before the
    # first native create/rebuild, rather than rounding on later save.
    from ground_generation_grid import generate
    path,grid_proof=generate(m["outlines"][0]["commands"],outline,g,policy)
    m.setdefault("ground_generation_grid",[]).append(dict(grid_proof,name=name,layer=layer,net=net))
   else:
    # Preserve existing complex/exclusion geometry; this narrow native
    # grid proof does not apply and says nothing about cache stability.
    coords=list(g.exterior.coords)
    path=[coords[0][0]/MM,coords[0][1]/MM,"L"]+[v/MM for pt in coords[1:] for v in pt]
   result.append(dict(net=net,layer=layer,path=path,name=name,priority=k+1,lineWidth=10))
 if not result:raise ValueError("empty copper")
 return "create",result,m

class PowerGeometryError(ValueError):
    def __init__(self,message,violations):
        super().__init__(message);self.violations=violations

def plan_regions(index,policy):
    from power_copper import resolve_keepouts,keepout_native_specs,native_keepout_violations,power_specs
    from copper_generation_margin import derive as derive_generation_margin
    # Before any geometry creation, independently bind the actually saved
    # board rules. A carried layout policy must match this recomputation.
    policy,edge_receipt=derive_generation_margin(index,policy,binding(index))
    resolved=resolve_keepouts(index,policy)
    if len(policy.get("ground_nets",[]))>1 and resolved:
        raise ValueError("additional component keepouts require explicit separate domain review")
    action,regions,m=_legacy_plan_regions(index,policy)
    _,_,board,_=inspect_project(index)
    _,outline=region_model(board)
    from component_npth_cam import planned_keepouts as component_npth_keepouts
    loc_guard=component_npth_keepouts(index,list(records(board,"PCB")),outline,policy,resolved,read(index)["parts"])
    if loc_guard:
        if action!="create" or len(policy.get("ground_nets",[]))>1:
            raise ValueError("component NPTH guard creation needs a fresh single-reference copper plan")
        # Existing L1 and other user-requested body exclusions remain separate.
        resolved=[*resolved,*loc_guard]
    violations=native_keepout_violations(index,resolved)
    if violations:raise PowerGeometryError("route/fill intersects planned component keepout",violations)
    power,proof=power_specs(index,policy,outline,resolved)
    if power:
        if action=="rebuild":
            # Existing authoritative copper priorities cannot be changed
            # implicitly. The installed native engine fills earliest orders
            # first, so augmenting higher-priority GND can leave empty power.
            raise ValueError('existing POW/GND POUR priorities require explicit re-plan; rebuild only preserves them')
        ordered=[*power,*regions]
        layer_order={}
        for p in ordered:
            layer=p['layer'];layer_order[layer]=layer_order.get(layer,0)+1
            p['priority']=layer_order[layer]
        regions=ordered
    m['resolved_keepouts']=resolved
    m['keepout_specs']=keepout_native_specs(resolved)
    m['power_proof']=proof
    if edge_receipt is not None:m['copper_generation_guard']=edge_receipt
    return action,regions,m


def save_gerber(value,path):
 raw=base64.b64decode(value["base64"],validate=True)
 if len(raw)!=value["size"] or not raw:raise ValueError("Gerber byte length mismatch")
 with path.open("xb") as f:f.write(raw)
 with zipfile.ZipFile(path) as z:
  if z.testzip() is not None:raise ValueError("Gerber CRC")
  names=z.namelist()
  if len(set(names))!=len(names):raise ValueError("duplicate manufacturing file")
  files={n:dict(bytes=len(z.read(n)),sha256=sha(z.read(n))) for n in names if not n.endswith("/")}
 return dict(path=str(path),sha256=sha(raw),files=files)
def live_noncopper(board, verified_added_regions=()):
 # Every non-copper active record, except native housekeeping records that
 # do not describe electrical or mechanical design. Do not allow route edits.
 return Counter(json.dumps([t,i,o],sort_keys=True,ensure_ascii=False) for t,i,o in records(board,"PCB") if t not in {"POUR","POURED","PRIMITIVE","META","CANVAS","ACTIVE_LAYER","SILK_OPTS"} and not (t=="REGION" and i in set(verified_added_regions)) )

def cam_parser():
    """Use the installed audited PCB-Skill RS274X parser, not an image preview."""
    import sys,importlib.util
    # Desktop packaging may bundle these resources; prefer bundled exact parser.
    from layout_skill import SCRIPTS
    bundled=SCRIPTS/"teardrop_cam.py"
    path=bundled
    if not path.is_file():raise ValueError("independent CAM parser unavailable")
    spec=importlib.util.spec_from_file_location("easyeco_copper_cam",path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod,sha(path.read_bytes())

def _drill_points46(raw):
    """Observed official FS46 plated through-hole grammar, no inferred units.
    Decimal coordinate words carry up to six fractional digits; explicit
    decimal notation is unambiguous despite the header's omitted-zero mode.
    FS46 slots are not supported by this narrow adapter.
    """
    import re
    from decimal import Decimal
    lines=raw.decode('ascii').splitlines()
    if not lines or lines[0]!=';TYPE=PLATED' or lines[-1]!='M30':raise ValueError('invalid FS46 plated drill container')
    commands=[x for x in lines if x and not x.startswith(';')]
    if commands[:2]!=['M48','METRIC,LZ,0000.000000'] or commands.count('%')!=1 or commands.count('M30')!=1:
        raise ValueError('ambiguous FS46 drill format')
    split=commands.index('%'); tools={}
    if commands[split+1:split+3]!=['G05','G90']:raise ValueError('missing FS46 absolute drill mode')
    for ln in commands[2:split]:
        m=re.fullmatch(r'T(0[1-9]|[1-9][0-9])C(\d{1,4}\.\d{1,6})',ln)
        if not m or m[1] in tools or not Decimal(0)<Decimal(m[2])<=Decimal(10):raise ValueError('invalid or repeated FS46 drill tool')
        tools[m[1]]=Decimal(m[2])
    active=None; seen=set();out=[]
    for ln in commands[split+3:-1]:
        m=re.fullmatch(r'T(0[1-9]|[1-9][0-9])',ln)
        if m:
            if m[1] not in tools:raise ValueError('unknown FS46 tool')
            active=m[1];continue
        m=re.fullmatch(r'X(-?\d{1,4}\.\d{1,6})Y(-?\d{1,4}\.\d{1,6})',ln)
        if not m or active is None:raise ValueError('unsupported FS46 hole (requires explicit decimal words)')
        xy=tuple(Decimal(s) for s in m.groups())
        if xy in seen:raise ValueError('ambiguous or repeated actual FS46 hole')
        seen.add(xy);out.append((*map(float,xy),float(tools[active])))
    if not out:raise ValueError('empty FS46 plated drill')
    return out

def drill_points(raw,slots=None):
    """Strict observed metric absolute Excellon subset; G85 slots require explicit geometry matching."""
    import re
    lines=raw.decode("ascii").splitlines()
    if "METRIC,LZ,0000.000000" in lines:return _drill_points46(raw)
    if not lines or lines[0]!=";TYPE=PLATED" or "METRIC,LZ,0000.00000" not in lines or "G90" not in lines:
        raise ValueError("unknown plated drill grammar")
    apertures={};active=None;pts=[];header=True
    for line in lines:
        if line.startswith(";") or line in ("M48","METRIC,LZ,0000.00000","G05","G90","M30",""):continue
        if line=="%":header=False;continue
        m=re.fullmatch(r"T(\d+)C(\d+\.\d+)",line)
        if m and header:apertures[m[1]]=float(m[2]);continue
        m=re.fullmatch(r"T(\d+)",line)
        if m and not header and m[1] in apertures:active=m[1];continue
        m=re.fullmatch(r"X(-?\d+\.\d+)Y(-?\d+\.\d+)",line)
        if not m and active and not header and slots is not None:
            slot=re.fullmatch(r"X(-?\d+\.\d+)Y(-?\d+\.\d+)G85X(-?\d+\.\d+)Y(-?\d+\.\d+)",line)
            if slot:
                x,y,u,v=map(float,slot.groups())
                if (x,y)==(u,v):raise ValueError("zero length slot")
                slots.append(((x,y),(u,v),apertures[active]))
                continue
        if not m or not active or header:raise ValueError("unsupported Excellon drill/slot command: "+line)
        pts.append((float(m[1]),float(m[2]),apertures[active]))
    if lines[-1]!="M30" or not (pts or slots):raise ValueError("truncated or empty plated drill")
    if len(set(pts))!=len(pts):raise ValueError("duplicate plated drill")
    return pts

def _bound_projection_archive(index,archive,receipt):
    """Read only an exact previously captured design/archive pair.

    Rectangular PTH attribution requires this binding from the native stage.
    A caller without it can still use the existing strict CAM graph and
    circular PTH diagnostic, but cannot credit rectangles.
    """
    from io import BytesIO
    if (not isinstance(receipt,dict) or set(receipt)!={"design_files","gerber_sha256"}
        or not receipt["design_files"] or binding(index)!=receipt["design_files"]):
        raise ValueError("stale rectangular PTH projection design binding")
    raw=Path(archive).read_bytes()
    if sha(raw)!=receipt["gerber_sha256"]:
        raise ValueError("stale rectangular PTH projection CAM binding")
    return BytesIO(raw)


def cam_capture(index,archive,policy,outline,*,include_nets=False,_probe_identity_diagnostic=None,
                projection_binding=None):
    """Actual manufacturing copper components, pad/probe binding, drilled vias,
    island detection and paired reference-plane projection. Strict subset only.
    No inferred connectivity from a nominal POUR ID or a visual image.
    """
    from shapely.geometry import Point,LineString,box,Polygon
    from shapely import STRtree,union_all
    from itertools import groupby
    from pcb_visual import collect_visual
    if projection_binding is not None:
        archive=_bound_projection_archive(index,archive,projection_binding)
    parser,parser_sha=cam_parser()
    _,_,board,_=inspect_project(index)
    model=read(index)["parts"];vis,_=collect_visual(board,model)
    from reference_ground import projection_reference
    ground_name=projection_reference(policy,model)
    if vis["missing_footprints"] or vis["omitted"]:raise ValueError("unknown physical footprint/via geometry")
    rows=list(records(board,"PCB"))
    if set(collect_regions(rows)["copper_layers"])!={1,2}:raise ValueError("CAM stage supports exactly two active copper layers")
    with zipfile.ZipFile(archive) as z:
        if projection_binding is not None and len(z.namelist())!=len(set(z.namelist())):
            raise ValueError("ambiguous manufacturing archive member for rectangular PTH projection")
        names={1:"Gerber_TopLayer.GTL",2:"Gerber_BottomLayer.GBL"}
        copper={}
        for layer,n in names.items():
            objs=parser.parse(z.read(n));out=Polygon()
            for dark,group in groupby(objs,key=lambda row:row[0]):
                piece=union_all([g for _,g in group]);out=out.union(piece) if dark else out.difference(piece)
            if out.is_empty or not out.is_valid:raise ValueError("incomplete actual copper geometry")
            copper[layer]=out
        gko=z.read("Gerber_BoardOutlineLayer.GKO")
        from rounded_outline import rounded as rounded_spec,verify_gko as verify_rounded_gko,verify_dark_shapes,verify_holes as verify_rounded_holes
        rounded=rounded_spec(rows);rounded_proof=None
        if rounded:
            from rounded_outline import polygon
            if not polygon(rounded,MM).equals(outline):raise ValueError("actual native rounded outline differs from CAM-stage physical model")
            if len(z.namelist())!=len(set(z.namelist())):raise ValueError("ambiguous actual rounded CAM member")
            rounded_proof=verify_rounded_gko(rounded,gko)
            rounded_proof["actual_copper_edge"]={str(l):verify_dark_shapes(rounded,parser.parse(z.read(n)),raw=z.read(n)) for l,n in names.items()}
        border=union_all([o for p,o in parser.parse(gko) if p])
        from milled_cutout import native_cutouts,physical_outline,verify_gko,verify_drills,verify_drill_members
        cuts=native_cutouts(rows)
        milling_proof=[]
        if cuts:
            if not physical_outline(box(*outline.bounds),cuts).equals(outline):raise ValueError("actual native milling/outline model differs")
            milling_proof=verify_gko(cuts,gko,copper,outline.bounds)
        # Native outline coordinates and Gerber board outline bound the exact
        # frame, with 10mil stroke. Probe verifies independently asymmetric parts.
        if border.is_empty or border.boundary.hausdorff_distance(outline.boundary)>.15:
            raise ValueError("manufacturing/native board outline transform disagreement")
        from mechanical_copper import verify_and_remove
        copper,mechanical_copper=verify_and_remove(rows,outline,z,copper)
        from component_npth_cam import locator_inventory,verify as verify_component_npth,NPTH
        locators=locator_inventory(index,parts=model)
        if locators and cuts:
            raise ValueError("combined component NPTH and actual internal milling needs a separate complete proof")
        component_npth=verify_component_npth(index,rows,outline,z,copper,parser,policy,standalone=bool(mechanical_copper)) if locators else {}
        if not component_npth and not mechanical_copper and any(n.lower().endswith(".drl") and "NPTH" in n.upper() for n in z.namelist()):
            raise ValueError("unmapped actual NON_PLATED drill")
        probe=decode(z.read("FlyingProbeTesting.json").decode("utf-8-sig"))
        if probe.get("lengthUnit")!="mil":raise ValueError("unexpected probe unit")
        if _probe_identity_diagnostic is not None:
            from cam_probe_identity import check_table
            check_table(probe['components']);check_table(probe['pins'])
        fields=probe["components"]["fields"];crows=[dict(zip(fields,r)) for r in probe["components"]["rows"]]
        expected_probe_refs=set(model)-set(locators)
        if locators:
            # Mechanical components remain in the design/native identity
            # inventory but must have no electrical FlyingProbe rows.
            nums=[r.get("COMPONENT_NO") for r in crows]
            if (len(fields)!=len(set(fields)) or any(len(r)!=len(fields) for r in probe["components"]["rows"])
                or any(type(n) is not int or n<=0 for n in nums) or len(nums)!=len(set(nums))):
                raise ValueError("ambiguous component NPTH probe inventory")
        if len(crows)!=len(expected_probe_refs) or {r["COMPONENT_NAME"] for r in crows}!=expected_probe_refs:
            raise ValueError("probe part inventory mismatch")
        for r in crows:
            part=model[r["COMPONENT_NAME"]]
            if math.hypot(r["X_COORDINATE"]-part["x"],r["Y_COORDINATE"]-part["y"])*MM>.003:
                raise ValueError("probe/native component coordinates mismatch")
        fields=probe["pins"]["fields"];known={f"{ref}_{num}":net for ref,o in model.items() for num,net in o["pins"].items()}
        seen={}
        raw_probes=[dict(zip(fields,row)) for row in probe["pins"]["rows"]]
        # Actual PTH exports may duplicate an identical probe row, with
        # distinct positive PIN_NO values (one or two such rows). The existing
        # seen check below rejects conflicting duplicates. In addition,
        # rectangular attribution requires unique native pad/drill ownership.
        rect_probe_counts=Counter(p.get("PIN_NAME") for p in raw_probes)
        probe_numbers=[p.get("PIN_NO") for p in raw_probes]
        if locators and (len(fields)!=len(set(fields)) or any(len(r)!=len(fields) for r in probe["pins"]["rows"])
            or any(type(i) is not int or i<=0 for i in probe_numbers) or len(set(probe_numbers))!=len(probe_numbers)):
            raise ValueError("ambiguous raw electrical probe inventory with mechanical locator")
        rect_probe_schema=(projection_binding is not None and ground_name=="GND" and len(fields)==len(set(fields))
            and all(len(r)==len(fields) for r in probe["pins"]["rows"])
            and all(type(i) is int and i>0 for i in probe_numbers)
            and len(set(probe_numbers))==len(probe_numbers))
        from physical_pad_binding import bind_repeated_smd
        multi_seen,multi_native,multi_proof=bind_repeated_smd(board,model,vis,known,raw_probes)
        logical_present={p["PIN_NAME"] for p in raw_probes}
        for pin in raw_probes:
            pin=dict(pin);key=pin.pop("PIN_NO");name=pin["PIN_NAME"]
            if name in multi_proof:continue
            if name in seen and pin!=seen[name]:raise ValueError("probe repeated pin has different geometry")
            seen[name]=pin
        if multi_seen and (len(fields)!=len(set(fields)) or any(len(row)!=len(fields) for row in probe['pins']['rows']) or set(multi_seen)&set(seen)):
            raise ValueError('expanded physical probe identity or raw row schema ambiguous')
        seen.update(multi_seen)
        from native_authority import embedded_vias
        exported={r:{"pins":{k:net for k,net in row["pins"].items() if r+"_"+k in logical_present}} for r,row in model.items()}
        via_atoms=embedded_vias(index,{r:dict(row,footprint=vis["footprint_bindings"][r]) for r,row in model.items()},exported)
        for ref,atoms in via_atoms.items():
            part=model[ref]
            if part["layerId"]!=1:raise ValueError("mirrored embedded via requires separate proof")
            a=math.radians(part["angle"])
            for ident,atom in atoms.items():
                known.pop(ref+"_"+ident)
                v=atom["via"];dx,dy=v["centerX"],v["centerY"]
                vis["vias"].append(dict(id=ref+"."+ident,net=atom["net"],hole=v["holeDiameter"],
                    x=part["x"]+dx*math.cos(a)-dy*math.sin(a),y=part["y"]+dx*math.sin(a)+dy*math.cos(a)))
        logical_probe_count=len(known)
        expanded_names={(v["ref"],str(v["pin"]),v["id"]):key for key,v in multi_native.items()}
        for logical,atoms in multi_proof.items():
            net=known.pop(logical)
            for atom in atoms:
                key=atom["atom"]
                if key in known:raise ValueError("expanded physical probe identity collision")
                known[key]=net
        if set(seen)!=set(known):raise ValueError("probe/native pin inventory mismatch")
        # Strict production name gate stays unchanged. The optional private
        # diagnostic cannot return a normal CAM result: it must raise after
        # all physical contacts and drill/annulus/copper topology are read.
        mismatches=[k for k,v in known.items() if v and seen[k]["NET_NAME"]!=v]
        if mismatches and _probe_identity_diagnostic is None:raise ValueError("probe/native named net mismatch: "+mismatches[0])
        if _probe_identity_diagnostic is not None:
            if not mismatches:raise ValueError("no raw probe name mismatch")
            ids=[dict(zip(fields,x)).get("PIN_NO") for x in probe["pins"]["rows"]]
            if (len(fields)!=len(set(fields)) or any(len(x)!=len(fields) for x in probe["pins"]["rows"])
                or any(type(i) is not int or i<1 for i in ids) or len(ids)!=len(set(ids))):
                raise ValueError("ambiguous raw probe identity")
        # Full pin/via coordinate binding; no graph labels derived from nominal net alone.
        physical={};physical_pads={}
        for p in vis["pads"]:
            if not p.get("ref") or not p.get("pin"):continue
            q=p["instance"]
            x,y=p["x"],p["y"]
            if q["layer"]==2:y=-y
            angle=math.radians(q["angle"])
            px=q["x"]+x*math.cos(angle)-y*math.sin(angle)
            py=q["y"]+x*math.sin(angle)+y*math.cos(angle)
            logical=p["ref"]+"_"+str(p["pin"])
            key=expanded_names.get((p["ref"],str(p["pin"]),p["id"]),logical)
            if logical in multi_proof and key==logical:raise ValueError("unbound physical repeated-pad object")
            physical.setdefault(key,[]).append((px,py));physical_pads.setdefault(key,[]).append(p)
        for k,p in seen.items():
            if not any(math.hypot(x-p["PIN_X"],y-p["PIN_Y"])*MM<.004 for x,y in physical.get(k,[])):
                raise ValueError("probe/native physical pad transform mismatch: "+k)
        slots=[]
        holes=drill_points(z.read("Drill_PTH_Through.DRL"),slots)
        actual_slots=list(slots)
        if cuts:
            verify_drill_members(z,holes,drill_points,bool(mechanical_copper))
            verify_drills(cuts,holes+[tuple(h["drill_mm"]) for h in mechanical_copper.get("holes",[])],slots)
        slot_proof={}
        for pad in vis["pads"]:
            h=pad.get("hole") or {}
            if h.get("type")!="SLOT":continue
            name=pad["ref"]+"_"+str(pad["pin"])
            if name not in seen or name in slot_proof or not pad["plated"] or h["dx"] or h["dy"] or pad["instance"]["layer"]!=1:
                raise ValueError("unsupported slot geometry "+name)
            pp=seen[name]
            small,big=sorted((h["width"],h["height"]))
            if pp["PIN_TYPE"]!="DIP" or abs(pp["HOLE_LEN"]-big)>.003 or abs(pp["HOLE_SIZE"]-small)>.003:
                raise ValueError("probe slot dimensions mismatch")
            theta=math.radians(pad["instance"]["angle"]+pad["angle"]+h["relative_angle"]+(90 if h["height"]>h["width"] else 0))
            x,y=pp["PIN_X"]*MM,pp["PIN_Y"]*MM
            length=(big-small)*MM/2
            ends=[(x+s*length*math.cos(theta),y+s*length*math.sin(theta)) for s in [-1,1]]
            matches=[z for z in slots if abs(z[2]-small*MM)<.004 and any(max(math.dist(a,b) for a,b in zip(ends,order))<.004 for order in (z[:2],z[:2][::-1]))]
            if len(matches)!=1:raise ValueError("G85 slot transform mismatch "+name)
            slot_proof[name]=matches[0]
            slots.remove(matches[0])
        if slots:raise ValueError("unmapped plated slot")
        drill_matches=set();offset_pad_names=set()
        drill_claims=Counter();rect_drill_candidates={}
        def hole(x,y,d):
            match=[i for i,(a,b,c) in enumerate(holes) if math.hypot(x-a,y-b)<.004 and abs(c-d)<.004]
            if len(match)!=1:raise ValueError("plated drill/pad/via mismatch")
            drill_matches.add(match[0]);actual=holes[match[0]]
            drill_claims[actual]+=1;return actual
        polygons={layer:([g] if g.geom_type=="Polygon" else list(g.geoms) if g.geom_type=="MultiPolygon" else []) for layer,g in copper.items()}
        if any(not v for v in polygons.values()):raise ValueError("non-polygon physical copper")
        trees={layer:STRtree(v) for layer,v in polygons.items()}
        parent={ (layer,i):(layer,i) for layer,v in polygons.items() for i in range(len(v))}
        def find(key):
            while parent[key]!=key:
                parent[key]=parent[parent[key]];key=parent[key]
            return key
        def union(keys):
            a=find(keys[0])
            for k in keys[1:]:parent[find(k)]=a
        def hit(layer,x,y):
            ids=trees[layer].query(Point(x,y),predicate="intersects")
            if len(ids)!=1:raise ValueError("unmapped/ambiguous CAM contact")
            return (layer,int(ids[0]))
        contacts={};pin_layers={};labels={}
        def attach(name,net,keys):
            union(keys);contacts[name]=keys
            labels[name]=net
        for name,p in seen.items():
            x,y=p["PIN_X"]*MM,p["PIN_Y"]*MM
            offset_drill=None
            if p["PIN_TYPE"]=="DIP":
                if name not in slot_proof:
                    native_pad=physical_pads.get(name,[])
                    if len(native_pad)!=1:raise ValueError("ambiguous native drill/pad identity "+name)
                    native_pad=native_pad[0];native_hole=native_pad.get("hole") or {}
                    if not native_pad["plated"] or native_pad["layer"]!=12 or native_hole.get("type")!="ROUND":
                        raise ValueError("native plated round barrel or supported offset absent: "+name)
                    if abs(p["HOLE_SIZE"]-p["HOLE_LEN"])>.001 or abs(p["HOLE_SIZE"]-native_hole["width"])>.003 or abs(p["HOLE_LEN"]-native_hole["height"])>.003:
                        raise ValueError("native/probe drill dimensions disagree "+name)
                    if native_hole.get("dx") or native_hole.get("dy"):
                        from offset_round_drill import unique_actual
                        off_index,offset_drill=unique_actual(native_pad,holes,drill_matches)
                        drill_matches.add(off_index);offset_pad_names.add(name)
                        drill_claims[offset_drill]+=1
                    else:
                        actual_drill=hole(x,y,p["HOLE_SIZE"]*MM)
                        if rect_probe_schema and p.get("PAD_SHAPE")=="R" and rect_probe_counts[name] in (1,2):
                            rect_drill_candidates[name]=actual_drill
                else:
                    from shapely.geometry import LineString
                    a,b,d=slot_proof[name]
                    if not all(copper[layer].covers(LineString([a,b]).buffer(d/2+.015)) for layer in (1,2)):
                        raise ValueError("insufficient G85 slot annulus "+name)
                sel=[1,2]
            elif p["PIN_TYPE"]=="SMD" and p["LAYER"] in ("T","B"):sel=[1 if p["LAYER"]=="T" else 2]
            else:raise ValueError("unsupported probe contact")
            # Physical pin centre is inside a flash on the copper layer. For
            # PTH an annulus exists on both layers outside the drill radius.
            keys=[hit(layer,x,y) for layer in sel]
            if offset_drill is not None:
                from offset_round_drill import complete_annulus
                cx,cy,_=offset_drill
                actual_keys=[hit(layer,cx,cy) for layer in sel]
                if keys!=actual_keys or not all(complete_annulus(polygons[k[0]][k[1]],offset_drill) for k in actual_keys):
                    raise ValueError("offset native pad/probe and actual plated annulus not on same copper: "+name)
                keys=actual_keys
            elif p["PIN_TYPE"]=="DIP":
                r=(p["HOLE_SIZE"]*MM/2)+.015
                for layer,k in zip(sel,keys):
                    if not all(polygons[k[0]][k[1]].covers(Point(x+r*math.cos(i*math.pi/4),y+r*math.sin(i*math.pi/4))) for i in range(8)):
                        raise ValueError("PTH annular copper not demonstrated")
            if name in multi_native:
                from physical_pad_binding import require_physical_shape
                if len(keys)!=1 or keys[0][0]!=1:raise ValueError("unmapped repeated-pad copper layer "+name)
                require_physical_shape(name,multi_native[name],p,polygons[1][keys[0][1]])
            attach(name,known[name] or "NC:"+name,keys)
            pin_layers[name]=sel
        for v in vis["vias"]:
            if v.get("unused_layers"):raise ValueError("via span not independently mapped")
            x,y=v["x"]*MM,v["y"]*MM;hole(x,y,v["hole"]*MM)
            keys=[hit(layer,x,y) for layer in (1,2)]
            r=v["hole"]*MM/2+.015
            if not all(polygons[k[0]][k[1]].covers(Point(x+r*math.cos(i*math.pi/4),y+r*math.sin(i*math.pi/4))) for k in keys for i in range(8)):
                raise ValueError("via annular copper not demonstrated")
            attach("via:"+v["id"], v["net"] or "NC:via:"+v["id"],keys)
        if len(drill_matches)!=len(holes):raise ValueError("unmapped plated drill")
        nets_by_root={};roots_by_net={}
        for name,keys in contacts.items():
            root=find(keys[0]);net=labels[name]
            nets_by_root.setdefault(root,set()).add(net)
            roots_by_net.setdefault(net,set()).add(root)
        shorts=[sorted(v) for v in nets_by_root.values() if len(v)>1]
        splits={n:len(v) for n,v in roots_by_net.items() if len(v)>1}
        if _probe_identity_diagnostic is not None:
            from cam_probe_identity import DiagnosticOnly,classify,verify_tracks
            if set(physical_pads)!=set(known) or any(len(v)!=1 for v in physical_pads.values()):
                raise ValueError("incomplete or ambiguous physical pad coverage for diagnostic")
            atom={k:v[0] for k,v in physical_pads.items()}
            # These roots come from actual Gerber polygons and matched plated
            # holes above, never from a network name or pair of near points.
            diagnostic=classify(known,seen,_probe_identity_diagnostic,atom,
                {k:find(keys[0]) for k,keys in contacts.items()},labels,shorts,splits,
                {k:polygons[1][contacts[k][0][1]] for k in mismatches if len(contacts[k])==1 and contacts[k][0][0]==1})
            alias_nets={a['native_net'] for a in diagnostic['aliases']}
            matching={(n,l):union_all([pg for i,pg in enumerate(ps) if find((l,i)) in roots_by_net.get(n,set())])
                      for n in alias_nets for l,ps in polygons.items()}
            other={l:sum(pg.area for i,pg in enumerate(ps) if find((l,i)) not in nets_by_root) for l,ps in polygons.items()}
            diagnostic['unattached_copper_area_by_layer_mm2']=verify_tracks(rows,diagnostic['aliases'],matching,other)
            raise DiagnosticOnly(diagnostic)
        gnd_roots=roots_by_net.get(ground_name,set())
        ground={layer:union_all([g for i,g in enumerate(polygons[layer]) if find((layer,i)) in gnd_roots]) for layer in copper}
        orphan={layer:union_all([g for i,g in enumerate(polygons[layer]) if find((layer,i)) not in nets_by_root]) for layer in copper}
        # Only unique actual plated drill ownership in the complete graph may
        # confer new rectangular-land attribution. Never infer from probe R.
        rect_drills={name:d for name,d in rect_drill_candidates.items() if drill_claims[d]==1}
        rect_pads={name:physical_pads[name][0] for name in rect_drills if len(physical_pads.get(name,[]))==1}
        # Projection is a geometric indicator only, not impedance/return proof.
        critical=policy.get("critical_nets",[])
        projection={}
        for net in critical:
            lines=[(o["layerId"],LineString([(o["startX"]*MM,o["startY"]*MM),(o["endX"]*MM,o["endY"]*MM)])) for t,i,o in rows if t=="LINE" and o.get("netName")==net and o.get("layerId") in (1,2)]
            actual=sum(g.length for l,g in lines);coverage=sum(g.intersection(ground[3-l]).length for l,g in lines)
            projection[net]=dict(length_mm=actual,opposite_ground_projection_mm=coverage,uncovered_mm=max(0,actual-coverage))
            # Attribute only same-revision actual plated contact clearance.
            # A geometric diagnostic never changes uncovered_mm or a gate.
            from pth_projection import regions_for_net,detail
            regions=(regions_for_net(net,{n:p for n,p in seen.items() if n not in offset_pad_names},known,contacts,polygons,pin_layers,ground,
                                    rectangular_pads=rect_pads,round_drills=rect_drills,reference_net=ground_name)
                     if not shorts and not splits and len(gnd_roots)==1 else {"1":[],"2":[]})
            projection[net].update(pth_regions_by_layer=regions,near_pth_mm=0.,away_from_pth_mm=0.,
                 path_basis="native LINE centreline; no zero-length return proof")
            for l,path in lines:detail(projection[net],path,ground[3-l],l)
        report=dict(parser_sha256=parser_sha,probe_pins=len(seen),components=len(model),plated_holes=len(holes),plated_slots=slot_proof,embedded_vias=sum(map(len,via_atoms.values())),via_count=len(vis["vias"]),ground_pads=sum(v==ground_name for v in known.values()),ground_root_count=len(gnd_roots),
                    shorts=shorts,splits=splits,copper_area_mm2={str(l):g.area for l,g in copper.items()},ground_area_mm2={str(l):g.area for l,g in ground.items()},orphan_area_mm2={str(l):g.area for l,g in orphan.items()},reference_projection=projection)
        if ground_name!="GND":report["reference_net"]=ground_name
        # Report private physical terminals without marking them logical NC. A
        # raw manufacturing label never joins nets or excuses a named mismatch.
        if any(not v for v in known.values()):
            from shapely import normalize,to_wkb
            report["unnamed_land_evidence"]={}
            for name,net in known.items():
                if net:continue
                root=find(contacts[name][0])
                members=sorted(n for n,keys in contacts.items() if find(keys[0])==root)
                shapes={str(l):sha(to_wkb(normalize(union_all([g for i,g in enumerate(ps) if find((l,i))==root])),byte_order=1))
                        for l,ps in polygons.items()}
                report["unnamed_land_evidence"][name]=dict(contacts=members,copper_shape_sha256=shapes)
        report["logical_probe_pins"]=logical_probe_count
        report["multi_physical_pad_bindings"]=multi_proof
        if mechanical_copper:report["fixed_mechanical_copper"]=mechanical_copper
        if component_npth:
            if component_npth["main_plated_round_count"]!=len(holes) or component_npth["main_plated_slot_count"]!=len(actual_slots):
                raise ValueError("component NPTH proof contradicts actual plated inventory")
            report["component_mechanical_npth"]=component_npth
            report["probe_components"]=len(crows)
        if milling_proof:report["milled_cutouts"]=milling_proof
        if rounded_proof:
            # Include every actual plated and non-plated drill inventory.
            allowed={'Drill_PTH_Through.DRL','Drill_PTH_Through_Via.DRL','Drill_NPTH_Through.DRL'}
            members=[n for n in z.namelist() if n.lower().endswith('.drl')]
            if len(members)!=len(set(members)) or set(members)-allowed:raise ValueError("unknown rounded board drill archive member")
            if 'Drill_PTH_Through_Via.DRL' in members and not set(drill_points(z.read('Drill_PTH_Through_Via.DRL')))<=set(holes):
                raise ValueError("rounded board via drills differ from primary PTH inventory")
            if 'Drill_NPTH_Through.DRL' in members:
                from mechanical_copper import drill_parse
                npth=drill_parse(z.read('Drill_NPTH_Through.DRL'))
            else:npth=[]
            verify_rounded_holes(rounded,holes+npth,actual_slots)
            rounded_proof["physical_holes_inside"]=True
            rounded_proof["actual_round_drill_count"]=len(holes)+len(npth)
            rounded_proof["actual_slot_count"]=len(actual_slots)
            report["physical_rounded_outline"]=rounded_proof
        if projection_binding is not None and binding(index)!=projection_binding["design_files"]:
            raise ValueError("rectangular PTH projection design changed during CAM readback")
        if include_nets:
            netgeom={}
            for net,roots in roots_by_net.items():
                for layer in copper:
                    netgeom[(net,layer)]=union_all([g for i,g in enumerate(polygons[layer]) if find((layer,i)) in roots])
            return report,copper,ground,orphan,netgeom
        return report,copper,ground,orphan
def cam_compare(source,candidate,pre,post,policy,power_proof=(),resolved_keepouts=(),*,projection_bindings=(None,None)):
    from power_copper import assess_power
    if len(policy.get("ground_nets",[]))>1:
        if power_proof or resolved_keepouts:raise ValueError("unsupported combined domain/power/keepout CAM operation")
        from domain_copper import replay
        return replay(source,candidate,pre,post,policy,region_model=region_model,geom_commands=geom_commands,cam_capture=cam_capture)
    _,_,b,_=inspect_project(candidate)
    _,outline=region_model(b)
    a,c0,g0,o0,n0=cam_capture(source,pre,policy,outline,include_nets=True,projection_binding=projection_bindings[0])
    z,c1,g1,o1,n1=cam_capture(candidate,post,policy,outline,include_nets=True,projection_binding=projection_bindings[1])
    plan=policy.get("copper_plan",{})
    margin=plan.get("edge_clearance_mm",0)
    inner=outline.buffer(-margin,join_style=2)
    from shapely.geometry import box,Polygon
    from shapely.ops import unary_union
    pkeys={(p['net'],p['layer']) for p in power_proof}
    for l in (1,2):
        allowed=inner
        for e in plan.get("excluded_regions_mm",[]):
            if e["layer"]==l:allowed=allowed.difference(box(*e["bounds_mm"]))
        for r in resolved_keepouts:
            if r['layer']==l and 'POUR' in r['flags']:allowed=allowed.difference(box(*r['bounds_mm']))
        allowed_copper=unary_union([g1[l],*[n1.get(k,Polygon()) for k in pkeys if k[1]==l]])
        gained=c1[l].difference(c0[l]);lost=c0[l].difference(c1[l])
        loss_regions=[box(*r['bounds_mm']).buffer(.05) for r in resolved_keepouts if r['layer']==l and 'POUR' in r['flags']]
        from shapely.geometry import LineString
        for pp in power_proof:
            if pp['layer']==l:
                loss_regions.extend(LineString(q).buffer(pp['width_mm']/2+policy.get('clearance_mil',8)*MM+.10,cap_style=3,join_style=2) for q in pp['route_polylines'])
        allowed_loss=g0[l].intersection(unary_union(loss_regions)) if loss_regions else Polygon()
        z.setdefault("delta",{})[str(l)]=dict(added_mm2=gained.area,removed_mm2=lost.area,
            outside_allowed_mm2=gained.difference(allowed).area,added_orphan_mm2=gained.intersection(o1[l]).area,
            added_non_ground_mm2=gained.difference(g1[l]).area,added_unapproved_mm2=gained.difference(allowed_copper).area,
            removed_protected_mm2=lost.difference(allowed_loss).area)
    z['power_regions']=assess_power(power_proof,n0,n1)
    z['keepout_actual']=[]
    for r in resolved_keepouts:
        if not set(r['flags'])&{'POUR','FILL'}:continue
        region=box(*r['bounds_mm']);l=r['layer']
        if {'TRACK','VIA','POUR','FILL'}<=set(r['flags']):
            overlap=c1[l].intersection(region).area
            # A source-derived mechanical guard has no electrical pads; do
            # not permit even the ordinary body keepout area tolerance.
            limit=1e-8 if r.get("geometry")=="component_npth_guard" else .005
            z['keepout_actual'].append(dict(ref=r['ref'],layer=l,overlap_mm2=overlap,status='geometry_supported' if overlap<=limit else 'retryable_geometry'))
        else:
            z['keepout_actual'].append(dict(ref=r['ref'],layer=l,status='evidence_blocker',reason='partial copper prohibition needs native cached-pour attribution'))
    return dict(before=a,after=z)


def isolate_native_save(source,saved,destination):
 """Never adopt an editor-rewritten project index. Carry only the PCB into a
 clean copy and require fresh native inspection of that exact combination."""
 src,origin,pcb,_=inspect_project(source)
 work,updated,edited,_=inspect_project(saved)
 key=pcb.relative_to(src.parent).as_posix()
 if set(origin)!=set(updated) or edited.relative_to(work.parent).as_posix()!=key:
  raise ValueError("native save changed document set")
 if any(origin[k]!=updated[k] for k in origin if k not in (key,src.name)):
  raise ValueError("native save modified protected design document")
 if read(src)["parts"]!=read(work)["parts"]:raise ValueError("native save changed parts")
 copy_project(src.parent,destination,symlinks=False)
 candidate=destination/src.name
 if binding(candidate)!=origin:raise ValueError("fresh candidate copy mismatch")
 target=destination/pcb.relative_to(src.parent)
 plain(target,directory=False)
 target.write_bytes(edited.read_bytes())
 expected=dict(origin);expected[key]=updated[key]
 if binding(candidate)!=expected or binding(src)!=origin or binding(work)!=updated:
  raise ValueError("native save extraction binding mismatch")
 return candidate,dict(discarded_index_change=origin[src.name]!=updated[src.name],
                       original_index=origin[src.name],editor_index=updated[src.name],pcb_sha256=updated[key])

def via_trial(index,stage,policy,pre,raw):
 from skill_teardrop_stage import plan,write_candidate,verified_native_save,verify_candidate
 items,screen=plan(index,pre,policy['teardrop_allowed_nets'],count=policy.get('teardrop_trial_count',2),
                   clear_mm=max(.18,policy['clearance_mil']*.0254))
 if not items:return index,dict(status='no_eligible_contact',screen=screen)
 working=write_candidate(index,stage/'ViaNative',items)
 verified_native_save(working)
 target,extraction=isolate_native_save(index,working,stage/'VerifiedVia')
 verification=verify_candidate(index,target,pre,stage/'after-via.zip',items,raw['netlist'],raw['drc'])
 return target,dict(status='verified_subset',count=len(items),screen=screen,extraction=extraction,
                    verification=verification,items=[{k:v for k,v in item.items() if k!='geometry'} for item in items])

def _run(index,context,trial=False,subset=None):
 from task_feedback import progress
 progress("铺铜 1/3 · 核对区域与原始制造层")
 issues=[];ev={};candidate=None;diagnostic_safe=False
 began_ms=time.time_ns()//1_000_000;empty_pending=None
 try:
  auth=context.get("authorization",{})
  if auth.get("operate_copies") is not True or auth.get("native_offline") is not True or auth.get("external_ai") is not False or auth.get("publish") is not False:raise ValueError("copper stage lacks bounded local authorization")
  idx,old,board,pages=inspect_project(index);stage=Path(context["stage_dir"]).resolve(strict=True)
  from precision_cam_scope import enabled as precision_enabled,MODE as PRECISION_MODE
  selected_precision=precision_enabled(context,idx)
  if context.get("precision_cam_scope") is not None:ev["precision_cam_scope"]=context["precision_cam_scope"]
  if context.get("precision_cam_stage_binding") is not None:ev["precision_cam_stage_binding"]=context["precision_cam_stage_binding"]
  if selected_precision:ev["precision_cam_required"]=PRECISION_MODE
  post_cam=stage/("after-copper-initial.zip" if selected_precision else "after-copper.zip")
  if not context.get('source_binding'):raise ValueError('missing workflow source binding')
  ev['source_binding']=context['source_binding']
  plain(stage)
  if not allowed_destination(idx.parent,stage/"CopperCandidate"):raise ValueError("invalid or nested candidate destination")
  policy=context.get("policy",{})
  try:action,regions,before=plan_regions(idx,policy)
  except ValueError as exc:
   if "explicit local design policy" in str(exc):
    from reference_ground import projection_reference
    ev["plan_draft"]={"net":projection_reference(policy),"layers":[1,2],"edge_clearance_mm":.4,"excluded_regions_mm":[],"rationale":"草案，须核对真实叠层、共地/分地、器件禁布和敏感节点，确认后由本地工程政策提交；不自动执行"}
   raise
  if selected_precision:
   if policy.get("copper_plan",{}).get("net")!="GND":
    raise ValueError("selected precision stability remains limited to the existing exact GND scope")
   grid=before.get("ground_generation_grid",[])
   expected={(q["net"],q["layer"],q["name"]) for q in regions if q["net"]=="GND"}
   if (action!="create" or trial or policy.get("teardrop_allowed_nets") or policy.get("ground_via_rework") or
       before.get("resolved_keepouts") or {q["layer"] for q in grid}!={1,2} or
       len(grid)!=len(expected) or {(q["net"],q["layer"],q["name"]) for q in grid}!=expected):
    raise ValueError("selected precision copper stability requires new exact two-layer GND grid, unchanged routing and no optional rail/via/keepout edit")
  ev["native_copper_rules"]=[dict(id=i,value=o) for t,i,o in records(board,"PCB") if t=="RULE" and isinstance(i,str) and decode(i)[1] in ("COPPER","PLANE","SAFE")]
  ev.update(input_binding=old,action=action,regions=regions,pre_regions=before["totals"],source_binding=context.get("source_binding"))
  from power_copper import read_created_keepouts,native_keepout_violations,write_native_keepouts
  ev["resolved_keepouts"]=before["resolved_keepouts"];ev["power_proof"]=before["power_proof"]
  if before.get("copper_generation_guard"):ev["copper_generation_guard"]=before["copper_generation_guard"]
  if before.get("ground_generation_grid"):ev["ground_generation_grid"]=before["ground_generation_grid"]
  if before.get("domain_plan"):ev["domain_plan"]=before["domain_plan"]
  old_regions={i:o for t,i,o in records(board,"PCB") if t=="REGION"}
  dest=stage/"NativeWork";copy_project(idx.parent,dest,symlinks=False);candidate=dest/idx.name
  if binding(candidate)!=old:raise ValueError("copy mismatch")
  a=invoke(candidate,"inspect");ev["pre_gerber"]=save_gerber(a.pop("manufacture"),stage/"before-copper.zip")
  ev["pre_drc"]=a["drc"];ev["pre_native_netlist"]=sha(json.dumps(decode(a["netlist"]),sort_keys=True).encode())
  copper_base=idx
  baseline_cam=stage/"before-copper.zip"
  if policy.get("teardrop_allowed_nets"):
   try:
    copper_base,ev["via_trial"]=via_trial(idx,stage,policy,baseline_cam,a)
   except (ValueError,RuntimeError,OSError,KeyError,TypeError,ImportError,zipfile.BadZipFile) as exc:
    if binding(idx)!=old or binding(candidate)!=old:raise ValueError("via trial changed protected input") from exc
    ev["via_trial"]=dict(status="rejected",reason=str(exc))
    issues.append("过孔泪滴试验失败，保留原路线，不采用失败副本："+str(exc))
   if copper_base!=idx:
    baseline_cam=stage/"after-via.zip"
    copy_project(copper_base.parent,stage/"NativeWithVia",symlinks=False)
    candidate=stage/"NativeWithVia"/idx.name
    if binding(candidate)!=binding(copper_base):raise ValueError("via copy mismatch")
  progress("铺铜 2/3 · 在独立副本重建铜层")
  created_keepout_ids=write_native_keepouts(candidate,before["keepout_specs"]) if before["keepout_specs"] else []
  removed={}
  if trial:
   from rail_bank import editable,apply
   edit_board=inspect_project(candidate)[2]
   removed=editable(list(records(edit_board,'PCB')),before['power_proof'],policy,index)
   if subset is not None:removed={i:b for i,b in removed.items() if i in subset}
   ev['rail_trial']={'removed_lines':removed,'mode':'generated_rails_or_passive_return'}
   apply(edit_board,removed)
  result=invoke(candidate,action,regions)
  result["keepoutCreated"]=created_keepout_ids
  result["keepoutMethod"]="documented PROHIBIT record + native save/reopen"
  ev["native_operation"]=result
  if result["saved"] is not True or result["rebuilt"]<=0:raise ValueError("native copper create/rebuild failed")
  progress("铺铜 3/3 · 独立回读与制造层比对")
  # Independent close/reopen, fresh export and physical readback.
  candidate,ev["index_isolation"]=isolate_native_save(copper_base,candidate,stage/"CopperCandidate")
  _,after,cb,cp=inspect_project(candidate)
  checked_board=inspect_project(copper_base)[2]
  b=invoke(candidate,"inspect");ev["post_gerber"]=save_gerber(b.pop("manufacture"),post_cam)
  ev['post_ratlines']=b.get('rats')
  ev["post_drc"]=b["drc"];ev["post_native_netlist"]=sha(json.dumps(decode(b["netlist"]),sort_keys=True).encode())
  # Bind the actual failed trial before refusing it. Its CAM may identify a
  # strictly smaller repair subset, but never authorize the failed board.
  if binding(idx)!=old or binding(candidate)!=after:raise ValueError("source/reopened copy changed")
  ev["candidate_binding"]=after
  if trial:
   from rail_bank import capture_receipt
   ev["post_rail_capture"]=capture_receipt(candidate,ev["post_gerber"],ev["post_drc"],ev["post_ratlines"],ev["post_native_netlist"])
   if not isinstance(b.get('rats'),dict) or b['rats'].get('total')!=0 or b['rats'].get('items')!=[] or b['rats'].get('hasMore') is not False:raise ValueError('rail trial requires zero native ratlines')
  if ev["pre_native_netlist"]!=ev["post_native_netlist"]:
   # Distinct offline folders can change the editor session's projectId.
   # Require identical saved index, document identity, all other raw fields
   # and independently bound UID/footprint/pin maps before accepting it.
   from skill_teardrop_stage import compare_official
   ev["session_identity_proof"]=compare_official(idx,candidate,a["netlist"],b["netlist"])
  if binding(idx)!=old or binding(candidate)!=after:raise ValueError("source/reopened copy changed")
  ev["keepout_created"]=read_created_keepouts(candidate,before["keepout_specs"],result.get("keepoutCreated",[]),old_regions)
  new_ids=[r["id"] for r in ev["keepout_created"]]
  keepout_violations=native_keepout_violations(candidate,before["resolved_keepouts"])
  if keepout_violations:raise PowerGeometryError("new copper stage violates native keepout",keepout_violations)
  from rail_bank import receipt
  old_noncopper=live_noncopper(checked_board);new_noncopper=live_noncopper(cb,new_ids)+receipt(removed)
  if read(idx)["parts"]!=read(candidate)["parts"]:
   raise ValueError("non-copper geometry changed")
  if old_noncopper!=new_noncopper:
   # Narrowly witness native serialization of a single true-NC empty NET row.
   # No rail-trial/keepout/track-edit exception and no user-provided evidence.
   if context.get("inherited_import_changes_verified") is not None:raise ValueError("non-copper geometry changed")
   if trial or removed or copper_base!=idx:raise ValueError("non-copper geometry changed")
   args=dict(native_operation=result,pre_native=a,post_native=b,pre_gerber=ev["pre_gerber"],
             post_gerber=ev["post_gerber"],pre_path=baseline_cam,post_path=post_cam,started_ms=began_ms)
   if new_ids:
    from floating_keepout_serialization import begin
    empty_pending=begin(idx,candidate,old_noncopper,new_noncopper,context=context,
                        specs=before["keepout_specs"],ids=new_ids,**args)
   else:
    from empty_net_normalization import begin
    empty_pending=begin(idx,candidate,old_noncopper,new_noncopper,**args)
   ev["native_empty_net_normalization"]=empty_pending.facts
  if any(old[k]!=after.get(k) for k in old if k.startswith("sch/")):raise ValueError("schematic changed")
  try:post,_=region_model(cb)
  except ValueError as exc:
   if before["power_proof"] and "unresolved native copper/outline" in str(exc):
    ev["candidate_binding"]=after
    raw_regions=collect_regions(records(cb,"PCB"))
    ev["failed_native_regions"]=raw_regions["omitted"]
    ev["native_region_inventory"]=raw_regions["totals"]
    missing=raw_regions["omitted"]
    if not missing or any(x["category"]!="cached" or x["reason"]!="无缓存铜形" for x in missing):raise
    return dict(status="blocked",diagnostic_safe=False,issues=[str(exc)],evidence=ev,candidate_index=str(candidate),
      feedback=[dict(kind="retryable_geometry",source_stage="copper",message="Native pour left absent/unsupported cache shape; check priority and clearances",refs=[],nets=[v["net"] for v in before["power_proof"]],metrics={"native_omissions":raw_regions["omitted"]})])
   raise
  ev["post_regions"]=post["totals"];ev["post_drawn"]=post["drawn"]
  ev["candidate_binding"]=after
  defs=[p for p in post["objects"] if p["category"]=="pour"]
  caches=[p for p in post["objects"] if p["category"]=="cached"]
  if not defs or not caches or post["missing_cache"]:raise ValueError("saved native copper shapes missing")
  if action in ("create","augment"):
   old_pours={p["id"]:p for p in before["objects"] if p["category"]=="pour"}
   added_pours=[p for p in defs if p["id"] in result["created"]]
   if len(added_pours)!=len(regions) or {p["id"] for p in defs}!=set(old_pours)|set(result["created"]):raise ValueError("created pour ID/count policy changed")
   for p in added_pours:
    match=[q for q in regions if q["net"]==p["net"] and q["layer"]==p["layer"] and q["name"].casefold()==p["name"].casefold()]
    if len(match)!=1 or p["keep_island"] is not False:raise ValueError("created net/layer/island policy changed")
    q=match[0]
    actual=geom_commands(p["groups"][0]["paths"][0]);requested=geom_commands(path_commands(q["path"]))
    if actual.symmetric_difference(requested).area>.001 or actual.hausdorff_distance(requested)>.00002:raise ValueError("created pour polygon changed beyond native coordinate rounding")
    if before.get("rounded_outline"):
     from copper_generation_margin import outer_generation_region
     _,physical=region_model(cb)
     # Reread exact native rules/derived guard, not original policy estimate.
     from copper_generation_margin import derive as derive_generation_margin
     effective_guard,_=derive_generation_margin(idx,policy,binding(idx))
     guard=outer_generation_region(physical,effective_guard,rounded_outline=before["rounded_outline"])
     if not guard.covers(actual):raise ValueError("saved copper definition leaves actual rounded board inward edge guard")
    # Any new rectangular GND native-grid receipt must match the actual
    # saved definition exactly, not just the old tolerant preview check.
    grid_matches=[v for v in before.get("ground_generation_grid",[]) if (v["name"],v["layer"],v["net"])==(q["name"],q["layer"],q["net"])]
    if grid_matches:
     from ground_generation_grid import verify_saved
     if len(grid_matches)!=1 or p["ignored_paths"] or len(p["groups"])!=1 or len(p["groups"][0]["paths"])!=1:
      raise ValueError("ambiguous or multiple-contour generated GND native-grid receipt")
     verify_saved(p["groups"][0]["paths"][0],grid_matches[0])
    from power_witness_bank import verify_saved_witness
    verify_saved_witness(before['power_proof'],q,p,actual)
   from joint_native_banks import verify_saved_peers
   verify_saved_peers(before['power_proof'],added_pours,geom_commands)
   from peer_generation_margin import verify_saved as verify_saved_peer_margin
   margin=verify_saved_peer_margin(before['power_proof'],added_pours,geom_commands)
   if margin is not None:ev['peer_generation_margin_saved']=margin
   for p in defs:
    if p["id"] in old_pours and p["groups"]!=old_pours[p["id"]]["groups"]:raise ValueError("existing pour polygon changed")
  ev["saved_pours"]=[{k:p[k] for k in ("id","net","layer","keep_island","groups")} for p in defs]
  ev["actual_copper"]=[{"id":p["parent_id"],"layer":p["layer"],"net":p["net"],"path_count":p["paths_count"]} for p in caches]
  # An explicit native full-board check may be valid evidence but is not enough
  # to certify independent CAM island continuity and sensitive return safety.
  post_projection_binding={"design_files":after,"gerber_sha256":ev["post_gerber"]["sha256"]}
  pre_projection_binding=({"design_files":old,"gerber_sha256":ev["pre_gerber"]["sha256"]}
                          if copper_base==idx else None)
  try:
   if empty_pending is not None:
    from empty_net_normalization import finish
    ev["native_empty_net_normalization"],ev["cam"]=finish(empty_pending,policy=context.get("policy",{}),power_proof=before["power_proof"],resolved_keepouts=before["resolved_keepouts"])
   else:ev["cam"]=cam_compare(copper_base,candidate,baseline_cam,post_cam,context.get("policy",{}),before["power_proof"],before["resolved_keepouts"],
                               projection_bindings=(pre_projection_binding,post_projection_binding))
  except (OSError,ValueError,KeyError,TypeError,ImportError,RuntimeError) as exc:
   if empty_pending is not None:raise ValueError("empty NET normalization requires independent current CAM: "+str(exc)) from exc
   if str(exc).startswith("probe/native named net mismatch: "):
    # Advisory sidecar only. Always retain the original error below.
    try:
     from cam_probe_identity import capture_pair
     if Path(baseline_cam).resolve()!=Path(ev["pre_gerber"]["path"]).resolve():raise ValueError("different baseline artwork")
     ev["raw_probe_name_review"]=capture_pair(copper_base,candidate,ev["pre_gerber"],ev["post_gerber"],policy,
         context["baseline_index"],context["native_baseline"]["native_authority"],a["netlist"],b["netlist"])
    except (OSError,ValueError,KeyError,TypeError,ImportError,RuntimeError,ArithmeticError,AttributeError) as why:
     ev["raw_probe_name_review"]={"status":"insufficient_independent_evidence","reason":str(why),"raw_name_gate":"blocked","release_authorized":False}
   issues.append("独立CAM铜形/连通严格复核失败："+str(exc))
  else:
   cr=ev["cam"]["after"]
   if cr["shorts"] or cr["splits"] or cr["ground_root_count"]!=1:issues.append("独立CAM发现异网相连/未连或GND不连续")
   if any(d["outside_allowed_mm2"]>.005 or d["added_orphan_mm2"]>.005 or d["added_unapproved_mm2"]>.005 or d["removed_protected_mm2"]>.005 for d in cr["delta"].values()):issues.append("独立CAM发现新增铜范围、孤岛、网别或旧铜缺失问题")
   if any(float(v)>.005 for v in cr["orphan_area_mm2"].values()):issues.append("独立CAM发现残留孤岛")
   if action=="create" and sum(d["added_mm2"] for d in cr["delta"].values())<.005:issues.append("无真实Gerber新增铜")
   failures=[v for v in cr.get("power_regions",[]) if v["status"]!="geometry_supported"]
   keepout_failures=[v for v in cr.get("keepout_actual",[]) if v["status"]!="geometry_supported"]
   if failures or keepout_failures:
    issues.append("Power copper/keepout actual CAM needs correction")
    ev["geometry_feedback"]=[*failures,*keepout_failures]
   if all(v["keep_island"] is False for v in defs) and not [x for x in issues if not x.startswith("过孔泪滴试验失败")] and b["drc"].get("state")=="passed" and b["drc"].get("totalCount")==0 and b["drc"].get("failedItems")==0:diagnostic_safe=True
  if ev.get("via_trial",{}).get("status")=="no_eligible_contact":issues.append("未找到满足条件的泪滴接入点")
  if trial and diagnostic_safe:
   # Verify former centreline coverage on the correct manufactured net,
   # and keep removed routes in the projection denominator.
   from shapely.geometry import LineString
   _,outline=region_model(cb)
   _,_,ground,_,mapped=cam_capture(candidate,post_cam,policy,outline,include_nets=True,
                                     projection_binding=post_projection_binding)
   from rail_bank import project_removed_paths
   project_removed_paths(cr["reference_projection"],removed,mapped,ground)
   ev['rail_trial']['same_net_copper_verified']=True
  if selected_precision:
   if not diagnostic_safe or empty_pending is not None or not isinstance(b.get("rats"),dict) or b["rats"].get("total")!=0 or b["rats"].get("items")!=[] or b["rats"].get("hasMore") is not False:
    raise ValueError("selected precision initial create has no clean native graph/DRC/flyline evidence for one rebuild")
   from local_stage_progress import checkpoint
   checkpoint('initial-cam',(post_cam,ev["post_gerber"]["sha256"]),(baseline_cam,ev["pre_gerber"]["sha256"]))
   from copper_initial_stability import stabilize
   stable=ev["initial_copper_stability"]=dict(first_creation_native_drc=ev["post_drc"],
       first_creation_native_netlist=ev["post_native_netlist"],first_creation_ratlines=ev["post_ratlines"],
       first_creation_legacy=ev["post_gerber"],first_creation_graph=ev["cam"],
       first_creation_index_isolation=ev["index_isolation"],first_creation_session_identity_proof=ev.get("session_identity_proof"),
       first_creation_post_regions=ev["post_regions"],first_creation_post_drawn=ev["post_drawn"],
       first_creation_saved_pours=ev["saved_pours"],first_creation_actual_copper=ev["actual_copper"])
   candidate,after,entry,comparison,report,layout_netlist=stabilize(
       candidate,stage,policy,context["precision_cam_scope"]["capability"],idx,baseline_cam,pre_projection_binding,
       post_cam,ev["post_gerber"]["sha256"],before["power_proof"],before["resolved_keepouts"],stable)
   post_cam=Path(entry["path"])
   b=dict(drc=report["results"]["pcb"],rats=report["raw_flylines"],netlist=layout_netlist)
   ev.update(candidate_binding=after,post_gerber=entry,cam=comparison,post_drc=b["drc"],post_ratlines=b["rats"],
             post_native_netlist=sha(json.dumps(decode(layout_netlist),sort_keys=True).encode()))
   ev.pop("session_identity_proof",None)
   if ev["pre_native_netlist"]!=ev["post_native_netlist"]:
    from skill_teardrop_stage import compare_official
    ev["session_identity_proof"]=compare_official(idx,candidate,a["netlist"],layout_netlist)
   _,_,cb,_=inspect_project(candidate)
   post,_=region_model(cb)
   defs=[p for p in post["objects"] if p["category"]=="pour"]
   caches=[p for p in post["objects"] if p["category"]=="cached"]
   ev.update(post_regions=post["totals"],post_drawn=post["drawn"],
       saved_pours=[{k:p[k] for k in ("id","net","layer","keep_island","groups")} for p in defs],
       actual_copper=[{"id":p["parent_id"],"layer":p["layer"],"net":p["net"],"path_count":p["paths_count"]} for p in caches])
   from copper_initial_stability import verify_grid
   first_board=inspect_project(Path(stable["first"]["candidate"]))[2]
   first_grid_ids=verify_grid(first_board,ev["ground_generation_grid"],created_ids=result["created"])
   verify_grid(cb,ev["ground_generation_grid"],created_ids=result["created"],expected_ids=first_grid_ids)
   if binding(idx)!=old or binding(candidate)!=after:raise ValueError("source or stable candidate changed")
   post_projection_binding={"design_files":after,"gerber_sha256":entry["sha256"]}
   cr=ev["cam"]["after"]
  if diagnostic_safe:
   projection=ev["cam"]["after"]["reference_projection"]
   gaps={k:row["uncovered_mm"] for k,row in projection.items() if row["uncovered_mm"]>.005 or not row["length_mm"]}
   if gaps:issues.append("关键网络未完全覆盖对侧地铜或缺失实走证据 "+str(gaps))
   if policy.get("power_copper_plan"):
    try:
     from pour_return_diagnostic import audit as pour_return_audit
     ev["pour_return_diagnostic"]=pour_return_audit(candidate,post_cam,policy,after,ev["post_gerber"]["sha256"])
    except (ValueError,TypeError,KeyError,OSError,RuntimeError,ImportError,zipfile.BadZipFile) as exc:
     ev["pour_return_diagnostic"]=dict(status="blocked",electrical_return_verified=False,release_authorized=False,reason=str(exc),
      feedback=[dict(kind="evidence_blocker",source_stage="copper",message="Power copper terminal/return diagnostic unavailable: "+str(exc),refs=[],nets=[],metrics={})])
   ev["thermal_review"]={"state":"needs_review","geometry_checked":True,
      "unverified":["actual load current and temperature rise","thermal pad copper neck and return current under load"]}
   issues.append("已核对制造铜、孔和连通性，缺少热焊盘载流、温升及实际回流工程复核，不能签收")
  if b["drc"].get("state")!="passed" or b["drc"].get("totalCount")!=0:issues.append("原生DRC仍有问题")
  feedback=[]
  for v in ev.get("geometry_feedback",[]):
   feedback.append(dict(kind=v.get("status","retryable_geometry"),source_stage="copper",message="Actual CAM power neck/keepout does not satisfy policy",refs=[v["ref"]] if "ref" in v else sorted({a["ref"] for a in v.get("anchors",[]) if "ref" in a}),nets=[v["net"]] if "net" in v else [],metrics=v))
  if diagnostic_safe:
   feedback.extend(ev.get("pour_return_diagnostic",{}).get("feedback",[]))
   feedback.append(dict(kind="evidence_blocker",source_stage="copper",message="Current rating, copper thickness, actual temperature rise and return-path confirmation unavailable",refs=[],nets=[],metrics={"geometry_supported":True}))
  return dict(status="needs_review",diagnostic_safe=diagnostic_safe,issues=issues,evidence=ev,candidate_index=str(candidate),feedback=feedback)
 except JointBankHold as e:
  issues.append(str(e));ev['peer_bank_write_blockers']=e.findings
  return dict(status='blocked',diagnostic_safe=False,issues=issues,evidence=ev,feedback=e.findings)
 except PowerGeometryError as e:
  issues.append(str(e));ev["keepout_violations"]=e.violations
  return dict(status="blocked",diagnostic_safe=False,issues=issues,evidence=ev,feedback=[
   dict(kind="retryable_geometry",source_stage="copper",message=str(e),refs=[v["ref"]],nets=[v["net"]] if v.get("net") else [],metrics=v) for v in e.violations])
 except (OSError,ValueError,KeyError,TypeError,RuntimeError,ImportError,LookupError,zipfile.BadZipFile) as e:
  issues.append(str(e));return dict(status="blocked",diagnostic_safe=False,issues=issues,evidence=ev,feedback=[
   dict(kind="evidence_blocker",source_stage="copper",message=str(e),refs=[],nets=[],metrics={})])


def _normal_copper(index,context):
    from rail_bank import eligible
    history=context.get('previous') or []
    origin=context.get('source_index')
    policy=context.get('policy',{})
    if not eligible(index,context):return _run(index,context)
    folder=Path(context['stage_dir'])/'RailTrial'
    folder.mkdir()
    result=_run(index,dict(context,stage_dir=folder),True)
    proof=result.get('evidence',{}).get('rail_trial',{})
    if result.get('diagnostic_safe') and proof.get('same_net_copper_verified'):
        return result
    if binding(index)!=history[-1]['output_binding'] or binding(origin)!=context['source_binding']:
        raise ValueError('protected input changed during rail trial')
    # A lost thermal or anchor invalidates the bulk edit. Select only
    # physically covered individual lines from that failed manufacturing trial.
    retry=None
    try:
        from rail_bank import surviving,capture_receipt
        work=folder/'CopperCandidate'/Path(index).name
        evidence=result.get('evidence',{})
        entry=evidence.get('post_gerber',{})
        archive=folder/'after-copper.zip'
        if (evidence.get('candidate_binding')!=binding(work) or Path(entry.get('path','')).resolve()!=archive.resolve()
                or sha(archive.read_bytes())!=entry.get('sha256')
                or evidence.get('post_rail_capture')!=capture_receipt(work,entry,evidence['post_drc'],evidence['post_ratlines'],evidence['post_native_netlist'])):raise ValueError('failed rail trial lacks bound manufacturing capture')
        _,_,board,_=inspect_project(work)
        _,outline=region_model(board)
        _,_,_,_,mapped=cam_capture(work,archive,policy,outline,include_nets=True)
        edits=proof.get('removed_lines',{})
        subset=surviving(edits,mapped)
        if 0<len(subset)<len(edits):
            new=folder.parent/'RailRepair'
            new.mkdir()
            retry=_run(index,dict(context,stage_dir=new),True,subset)
            retry['evidence']['restored_lines']=sorted(set(edits)-subset)
            retry['evidence']['initial_issues']=result['issues']
            retry['evidence']['initial_rail_capture']=evidence['post_rail_capture']
            if retry.get('diagnostic_safe') and retry['evidence'].get('rail_trial',{}).get('same_net_copper_verified'):return retry
    except (OSError,KeyError,ValueError,RuntimeError,TypeError,zipfile.BadZipFile) as exc:
        retry={'issues':[str(exc)]}
    if binding(index)!=history[-1]['output_binding'] or binding(origin)!=context['source_binding']:
        raise ValueError('protected input changed during repair')
    fallback=_run(index,context)
    fallback['evidence']['repair_issues']=(retry or {}).get('issues',[])
    fallback['evidence']['rail_fallback']={'reason':result.get('issues',[]),'attempted':sorted(proof.get('removed_lines',{})),'initial_rail_capture':result.get('evidence',{}).get('post_rail_capture')}
    return fallback


def run(index,context):
    """The standard copper stage; optional explicitly authorized GND ECO."""
    policy=context.get('policy',{})
    from precision_cam_scope import enabled as precision_enabled
    try:
        selected=precision_enabled(context,index)
    except (ValueError,TypeError,OSError,KeyError,RuntimeError) as exc:
        return dict(status="blocked",diagnostic_safe=False,issues=[str(exc)],evidence={},
                    feedback=[dict(kind="evidence_blocker",source_stage="copper",message=str(exc),refs=[],nets=[],metrics={})])
    if selected:
        # Selected precision cannot enter optional route-deleting/ground
        # via repair and then silently fall back to an old copper candidate.
        from rail_bank import eligible
        if policy.get("route_engine")=="local" and eligible(index,context):
            reason="selected precision initial stability does not authorize optional rail-trial route removal"
            return dict(status="blocked",diagnostic_safe=False,issues=[reason],evidence={},
                        feedback=[dict(kind="evidence_blocker",source_stage="copper",message=reason,refs=[],nets=[],metrics={})])
        return _run(index,context)
    if 'ground_via_rework' not in policy:
        return _normal_copper(index,context)
    from via_neck_stage import rework,validate
    validate(policy,context['source_index'])
    baseline=_normal_copper(index,context)
    return rework(index,context,baseline)
