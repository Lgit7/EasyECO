"""Prospective outer board-edge generation guard. Never a CAM acceptance waiver."""
from copy import deepcopy
from decimal import Decimal
import hashlib,json,math
from native import records,decode
from pcb_review import inspect_project
from transaction import binding

MM=Decimal("0.0254")
DEFAULT_MARGIN_MM=.01
MAX_MARGIN_MM=.05


def number(x):
    return type(x) in (int,float) and math.isfinite(x)


def need(ok,message):
    if not ok:raise ValueError("Copper generation edge guard: "+message)


def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def margin_mm(policy):
    v=policy.get("copper_generation_margin_mm",DEFAULT_MARGIN_MM)
    need(number(v) and DEFAULT_MARGIN_MM<=v<=MAX_MARGIN_MM,
         "explicit generation margin must be 0.01 to 0.05 mm; never a negative tolerance")
    return v


def generation_edge_mm(policy):
    """Used only when choosing/serializing prospective copper geometry.

    The original copper_plan.edge_clearance_mm remains the actual requested
    threshold for manufacturing and must NOT be replaced at acceptance time.
    The raw-policy fallback is a layout estimate; actual stage generation
    always derives/verifies the source rule bound before writing candidates.
    """
    plan=policy.get("copper_plan")
    if plan is None:
        need("copper_generation_edge_mm" not in policy and "copper_generation_rule_sha256" not in policy,
             "derived generation guard has no original copper plan")
        return .5  # unchanged legacy estimate, no new generation assertion
    need(isinstance(plan,dict) and number(plan.get("edge_clearance_mm")) and .3<=plan["edge_clearance_mm"]<=3,
         "explicit safe copper-to-edge policy required")
    minimum=float(Decimal(str(plan["edge_clearance_mm"]))+Decimal(str(margin_mm(policy))))
    v=policy.get("copper_generation_edge_mm",minimum)
    need(number(v) and minimum<=v<=3+MAX_MARGIN_MM,"stale or invalid prospective edge guard")
    return v


def outer_generation_region(outline,policy,*,rounded_outline=None):
    """Only the supported physical rectangular outside is inset.

    Interior milling/exclusion definitions are handled by their existing
    exact geometry checks and original requested clearances, not altered by
    this outer-wall margin.
    """
    from shapely.geometry import Polygon,box
    need(outline.geom_type=="Polygon" and outline.is_valid and not outline.is_empty,
         "unknown physical outer board boundary")
    if rounded_outline:
        from rounded_outline import polygon
        outer=polygon(rounded_outline,float(MM))
        need(outline.equals(outer),"unverified source rounded contour/combined inner holes")
    else:
        outer=box(*outline.bounds)
        need(Polygon(outline.exterior).equals(outer),"unsupported complex outside board contour")
    inset=outer.buffer(-generation_edge_mm(policy),join_style=2)
    need(not inset.is_empty and inset.is_valid and inset.geom_type=="Polygon",
         "positive generation margin cannot fit physical board")
    return inset


def _non_safe_selectors(rows):
    """Exact legacy NET selectors for copper/plane connection style only.

    No SAFE/track/class selector or unknown assignment is accepted. The
    separately bound referenced rule bodies are checked to be connection-only
    and all actual SAFE matrices still contribute to the conservative bound.
    """
    need(not any(t in ("NET_CLASS","NETCLASS","DIFF_PAIR") or
                 (t.startswith("RULE_") and t not in ("RULE_TEMPLATE","RULE_SELECTOR"))
                 for t,i,o in rows if o),"unsupported native rule selector/class or special-rule assignment")
    from collections import Counter
    nets=Counter(); rules={}; seen=set(); out=[]
    for t,i,o in rows:
        if t not in ("NET","RULE"):continue
        k=decode(i)
        if t=="NET" and isinstance(k,list) and len(k)==2 and k[0]=="NET" and isinstance(k[1],str) and o:
            nets[k[1]]+=1
        if t=="RULE" and isinstance(k,list) and len(k)==3 and k[0]=="RULE" and k[1] in ("COPPER","PLANE") and isinstance(k[2],str):
            rules.setdefault((k[1],k[2]),[]).append(o)
    def bound_rule(typ,name):
        rr=rules.get((typ,name),[])
        need(len(rr)==1 and isinstance(rr[0],dict) and set(rr[0])=={"ruleState","ruleContext"} and rr[0]["ruleState"] in ("DEFAULT","NORMAL"),"unknown or ambiguous selected copper/plane rule")
        ctx=rr[0]["ruleContext"]
        keys={"unit","sglPad","mulPad","track"} if typ=="COPPER" else {"unit","mulPad"}
        need(isinstance(ctx,dict) and set(ctx)==keys and ctx["unit"] in ("mm","mil"),"unknown selected connection rule context")
        for key in keys-{"unit"}:
            a=ctx[key]
            need(isinstance(a,dict) and set(a)=={"isOpen","content"} and type(a["isOpen"]) is bool and isinstance(a["content"],list) and bool(a["content"]),"invalid selected connection rules")
            ls=set()
            for item in a["content"]:
                fields={"layerId","connType"} if key=="track" else {"layerId","connType","spoWidth","spoSpac","spoAng"}
                need(isinstance(item,dict) and set(item)==fields and type(item["layerId"]) is int and item["layerId"] in (1,2) and item["layerId"] not in ls and item["connType"] in ("DIRECT","DIVERGENCE"),"unsupported selected connection geometry")
                ls.add(item["layerId"])
                if key!="track":
                    need(all(number(item[k]) and 0<=item[k]<=360 for k in ("spoWidth","spoSpac","spoAng")),"invalid selected connection dimensions")
        return digest(rr[0])
    for t,i,o in rows:
        if t!="RULE_SELECTOR":continue
        k=decode(i)
        need(isinstance(k,list) and len(k)==2 and k[0]=="RULE_SELECTOR" and isinstance(k[1],list) and len(k[1])==2 and k[1][0]=="NET" and type(k[1][1]) is str and nets[k[1][1]]==1 and k[1][1] not in seen,
             "unknown/duplicate actual NET selector")
        need(isinstance(o,dict) and set(o)=={"ruleOrder","ruleKeyValue","copperValue","innerPlaneValue"} and type(o["ruleOrder"]) is int and o["ruleOrder"]==4,
             "unsupported native rule selector/class or special-rule assignment")
        a,b,c=o["ruleKeyValue"],o["copperValue"],o["innerPlaneValue"]
        need(isinstance(a,dict) and set(a)=={"COPPER"} and type(a["COPPER"]) is str and bool(a["COPPER"]) and b=={"COPPER":"Copper_"+a["COPPER"]} and isinstance(c,dict) and set(c)=={"PLANE"} and type(c["PLANE"]) is str and c["PLANE"].startswith("Plane_") and len(c["PLANE"])>6,
             "unsupported or inconsistent non-SAFE connection selector")
        net=k[1][1];seen.add(net)
        out.append(dict(net=net,selector_sha256=digest(o),copper_rule=a["COPPER"],copper_rule_sha256=bound_rule("COPPER",a["COPPER"]),plane_rule=c["PLANE"][6:],plane_rule_sha256=bound_rule("PLANE",c["PLANE"][6:])))
    return sorted(out,key=lambda r:r["net"])


def _native_safe_bound(rows):
    """Conservative upper envelope of explicit native SAFE spacing matrices.

    The observed native schema stores geometric database units in mil;
    unit is a display preference. With anonymous columnNames, do not
    guess a row number for board outline. Every possible applicable matrix
    spacing contributes, so this upper bound cannot underestimate any
    native copper-to-board-edge requirement recorded in the supported scope.
    Unsupported assignments/per-layer rule format require actual review.
    """
    profiles=[];seen=set()
    selectors=_non_safe_selectors(rows)
    # Exact generated SAFE companions of validated connection selectors are
    # retained in the upper envelope even though legacy stores state int 0.
    generated={n for v in selectors for n in ("Copper_"+v["copper_rule"],"Plane_"+v["plane_rule"])}
    for t,i,o in rows:
        if t!="RULE":continue
        k=decode(i)
        need(isinstance(k,list) and len(k)==3 and k[0]=="RULE","unknown native rule identity")
        if k[1]!="SAFE":continue
        need(k[2] not in seen and isinstance(o,dict) and set(o)=={"ruleState","ruleContext"} and
             (o["ruleState"] in ("DEFAULT","NORMAL") or (type(o["ruleState"]) is int and o["ruleState"]==0 and k[2] in generated)),
             "ambiguous native SAFE profile")
        seen.add(k[2]);ctx=o["ruleContext"]
        need(isinstance(ctx,dict) and set(ctx)=={"unit","isForAll","safeSpacing"} and
             ctx["unit"] in ("mm","mil") and ctx["isForAll"]=="ALL" and isinstance(ctx["safeSpacing"],list) and bool(ctx["safeSpacing"]),
             "unknown or per-layer SAFE spacing scope")
        layers=set();values=[]
        for layer in ctx["safeSpacing"]:
            need(isinstance(layer,dict) and (set(layer)=={"layerId","isOpen","content","columnNames"} or
                 (bool(selectors) and set(layer)=={"layerId","isOpen","content"})) and
                 type(layer["layerId"]) is int and layer["layerId"] in (1,2) and layer["layerId"] not in layers and
                 type(layer["isOpen"]) is bool and isinstance(layer.get("columnNames",[]),list),
                 "unknown or duplicate native SAFE layer")
            layers.add(layer["layerId"]);matrix=layer["content"]
            # The actual supported EasyEDA native matrix omits one
            # diagonal cell in its final rows. Accept that exact observed
            # dimension or the complete 13-row triangle, never a shorter
            # arbitrary matrix that might omit the board-edge category.
            need(isinstance(matrix,list) and all(isinstance(row,list) for row in matrix) and
                 [len(row) for row in matrix] in (list(range(1,12))+[11,12],list(range(1,14))) and
                 all(number(v) and 0<=v<=200 for row in matrix for v in row),
                 "incomplete or unknown native SAFE spacing matrix")
            values.extend(v for row in matrix for v in row)
        need(1 in layers and bool(values) and max(values)>0,
             "native SAFE profile has no positive surface spacing bound")
        profiles.append({"name":k[2],"state":o["ruleState"],"layers":sorted(layers),
                         "maximum_mil":max(values),"rule_sha256":digest(o)})
    need(sum(p["state"]=="DEFAULT" for p in profiles)==1,"missing unique actual default SAFE rule")
    profiles.sort(key=lambda p:p["name"])
    maximum=max(Decimal(str(p["maximum_mil"])) for p in profiles)*MM
    return maximum,profiles,selectors


def derive(index,policy,expected_binding,raw_policy_sha256=None):
    """Locally derive a bound generation-only policy from actual saved rules.

    Caller keeps raw user policy/hash and the original strict CAM threshold.
    The derived scalar and rule digest are internal, independently recomputed
    at the copper stage after layout/routing have produced a real candidate.
    """
    p=deepcopy(policy)
    extra=margin_mm(p)
    if p.get("copper_plan") is None:
        need("copper_generation_edge_mm" not in p and "copper_generation_rule_sha256" not in p,"derived guard without explicit copper plan")
        # No implicit authorization to move fixed domains or existing pours.
        need("copper_generation_margin_mm" not in p,
             "configuring a generation margin requires explicit single-GND copper plan; fixed/domain geometry needs separate review")
        return p,None
    plan=p["copper_plan"]
    generation_edge_mm(p)
    from reference_ground import single_reference
    reference=single_reference(p,plane_net=plan.get("net"))
    need(p.get("ground_nets")==[reference],"unsupported/multi-domain copper plan")
    need(isinstance(expected_binding,dict) and bool(expected_binding) and binding(index)==expected_binding,
         "source binding changed before edge guard derivation")
    idx,files,board,_=inspect_project(index)
    need(files==expected_binding,"inspected source binding differs")
    pcb_hash=hashlib.sha256(board.read_bytes()).hexdigest()
    need(files.get(board.relative_to(idx.parent).as_posix())==pcb_hash,"missing exact PCB binding")
    if reference!="GND":
        from native import read
        single_reference(p,read(idx)["parts"],plane_net=plan["net"],require_actual=True)
    rows=list(records(board,"PCB"))
    from region_preview import collect_regions
    active=set(collect_regions(rows)["copper_layers"])
    for l,typ in ((1,"TOP"),(2,"BOTTOM")):
        ls=[o for t,i,o in rows if t=="LAYER" and decode(i)==["LAYER",l]]
        need(len(ls)==1 and ("layerId" not in ls[0] or (type(ls[0]["layerId"]) is int and ls[0]["layerId"]==l)) and ls[0].get("layerType")==typ
             and ls[0].get("use") is True and ls[0].get("locked",False) is False,
             "missing, locked or ambiguous actual surface copper layer")
    layers=plan.get("layers")
    need(active=={1,2} and isinstance(layers,list) and bool(layers) and
         all(type(v) is int and v in (1,2) for v in layers) and len(set(layers))==len(layers),
         "unknown or unsupported physical copper-layer scope")
    native_max,profiles,selectors=_native_safe_bound(rows)
    original=Decimal(str(plan["edge_clearance_mm"]))
    bound=max(original,native_max);generation=float(bound+Decimal(str(extra)))
    need(generation<=3+MAX_MARGIN_MM,"required source spacing outside supported generation guard")
    rules_digest=digest({"safe_profiles":profiles,"connection_selectors":selectors}) if selectors else digest(profiles)
    if "copper_generation_edge_mm" in p:
        need(p["copper_generation_edge_mm"]==generation and p.get("copper_generation_rule_sha256")==rules_digest,
             "planned generation guard or source SAFE profiles changed")
    else:
        need("copper_generation_rule_sha256" not in p,"generation rule digest supplied without bound edge")
    p["copper_generation_edge_mm"]=generation
    p["copper_generation_rule_sha256"]=rules_digest
    need(binding(idx)==expected_binding and hashlib.sha256(board.read_bytes()).hexdigest()==pcb_hash,
         "source changed during edge guard derivation")
    return p,dict(scope="prospective outer copper generation only; no actual manufactured clearance or approval",
        requested_edge_clearance_mm=plan["edge_clearance_mm"],
        conservative_native_safe_matrix_upper_bound_mm=float(native_max),
        native_safe_profiles=profiles,native_safe_rule_sha256=rules_digest,
        **({"native_non_safe_connection_selectors":selectors} if selectors else {}),
        generation_margin_mm=extra,generation_edge_mm=generation,
        source_binding_sha256=digest(expected_binding),source_pcb_sha256=pcb_hash,
        requested_policy_file_sha256=raw_policy_sha256,input_normalized_policy_sha256=digest(policy),
        effective_policy_sha256=digest(p),manufactured_clearance_verified=False)
