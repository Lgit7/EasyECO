"""Conservative editing of named, isolated schematic stubs and unconnected PCB pads."""
from pathlib import Path
from crosscheck import audit, endpoint, library
from native import decode,numbered_records
import json


def one(items, what):
    values = list(items)
    if len(values) != 1:
        raise ValueError(f"expected one {what}, found {len(values)}")
    return values[0]


class Document:
    def __init__(self, path, kind):
        self.path = path
        self.lines = path.read_bytes().splitlines(keepends=True)
        self.rows = []
        self.changes = {}
        self.rows=list(numbered_records(path,kind))

    def prepare_append(self):
        # A validated EOF atom without its optional final delimiter must become
        # a complete atom before a new line is appended to an independent copy.
        raw=self.lines[-1]
        text=raw.rstrip(b" \t\r\n")
        if text and not text.split(b"||",1)[1].endswith(b"|"):
            self.lines[-1]=text+b"|\n"
        elif not raw.endswith(b"\n"):
            self.lines[-1]=raw+b"\n"

    def target(self, ref):
        cid = one((o["parentId"] for _, t, _, o in self.rows if t == "ATTR"
                   and o.get("key") == "Designator" and o.get("value") == ref), ref)
        comp = one((o for _, t, i, o in self.rows if t == "COMPONENT" and i == cid), "component")
        if comp.get("locked") or comp.get("pinSwap") or comp.get("isMirror"):
            raise ValueError("locked or pin-swapped component or mirrored component")
        return cid, comp

    def replace(self, n, obj, field, old, new):
        if n in self.changes or obj.get("locked") or obj[field] != old:
            raise ValueError("locked, shared or stale record")
        raw = self.lines[n]
        head, body = raw.split(b"||", 1)
        suffix = body[len(body.rstrip(b"| \r\n\t")):]
        data = json.dumps({**obj, field: new}, ensure_ascii=False, separators=(",", ":"))
        self.changes[n] = head + b"||" + data.encode() + suffix

    def save(self):
        if not self.changes:
            raise ValueError("no records selected")
        self.path.write_bytes(b"".join(self.changes.get(i, row) for i, row in enumerate(self.lines)))


def bounds(line):
    return [(line[s+"X"], line[s+"Y"]) for s in ("start", "end")]


def touches(first, second):
    return all(max(min(a), min(b)) <= min(max(a), max(b))
               for a, b in zip(zip(*first), zip(*second)))


def schematic(doc, ref, edits):
    cid, comp = doc.target(ref)
    symbol = one((o["value"] for _, t, _, o in doc.rows if t == "ATTR"
                  and o.get("parentId") == cid and o.get("key") == "Symbol"), "symbol")
    symbols = library(doc.path)
    pins, nums = symbols[symbol]
    contacts = []
    for _, tag, ident, obj in doc.rows:
        if tag != "COMPONENT":
            continue
        sid = one((a["value"] for _, t, _, a in doc.rows if t == "ATTR"
                   and a.get("parentId") == ident and a.get("key") == "Symbol"), "symbol")
        candidates, _ = symbols[sid]
        if not candidates:
            device = decode(obj.get("attrs", {}).get("DeviceName") or "{}")
            if device.get("name") == "Drawing-Symbol_A4" and not any(
                    a.get("key") == "Designator" and a.get("parentId") == ident
                    for _, _, _, a in doc.rows):
                continue
            raise ValueError("unknown symbol contacts")
        for candidate in candidates.values():
            contact = endpoint(obj, candidate)
            if contact is None:
                raise ValueError("unsupported component orientation")
            contacts.append(contact)
    lines = [(n, o) for n, t, _, o in doc.rows if t == "LINE"]
    for number, (old, new) in edits.items():
        pin = one((p for pid, p in pins.items() if p["partId"] == comp["partId"]
                   and str(nums.get(pid)) == number), f"exact symbol pin {number}")
        point = endpoint(comp, pin)
        row, line = one(((n, o) for n, o in lines if point in bounds(o)), "stub endpoint")
        group = line["lineGroup"]
        wire = one((o for _, t, i, o in doc.rows if t == "WIRE" and i == group), "wire")
        a, b = bounds(line)
        if (line.get("locked") or wire.get("locked") or not group or a == b
                or (a[0] != b[0] and a[1] != b[1])):
            raise ValueError("unsupported or locked wire")
        if sum(touches([a,b], [pt,pt]) for pt in contacts) != 1:
            raise ValueError("shared pin connection")
        if any(n != row and (o.get("lineGroup") == group or touches([a,b], bounds(o)))
               for n, o in lines):
            raise ValueError("shared or intersecting wire")
        n, label = one(((n,o) for n,t,_,o in doc.rows if t == "ATTR"
                        and o.get("parentId") == group and o.get("key") == "NET"), "NET label")
        doc.replace(n, label, "value", old, new)


def geometry(tag, obj):
    return bool(obj) and (tag in {"LINE", "ARC", "VIA", "POUR", "TEARDROP", "REGION", "FILL",
                   "PAD", "TRACK", "COPPER", "SOLIDREGION", "PLANE", "POURED"} or (
        tag == "POLY" and obj.get("polyType") != "BOARD_OUTLINE"))


def pcb(doc, ref, edits):
    cid, _ = doc.target(ref)
    seen = set()
    for n, tag, ident, obj in doc.rows:
        if geometry(tag, obj):
            raise ValueError(f"requires unrouted board; found {tag}")
        if tag == "PAD_NET":
            key = decode(ident)
            number = str(key[2])
            if key[1] == cid and number in edits:
                if number in seen:
                    raise ValueError("multiple pads for one pin")
                seen.add(number)
                doc.replace(n, obj, "padNet", *edits[number])
    if seen != edits.keys():
        raise ValueError("incomplete PCB pad selection")


def prepare(index, proposal, report=None):
    if report is None:
        report = audit(index)
    if not report["passed"]:
        raise ValueError("baseline cross-check failed")
    ref = proposal["target"]
    original, approved = proposal["original"], proposal["approved"]
    if set(original) != set(approved):
        raise ValueError("same footprint requires a pin permutation")
    edits = {p: (v, approved[p]) for p,v in original.items() if v != approved[p]}
    root = Path(index).parent
    board = Document(one((root/"pcb").glob("*.epcb2"), "PCB"), "PCB")
    pcb(board, ref, edits)
    item=report["schematic"][ref]
    if item.get("units") or item.get("embedded_device_fallback",{}).get("symbol"):
        raise ValueError("target multi-unit or inherited symbol requires read-only review")
    name = item["sheet"]
    page = Document(one((p for p in (root/"sch").rglob("*.esch2") if p.name == name), "sheet"), "SCH_PAGE")
    schematic(page, ref, edits)
    return page, board
