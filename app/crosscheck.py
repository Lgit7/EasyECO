"""Independent evidence from embedded symbols and explicitly named wire endpoints."""
from collections import Counter, defaultdict
from pathlib import Path

from native import decode, read, records, numbered_records


def put(table, key, value):
    if not key or key in table:
        raise ValueError(f"missing or duplicate identifier: {key}")
    table[key] = value


def library(path):
    symbols = {}
    current = None
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            header, body = line.strip().split("||", 1)
            h = decode(header)
            tag = h["type"]
            if tag == "DOCHEAD":
                doc = decode(body.removesuffix("|"))
                current = None
                if doc["docType"] == "SYMBOL":
                    current = ({}, {})
                    put(symbols, doc["uuid"], current)
            elif current and body not in ("|", '""|') and tag in ("PIN", "ATTR"):
                obj = decode(body.removesuffix("|"))
                pins, numbers = current
                if tag == "PIN":
                    put(pins, h["id"], obj)
                elif obj.get("key") == "Pin Number":
                    put(numbers, obj["parentId"], obj["value"])
    return symbols


def endpoint(component, pin, *, read_mirror=False):
    x, y = pin["x"], pin["y"]
    angle = component.get("rotation", 0)
    if (component.get("isMirror") and not read_mirror) or angle not in (0, 90, 180, 270):
        return None
    component_axis=component.get("yAxisDirection")
    pin_axis=pin.get("yAxisDirection")
    if component_axis not in (None,"up") or pin_axis not in (None,"up","down"):
        return None
    # Mixed eprj3 local schematic + legacy embedded symbol: absence is
    # native screen coordinates (down), not implicitly local up. Only the
    # explicit up component establishes the mixed normalized page context.
    # Keep legacy all-unmarked callers unchanged; explicit other mixtures fail closed.
    if component_axis=="up" and pin_axis in (None,"down"):
        y=-y
    elif pin_axis=="down":
        return None
    for _ in range(int(angle // 90)):
        x, y = -y, x
    if component.get("isMirror"):
        x = -x  # horizontal reflection in sheet coordinates after rotation
    return component["x"] + x, component["y"] + y


def wire_topology(path):
    """Return only LINE geometry owned by a live SCH_PAGE WIRE atom.

    A LINE with a lineGroup alone is not connectivity evidence: native pages
    may retain graphical or orphaned segments for non-existent WIRE IDs. Do
    not join those segments to pin endpoints. Explicit WIRE deletion atoms
    are distinguishable from a genuine (including empty-object) WIRE body
    using the validated physical record index; records() alone gives both {}.
    """
    path=Path(path)
    raw=path.read_text(encoding="utf-8-sig").splitlines()
    rows=[]
    live=set()
    deleted=set()
    for n,t,i,o in numbered_records(path,"SCH_PAGE"):
        rows.append((t,i,o))
        if t!="WIRE":continue
        if not isinstance(i,str) or not i:
            raise ValueError(f"{path.name}: invalid WIRE parent identifier")
        _,body=raw[n].strip().split("||",1)
        # Native parser accepts explicitly empty-string deletion atom only;
        # {} is an actual JSON object, not an empty deletion payload.
        tombstone=body.removesuffix("|") in ("", '""')
        if tombstone:
            if i in live:raise ValueError(f"{path.name}: ambiguous live/deleted WIRE {i}")
            deleted.add(i)
        else:
            if i in live or i in deleted:
                raise ValueError(f"{path.name}: duplicate or ambiguous WIRE {i}")
            live.add(i)
    owned=[]
    skipped=Counter()
    ungrouped=0
    parented=set()
    for t,i,o in rows:
        if t!="LINE" or not o:continue
        g=o.get("lineGroup")
        if not g:
            ungrouped+=1
            continue
        if not isinstance(g,str):
            raise ValueError(f"{path.name}: invalid LINE parent type")
        if g in live:
            owned.append((i,o)); parented.add(g)
        else:
            skipped[g]+=1
    diag=dict(sheet=path.name,live_wire_count=len(live),deleted_wire_count=len(deleted),
              parented_line_count=len(owned),orphan_line_count=sum(skipped.values()),
              orphan_groups=dict(sorted(skipped.items())),ungrouped_line_count=ungrouped,
              wire_without_line_count=len(live-parented),
              no_live_wire_evidence=bool(skipped and not live))
    return rows,owned,diag


def sheet(path, *, wire_diagnostics=None):
    symbols = library(path)
    # Older officially upgraded documents inherit Symbol/Footprint by exact
    # embedded DEVICE identity. Do not guess from partId or supplier name.
    from bom import devices
    defaults = devices(path)
    nc = {}
    segments = []
    components, attrs, ends = {}, defaultdict(dict), defaultdict(set)
    rows,owned_lines,diag=wire_topology(path)
    if wire_diagnostics is not None:wire_diagnostics.append(diag)
    for tag, key, obj in rows:
        if not obj:
            continue
        if tag == "COMPONENT":
            put(components, key, obj)
        elif tag == "ATTR" and obj.get("key") in ("Symbol","Device","Unique ID","Designator","Footprint","NET"):
            put(attrs[obj["parentId"]], obj["key"], obj["value"])
        elif tag == "ATTR" and obj.get("key") == "NO_CONNECT" and obj.get("value") == "yes":
            put(nc, obj["parentId"], (obj["x"], obj["y"]))
    for _,obj in owned_lines:
        segments.append((obj["startX"], obj["startY"], obj["endX"], obj["endY"]))
        for side in ("start", "end"):
            ends[obj[side+"X"], obj[side+"Y"]].add(obj["lineGroup"])
    for key, fields in list(attrs.items()):
        if "Designator" not in fields:
            continue
        ref = fields["Designator"]
        comp = components[key]
        # Newer pages can store a device UUID inside the component metadata.
        descriptor=(comp.get("attrs") or {}).get("DeviceName")
        if not fields.get("Device") and isinstance(descriptor,str) and descriptor.lstrip().startswith("{"):
            linked=decode(descriptor).get("uuid")
            if linked and linked in defaults and defaults[linked].get("Symbol")==fields.get("Symbol"):
                fields["Device"]=linked
        device_defaults=defaults.get(fields.get("Device"),{})
        symbol=fields.get("Symbol") or device_defaults.get("Symbol")
        if not symbol or symbol not in symbols:
            raise ValueError(f"{ref}: 缺少可核实的原理图 Symbol/DEVICE 定义")
        inherited_symbol=not fields.get("Symbol")
        footprint=fields.get("Footprint") or device_defaults.get("Footprint")
        inherited_footprint=not fields.get("Footprint") and bool(footprint)
        pins, numbers = symbols[symbol]
        parts = {pin["partId"] for pin in pins.values()}
        single = len(parts) == 1 and comp["partId"] not in parts
        nets = {}
        isolated = []
        for pid, pin in pins.items():
            if not single and pin["partId"] != comp["partId"]:
                continue
            point = endpoint(comp, pin, read_mirror=True)
            names = {attrs[group].get("NET") for group in ends.get(point, ())}
            net = names.pop() if len(names) == 1 else None
            number = numbers[pid]
            if number is None:
                raise ValueError("missing pin number")
            if (key+"-"+pid) in nc:
                if point is None or point != nc[key+"-"+pid]:
                    raise ValueError(f"misplaced no-connect: {ref}.{number}")
                x,y = point
                if any((x-a)*(d-b)==(y-b)*(c-a) and (x-a)*(x-c)+(y-b)*(y-d)<=0
                       for a,b,c,d in segments):
                    raise ValueError(f"wired no-connect: {ref}.{number}")
                isolated.append(str(number))
                net = ""
            put(nets, str(number), net)
        item=dict(sheet=path.name,single_part_fallback=single,footprint=footprint,pins=nets,no_connect=isolated)
        if fields.get("Unique ID") and fields.get("Device") and comp.get("partId") and not single:
            item["unit_identity"]={"uid":fields["Unique ID"],"device":fields["Device"],"symbol":symbol,"footprint":footprint,"part":comp["partId"]}
        if inherited_symbol or inherited_footprint:
            item["embedded_device_fallback"]={"device":fields.get("Device"),"symbol":inherited_symbol,"footprint":inherited_footprint}
        yield ref,item



def merge_units(ref,old,new):
    """Merge only explicitly same physical device and disjoint symbol units."""
    a,b=old.get("unit_identity"),new.get("unit_identity")
    if not a or not b or any(a[k]!=b[k] for k in ("uid","device","symbol","footprint")):
        raise ValueError(f"missing or duplicate identifier: {ref} (different or unverified physical device)")
    units=old.get("units",[{**a,"sheet":old["sheet"]}])
    if b["part"] in {u["part"] for u in units} or set(old["pins"])&set(new["pins"]):
        raise ValueError(f"missing or duplicate identifier: {ref} (overlapping symbol-unit pins)")
    merged=dict(old)
    merged["pins"]={**old["pins"],**new["pins"]}
    merged["no_connect"]=sorted(set(old["no_connect"])|set(new["no_connect"]))
    merged["units"]=[*units,{**b,"sheet":new["sheet"]}]
    merged["pin_sheets"]={**old.get("pin_sheets",{pin:old["sheet"] for pin in old["pins"]}),
                          **{pin:new["sheet"] for pin in new["pins"]}}
    if old.get("embedded_device_fallback") or new.get("embedded_device_fallback"):
        merged["embedded_device_fallback"]=old.get("embedded_device_fallback") or new["embedded_device_fallback"]
    return merged

def audit(index,*,pcb_scope=False):
    index = Path(index)
    if index.suffix.lower() != ".eprj3":
        raise ValueError("audit requires a project index")
    board = read(index)
    pcb = board["parts"]
    pages = sorted((index.parent / "sch").rglob("*.esch2"))
    sch = {}
    wire_diagnostics = []
    for page in pages:
        if pcb_scope and not any(t=="ATTR" and o and o.get("key")=="Designator" and o.get("value") in pcb for t,i,o in records(page,"SCH_PAGE")):
            continue
        for ref, item in sheet(page,wire_diagnostics=wire_diagnostics):
            if pcb_scope and ref not in pcb:continue
            if ref in sch:
                sch[ref]=merge_units(ref,sch[ref],item)
            else:
                put(sch, ref, item)
    if not sch:
        raise ValueError("no schematic designators")
    issues, matched = [], 0
    mechanical={}
    if any(p.get("pins")=={} for p in pcb.values()):
        from mechanical_locator import locators
        try:mechanical=locators(index)
        except ValueError:pass # Unknown empty symbols retain the existing hard issue.
    for diagnostic in wire_diagnostics:
        if diagnostic["no_live_wire_evidence"]:
            issues.append(dict(ref="<SCH>",sheet=diagnostic["sheet"],
                               issue="LINE groups without live WIRE parent evidence; native netlist required"))
    for ref in sorted(sch.keys() | pcb.keys()):
        a, b = sch.get(ref), pcb.get(ref)
        if not a or not b:
            issues.append(dict(ref=ref, issue="missing schematic" if not a else "missing PCB"))
            continue
        if not a["footprint"] or a["footprint"] != b["footprint"]:
            issues.append(dict(ref=ref, issue="footprint", schematic=a["footprint"], pcb=b["footprint"]))
        if not a["pins"] and ref not in mechanical:
            issues.append(dict(ref=ref, issue="no symbol pins"))
        for pin in sorted(a["pins"].keys() | b["pins"].keys()):
            left, right = a["pins"].get(pin), b["pins"].get(pin)
            if pin in a["no_connect"] and left == right == "":
                matched += 1
                continue
            if not all(isinstance(v, str) and v.strip() for v in (left,right)):
                reason = "unresolved"
            elif left != right:
                reason = "net mismatch"
            else:
                matched += 1
                continue
            issues.append(dict(ref=ref, pin=pin, issue=reason, schematic=left, pcb=right))
    from legacy_pad_atoms import verified_receipt
    legacy_receipt=verified_receipt(board)
    if board.get("unnumbered_pad_atoms") and legacy_receipt is None:
        issues.append(dict(ref="<PCB>",issue="legacy unnumbered empty-net PAD_NET atoms; physical assignment unverified",count=board["unnumbered_pad_atoms"]["count"]))
    nets = defaultdict(list)
    for ref, item in sorted(sch.items()):
        for pin, name in sorted(item["pins"].items()):
            if isinstance(name, str) and name.strip():
                nets[name].append(dict(ref=ref, pin=pin, sheet=item.get("pin_sheets",{}).get(pin,item["sheet"])))
    result=dict(networks=nets, passed=not issues, issues=issues, schematic=sch,
                wire_diagnostics=wire_diagnostics,
                summary=dict(pages=len(pages), schematic_parts=len(sch), pcb_parts=len(pcb),
                             single_part_fallbacks=sum(item["single_part_fallback"] for item in sch.values()),
                             matched_pins=matched, issues=len(issues)))
    if legacy_receipt is not None:result["verified_nonlogical_pad_atoms"]=legacy_receipt
    if mechanical:result["mechanical_locator_sources"]=mechanical
    return result


def impact(index, target):
    """Group direct peers by explicit net label, retaining all audit warnings."""
    report = audit(index)
    part = report["schematic"][target]
    peers = {}
    for number, name in part["pins"].items():
        peers[number] = dict(net=name, peers=[
            entry for entry in report["networks"].get(name, [])
            if (entry["ref"], entry["pin"]) != (target, number)])
    return dict(target=target, sheet=part["sheet"], pins=peers,
                summary=report["summary"], passed=report["passed"], issues=report["issues"])
