"""Independent evidence from embedded symbols and explicitly named wire endpoints."""
from collections import defaultdict
from pathlib import Path

from native import decode, read, records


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
            elif current and body != "|" and tag in ("PIN", "ATTR"):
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
    if any(obj.get("yAxisDirection", "up") != "up" for obj in (component, pin)):
        return None
    for _ in range(int(angle // 90)):
        x, y = -y, x
    if component.get("isMirror"):
        x = -x  # horizontal reflection in sheet coordinates after rotation
    return component["x"] + x, component["y"] + y


def sheet(path):
    symbols = library(path)
    nc = {}
    segments = []
    components, attrs, ends = {}, defaultdict(dict), defaultdict(set)
    for tag, key, obj in records(path, "SCH_PAGE"):
        if tag == "COMPONENT":
            put(components, key, obj)
        elif tag == "ATTR" and obj.get("key") in ("Symbol","Designator","Footprint","NET"):
            put(attrs[obj["parentId"]], obj["key"], obj["value"])
        elif tag == "ATTR" and obj.get("key") == "NO_CONNECT" and obj.get("value") == "yes":
            put(nc, obj["parentId"], (obj["x"], obj["y"]))
        elif tag == "LINE" and obj.get("lineGroup"):
            segments.append((obj["startX"], obj["startY"], obj["endX"], obj["endY"]))
            for side in ("start", "end"):
                ends[obj[side+"X"], obj[side+"Y"]].add(obj["lineGroup"])
    for key, fields in list(attrs.items()):
        if "Designator" not in fields:
            continue
        ref = fields["Designator"]
        comp = components[key]
        pins, numbers = symbols[fields["Symbol"]]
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
        yield ref, dict(sheet=path.name, single_part_fallback=single, footprint=fields.get("Footprint"), pins=nets, no_connect=isolated)


def audit(index):
    index = Path(index)
    if index.suffix != ".eprj3":
        raise ValueError("audit requires a project index")
    pcb = read(index)["parts"]
    pages = sorted((index.parent / "sch").rglob("*.esch2"))
    sch = {}
    for page in pages:
        for ref, item in sheet(page):
            put(sch, ref, item)
    if not sch:
        raise ValueError("no schematic designators")
    issues, matched = [], 0
    for ref in sorted(sch.keys() | pcb.keys()):
        a, b = sch.get(ref), pcb.get(ref)
        if not a or not b:
            issues.append(dict(ref=ref, issue="missing schematic" if not a else "missing PCB"))
            continue
        if not a["footprint"] or a["footprint"] != b["footprint"]:
            issues.append(dict(ref=ref, issue="footprint", schematic=a["footprint"], pcb=b["footprint"]))
        if not a["pins"]:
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
    nets = defaultdict(list)
    for ref, item in sorted(sch.items()):
        for pin, name in sorted(item["pins"].items()):
            if isinstance(name, str) and name.strip():
                nets[name].append(dict(ref=ref, pin=pin, sheet=item["sheet"]))
    return dict(networks=nets, passed=not issues, issues=issues, schematic=sch,
                summary=dict(pages=len(pages), schematic_parts=len(sch), pcb_parts=len(pcb),
                             single_part_fallbacks=sum(item["single_part_fallback"] for item in sch.values()),
                             matched_pins=matched, issues=len(issues)))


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
