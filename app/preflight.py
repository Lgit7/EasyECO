"""Scope routed-board evidence and test an edit in memory before creating a copy."""
from collections import Counter
from pathlib import Path

from crosscheck import audit
from edit import one, prepare, geometry
from native import read, records
from transaction import unbind, validate


def route_scope(path, nets):
    counts = {key: Counter() for key in ("affected", "other", "unassigned")}
    locked = 0
    by_net = {}
    for tag, _, obj in records(path, "PCB"):
        if not geometry(tag, obj):
            continue
        net = obj.get("netName")
        key = "unassigned" if not isinstance(net, str) or not net.strip() else (
            "affected" if net in nets else "other")
        counts[key][tag] += 1
        if key == "affected":
            by_net.setdefault(net, Counter())[tag] += 1
        locked += int(bool(obj.get("locked")))
    return dict(counts=counts, affected_by_net=by_net, locked=locked,
                total=sum(sum(c.values()) for c in counts.values()))


def preflight(index, proposal, planner, native=False):
    index = Path(index)
    expected = unbind(index, proposal, required=True)
    if expected != planner(read(index), proposal["target"], proposal["mapping"]):
        raise ValueError("modified or stale plan")
    changes = {k: [v,proposal["approved"].get(k)] for k,v in proposal["original"].items()
               if proposal["approved"].get(k) != v}
    affected = {v for pair in changes.values() for v in pair if v}
    board = one((index.parent/"pcb").glob("*.epcb2"),"PCB")
    routes = route_scope(board, affected)
    report = audit(index)
    blockers = []
    checks = {}
    if not report["passed"]:
        blockers.append("unresolved baseline or schematic/PCB mismatch")
    target_item=report.get("schematic",{}).get(proposal["target"],{})
    if target_item.get("units") or target_item.get("embedded_device_fallback",{}).get("symbol"):
        blockers.append("目标器件为多单元或继承符号，当前仅支持只读分析该器件")
    if routes["total"]:
        blockers.append("existing geometry requires manual review")
    modifications = {}
    if not blockers:
        try:
            for doc in prepare(index, proposal, report):
                modifications[doc.path.relative_to(index.parent).as_posix()] = sorted(
                    n+1 for n in doc.changes)
        except (ValueError, KeyError) as exc:
            blockers.append(str(exc))
    if native:
        for rel in proposal["design_files"]:
            if Path(rel).suffix.lower() in (".esch2",".epcb2"):
                checks[rel] = validate(index.parent/rel)
                if not checks[rel]["passed"]:
                    blockers.append(f"native baseline: {rel}")
    unbind(index, proposal, required=True)
    return dict(target=proposal["target"], changes=changes, routes=routes,
                issues=report["issues"], baseline=report["summary"],
                planned_lines=modifications, native=checks, blockers=blockers,
                passed=not blockers, scope="preflight only")
