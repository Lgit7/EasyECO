"""Strict reconciliation of an official fresh paired JLCEDA netlist export.

This verifies connectivity/identity only. It is not ERC, DRC, assembly,
manufacturing or release approval. Do not accept evidence from model policy
or external JSON: native_drc.run constructs it inside a fresh native session.
"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path
from collections import defaultdict
from native import decode, records, read
from transaction import binding


def _require(ok, message):
    if not ok:
        raise ValueError("native authority: "+message)


def _str(v, label, allow_blank=False):
    _require(type(v) is str and (allow_blank or bool(v.strip())), label)
    return v


def _hex(v):
    return isinstance(v,str) and re.fullmatch(r"[0-9a-f]{64}",v) is not None


def _tool_valid(tool):
    return (isinstance(tool,dict) and _hex(tool.get("cli_sha256"))
            and isinstance(tool.get("bridge_version"),str) and bool(tool["bridge_version"])
            and isinstance(tool.get("cli_path"),str) and bool(tool["cli_path"])
            and tool.get("verified") is True)


def _hash(obj):
    if isinstance(obj,str):
        raw=obj.encode("utf8")
    else:
        raw=json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


def parse_export(raw, *, index=None):
    """Strict official 2.0 export reader; reject ambiguous identities/maps."""
    data=decode(raw) if isinstance(raw,str) else raw
    _require(isinstance(data,dict) and data.get("version")=="2.0.0","unsupported netlist version")
    project=_str(data.get("projectId"),"missing project identity")
    components=data.get("components")
    _require(isinstance(components,dict) and bool(components),"empty components")
    parts={};mechanical=None
    for uid,item in components.items():
        _str(uid,"empty UID")
        _require(isinstance(item,dict) and isinstance(item.get("props"),dict),"missing component properties")
        p=item["props"]
        ref=_str(p.get("Designator"),"empty designator")
        _require(ref not in parts and p.get("Unique ID")==uid,"duplicate or mismatched UID/designator")
        footprint=_str(p.get("Footprint"),"missing footprint "+ref)
        pinmap=item.get("pinInfoMap")
        _require(isinstance(pinmap,dict),"invalid pin map "+ref)
        if not pinmap:
            _require(index is not None,"empty pin map "+ref)
            if mechanical is None:
                from mechanical_locator import locators
                mechanical=locators(index)
            q=mechanical.get(ref)
            _require(q is not None and q["uid"]==uid and q["footprint"]==footprint,
                     "unverified empty native mechanical pin map "+ref)
        pins={}
        for pin,row in pinmap.items():
            _str(pin,"empty pin number")
            _require(isinstance(row,dict) and row.get("number")==pin,"mismatched pin number "+ref+"."+pin)
            pins[pin]=_str(row.get("net"),"missing net "+ref+"."+pin,allow_blank=True)
        parts[ref]={"uid":uid,"footprint":footprint,"pins":pins}
    if mechanical is not None:
        _require(set(mechanical)<=set(parts) and all(parts[r]["pins"]=={} for r in mechanical),
                 "native mechanical inventory/pin coverage mismatch")
    return project,parts


def saved_identity(index):
    """Find actual PCB ref/UID/device, verifying exact embedded footprint fallback."""
    from pcb_review import inspect_project
    from bom import devices
    from pcb_visual import collect_visual
    idx,_,board,_=inspect_project(index)
    saved=read(idx)
    from legacy_pad_atoms import verified_receipt
    _require(not saved.get("unnumbered_pad_atoms") or verified_receipt(saved) is not None,
             "unresolved unnumbered logical pad atoms")
    parts=saved["parts"]
    _require(bool(parts),"empty saved PCB")
    attrs=defaultdict(dict);components={}
    for tag,ident,obj in records(board,"PCB"):
        if not obj:continue
        if tag=="COMPONENT":
            _require(ident not in components,"duplicate saved component")
            components[ident]=obj
        elif tag=="ATTR" and obj.get("key") in {"Designator","Device","Footprint","Unique ID"}:
            parent=obj.get("parentId");key=obj["key"]
            _require(key not in attrs[parent],"duplicate saved component attribute")
            attrs[parent][key]=obj.get("value")
    ref_to_id={}
    for ident,c in components.items():
        row=attrs[ident];ref=_str(row.get("Designator"),"missing saved PCB designator")
        _require(ref not in ref_to_id,"duplicate saved designator")
        ref_to_id[ref]=ident
    _require(set(ref_to_id)==set(parts),"saved component coverage mismatch")
    visual,_=collect_visual(board,parts)
    _require(not visual.get("missing_footprints"),"missing actual embedded footprint")
    devices_by_id=devices(board)
    normalized={};fallback={};uids=set()
    mechanical={}
    if any(p.get("pins")=={} for p in parts.values()):
        from mechanical_locator import locators
        mechanical=locators(idx)
    for ref,part in parts.items():
        ident=ref_to_id[ref];row=attrs[ident];obj=components[ident]
        fields=obj.get("attrs") or {}
        _require(isinstance(fields,dict),"malformed saved component attrs")
        direct=row.get("Unique ID")
        embedded=fields.get("Unique ID")
        _require(not direct or not embedded or direct==embedded,"conflicting saved UID "+ref)
        uid=_str(direct or embedded,"missing saved UID "+ref)
        _require(uid not in uids,"duplicate saved UID "+uid);uids.add(uid)
        f=part["footprint"]
        f_visual=visual["footprint_bindings"].get(ref)
        _require(isinstance(part.get("pins"),dict),"invalid saved pin map "+ref)
        if not part["pins"]:
            q=mechanical.get(ref)
            _require(q is not None and q["uid"]==uid and q["footprint"]==f_visual,
                     "unverified empty saved mechanical pin map "+ref)
        for p,n in part["pins"].items():
            _str(p,"missing saved pin")
            _str(n,"unresolved saved pad "+ref+"."+p,allow_blank=True)
        if not f:
            dev=_str(row.get("Device"),"missing exact embedded DEVICE "+ref)
            linked=devices_by_id.get(dev,{}).get("Footprint")
            evidence=visual["device_fallback"].get(ref)
            _require(isinstance(evidence,dict) and evidence=={"device":dev,"footprint":linked}
                and isinstance(linked,str) and bool(linked) and linked==f_visual,"unverified footprint fallback "+ref)
            fallback[ref]={"device":dev,"footprint":linked}
            f=linked
        else:
            _require(f==f_visual,"actual footprint differs from saved identity "+ref)
        normalized[ref]={"uid":uid,"footprint":f,"pins":part["pins"]}
    return normalized,fallback


def embedded_vias(index,saved,exported):
    """Separate physical via atoms only if the native footprint proves pad containment and net."""
    from pcb_review import inspect_project
    board=inspect_project(index)[2]
    extras={r:set(row["pins"])-set(exported[r]["pins"]) for r,row in saved.items()}
    if not any(extras.values()):return {}
    libs=defaultdict(dict)
    active=None
    for line in board.read_text("utf-8-sig").splitlines():
        if not line.strip():continue
        left,right=line.strip().split("||",1)
        head=decode(left)
        tag=head["type"]
        if tag=="DOCHEAD":
            body=decode(right.removesuffix("|"))
            active=body["uuid"] if body["docType"]=="FOOTPRINT" else None
        elif active and tag in ("PAD","VIA"):
            key=head["id"]
            _require(key not in libs[active],"ambiguous embedded footprint atom")
            libs[active][key]=(tag,decode(right.removesuffix("|")))
    evidence={}
    for ref,ids in extras.items():
        lib=libs[saved[ref]["footprint"]]
        for key in ids:
            tag,via=lib.get(key,(None,None))
            net=saved[ref]["pins"][key]
            _require(tag=="VIA" and via and net and via.get("viaType")=="NORMAL" and via.get("netName") in ("",net)
                     and 0<via["holeDiameter"]<via["viaDiameter"],"unproven extra pin "+ref+"."+key)
            matches=[]
            for kind,p in lib.values():
                if kind!="PAD" or not p:continue
                pad=p.get("defaultPad") or {}
                _require(str(p.get("num"))!=key,"ambiguous via and pad number")
                if (pad.get("padType")=="RECT" and not pad.get("radius") and not p.get("padAngle")
                    and not p.get("specialPad") and not p.get("padOffsetX") and not p.get("padOffsetY")
                    and all(2*abs(via[k]-p[k])+via["viaDiameter"]<=pad[size] for k,size in (("centerX","width"),("centerY","height")))):
                    matches.append(str(p["num"]))
            _require(len(matches)==1 and exported[ref]["pins"].get(matches[0])==net,"via pad/net conflict "+ref+"."+key)
            evidence.setdefault(ref,{})[key]=dict(net=net,pad=matches[0],via=via)
    return evidence


def reconcile(index, source, layout, local=None, *, pcb_scope=True):
    """All native refs/pins/UIDs/footprints must match each other and saved files.

    A strict local parse may leave a known pin *name* unresolved. It may not
    lose the pin, component, UID or footprint identity, have an explicitly
    different named network, or create new unknown issue categories. Native
    empty strings stay empty strings; this is not proof of explicit NC.
    """
    from crosscheck import audit
    s_id,sch=parse_export(source,index=index);p_id,pcb=parse_export(layout,index=index)
    _require(s_id==p_id,"exports are from different native projects")
    saved,fallback=saved_identity(index)
    _require(sch.keys()==pcb.keys()==saved.keys(),"native SCH/PCB/saved ref coverage mismatch")
    _require(sch==pcb,"native SCH/PCB UID, footprint or pin mapping differs")
    vias=embedded_vias(index,saved,pcb)
    logical={r:dict(item,pins={k:v for k,v in item["pins"].items() if k not in vias.get(r,{})}) for r,item in saved.items()}
    _require(pcb==logical,"native PCB export differs from saved mapping or identity")
    if local is None:
        local=audit(index,pcb_scope=pcb_scope)
    _require(isinstance(local,dict) and isinstance(local.get("schematic"),dict) and isinstance(local.get("issues"),list),"local audit unavailable")
    local_sch=local["schematic"]
    _require(set(local_sch)==set(sch),"local schematic ref coverage mismatch")
    unresolved=[]
    for ref,native in sch.items():
        item=local_sch[ref]
        uid=item.get("unit_identity") or {}
        _require(uid.get("uid")==native["uid"],"local schematic UID unavailable/different "+ref)
        _require(item.get("footprint")==native["footprint"],"local schematic footprint unavailable/different "+ref)
        if ref in fallback:
            _require(uid.get("device")==fallback[ref]["device"],"schematic and saved DEVICE differ "+ref)
        pins=item.get("pins")
        _require(isinstance(pins,dict) and pins.keys()==native["pins"].keys(),"local schematic pin coverage mismatch "+ref)
        nc=set(item.get("no_connect",[]))
        _require(nc<=pins.keys(),"invalid explicit NC pin "+ref)
        for pin,local_net in pins.items():
            native_net=native["pins"][pin]
            if pin in nc:
                _require(local_net==native_net=="","explicit NC contradicted by native export "+ref+"."+pin)
            elif local_net not in (None,""):
                _require(type(local_net) is str and local_net==native_net,"known local network contradicted by native export "+ref+"."+pin)
            else:
                unresolved.append((ref,pin))
    # Cross-check every reported old parser issue; never ignore a novel warning.
    resolved_issues=[];issue_ids=set()
    for issue in local["issues"]:
        _require(isinstance(issue,dict),"invalid local issue")
        ref=issue.get("ref")
        kind=issue.get("issue")
        key=(ref,kind,issue.get("pin"))
        _require(key not in issue_ids,"duplicate local issue")
        issue_ids.add(key)
        if kind=="unresolved" and issue.get("pin") in vias.get(ref,{}):
            _require(issue["schematic"] is None and issue["pcb"]==vias[ref][issue["pin"]]["net"],"contradictory via issue")
        elif kind=="unresolved":
            pin=issue.get("pin")
            _require((ref,pin) in unresolved and issue.get("schematic") in (None,"")
                and issue.get("pcb")==saved[ref]["pins"][pin],"unresolved issue contains an actual contradiction")
        elif kind=="footprint":
            _require(ref in fallback and issue.get("schematic")==fallback[ref]["footprint"]
                and issue.get("pcb") in (None,""),"unproven footprint issue")
        else:
            raise ValueError("native authority: verified local issue cannot be waived: "+str(kind))
        resolved_issues.append(dict(issue))
    _require(type(local.get("passed")) is bool and local["passed"]==(not local["issues"]),"local audit pass flag mismatch")
    proof={
        "kind":"fresh native JLCEDA connectivity only",
        "passed":True,"project_id":s_id,
        "schematic_parts":len(sch),"pcb_parts":len(pcb),
        "matched_pins":sum(len(v["pins"]) for v in sch.values()),
        "empty_native_pins":sum(n=="" for v in sch.values() for n in v["pins"].values()),
        "nets":len({n for v in sch.values() for n in v["pins"].values() if n}),
        "differences":[],
        "by_field":{},
        "local_parser_passed":local["passed"],
        "resolved_local_issues":resolved_issues,
        "exact_embedded_footprint_fallback":fallback,
        "embedded_vias":vias,
        "mapping_sha256":_hash(dict(logical=sch,embedded_vias=vias)) if vias else _hash(sch),
        "schematic_export_sha256":_hash(source),
        "pcb_export_sha256":_hash(layout),
        "not_verified":["ERC","DRC","manufacturing","release","explicit NC unless local evidence supports it"],
    }
    from legacy_pad_atoms import verified_receipt
    saved_board=read(index)
    legacy=verified_receipt(saved_board)
    _require(not saved_board.get("unnumbered_pad_atoms") or legacy is not None,
             "legacy nonlogical footprint proof changed during native identity review")
    if legacy is not None:proof["verified_nonlogical_pad_atoms"]=legacy
    if any(q["pins"]=={} for q in saved.values()):
        from mechanical_locator import locators
        mechanical=locators(index)
        _require(set(mechanical)=={r for r,q in saved.items() if q["pins"]=={}},
                 "unverified mechanical source identity")
        if local.get("mechanical_locator_sources") is not None:
            _require(local["mechanical_locator_sources"]==mechanical,"local mechanical proof differs")
        proof["mechanical_locator_sources"]=mechanical
    return proof


def build(index, source, layout, *, design_files, reopened_files, documents, tool, pcb_scope=True, original_source=None):
    """Build proof only inside native_drc.run after a newly closed session."""
    from pcb_review import inspect_project
    from native_drc import uuid
    idx,actual,board,pages=inspect_project(index)
    _require(actual==design_files==reopened_files,"saved/copy design hashes differ")
    identities={"board":uuid(board,"PCB"),"pages":[uuid(p,"SCH_PAGE") for p in pages]}
    _require(identities==documents and len(set(identities["pages"]))==len(pages),"document UUID coverage mismatch")
    _require(_tool_valid(tool),"missing native CLI version evidence")
    original=None
    if original_source is not None:
        from dot_bridge import project_binding
        original=project_binding({"dot_source":str(original_source)},idx)
    proof=reconcile(idx,source,layout,pcb_scope=pcb_scope)
    _require(binding(idx)==design_files,"source changed while verifying native evidence")
    if original_source is not None:
        _require(project_binding({"dot_source":str(original_source)},idx)==original,"original archive changed while verifying")
    proof.update(design_files=design_files,reopened_files=reopened_files,documents=documents,
                 tool=tool,original_source=original)
    return proof


def require_current(index, proof, *, original_source=None):
    """The caller must supply proof freshly generated in this invocation.

    Recompute binding before the next validation step. This function does NOT
    authenticate a prior report or turn a model's decision into authority.
    """
    _require(isinstance(proof,dict) and proof.get("passed") is True
             and proof.get("kind")=="fresh native JLCEDA connectivity only"
             and proof.get("differences")==[] and proof.get("design_files")==binding(index)
             and proof.get("reopened_files")==proof.get("design_files")
             and _tool_valid(proof.get("tool")) and all(_hex(proof.get(k)) for k in
                 ("mapping_sha256","schematic_export_sha256","pcb_export_sha256"))
             and isinstance(proof.get("documents"),dict)
             and type(proof.get("matched_pins")) is int and proof["matched_pins"]>0
             and type(proof.get("schematic_parts")) is int and proof["schematic_parts"]==proof.get("pcb_parts")
             and proof["schematic_parts"]>0 and isinstance(proof.get("resolved_local_issues"),list),
             "missing or stale fresh native evidence")
    from legacy_pad_atoms import verified_receipt
    saved=read(index)
    legacy=verified_receipt(saved)
    _require((not saved.get("unnumbered_pad_atoms") or legacy is not None)
             and proof.get("verified_nonlogical_pad_atoms")==legacy,"missing or changed legacy nonlogical footprint proof")
    mechanical={}
    if any(q.get("pins")=={} for q in saved.get("parts",{}).values()):
        from mechanical_locator import locators
        mechanical=locators(index)
    _require(proof.get("mechanical_locator_sources",{})==mechanical,"missing or changed mechanical source proof")
    if original_source is not None:
        from dot_bridge import project_binding
        _require(proof.get("original_source")==project_binding({"dot_source":str(original_source)},index),"original archive changed")
    return proof


def require_pair(base, candidate, baseline_report, candidate_report, *, original_source=None):
    """Require independent fresh authority before/after, not cached model data.

    Both reports must come from the current execution's native_drc.run calls.
    This helper validates only preserved connectivity and fresh source
    identities. It cannot waive edit scope, BOM, format, routing or CAM gates.
    """
    old=require_current(base,baseline_report.get("native_authority"),original_source=original_source)
    new=require_current(candidate,candidate_report.get("native_authority"))
    _require(old["documents"]==new["documents"],"document identities changed")
    _require(old["tool"]==new["tool"],"native tool changed between runs")
    _require(old["mapping_sha256"]==new["mapping_sha256"],"native before/after identity or net mapping changed")
    _require(old.get("mechanical_locator_sources",{})==new.get("mechanical_locator_sources",{}),
             "native before/after mechanical source identity/geometry changed")
    _require(old.get("verified_nonlogical_pad_atoms")==new.get("verified_nonlogical_pad_atoms"),
             "native before/after legacy nonlogical records or footprint graphics changed")
    return {"baseline":old,"candidate":new}


def require_candidate_drc(candidate_report):
    """Additional fail-closed rule for authority-backed full-route acceptance.

    A connectivity reconciliation alone must never authorize publishing a
    candidate that the official fresh rule checker did not mark clean.
    Existing application scope/format/BOM/route/CAM gates still run separately.
    """
    from native_drc import summarize
    checked=summarize(candidate_report)
    _require(checked["clean"] is True and not checked["schematic"] and not checked["pcb"],
             "candidate native ERC/DRC is not clean")
    return checked
