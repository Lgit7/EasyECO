"""Strict CAM proof for source-bound zero-pin component NPTH locators.
The declared locator is mechanical; no plated graph edge, pad or probe is skipped.
Actual non-plated drills and independently composed both-layer material must agree.
"""
import hashlib,math,re
from itertools import groupby
from pathlib import PurePosixPath
from shapely import union_all
from shapely.geometry import Point,LineString,Polygon
from copper_generation_margin import _native_safe_bound
from mechanical_copper import drill_parse

MM=.0254
TOL_MM=.004
NPTH='Drill_NPTH_Through.DRL'
PTH='Drill_PTH_Through.DRL'
VIAS='Drill_PTH_Through_Via.DRL'
LAYERS={1:'Gerber_TopLayer.GTL',2:'Gerber_BottomLayer.GBL'}

def require(ok,message):
    if not ok:raise ValueError("component NPTH: "+message)

def locator_inventory(index,parts=None):
    # The unchanged electrical-only path has no candidate zero-pin
    # component. Only skip when the caller just read the complete model.
    if parts is not None and all(p.get("pins") for p in parts.values()):
        return {}
    # Always re-read the actual embedded zero-pin footprint and locked native
    # identity from the shared schematic/PCB locator verifier.
    from mechanical_locator import locators
    return locators(index)

def number(v):
    return type(v) in (float,int) and math.isfinite(v)

def _drill_container_identity(raw,expected):
    """Do not interpret a contradictory plating marker or overwritten tool.
    Validate before the existing decimal/slot parser; no geometry tolerance
    or drill coordinate matching rules are changed.
    """
    lines=raw.decode("ascii").splitlines()
    marker=";TYPE="+expected
    types=[v for v in lines if re.match(r"^\s*;\s*TYPE",v,re.I)]
    require(bool(lines) and lines[0]==marker and types==[marker],
            "NON_PLATED drill grammar or plated TYPE identity ambiguous")
    # An exact observed absolute metric program, not a permissive sequence
    # of individually recognized commands. In particular, M30 terminates
    # the program; the old FS45 reader must never process holes after it.
    commands=[v for v in lines if v.strip() and not v.startswith(";")]
    units={"METRIC,LZ,0000.00000"}
    if expected=="PLATED":units.add("METRIC,LZ,0000.000000")
    require(len(commands)>=8 and commands[0]=="M48" and commands[1] in units
            and all(commands.count(v)==1 for v in ("M48",commands[1],"%","G05","G90","M30"))
            and commands[-1]=="M30","ambiguous drill program header, units or termination")
    header=commands.index("%");tools={}
    require(header>2 and commands[header+1:header+3]==["G05","G90"]
            and header+3<len(commands)-1,"ambiguous absolute round drill mode or empty program")
    # Numeric tool ID identity is independent of a redundant leading zero.
    # This prevents both identical and conflicting repeated assignments,
    # including T01/T1 aliases that the legacy parser otherwise separates.
    for line in commands[2:header]:
        m=re.fullmatch(r"T(\d+)C(\d+\.\d+)",line)
        require(m is not None,"invalid drill tool definition")
        ident=int(m[1]);diam=float(m[2])
        require(ident>0 and ident not in tools and math.isfinite(diam) and diam>0,
                "invalid or repeated drill tool definition")
        tools[ident]=diam
    for line in commands[header+3:-1]:
        if re.match(r"^\s*T\s*\d+\s*C",line,re.I):
            raise ValueError("component NPTH: drill tool definition outside header")
        # Coordinate, tool selection and supported G85 slots are still
        # parsed and geometrically matched by the unchanged strict callers.
        require(not re.match(r"^METRIC",line,re.I),"ambiguous units in drill body")
    require(bool(tools),"missing positive drill tool table")

def archive_members(z):
    allnames=z.namelist()
    require(len(allnames)==len(set(allnames)),"duplicate manufacturing archive member")
    drillnames=[]
    for n in allnames:
        p=PurePosixPath(n)
        require(not p.is_absolute() and '..' not in p.parts and '\\' not in n,
                "ambiguous manufacturing member path")
        suffix=p.suffix.lower()
        if suffix in ('.drl','.xln') or (suffix=='.txt' and any(x in p.name.lower() for x in ('drill','pth','npth'))):
            drillnames.append(n)
    require(len(drillnames)==len(set(drillnames)) and
            set(drillnames)<= {PTH,VIAS,NPTH} and PTH in drillnames,
            "unknown or aliased drill member")
    for name in drillnames:
        _drill_container_identity(z.read(name),"NON_PLATED" if name==NPTH else "PLATED")
    return set(drillnames)

def padmap_locators(index,padmap):
    loc=locator_inventory(index)
    if not loc:return loc
    found={}
    for item in padmap:
        r=item.get("ref")
        if r in loc:
            require(r not in found and item.get("id")==loc[r]["component_id"] and item.get("pads")==[],
                    "native mechanical component missing identity or contains an electrical pad")
            found[r]=item
    require(set(found)==set(loc),"native pad map omits a mechanical component")
    return loc

def _bound_composition(raw,objects):
    """Return nominal material and conservative upper material envelope.

    Reuse the exact rounded-outline parser bounds: endpoint/chord allowance
    0.0035 mm and q=32 circular aperture tessellation error bounded by the
    full parsed object's extent. Positive objects are enlarged; subtractive
    objects remove only their contracted, provably interior material.
    """
    text=raw.decode("ascii")
    fs=re.findall(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%",text)
    require(len(fs)==1 and fs[0][:2]==fs[0][2:],"unknown Gerber coordinate format")
    unit=10**-int(fs[0][1])
    require(all(abs(int(v))*unit<=10000 for v in re.findall(r"[IJ]([+-]?\d+)",text)),
            "unbounded actual Gerber arc offset")
    nominal=Polygon();upper=Polygon();n=0
    for dark,group in groupby(objects,key=lambda row:row[0]):
        originals=[];guarded=[]
        for _,g in group:
            require(g.is_valid and not g.is_empty,"invalid actual Gerber shape")
            x,y,u,v=g.bounds;extent=max(u-x,v-y)
            require(number(extent) and extent>0,"invalid Gerber positive extent")
            # Enlarge the reserve slightly for the second buffering step's
            # own polygon tessellation/numerical tolerance.
            reserve=(.0035+extent*(1-math.cos(math.pi/128)))*1.01+.000001
            originals.append(g);guarded.append(g.buffer(reserve if dark else -reserve,quad_segs=64));n+=1
        orig=union_all(originals);safe=union_all(guarded)
        nominal=nominal.union(orig) if dark else nominal.difference(orig)
        upper=upper.union(safe) if dark else upper.difference(safe)
    require(n>0 and nominal.is_valid and not nominal.is_empty and upper.is_valid and not upper.is_empty
            and nominal.difference(upper).is_empty,"invalid/constrained upper copper material proof")
    return nominal,upper

def _match_drills(loc,actual,plated,slots,outline):
    require(len(actual)==len(loc),"actual NON_PLATED drill count differs")
    remaining=list(actual);matched={}
    for r,v in sorted(loc.items()):
        c=v.get("center_mil");d=v.get("diameter_mil")
        require(v.get("ref")==r and v.get("locked") is True and
                isinstance(c,(tuple,list)) and len(c)==2 and all(number(x) for x in c)
                and number(d) and d>0,"unverified/unsupported working locator identity")
        x,y=(a*MM for a in c);diam=d*MM
        candidates=[i for i,(u,w,b) in enumerate(remaining)
                    if math.hypot(u-x,w-y)<TOL_MM and abs(b-diam)<TOL_MM]
        require(len(candidates)==1,"missing, ambiguous or wrong-size native NON_PLATED drill "+r)
        hole=remaining.pop(candidates[0]);a,b,diam_actual=hole
        point=Point(a,b);radius=diam_actual/2
        require(outline.covers(point) and point.distance(outline.boundary)>radius,
                "actual NON_PLATED opening leaves native physical contour")
        require(all(math.hypot(a-u,b-v)>(diam_actual+w)/2 for u,v,w in plated),
                "NON_PLATED opening duplicates or overlaps a plated round drill")
        require(all(point.distance(LineString([s,t]))>(diam_actual+w)/2 for s,t,w in slots),
                "NON_PLATED opening overlaps a plated slot")
        require(all(math.hypot(a-u,b-v)>(diam_actual+w)/2 for u,v,w in matched.values()),
                "NON_PLATED openings overlap")
        matched[r]=hole
    require(not remaining,"unmapped NON_PLATED opening")
    return matched

def verify(index,rows,outline,z,copper,parser,policy,*,standalone=False):
    loc=locator_inventory(index)
    if not loc:
        return {}
    require(not standalone,"combined standalone and component NPTH needs its own complete proof")
    require(set(copper)==set(LAYERS),"unsupported component NPTH copper layer inventory")
    members=archive_members(z)
    require(NPTH in members,"separate actual NON_PLATED drill absent")
    rawnpth=z.read(NPTH);holes=drill_parse(rawnpth)
    from skill_copper_stage import drill_points
    slots=[];primary=z.read(PTH);plated=drill_points(primary,slots)
    if VIAS in members:
        secondary_slots=[];secondary=drill_points(z.read(VIAS),secondary_slots)
        require(not secondary_slots and set(secondary)<=set(plated),
                "supplemental via drill inventory differs from primary")
    matched=_match_drills(loc,holes,plated,slots,outline)
    native,profiles,selectors=_native_safe_bound(rows)
    requested=policy.get("clearance_mil",0)
    require(number(requested) and requested>=0,"invalid requested copper clearance")
    threshold=max(float(native),requested*MM)
    require(threshold>0,"no positive actual native spacing threshold")
    layers={}
    for layer,member in LAYERS.items():
        raw=z.read(member);nominal,upper=_bound_composition(raw,parser.parse(raw))
        require(nominal.equals(copper[layer]),"actual composed copper differs from graph input")
        layers[layer]=(nominal,upper,hashlib.sha256(raw).hexdigest())
    receipts=[]
    for r,(x,y,d) in sorted(matched.items()):
        v=loc[r];point=Point(x,y);radius=d/2;clear={}
        for layer,(nominal,upper,member_sha) in layers.items():
            # Point-to-material distance minus actual circular drill radius is
            # the exact radial separation; no polygonized aperture shortcut.
            actual=point.distance(nominal)-radius
            lower=point.distance(upper)-radius
            require(number(actual) and number(lower) and lower>0 and lower>=threshold,
                    "actual hole-edge copper clearance not proven "+r+" layer "+str(layer)+": "+str(lower)+" mm < "+str(threshold)+" mm")
            require(lower<=actual+1e-10,"inconsistent conservative copper distance")
            clear[str(layer)]={"hole_edge_clearance_mm":actual,"conservative_lower_mm":lower,
                               "required_mm":threshold,"actual_copper_member_sha256":member_sha}
        receipts.append({"ref":r,"component_id":v["component_id"],"uid":v["uid"],"footprint":v["footprint"],
                         "atom_id":v["atom_id"],"drill_mm":[x,y,d],"layers":clear})
    return dict(method="source-bound component NPTH, actual round drill bijection and conservative dark/clear material",
                holes=receipts,native_safe_max_mm=float(native),policy_clearance_mm=requested*MM,
                native_safe_profiles=profiles,selector_rules=selectors,
                drill_member_sha256=hashlib.sha256(rawnpth).hexdigest(),
                main_plated_round_count=len(plated),main_plated_slot_count=len(slots),
                conductive_graph_edges_from_npth=0)


def planned_keepouts(index,rows,outline,policy,other,resolved_parts=None):
    """Prospective native rectangles enclose each actual circular opening,
    rule clearance and a positive grid/geometry reserve on both copper faces.
    No copper, layout, or drill data is edited here.
    """
    from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
    from shapely.geometry import box
    parts=resolved_parts
    loc=locator_inventory(index,parts=parts)
    if not loc:return []
    require(outline.is_valid and not outline.is_empty,"unknown physical contour")
    native,profiles,selectors=_native_safe_bound(rows)
    requested=policy.get("clearance_mil",0)
    require(number(requested) and requested>=0,"invalid requested copper clearance")
    threshold=max(float(native),requested*MM)
    require(threshold>0,"no positive mechanical copper spacing rule")
    x0,y0,x1,y1=outline.bounds
    extent=max(x1-x0,y1-y0)
    # Above the conservative per-object Gerber envelope for any board-sized
    # shape, plus native coordinate quantization and finite geometry reserve.
    reserve=max(.025,(.0035+extent*(1-math.cos(math.pi/128)))*1.01+.005)
    grid=Decimal("0.0001");scale=Decimal("0.0254")
    def bound_mm(value,mode):
        return float((Decimal(str(value))/scale).quantize(grid,rounding=mode)*scale)
    out=[];seen=set()
    for r,v in sorted(loc.items()):
        c=v.get("center_mil");d=v.get("diameter_mil")
        require(v.get("ref")==r and v.get("locked") is True and isinstance(c,(list,tuple))
                and len(c)==2 and all(number(a) for a in c) and number(d) and d>0,
                "working mechanical locator identity missing")
        x,y=(a*MM for a in c);radius=d*MM/2+threshold+reserve
        bounds=[bound_mm(x-radius,ROUND_FLOOR),bound_mm(y-radius,ROUND_FLOOR),
                bound_mm(x+radius,ROUND_CEILING),bound_mm(y+radius,ROUND_CEILING)]
        rect=box(*bounds)
        require(outline.covers(rect),"mechanical copper guard cannot fit board "+r)
        for l in (1,2):
            require((r,l) not in seen,"duplicate mechanical guard")
            seen.add((r,l))
            # Same-layer locator rectangles cannot overlap another generated
            # locator or the separate requested component/L1 exclusion.
            for k in [*other,*out]:
                require(not (k["layer"]==l and (k["ref"]==r or rect.intersects(box(*k["bounds_mm"])))),
                        "mechanical copper guard overlaps an existing planned exclusion "+r)
            out.append(dict(ref=r,layer=l,layers=[l],flags=["TRACK","VIA","POUR","FILL"],
                bounds_mm=bounds,geometry="component_npth_guard",footprint=v["footprint"],
                evidence="source-bound mechanical locator; actual native drill proof remains mandatory",
                rationale="native round hole radius plus actual SAFE clearance and positive quantization reserve",
                native_clearance_mm=float(native),clearance_required_mm=threshold,positive_reserve_mm=reserve,
                locator_uid=v["uid"],locator_atom_id=v["atom_id"]))
    require(len(out)==2*len(loc),"incomplete mechanical guard ownership")
    return out
