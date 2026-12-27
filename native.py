"""Read-only EasyEDA Pro PCB evidence extraction."""
import hashlib
import json
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(s):
    return json.loads(s, object_pairs_hook=unique)


def records(path, kind):
    active = found = False
    attributes = set()
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            line = line.strip()
            if not line:
                continue
            try:
                header, data = line.split("||", 1)
                h = decode(header)
                tag = h["type"]
                # Native exports can omit the final delimiter on an empty ATTR.
                # Only tolerate an inert deletion, never a missing value for a live ID.
                if (active and kind == "SCH_PAGE" and tag == "ATTR" and not data
                        and h.get("id") and h["id"] not in attributes and not stream.read(1)):
                    continue
                if not data.endswith("|"):
                    if not data.endswith("}") or stream.read(1):
                        raise ValueError("truncated record")
                    data += "|"
                if tag == "DOCHEAD":
                    active = decode(data[:-1])["docType"] == kind
                    if active and found:
                        raise ValueError("multiple main documents")
                    found |= active
                elif active:
                    if tag == "ATTR" and data[:-1]:
                        attributes.add(h.get("id"))
                    yield tag, h.get("id"), decode(data[:-1]) if data[:-1] else {}
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{path.name}:{number}: {exc}") from exc
    if not found:
        raise ValueError(f"missing {kind} in {path.name}")


def digest(items):
    return hashlib.sha256(json.dumps(sorted(items), sort_keys=True).encode()).hexdigest()


def board(path):
    parts, labels, pads, geometry = {}, {}, {}, []
    for tag, ident, obj in records(path, "PCB"):
        if tag == "COMPONENT":
            if not ident or ident in parts:
                raise ValueError("ambiguous component ID")
            parts[ident] = {k: obj[k] for k in ("x", "y", "angle", "layerId")}
        elif tag == "ATTR" and obj.get("key") in ("Designator", "Footprint"):
            fields = labels.setdefault(obj["parentId"], {})
            key = obj["key"]
            if key in fields:
                raise ValueError(f"duplicate {key}")
            fields[key] = obj["value"]
        elif tag == "PAD_NET":
            key = decode(ident)
            if not isinstance(key, list) or len(key) < 3 or key[0] != tag:
                raise ValueError("invalid PAD_NET ID")
            pin, net = str(key[2]), obj["padNet"]
            pins = pads.setdefault(key[1], {})
            if key[2] is None or not pin.strip() or not isinstance(net, str) or (pin in pins and pins[pin] != net):
                raise ValueError("invalid or conflicting pad map")
            pins[pin] = net
        elif tag in {"LINE", "VIA", "ARC", "POLY", "POUR", "TEARDROP", "REGION"}:
            geometry.append(json.dumps([tag, obj], sort_keys=True))
    if not parts or not pads or pads.keys() - parts.keys():
        raise ValueError("missing components or orphan pad data")
    result = {}
    for ident, pos in parts.items():
        fields = labels.get(ident, {})
        ref = fields.get("Designator")
        if not ref or ref in result:
            raise ValueError(f"missing or ambiguous reference: {ref}")
        result[ref] = dict(pos, footprint=fields.get("Footprint"), pins=pads.get(ident, {}))
    return {"parts": result, "geometry": digest(geometry), "geometry_count": len(geometry)}


def read(source):
    path = Path(source)
    if path.suffix == ".eprj3":
        if not isinstance(decode(path.read_text(encoding="utf-8-sig")), dict):
            raise ValueError("invalid project index")
        files = list((path.parent / "pcb").glob("*.epcb2"))
        if len(files) != 1:
            raise ValueError("select exactly one .epcb2 explicitly")
        path = files[0]
    if path.suffix != ".epcb2":
        raise ValueError("expected .eprj3 or .epcb2")
    return board(path)
