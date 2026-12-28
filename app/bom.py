"""Schematic BOM evidence, with no catalogue inference or order placement."""
from collections import defaultdict
from pathlib import Path
import csv
import io

from crosscheck import put
from native import decode, records, read

FIELDS = ("Device", "Name", "Value", "Manufacturer", "Manufacturer Part",
          "Supplier", "Supplier Part", "Footprint", "Add into BOM", "DNP")


def devices(page):
    result = {}
    seen_meta = {}
    active = None
    with page.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            left, right = line.strip().split("||", 1)
            kind = decode(left)["type"]
            if kind == "DOCHEAD":
                head = decode(right.removesuffix("|"))
                active = head["uuid"] if head["docType"] == "DEVICE" else None
            elif active and kind == "META":
                data = decode(right.removesuffix("|"))
                if active in seen_meta and seen_meta[active]==data:continue
                seen_meta[active]=data
                put(result, active, data.get("attributes", {}))
    return result


def inventory(index):
    index = Path(index)
    if index.suffix.lower() != ".eprj3":
        raise ValueError("bom requires a project index")
    library = {}
    rows = {}
    units = {}
    for page in sorted((index.parent/"sch").rglob("*.esch2")):
        lib = devices(page)
        for uid, attrs in lib.items():
            if library.setdefault(uid, attrs) != attrs:
                raise ValueError(f"conflicting device definitions: {uid}")
        components = {}
        fields = defaultdict(dict)
        for tag, uid, obj in records(page, "SCH_PAGE"):
            if tag == "COMPONENT" and obj:
                put(components,uid,obj.get("partId"))
            if tag == "ATTR" and obj.get("key") in (*FIELDS, "Designator","Unique ID"):
                put(fields[obj["parentId"]], obj["key"], obj.get("value"))
        for parent, values in fields.items():
            if "Designator" not in values:
                continue
            if parent not in components:
                raise ValueError("orphan schematic designator")
            ref=values["Designator"]
            identity=(values.get("Unique ID"),values.get("Device"))
            part=components[parent]
            if ref not in rows:
                put(rows,ref,dict(values))
                units[ref]=(identity,{part})
            else:
                old,parts=units[ref]
                if not all(identity) or not part or old!=identity or part in parts:
                    raise ValueError(f"missing or duplicate identifier: {ref} (unverified or repeated device unit)")
                for field in FIELDS:
                    left,right=rows[ref].get(field),values.get(field)
                    if left not in (None,"") and right not in (None,"") and left!=right:
                        raise ValueError(f"conflicting BOM fields in symbol units: {ref}.{field}")
                    if left in (None,"") and right not in (None,""):
                        rows[ref][field]=right
                parts.add(part)
    if not rows:
        raise ValueError("no BOM evidence")
    items = {}
    for ref, values in sorted(rows.items()):
        defaults = library.get(values.get("Device"), {})
        items[ref] = {k: values[k] if values.get(k) not in (None, "") else defaults.get(k)
                      for k in FIELDS}
    return items


def delta(old, new):
    return {ref: {"before": old.get(ref), "after": new.get(ref)}
            for ref in sorted(old.keys() | new.keys()) if old.get(ref) != new.get(ref)}


def summary(index):
    items = inventory(index)
    pcb = read(index)["parts"]
    missing = sorted(set(items) ^ set(pcb))
    return dict(count=len(items), items=items, unmatched=missing,
                missing_mpn=[ref for ref, row in items.items() if not row["Manufacturer Part"]],
                missing_supplier_part=[ref for ref, row in items.items() if not row["Supplier Part"]])


def csv_text(items):
    def safe(value):
        value = "" if value is None else str(value)
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Designator", *FIELDS])
    for ref, values in sorted(items.items()):
        writer.writerow([safe(ref), *(safe(values[k]) for k in FIELDS)])
    return out.getvalue()
