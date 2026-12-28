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
    if board.get("unnumbered_pad_atoms"):
        raise ValueError("legacy unnumbered pad evidence: use read-only inspection until verified")
    if any(net is None for part in parts.values() for net in part["pins"].values()):
        raise ValueError("unresolved PAD_NET evidence; review the project before planning")
    pins = parts[target]["pins"]
    if not pins or not isinstance(mapping, dict) or set(mapping) != set(pins):
        raise ValueError("supply every old pin exactly once")
    if any(not isinstance(p, str) or not p.strip() for p in mapping.values()):
        raise ValueError("destination pins must be nonempty strings")
    if len(set(mapping.values())) != len(pins):
        raise ValueError("destination collision")
    if not all(isinstance(net,str) and net.strip() for net in pins.values()):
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
    from eco_dossier import build
    evidence=build(before_path,after_path,proposal)
    result=verify_semantic(before_path,after_path,proposal)
    result["scope"]=evidence["status"]
    result["release_ready"]=False
    result["record_redlines"]=evidence["record_redlines"]
    if evidence["status"]=="blocked":
        result["passed"]=False
        result["errors"].extend(evidence["issues"])
    return result

def verify_semantic(before_path, after_path, proposal):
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
    compare=sub.add_parser("quality-compare",help="compare two saved boards with optional bound CAM exports")
    for side in ("before","after"):
        compare.add_argument(side)
        compare.add_argument("--"+side+"-cam")
        compare.add_argument("--"+side+"-manifest")
    design = sub.add_parser("design", help="create a native-checked engineering copy")
    design.add_argument("mode", choices=["repair","place","route","width","reroute","substitute"])
    design.add_argument("index")
    design.add_argument("destination")
    for dim in ("board-width","board-height","edge-mm"):
        design.add_argument("--"+dim,type=float)
    design.add_argument("--use-ai",action="store_true")
    design.add_argument("--intent-text",default="")
    design.add_argument("--reviewed-plan")
    design.add_argument("--dot-source",help="Original project selected in the desktop interface")
    design.add_argument("--dot-wait",action="store_true",help="user-confirmed local Dot wait in an existing preview process")
    design.add_argument("--dot-wait-seconds",type=int,default=1800,help="bounded local preview wait")
    design.add_argument("--dot-max-revisions",type=int,choices=[0,1,2],default=0,
                        help="explicit Dot preview revision authorization; 0 preserves V1 workflow")
    design.add_argument("--dot-until-minutes",type=int,choices=[-1,0,30,60,120],default=0,
                        help="explicit continuous Dot preview total minutes; 0 preserves V1/V2; mutually exclusive with fixed revisions")
    design.add_argument("--dot-binding-sha",help="locally captured source identity SHA256 for the approved preview")
    design.add_argument("--skill-plan",choices=["local","global"])
    design.add_argument("--geometry-preview",action="store_true")
    design.add_argument("--visual-rework",action="store_true",help="authorize API top/bottom route images and one feedback replan, preview only")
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
            for k in ("intent","proof","approval","document","digest"):
                parser.add_argument("--"+k,required=True)
            parser.add_argument("--preview", action="store_true", help="offline copy without native format validation")
        for field in fields:
            parser.add_argument(field)
    args = cli.parse_args()
    try:
        if args.action=="quality-compare":
            import quality_compare
            print(json.dumps(quality_compare.compare(args),ensure_ascii=False))
            return 0
        if args.action in ("detour-screen","bridge-screen"):
            from pcb_review import inspect_project
            from local_design import screen_detours,screen_slides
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
            if args.dot_until_minutes and args.dot_max_revisions:
                raise ValueError("V2 and V3 authorizations are mutually exclusive")
            if (args.dot_max_revisions or args.dot_until_minutes) and not (args.dot_wait and args.geometry_preview and args.use_ai
                    and args.mode in ("place","route") and args.skill_plan and not args.reviewed_plan):
                raise ValueError("Dot revisions require explicitly authorized AI layout/route read-only preview")
            if getattr(args,"dot_wait",False):
                import re
                valid_time=(args.dot_wait_seconds==1800 if args.dot_until_minutes==-1 else args.dot_wait_seconds==args.dot_until_minutes*60 if args.dot_until_minutes
                            else 1<=args.dot_wait_seconds<=1800)
                if not args.geometry_preview or not args.use_ai or not valid_time or not re.fullmatch(r"[0-9a-f]{64}",args.dot_binding_sha or ""):
                    raise ValueError("Dot 持续等待只支持用户确认过的只读预览，最长30分钟")
                import ai_service
                if ai_service.load().get("mode")!="dot":
                    raise ValueError("Dot 持续等待不能用于其它 AI 模式")
                if args.dot_until_minutes:
                    from dot_flow_runtime import begin_continuous
                    begin_continuous(args.dot_until_minutes)
            result = execute(args)
            if args.geometry_preview:
                if getattr(args,"dot_wait",False):
                    from dot_flow_runtime import check_active,finish
                    if result.get("edits",{}).get("rework_status")=="failed":
                        evidence=result["edits"]
                        detail=evidence.get("rework_error","Bounded Dot preview was rejected")
                        finish("failed",detail)
                        # No top-level after or AI approval policy can enter
                        # the ordinary ChangePreview/Generate code path.
                        best={k:result[k] for k in ("before","after","files","targets") if k in result}
                        best["edits"]={k:v for k,v in evidence.items() if k!="ai_policy"}
                        best.update(published=False,release_ready=False,read_only=True)
                        print(json.dumps(dict(error=detail,best_candidate=best,published=False,release_ready=False)))
                        return 2
                    check_active()
                    finish("complete","本地只读预览已完成，等待用户查看；尚未生成任何工程副本。")
                print(json.dumps(result))
                return 0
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
            result = apply(args.before, proposal, args.destination, plan, verify, preview=args.preview, credentials=vars(args))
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
        project_plan = args.action == "plan" and Path(args.before).suffix.lower() == ".eprj3"
        files = binding(args.before) if project_plan else None
        before = read(args.before,allow_empty=args.action=="inspect")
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
        # Dot handoff is a pending task, not a failed or approved geometry result.
        if getattr(args,"dot_wait",False):
            from dot_flow_runtime import finish
            detail=str(exc)
            terminal_state=getattr(exc,"terminal_state",None) if getattr(args,"dot_until_minutes",0) else None
            state=terminal_state or ("cancelled" if "已取消" in detail else "timeout" if "超时" in detail else "failed")
            finish(state,detail[:1200])
        try:
            from dot_bridge import DotPending
            if isinstance(exc,DotPending):
                print(json.dumps(exc.to_dict(),ensure_ascii=False))
                return 3
        except ImportError:pass
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    finally:
        if getattr(args,"dot_wait",False):
            from dot_flow_runtime import finish_if_running
            finish_if_running()


if __name__ == "__main__":
    sys.exit(main())
