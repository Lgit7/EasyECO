"""ECO project editor, planner and regression checker."""
import argparse
from agent_review import prepare_review
import bom
from report import render
from preflight import preflight
import json
import sys
from pathlib import Path

from crosscheck import audit, impact
from native import decode, digest, read
from review import review
from transaction import apply, binding, unbind


def fingerprint(board):
    return digest([json.dumps(board, sort_keys=True)])


def plan(board, target, mapping):
    parts = board["parts"]
    pins = parts[target]["pins"]
    if not pins or not isinstance(mapping, dict) or set(mapping) != set(pins):
        raise ValueError("supply every old pin exactly once")
    if any(not isinstance(p, str) or not p.strip() for p in mapping.values()):
        raise ValueError("destination pins must be nonempty strings")
    if len(set(mapping.values())) != len(pins):
        raise ValueError("destination collision")
    if not all(net.strip() for net in pins.values()):
        raise ValueError("unnamed net needs independent verification")
    approved = {mapping[p]: net for p, net in pins.items()}
    if approved == pins:
        raise ValueError("no observable electrical change")
    peers = {net: sorted(f"{ref}.{p}" for ref, item in parts.items() if ref != target
                         for p, n in item["pins"].items() if n == net)
             for net in sorted(set(pins.values()))}
    return dict(version=1, baseline=fingerprint(board), target=target, mapping=mapping,
                original=pins, approved=approved, peers=peers)


def check(before, after, proposal):
    target = proposal["target"]
    expected = plan(before, target, proposal["mapping"])
    if expected != proposal:
        raise ValueError("plan or baseline mismatch")
    a, b = before["parts"], after["parts"]
    errors = review(a, b, target, expected["approved"])
    if target in b and any(a[target][k] != b[target][k] for k in ("x","y","angle","layerId")):
        errors.append(f"placement: {target}")
    if before["geometry"] != after["geometry"]:
        errors.append("protected geometry changed")
    return dict(scope="PCB pad nets and selected geometry only", target=target,
                expected=expected["approved"], observed=b.get(target, {}).get("pins"),
                errors=errors, passed=not errors)


def verify(before_path, after_path, proposal):
    """Compare two saved projects against an independent PCB proposal."""
    before, after = read(before_path), read(after_path)
    pcb = check(before, after, unbind(before_path, proposal))
    original, candidate = audit(before_path), audit(after_path)
    target = proposal["target"]
    errors = list(pcb["errors"])
    changes = bom.delta(bom.inventory(before_path), bom.inventory(after_path))
    if changes:
        errors.append("unexpected BOM changes")
    for label, report in (("baseline", original), ("candidate", candidate)):
        if not report["passed"]:
            errors.append(f"{label} schematic/PCB mismatch or insufficient evidence")
    actual = candidate["schematic"].get(target, {}).get("pins")
    if actual != proposal["approved"]:
        errors.append(f"schematic pin map: {target}")
    if before["parts"][target]["footprint"] != after["parts"].get(target, {}).get("footprint"):
        errors.append("target footprint change needs separate approval")
    for ref, old in original["schematic"].items():
        if ref != target and candidate["schematic"].get(ref) != old:
            errors.append(f"protected schematic entry: {ref}")
    return dict(passed=not errors, target=target, errors=errors, pcb=pcb,
                bom_changes=changes, schematic_observed=actual,
                baseline={k: original[k] for k in ("summary","issues")},
                candidate={k: candidate[k] for k in ("summary","issues")})


def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="action", required=True)
    design = sub.add_parser("design", help="create a native-checked engineering copy")
    design.add_argument("mode", choices=["repair","place","route","width","reroute","substitute"])
    design.add_argument("index")
    design.add_argument("destination")
    design.add_argument("--from-part")
    design.add_argument("--to-part")
    design.add_argument("--targets", nargs="+", default=[])
    design.add_argument("--isolate-nc", nargs="+", default=[])
    design.add_argument("--segment",nargs="+")
    design.add_argument("--bridge",action="store_true",help="route the middle on the opposite outer layer")
    bridge_scan=sub.add_parser("bridge-screen",help="read-only through via screening")
    bridge_scan.add_argument("index")
    bridge_scan.add_argument("--targets",nargs="+",default=[])
    bridge_scan.add_argument("--clearance",type=float,default=6)
    for parser in (design,bridge_scan):
        parser.add_argument("--plating-um",type=float,help="assumed barrel copper thickness for DC estimate")
        parser.add_argument("--max-added-mm",type=float)
        parser.add_argument("--max-delta-mohm",type=float)
    design.add_argument("--slide",action="store_true",help="slide the center of a three-trace chain")
    design.add_argument("--auto-side",action="store_true",help="search both sides around the segment midpoint")
    design.add_argument("--offset",type=float,help="signed local trace offset in mil")
    design.add_argument("--width", type=float, help="trace width in mil")
    design.add_argument("--clearance", type=float, default=6)
    scan = sub.add_parser("detour-screen", help="read-only independent trace and via screening")
    scan.add_argument("index")
    scan.add_argument("--slide",action="store_true")
    scan.add_argument("--offset",type=float,required=True)
    scan.add_argument("--clearance",type=float,default=6)
    scan.add_argument("--targets",nargs="+",default=[])
    pcb = sub.add_parser("pcb-review", help="read-only PCB skill evidence, not production approval")
    pcb.add_argument("index")
    pcb.add_argument("--before")
    pcb.add_argument("--drc", action="store_true", help="run detailed native rules on disposable offline copies")
    pcb.add_argument("--protect", nargs="+", default=[])
    pcb.add_argument("--ground", nargs="+", default=["GND"])
    for command, fields in {"request": ["before","intent","destination"], "preflight": ["before","proposal"], "bom": ["before"], "bom-diff": ["before", "after"], "apply": ["before", "proposal", "destination"], "impact": ["before", "target"], "audit": ["before"], "inspect": ["before"], "plan": ["before","target","mapping"],
                            "verify": ["before","after","proposal"], "check": ["before","after","proposal"]}.items():
        parser = sub.add_parser(command)
        if command == "request":
            parser.add_argument("--pcb", action="store_true", help="include PCB skill evidence in review package")
        if command == "preflight":
            parser.add_argument("--html", action="store_true", help="write a self-contained HTML report to stdout")
        if command in ("preflight", "request"):
            parser.add_argument("--native", action="store_true", help="check original file formats with lceda-pro")
        if command == "bom":
            parser.add_argument("--csv", action="store_true")
        if command == "apply":
            parser.add_argument("--preview", action="store_true", help="offline copy without native format validation")
        for field in fields:
            parser.add_argument(field)
    args = cli.parse_args()
    try:
        if args.action in ("detour-screen","bridge-screen"):
            from pcb_review import inspect_project
            from local_design import screen_detours,screen_slides
            from transaction import binding
            idx,files,board,_=inspect_project(args.index)
            if args.action=="bridge-screen":
                import layer_bridge
                result=layer_bridge.screen(board,args.targets,args.clearance,args.plating_um,
                                           args.max_added_mm,args.max_delta_mohm)
            else:
                screen=screen_slides if args.slide else screen_detours
                result=screen(board,args.offset,args.clearance,args.targets)
            if binding(idx)!=files:
                raise ValueError("concurrent edit")
            print(json.dumps(result,indent=2))
            return int(not result["available"])
        if args.action == "design":
            from design_flow import execute
            result = execute(args)
            print(json.dumps(result, indent=2))
            return int(not result["published"])
        if args.action == "pcb-review":
            from pcb_review import review as pcb_review
            result = pcb_review(args.index, args.before, args.protect, args.ground, drc=args.drc)
            print(json.dumps(result, indent=2))
            return 2 if result["incomplete"] else int(bool(result["blockers"]))
        if args.action == "request":
            result = prepare_review(args.before, args.intent, args.destination, plan, args.native, pcb=args.pcb)
            print(json.dumps(result, indent=2))
            return int(not result["passed"])
        if args.action == "bom":
            report = bom.summary(args.before)
            if args.csv:
                sys.stdout.buffer.write(bom.csv_text(report["items"]).encode("utf-8-sig"))
            else:
                print(json.dumps(report, indent=2))
            return int(bool(report["unmatched"]))
        if args.action == "bom-diff":
            changes = bom.delta(bom.inventory(args.before), bom.inventory(args.after))
            print(json.dumps(changes, indent=2))
            return int(bool(changes))
        if args.action == "preflight":
            proposal = decode(Path(args.proposal).read_text(encoding="utf-8-sig"))
            result = preflight(args.before, proposal, plan, args.native)
            if args.html:
                sys.stdout.buffer.write(render(result, proposal).encode("utf-8"))
            else:
                print(json.dumps(result, indent=2, sort_keys=True))
            return int(not result["passed"])
        if args.action == "apply":
            proposal = decode(Path(args.proposal).read_text(encoding="utf-8-sig"))
            unbind(args.before, proposal, required=True)
            result = apply(args.before, proposal, args.destination, plan, verify, preview=args.preview)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["passed"] else 1
        if args.action in ("audit", "impact"):
            result = audit(args.before) if args.action == "audit" else impact(args.before, args.target)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["passed"] else 1
        if args.action == "verify":
            result = verify(args.before, args.after, decode(Path(args.proposal).read_text(encoding="utf-8-sig")))
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["passed"] else 1
        project_plan = args.action == "plan" and Path(args.before).suffix == ".eprj3"
        files = binding(args.before) if project_plan else None
        before = read(args.before)
        if args.action == "inspect":
            result = before
        elif args.action == "plan":
            result = plan(before, args.target, decode(Path(args.mapping).read_text(encoding="utf-8-sig")))
            if project_plan:
                result.update(version=2, design_files=files)
                unbind(args.before, result)
        else:
            proposal = decode(Path(args.proposal).read_text(encoding="utf-8-sig"))
            result = check(before, read(args.after), unbind(args.before, proposal))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1 if result.get("passed") is False else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
