"""Explicit same-page resistor substitution using project-local library data."""
import re
from bom import inventory
from crosscheck import audit, library
from edit import Document, one
from local_design import replace
from native import decode, read


def compatible(old, new, expected, replacement):
    for row, part in ((old, expected), (new, replacement)):
        if not part or row.get("Supplier Part") != part:
            raise ValueError("supplier part assumption mismatch")
        if not all(row.get(k) for k in ("Value","Manufacturer Part","Device","Footprint","Supplier")):
            raise ValueError("missing component evidence")
        if row.get("DNP") not in (None,"","no",False) or row.get("Add into BOM")!="yes":
            raise ValueError("not an installed BOM part")
    if old["Supplier"] != new["Supplier"] or expected == replacement or old["Device"] == new["Device"]:
        raise ValueError("ambiguous or unchanged part")
    if old["Footprint"] != new["Footprint"]:
        raise ValueError("footprint mismatch")


def signature(symbol, part):
    pins, numbers = symbol
    geometry = {numbers[key]:tuple(obj[k] for k in ("x","y","length","rotation","yAxisDirection","pinShape"))
                for key,obj in pins.items() if obj["partId"]==part}
    if len(pins)!=2 or set(geometry)!={"1","2"}:
        raise ValueError("requires one two-pin resistor symbol")
    return geometry


def substitute(index, board, refs, expected, replacement):
    if len(refs)!=2 or not all(re.fullmatch(r"R[0-9]+",r) for r in refs):
        raise ValueError("select target and donor resistor designators")
    target, donor = refs
    items = inventory(index)
    old, new = items[target], items[donor]
    compatible(old,new,expected,replacement)
    baseline = audit(index)
    if not baseline["passed"]:
        raise ValueError("baseline connectivity incomplete")
    parts = read(index)
    for ref in refs:
        if set(parts["parts"][ref]["pins"])!={"1","2"}:
            raise ValueError("unsupported physical pad map")
    page = one((p for p in (index.parent/"sch").rglob("*.esch2")
                if p.name==baseline["schematic"][target]["sheet"]), "target sheet")
    symbols = library(page)
    sch, pcb = Document(page,"SCH_PAGE"), Document(board,"PCB")
    for doc in (sch,pcb):
        rows=[]
        for ref in refs:
            cid,comp = doc.target(ref)
            n = one((n for n,t,i,_ in doc.rows if t=="COMPONENT" and i==cid),"component")
            attrs = {o["key"]:(k,o) for k,t,i,o in doc.rows if t=="ATTR" and o.get("parentId")==cid}
            device = comp["attrs"]["DeviceName"]
            if decode(device)["uuid"]!=items[ref]["Device"] or attrs["Device"][1]["value"]!=items[ref]["Device"]:
                raise ValueError("stale device binding")
            if doc is sch:
                sym = attrs["Symbol"][1]["value"]
                rows.append(signature(symbols[sym],comp["partId"]))
            if ref==target:
                pos,original,fields=n,comp,attrs
            else:
                updated=dict(original,attrs=dict(original["attrs"],DeviceName=device))
                keys=["Device"]
                if doc is sch:
                    if rows[0]!=rows[1]:
                        raise ValueError("pin geometry mismatch")
                    updated["partId"]=comp["partId"]
                    keys.append("Symbol")
                replace(doc,pos,updated)
                for key in keys:
                    line,obj=fields[key]
                    doc.replace(line,obj,"value",obj["value"],attrs[key][1]["value"])
    sch.save()
    pcb.save()
    if inventory(index)!=dict(items, **{target:new}) or read(index)!=parts or audit(index)!=baseline:
        raise ValueError("unexpected changes outside approved substitution")
    return dict(target=target, donor=donor, before=old, after=new,
                value_changed=old["Value"]!=new["Value"], electrical_qualification="not evaluated")


def check_exports(exports, ref, approved):
    for side in ("source","layout"):
        components=decode(exports[side])["components"]
        key,= [k for k,v in components.items() if v["props"]["Designator"]==ref]
        props=components[key]["props"]
        for field in ("Device","Footprint","Supplier Part","Manufacturer Part","Value"):
            if props.get(field)!=approved[field]:
                raise ValueError(f"{side} native {field} mismatch for {ref}")
