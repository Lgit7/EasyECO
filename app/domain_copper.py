"""Strict separate reference-ground zone policy and actual CAM proof.

Only explicit disjoint native-locked rectangular domain barriers on both
surface layers. Never infer electrical isolation ratings or combine grounds.
"""
import math
from shapely.geometry import box, Polygon, LineString
from shapely.ops import unary_union
from native import read, records
from pcb_review import inspect_project

MM=.0254
def fail(ok,msg):
    if not ok: raise ValueError(msg)
def rect(v):
    fail(isinstance(v,list) and len(v)==4 and all(type(x) in (int,float) and math.isfinite(x) for x in v) and v[0]<v[2] and v[1]<v[3],"invalid domain rectangle")
    return box(*v)
def close(a,b):
    return a.symmetric_difference(b).area<1e-6 and a.hausdorff_distance(b)<1e-6
def build(index,policy,model,outline,geom_commands,*,allow_pours=False):
    grounds=policy.get("ground_nets")
    fail(isinstance(grounds,list) and len(grounds)>1 and len(set(grounds))==len(grounds) and "GND" in grounds,"explicit distinct ground nets with GND required")
    fail(not policy.get("power_copper_plan") and not policy.get("copper_plan"),"multi-domain copper cannot silently combine with a separate power/ground plan")
    fail(set(model["copper_layers"])=={1,2} and outline.equals(box(*outline.bounds)),"domain plan supports exact two-layer rectangle only")
    edge=policy.get("edge_mm")
    fail(type(edge) in (int,float) and math.isfinite(edge) and .3<=edge<=3,"explicit safe domain margin required")
    known={n for p in read(index)["parts"].values() for n in p["pins"].values() if n}
    zones=policy.get("zones"); fail(isinstance(zones,list) and len(zones)==len(grounds),"one explicit zone per separate reference required")
    domains={}; netref={}
    for zone in zones:
        fail(isinstance(zone,dict) and zone.get("kind")=="allowed_zone" and zone.get("layers")==[1,2] and isinstance(zone.get("label"),str) and zone["label"].strip(),"unsupported domain zone")
        nets=zone.get("nets");fail(isinstance(nets,list) and len(nets)==len(set(nets)) and set(nets)<=known,"invalid domain nets")
        match=set(nets)&set(grounds);fail(len(match)==1,"each domain zone must identify exactly one ground")
        g=next(iter(match));fail(g not in domains and not set(nets)&set(netref),"duplicate domain ownership")
        shape=rect(zone["rect_mm"]);fail(outline.covers(shape),"domain zone outside source board")
        fail(all(x["shape"].intersection(shape).area<=1e-8 and x["shape"].distance(shape)>0 for x in domains.values()),"domain reference zones overlap or touch")
        inner=shape.buffer(-edge,join_style=2)
        fail(not inner.is_empty and inner.geom_type=="Polygon" and not inner.interiors and inner.area>=4,"domain inset has no supported region")
        domains[g]=dict(shape=shape,inner=inner,nets=list(nets))
        netref.update({n:g for n in nets})
    fail(set(domains)==set(grounds) and set(netref)==known,"incomplete actual net ownership")
    plans=policy.get("mechanical_keepouts");fail(isinstance(plans,list) and bool(plans),"explicit physical domain barriers missing")
    declared=[]
    for row in plans:
        fail(row.get("kind")=="keepout" and row.get("layers")==[1,2] and isinstance(row.get("label"),str) and row["label"].strip(),"unsupported domain barrier declaration")
        a=rect(row["rect_mm"]);fail(outline.covers(a),"domain barrier outside board")
        fail(all(a.intersection(x["shape"]).area<=1e-8 for x in domains.values()),"domain barrier overlaps assigned zone")
        declared.append(a)
    fail(len({a.wkb for a in declared})==len(declared),"duplicate domain barriers")
    expected=[(l,a) for l in (1,2) for a in declared]; actual=[]
    defs={o["id"]:o for o in model["objects"] if o["category"]=="pour"}
    seen_cache=set()
    for obj in model["objects"]:
        if allow_pours and obj["category"] in ("pour","cached"):
            fail(obj.get("net") in domains and obj.get("layer") in (1,2),"foreign domain pour/cache")
            if obj["category"]=="pour":
                fail(obj.get("ignored_paths")==0 and obj.get("keep_island") is False,"unsupported domain pour or island retention")
            else:
                # Cached object schema is distinct from the parent definition:
                # it has paths_count/parent_id, no ignored_paths field.
                parent_id=obj.get("parent_id"); parent=defs.get(parent_id)
                fail(obj.get("source_type")=="POURED" and parent is not None and
                    parent_id not in seen_cache and
                    obj.get("net")==parent["net"] and obj.get("layer")==parent["layer"] and obj.get("name")==parent.get("name") and
                    type(obj.get("paths_count")) is int and obj["paths_count"]>0 and
                    type(obj.get("group_count")) is int and obj["group_count"]>0 and
                    isinstance(obj.get("groups"),list) and len(obj["groups"])==obj["group_count"] and
                    all(isinstance(g,dict) and isinstance(g.get("paths"),list) and bool(g["paths"]) for g in obj["groups"]) and
                    sum(len(g["paths"]) for g in obj["groups"])==obj["paths_count"],
                    "unsupported or unbound domain cached polygon")
                seen_cache.add(parent_id)
            continue
        fail(obj["category"]=="keepout" and obj["source_type"]=="REGION" and obj.get("locked") and
             set(obj.get("prohibit_types",[]))=={"TRACK","VIA","COPPER","FILL"} and obj.get("ignored_paths")==0 and
             not obj.get("net") and obj.get("layer") in (1,2),"unsupported existing geometry in domain plan")
        groups=obj.get("groups",[]);fail(len(groups)==1 and len(groups[0].get("paths",[]))==1,"complex domain barrier geometry")
        shape=geom_commands(groups[0]["paths"][0]); matches=[i for i,(l,a) in enumerate(expected) if l==obj["layer"] and close(a,shape)]
        fail(len(matches)==1,"actual locked barrier does not match declared zone separation")
        actual.append((matches[0],obj["id"]))
    fail(len(actual)==len(expected) and len(set(x[0] for x in actual))==len(expected),"missing or duplicated actual domain barrier")
    if allow_pours:
        fail(bool(defs) and set(defs)==seen_cache and not model.get("missing_cache") and not model.get("omitted"),"domain pour/cache definition coverage incomplete")
    regions=[]
    for layer in (1,2):
        for i,(net,d) in enumerate(sorted(domains.items()),1):
            pts=list(d["inner"].exterior.coords)
            path=[pts[0][0]/MM,pts[0][1]/MM,"L"]+[v/MM for pt in pts[1:] for v in pt]
            regions.append(dict(net=net,layer=layer,path=path,name=f"EasyECO_DOMAIN_{net}_{layer}",priority=i,lineWidth=10))
    if allow_pours:
        expected={(r["net"],r["layer"],r["name"].casefold()) for r in regions}
        observed={(r["net"],r["layer"],r.get("name","").casefold()) for r in defs.values()}
        fail(len(defs)==len(expected) and expected==observed,"missing or foreign domain pour definition")
        for r in defs.values():
            groups=r.get("groups",[])
            fail(len(groups)==1 and len(groups[0].get("paths",[]))==1,"unsupported domain pour contour")
            actual_shape=geom_commands(groups[0]["paths"][0]);desired=domains[r["net"]]["inner"]
            fail(actual_shape.symmetric_difference(desired).area<=.001 and actual_shape.hausdorff_distance(desired)<=.00002,
                 "domain pour polygon changed beyond native coordinate rounding")
    return domains,netref,declared,regions,{str(i):v for i,v in actual}

def projection(index,crit,netref,mapped):
    from collections import defaultdict
    _,_,board,_=inspect_project(index); rows=list(records(board,"PCB")); result={}
    for net in crit:
        if net not in netref:raise ValueError("unknown critical net domain")
        ref=netref[net]; lengths=[];cover=[]
        for t,i,o in rows:
            if t=="ARC" and o and o.get("netName")==net:
                raise ValueError("actual domain critical ARC needs independent curve projection: "+net)
            if t!="LINE" or not o or o.get("netName")!=net:continue
            fail(o.get("layerId") in (1,2),"unsupported domain critical route layer")
            path=LineString([(o["startX"]*MM,o["startY"]*MM),(o["endX"]*MM,o["endY"]*MM)])
            lengths.append(path.length);cover.append(path.intersection(mapped[(ref,3-o["layerId"])]).length)
        total=sum(lengths); supported=sum(cover)
        result[net]=dict(reference_ground=ref,length_mm=total,opposite_ground_projection_mm=supported,uncovered_mm=max(0,total-supported),path_basis="native LINE same-domain geometric projection only; terminal relief and electrical return not verified")
    return result

def replay(source,candidate,pre,post,policy,*,region_model,geom_commands,cam_capture):
    _,_,sboard,_=inspect_project(source);_,_,cboard,_=inspect_project(candidate)
    sm,outline=region_model(sboard);cm,afteroutline=region_model(cboard)
    fail(close(outline,afteroutline),"domain board outline changed")
    domains,owners,barriers,regions,ids=build(source,policy,sm,outline,geom_commands)
    dd,oo,bb,rr,ii=build(candidate,policy,cm,afteroutline,geom_commands,allow_pours=True)
    fail(owners==oo and regions==rr and ids==ii,"domain barriers/ownership changed")
    cap_policy=dict(policy,critical_nets=[])
    a,c0,g0,o0,m0=cam_capture(source,pre,cap_policy,outline,include_nets=True)
    b,c1,g1,o1,m1=cam_capture(candidate,post,cap_policy,outline,include_nets=True)
    known=set(owners)
    for m in (m0,m1):
        fail(set(m)=={(n,l) for n in known for l in (1,2)},"actual CAM domain net mapping incomplete, NC or unsupported atom")
    for r in (a,b):
        fail(not r["shorts"] and not r["splits"],"cross-domain short or split actual net")
    def check(r,m,c,o):
        outside={};overlap={};root={}
        for g,d in domains.items():
            root[g]=1 if (not r["splits"].get(g) and any(not m[g,l].is_empty for l in (1,2))) else 0
            for n in d["nets"]:
                for l in (1,2):
                    x=m[n,l].difference(d["shape"]).area
                    if x>1e-8:outside[f"{n}:{l}"]=x
        for l in (1,2):
            area=c[l].intersection(unary_union(barriers)).area
            if area>1e-8: overlap[str(l)]=area
        r.update(domain_reference_roots=root,domain_outside=outside,domain_barrier_overlap_mm2=overlap)
        fail(all(x==1 for x in root.values()) and not outside and not overlap,"actual domain ownership/locked barrier proof failed")
        fail(all(x.area<1e-8 for x in o.values()),"unanchored actual copper")
    check(a,m0,c0,o0);check(b,m1,c1,o1)
    b["reference_projection"]=projection(candidate,policy.get("critical_nets",[]),owners,m1)
    a["reference_projection"]=projection(source,policy.get("critical_nets",[]),owners,m0)
    b["delta"]={}
    for l in (1,2):
        gained=c1[l].difference(c0[l]);lost=c0[l].difference(c1[l])
        allowed=sum([domains[g]["inner"].area for g in domains]) # diagnostic only
        allowed_shapes=unary_union([d["inner"] for d in domains.values()])
        approved=unary_union([m1[g,l].intersection(d["inner"]) for g,d in domains.items()])
        b["delta"][str(l)]=dict(added_mm2=gained.area,removed_mm2=lost.area,
            outside_allowed_mm2=gained.difference(allowed_shapes).area,
            added_orphan_mm2=gained.intersection(o1[l]).area,
            added_non_ground_mm2=gained.difference(unary_union([m1[g,l] for g in domains])).area,
            added_unapproved_mm2=gained.difference(approved).area,removed_protected_mm2=lost.area,allowed_zone_area_mm2=allowed)
    b["keepout_actual"]=[];b["power_regions"]=[]
    b["domain_scope"]="Separate actual net graph only; no insulation withstand, thermal or physical safety approval"
    return dict(before=a,after=b)


def current(index,archive,policy,*,region_model,geom_commands,cam_capture):
    """Fresh same-revision full CAM graph for final independent review.
    Never inherits the copper-stage result or makes an insulation claim.
    """
    _,_,board,_=inspect_project(index);model,outline=region_model(board)
    domains,owners,barriers,planned,ids=build(index,policy,model,outline,geom_commands,allow_pours=True)
    expected={(r["net"],r["layer"],r["name"].casefold()) for r in planned}
    actual={(o["net"],o["layer"],o.get("name","").casefold()) for o in model["objects"] if o["category"]=="pour"}
    fail(expected==actual,"current domain pour identity incomplete")
    for o in model["objects"]:
        if o["category"]!="pour":continue
        shape=geom_commands(o["groups"][0]["paths"][0])
        desired=domains[o["net"]]["inner"]
        fail(shape.symmetric_difference(desired).area<=.001 and shape.hausdorff_distance(desired)<=.00002,
             "current domain pour polygon changed beyond native coordinate rounding")
    report,c,g,orphan,mapped=cam_capture(index,archive,dict(policy,critical_nets=[]),outline,include_nets=True)
    fail(not report["shorts"] and not report["splits"] and not any(o.area>1e-8 for o in orphan.values()),"current actual domain graph short/split/orphan")
    fail(set(mapped)=={(n,l) for n in owners for l in (1,2)},"current domain net map missing or extra")
    roots={g:1 if all(n in owners for n in d["nets"]) and any(not mapped[g,l].is_empty for l in (1,2)) else 0 for g,d in domains.items()}
    fail(all(v==1 for v in roots.values()),"current domain reference root missing")
    for n,g in owners.items():
        for l in (1,2):fail(mapped[n,l].difference(domains[g]["shape"]).area<=1e-8,"current actual copper leaves zone "+n)
    overlap={str(l):c[l].intersection(unary_union(barriers)).area for l in (1,2)}
    fail(all(v<=1e-8 for v in overlap.values()),"current actual copper crosses physical barrier")
    return dict(domain_reference_roots=roots,barrier_overlap_mm2=overlap,native_barrier_ids=ids,reference_projection=projection(index,policy.get("critical_nets",[]),owners,mapped),scope="separate same-revision actual CAM roots/zone geometry; not insulation/load/thermal/physical safety approval")
