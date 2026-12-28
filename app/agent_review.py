"""Local tool boundary for a host agent. No model output can select a write path."""
from pathlib import Path
from output_paths import allowed_destination
import json
import tempfile

import bom
from native import decode, read
from preflight import preflight
from report import render
from transaction import binding, publish, unbind


def strings(value, field):
    if not isinstance(value, list) or not all(
            isinstance(v, str) and v and v == v.strip() for v in value):
        raise ValueError(f"{field} must be a list of nonempty strings")
    if len(set(value)) != len(value):
        raise ValueError(f"duplicate entry in {field}")
    return value


def resolve(board, request):
    if not isinstance(request, dict):
        raise ValueError("expected an intent object")
    allowed = {"target", "swap_pins", "swap_nets", "protect_nets", "protect_refs", "expected"}
    extra = set(request) - allowed
    if extra:
        raise ValueError(f"unsupported fields: {sorted(extra)}")
    parts = board["parts"]
    ref = request.get("target")
    if not isinstance(ref, str) or ref not in parts:
        raise ValueError("unknown target; inspect exact designators")
    protected = set(strings(request.get("protect_refs", []), "protect_refs"))
    if protected - parts.keys() or ref in protected:
        raise ValueError("unknown or conflicting protected designator")
    pins = parts[ref]["pins"]
    nets = {net for part in parts.values() for net in part["pins"].values()}
    locked = set(strings(request.get("protect_nets", []), "protect_nets"))
    if locked - nets:
        raise ValueError("unknown protected net")
    expected = request.get("expected", {})
    if not isinstance(expected, dict) or any(
            p not in pins or pins[p] != n for p,n in expected.items()):
        raise ValueError("stated pin/network assumptions disagree with saved PCB")
    modes = set(request) & {"swap_pins", "swap_nets"}
    if len(modes) != 1:
        raise ValueError("specify exactly one of swap_pins or swap_nets")
    mode = modes.pop()
    pair = strings(request[mode], mode)
    if len(pair) != 2:
        raise ValueError("a swap requires two entries")
    if mode == "swap_nets":
        selected = []
        for net in pair:
            candidates = [p for p,n in pins.items() if n == net]
            if len(candidates) != 1:
                raise ValueError(f"specify pin numbers for {net!r}; matches: {candidates}")
            selected.append(candidates[0])
        pair = selected
    if not set(pair) <= pins.keys():
        raise ValueError("unknown pin")
    x, y = pair
    if locked.intersection((pins[x],pins[y])):
        raise ValueError("swap violates protected net")
    mapping = {p:p for p in pins}
    mapping[x], mapping[y] = y, x
    return ref, mapping


def prepare_review(index, intent_file, destination, planner, native=False, *, pcb=False):
    index = Path(index).resolve(strict=True)
    dest = Path(destination).absolute()
    if index.suffix.lower() != ".eprj3" or not allowed_destination(index.parent,dest):
        raise ValueError("use an .eprj3 index and an external review directory")
    if dest.exists() or dest.is_symlink() or not dest.parent.is_dir():
        raise ValueError("select a new directory under an existing parent")
    request = decode(Path(intent_file).read_text(encoding="utf-8-sig"))
    files = binding(index)
    board = read(index)
    ref, mapping = resolve(board, request)
    proposal = dict(planner(board,ref,mapping), version=2, design_files=files)
    report = preflight(index,proposal,planner,native)
    materials = bom.summary(index)
    result = dict(passed=report["passed"], target=ref, changes=report["changes"],
                  blockers=report["blockers"], issues=len(report["issues"]),
                  material=materials["items"].get(ref), directory=str(dest),
                  project_modified=False)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".review-") as tmp:
        folder = Path(tmp)/"review"
        folder.mkdir()
        if pcb:
            from pcb_review import review
            evidence = review(index)
            if evidence["design_files"] != files:
                raise ValueError("PCB review baseline mismatch")
            result["pcb_review"] = dict(status=evidence["status"], release_ready=False,
                                        blockers=evidence["blockers"], incomplete=evidence["incomplete"])
            (folder/"pcb-review.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            report["pcb_review"] = result["pcb_review"]
        for name, obj in (("intent",request),("preflight",report),("summary",result)):
            (folder/(name+".json")).write_text(json.dumps(obj, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
        if report["passed"]:
            (folder/"proposal.json").write_text(json.dumps(proposal,indent=2), encoding="utf-8")
        (folder/"review.html").write_text(render(report,proposal), encoding="utf-8")
        (folder/"components.csv").write_bytes(bom.csv_text(materials["items"]).encode("utf-8-sig"))
        unbind(index,proposal,required=True)
        publish(folder,dest)
    return result
