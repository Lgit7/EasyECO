"""Bind an explicit safe power-corridor neck target to local route minimum.

Only a new prospective trace width, not a CAM neck witness or electrical
rating. No geometry edits, source mutations, external services or AI rules.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING
import hashlib,json,math,re
from native import decode, read, records
from transaction import binding
from pcb_review import inspect_project

MM=.0254


def require(ok,msg):
    if not ok:raise ValueError("Power route minimum: "+msg)


def number(v):
    return type(v) in (int,float) and math.isfinite(v)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def sha_value(v):
    return type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None


def _safe_supply_name(net):
    # A positive conventional supply name is only an additional scope check
    # on an explicit engineering corridor with actual pin/net/layer binding.
    # VIN/VOUT without a real supply graph may be analog signals.
    n=net.upper()
    if n in {"VCC","VDD","VEE","VBAT","VUSB"}:
        return True
    voltage=r"[0-9]+(?:V[0-9]+|(?:\.[0-9]+)?V)"
    return bool(re.fullmatch(r"(?:PWR|VCC|VDD|VEE|VIN|VOUT|DC|VBAT|VUSB|SYS)?[+_-]?"+voltage,n))


def _topology_sensitive(topology):
    require(isinstance(topology,dict),"unrecognized power topology")
    switches=topology.get("switch_nets",[])
    stages=topology.get("stages",[])
    require(isinstance(switches,list) and all(isinstance(n,str) for n in switches)
            and isinstance(stages,list) and all(isinstance(s,dict) for s in stages),"ambiguous switch/feedback/bootstrap topology")
    out=set(switches)
    for s in stages:
        for k in ("switch_net","bootstrap_net","feedback_net","ground_net"):
            v=s.get(k)
            require(v is None or isinstance(v,str),"invalid topology role net")
            if v:out.add(v)
    return {v.upper() for v in out}


def _non_sensitive(net,policy):
    require(net not in policy.get("ground_nets",[]) and net.upper()!="GND",
            "reference ground is not an authorized supply-width target")
    require(not re.search(r"(?:^|[_+\-])(?:SW(?:ITCH)?|LX|PH(?:ASE)?|BOOT(?:STRAP)?|BST|FB|COMP|SENSE)(?:$|[0-9_+\-])",
                          net.upper()),"switch/feedback/bootstrap or sensitive net")
    require(net.upper() not in _topology_sensitive(policy.get("power_topology",{})),
            "sensitive declared switch/feedback/bootstrap or ground net")


def _native_track_limits(rows,target_layer,net):
    # Selectors and class/differential associations need a separate exact
    # applicability resolver. Do not guess the active width limit.
    require(not any(t in ("NET_CLASS","NETCLASS","DIFF_PAIR","DIFFERENTIAL_PAIR","EQUAL_LENGTH_GROUP")
                    or (t.startswith("RULE_") and t!="RULE_TEMPLATE")
                    for t,i,o in rows if o),"native rule selector/class or differential scope not supported")
    net_rows=[]
    profiles=[]
    for t,i,o in rows:
        if t=="NET":
            key=decode(i)
            if key==["NET",net]:net_rows.append(o)
        elif t=="RULE":
            key=decode(i)
            require(isinstance(key,list) and len(key)==3 and key[0]=="RULE",
                    "unknown native rule identifier")
            if key[1]!="TRACK":continue
            require(type(o) is dict and set(o)=={"ruleState","ruleContext"} and o["ruleState"] in ("DEFAULT","NORMAL"),
                    "ambiguous native TRACK rule state")
            ctx=o["ruleContext"]
            require(type(ctx) is dict and set(ctx)=={"unit","track"} and ctx["unit"] in ("mm","mil"),
                    "unrecognized native TRACK rule units or shape")
            track=ctx["track"]
            require(type(track) is dict and set(track)=={"isOpen","content"} and track["isOpen"] is True
                    and isinstance(track["content"],list) and bool(track["content"]),
                    "no complete enabled native TRACK width limits")
            layer_rows=track["content"]
            seen=set()
            for v in layer_rows:
                require(type(v) is dict and set(v)=={"layerId","stroMin","stroDef","stroMax"} and
                        type(v["layerId"]) is int and v["layerId"] in (1,2) and v["layerId"] not in seen and
                        all(number(v[k]) for k in ("stroMin","stroDef","stroMax")) and
                        0<v["stroMin"]<=v["stroDef"]<=v["stroMax"],"invalid native TRACK layer width bounds")
                seen.add(v["layerId"])
                # Native saved RULE fields use database mil (unit is the
                # editor display unit, as for other saved PCB geometry).
                profiles.append({"rule":key[2],"state":o["ruleState"],"layer":v["layerId"],
                    "min_mil":v["stroMin"],"default_mil":v["stroDef"],"max_mil":v["stroMax"]})
    require(len(net_rows)==1 and type(net_rows[0]) is dict,"actual native target NET identity missing or ambiguous")
    n=net_rows[0]
    require(set(n)=={"netType","specialColor","retLine","differentialName","isPositiveNet","equalLengthGroupName"} and
            n["netType"] in (None,"") and n["differentialName"] in (None,"") and
            n["equalLengthGroupName"] in (None,"") and n["isPositiveNet"] is False,
            "target net has unrecognized type, differential or length/impedance constraints")
    defaults=[p for p in profiles if p["state"]=="DEFAULT"]
    require(len({p["rule"] for p in defaults})==1 and any(p["layer"]==target_layer for p in defaults),
            "no unique default native track rule for planned power layer")
    require(len({(p["rule"],p["layer"]) for p in profiles})==len(profiles),"duplicate native TRACK profile")
    # Even unselected profiles are included conservatively. Without a
    # selector, never widen beyond a possible native default/profile max.
    lo=max(p["min_mil"] for p in profiles);hi=min(p["max_mil"] for p in profiles)
    require(lo<=hi,"native track profiles have no common allowed width")
    return lo,hi,profiles


def _actual_pads(board,parts,visual,net,anchors,layer,minimum):
    from physical_pad_binding import _saved_identity
    from pcb_visual import pad_meta
    actual={(ref,str(pin)) for ref,row in parts.items() for pin,v in row["pins"].items() if v==net}
    require(len(actual)>=2 and set(anchors)<=actual,"power anchors do not match actual target network")
    groups={}
    for p in visual["pads"]:
        if p.get("known") and p.get("net")==net:
            key=p["ref"],str(p["pin"])
            groups.setdefault(key,[]).append(p)
    require(set(groups)==actual and all(len(v)==1 for v in groups.values()),
            "target physical pad coverage missing or ambiguous")
    docs,pcb,source_ids=_saved_identity(board,{ref for ref,pin in actual})
    receipt=[]
    for ref,pin in sorted(actual):
        pad=groups[(ref,pin)][0];cid,device,fp=source_ids[ref]
        native=docs.get(("FOOTPRINT",fp,"PAD",pad.get("id")))
        require(isinstance(native,dict) and visual["footprint_bindings"].get(ref)==fp and
                pad_meta(pad["id"],native,ref,parts[ref])==pad,
                "target physical pad geometry/footprint binding changed")
        binds=[o for t,i,o in pcb if t=="PAD_NET" and decode(i)==["PAD_NET",cid,pin,pad["id"]]]
        require(len(binds)==1 and binds[0].get("padNet")==net and
                not binds[0].get("partitionId") and binds[0].get("padLen") is None and
                binds[0].get("propagationDelay") is None and not binds[0].get("attrsMap"),
                "target PAD_NET binding or engineering constraints ambiguous")
        require(pad["layer"] in (1,2,12) and (pad["layer"]!=12 or pad.get("plated") is True),
                "unsupported or nonplated supply physical pad")
        if (ref,pin) in anchors:
            shape=pad["shape"]
            require(pad["layer"] in (layer,12) and (pad["layer"]!=12 or pad.get("plated") is True)
                    and shape.get("type") in ("RECT","OVAL","ELLIPSE")
                    and all(number(shape.get(k)) and shape[k]>=minimum for k in ("width","height")),
                    "main current anchor on wrong physical layer or too narrow for minimum")
            receipt.append({"ref":ref,"pin":pin,"physical_pad_id":pad["id"],"native_layer":pad["layer"]})
    return receipt


def _wanted(policy):
    raw=policy.get("power_copper_plan",[])
    require(isinstance(raw,list),"power_copper_plan must be a list")
    if not raw:return []
    base=policy.get("width_mil");widths=policy.get("widths",{})
    require(number(base) and 0<base<=200 and isinstance(widths,dict),"invalid declared route minimum")
    require(all(isinstance(n,str) and n and number(w) and base<=w<=200 for n,w in widths.items()),
            "invalid declared per-net minimum")
    planned=[];seen=set()
    for item in raw:
        require(type(item) is dict and {"net","layer","width_mm","min_neck_mm","rationale"}<=set(item)
                and not set(item)-{"net","layer","width_mm","min_neck_mm","rationale","anchors"},
                "invalid explicit power corridor")
        net,l,w,n=(item[k] for k in ("net","layer","width_mm","min_neck_mm"))
        require(type(net) is str and bool(net.strip()) and type(l) is int and l in (1,2)
                and number(n) and number(w) and .3<=n<=w<=5 and type(item["rationale"]) is str
                and bool(item["rationale"].strip()),"invalid target neck or power corridor")
        require((net,l) not in seen,"duplicate explicit power corridor")
        seen.add((net,l))
        prior=widths.get(net,base)
        target=int((Decimal(str(n))/Decimal("0.0254")).to_integral_value(rounding=ROUND_CEILING))
        if prior<target:
            planned.append((item,prior,target))
    require(all(sum(p["net"]==item["net"] for p in raw)==1 for item,_,_ in planned),
            "cannot derive a single net minimum from ambiguous multi-layer power corridors")
    return planned


def derive(index,requested_policy,expected_source_binding,requested_policy_sha256):
    """Pure local preflight. The trusted caller obtained raw file SHA via
    policy_load and continues to verify the original file. Both normalized
    requested/effective JSON digests are bound to the actual saved source.
    """
    p=deepcopy(requested_policy)
    wanted=_wanted(p)
    if not wanted:return p,None
    require(sha_value(requested_policy_sha256),"missing validated raw policy SHA")
    require(isinstance(expected_source_binding,dict) and bool(expected_source_binding)
            and binding(index)==expected_source_binding,"source binding changed before width derivation")
    require(not any(("width" in k.lower() or "impedance" in k.lower() or k.lower() in {"net_rules","track_rules","trace_rules","net_classes"})
                    and k not in ("widths","width_mil") for k in p),
            "unresolved explicit fixed/maximum/impedance width policy")
    idx,files,board,_=inspect_project(index)
    require(files==expected_source_binding,"inspected source binding differs")
    pcb_sha=hashlib.sha256(board.read_bytes()).hexdigest()
    key=board.relative_to(idx.parent).as_posix()
    require(files.get(key)==pcb_sha,"exact native PCB binding missing")
    if "source_pcb_sha256" in p:
        require(type(p["source_pcb_sha256"]) is str and p["source_pcb_sha256"].lower()==pcb_sha,
                "declared source PCB digest differs")
    rows=list(records(board,"PCB"))
    from region_preview import collect_regions
    layers=set(collect_regions(rows)["copper_layers"])
    from pcb_visual import collect_visual
    parts=read(idx)["parts"]
    visual,_=collect_visual(board,parts)
    require(not visual["missing_footprints"] and not visual["omitted"] and not visual["device_fallback"],
            "actual source physical pad geometry not fully verified")
    from power_topology import infer
    known={n for row in parts.values() for n in row["pins"].values() if n}
    actual_topology=infer(dict(parts=parts,known=known,ground=p.get("ground_nets",[])))
    sensitive=_topology_sensitive(actual_topology)
    supply={v for s in actual_topology["stages"] for v in (s.get("input_net"),s.get("output_net")) if v}
    ambiguous={n for b in actual_topology.get("blockers",[]) for n in b.get("nets",[])}
    widths=dict(p.get("widths",{}))
    changes=[]
    for item,prior,target in wanted:
        net,layer=item["net"],item["layer"]
        _non_sensitive(net,p)
        require(net in known and net.upper() not in sensitive and net not in ambiguous,
                "unknown or ambiguous actual switch/feedback/ground supply role")
        require(_safe_supply_name(net) or net in supply,"target lacks explicit supply name or verified actual supply topology")
        require(not any(re.fullmatch(r"L[0-9]+",ref,re.I) and net in row["pins"].values() for ref,row in parts.items())
                or net in supply,"inductor-connected target has no unique verified supply topology")
        allowed=p.get("route_layers",[1,2]);by_net=p.get("net_layers",{})
        require(isinstance(allowed,list) and all(type(l) is int for l in allowed) and allowed==[1,2]
                and isinstance(by_net,dict),"unsupported route layer policy")
        permitted=by_net.get(net,allowed)
        require(isinstance(permitted,list) and all(type(l) is int for l in permitted) and bool(permitted)
                and len(set(permitted))==len(permitted) and set(permitted)<=set(allowed) and layer in permitted
                and layer in layers,"planned power layer not accessible by current routing policy")
        anchors=item.get("anchors")
        require(type(anchors) is list and len(anchors)>=2 and
                all(type(a) is list and len(a)==2 and all(type(x) is str and x for x in a) for a in anchors)
                and len({tuple(a) for a in anchors})==len(anchors),"explicit unique main current pin anchors required")
        lo,hi,profiles=_native_track_limits(rows,layer,net)
        cap=min(hi,200,36 if p.get("route_engine")=="local" else 200)
        require(lo<=target<=cap and target*MM<=item["width_mm"]+1e-9,
                "required minimum cannot satisfy native max/fixed width, router or explicit corridor width")
        receipt=_actual_pads(board,parts,visual,net,{tuple(a) for a in anchors},layer,target)
        widths[net]=target
        changes.append({"net":net,"layer":layer,"anchors":receipt,"declared_minimum_mil":prior,
            "target_min_neck_mm":item["min_neck_mm"],"effective_minimum_mil":target,
            "effective_minimum_mm":target*MM,"native_profile_min_mil":lo,"native_profile_max_mil":hi,
            "native_track_profiles":profiles,"route_width_upper_bound_mil":cap,
            "supply_scope":"verified source graph supply" if net in supply else "explicit named supply corridor with bound native anchors"})
    p["widths"]=widths
    require(binding(index)==expected_source_binding and hashlib.sha256(board.read_bytes()).hexdigest()==pcb_sha,
            "source binding changed during power width derivation")
    return p,{"basis":"geometry-only prospect: ceil(explicit min_neck_mm / .0254) mil, never decrease a declared minimum",
              "requested_policy_file_sha256":requested_policy_sha256,
              "requested_normalized_policy_sha256":digest(requested_policy),
              "effective_policy_sha256":digest(p),"source_binding_sha256":digest(expected_source_binding),
              "source_pcb_sha256":pcb_sha,"changes":changes,"cam_neck_verified":False,
              "electrical_rating_verified":False,"manufacturing_approval":False}


def check_current(policy,receipt):
    """Later trusted layout topology may reveal new sensitive roles. Keep
    each derived width and declared target bound; never accept a model rule.
    """
    if receipt is None:return
    for change in receipt["changes"]:
        n=change["net"]
        _non_sensitive(n,policy)
        require(policy.get("widths",{}).get(n)==change["effective_minimum_mil"],
                "effective per-net minimum changed after planning")
        entries=[x for x in policy.get("power_copper_plan",[]) if x.get("net")==n and x.get("layer")==change["layer"]]
        require(len(entries)==1 and entries[0]["min_neck_mm"]==change["target_min_neck_mm"] and
                {tuple(a) for a in entries[0]["anchors"]}=={(a["ref"],a["pin"]) for a in change["anchors"]},
                "explicit power neck target changed after planning")
