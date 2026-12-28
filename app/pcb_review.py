"""Read-only PCB skill bridge. Evidence is scoped to saved files, never a release."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

import bom
from crosscheck import audit
from edit import one
from native import decode, digest, read, records
from preflight import route_scope
from transaction import binding

STAGES = ("逐页原理图", "布局规划", "布局预审", "布线与整网回归", "逐层与视觉精修", "独立复验")
TOOLS = ("schematic_review", "wire_spans", "board_preflight", "route_audit",
         "opening_view", "silk_review", "teardrop_review")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lint(parts, items):
    names = {n for part in parts.values() for n in part["pins"].values()}
    missing = []
    for ref, item in items.items():
        if re.match(r"^(TP|MK|MH|FID|LOGO|H)", ref, re.I):
            continue
        if str(item.get("Add into BOM")).lower() in ("false", "0", "no"):
            continue
        if not str(item.get("Supplier Part") or "").strip() and not re.match(
                r"^C\d+", str(item.get("Manufacturer Part") or ""), re.I):
            missing.append(ref)
    return {"SCH-04": sorted(n for n in names if isinstance(n,str) and re.fullmatch(
                r"NET\d+|SIG\d+|N\$\d+|UNNAMED\d*|WIRE\d+", n, re.I)),
            "SCH-05": sorted(missing),
            "name_only_candidates": {r:m.group(1) for r in missing
                if (m := re.search(r"\((C[0-9]+)\)", str(items[r].get("Name") or "")))},
            "PCB-13-components": sorted(ref for ref, part in parts.items()
                                        if max(abs(part["x"]), abs(part["y"])) > 1_000_000),
            "SCH-01": "unverified", "PCB-01": "unverified"}


def invoke(script, path, args):
    try:
        proc = subprocess.run([sys.executable, "-E", "-s", "-X", "utf8", "-B",
                               str(script), str(path), *args], capture_output=True,
                              cwd=script.parent, timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("skill timed out") from exc
    try:
        data = decode(proc.stdout.decode("utf8"))
    except ValueError as exc:
        raise ValueError(proc.stderr.decode("utf8", "replace")[-500:] or "invalid output") from exc
    expected = 0
    if not isinstance(data, dict) or not data:
        raise ValueError("empty skill result")
    if script.stem == "board_preflight" and data["review"]:
        expected = 2
    if script.stem == "route_audit":
        expected = 2 if data["failures"] else int(bool(data["review"]))
    if script.stem == "teardrop_review" and data.get("issues"):
        expected = 1
    if proc.returncode != expected or data.get("status") == "BLOCKED":
        raise ValueError(str(data)[:300])
    fingerprint = "pcb_hash" if script.stem == "teardrop_review" else "sha256"
    if script.stem != "opening_view" and data.get(fingerprint) != sha(path):
        raise ValueError("skill input hash mismatch")
    return data


def layers(path):
    active = {1, 2}
    states = {}
    for tag, key, obj in records(path, "PCB"):
        if tag == "LAYER" and obj.get("layerType") == "SIGNAL":
            lid = obj.get("layerId") or decode(key)[1]
            states[lid] = obj.get("use")
        if tag in ("LINE", "ARC", "FILL", "POLY", "POUR") and obj.get("netName"):
            active.add(obj["layerId"])
    return active | {k for k, v in states.items() if v}, sorted(k for k in active if states.get(k) is False)


def protected_features(board, parts, protected):
    """Cover placement and copper that the line/via route metrics do not include."""
    features = {net: [] for net in protected}
    pours = {}
    rows = list(records(board, "PCB"))
    for kind, key, obj in rows:
        if kind == "POUR":
            pours[key] = obj.get("netName")
    for kind, key, obj in rows:
        net = obj.get("netName")
        if kind == "POURED":
            net = pours.get(decode(key)[1])
        elif kind not in {"POUR", "TEARDROP", "PAD", "REGION", "TRACK", "COPPER",
                          "SOLIDREGION", "PLANE"}:
            continue
        if net in features:
            features[net].append(json.dumps([kind, obj], sort_keys=True))
    for ref, part in parts.items():
        for pin, net in part["pins"].items():
            if net in features:
                location = [part[k] for k in ("x", "y", "layerId", "angle", "footprint")]
                features[net].append(json.dumps([ref, pin, location]))
    return {net:digest(items) for net, items in features.items()}


def inspect_project(index, *, allow_pcb_only=False):
    index = Path(index).resolve(strict=True)
    if index.suffix.lower() != ".eprj3" or list(index.parent.glob("*.eprj3")) != [index]:
        raise ValueError("select a single-project .eprj3 directory")
    files = binding(index)
    board = one((index.parent/"pcb").glob("*.epcb2"), "PCB")
    pages = sorted((index.parent/"sch").rglob("*.esch2"))
    if not pages and not allow_pcb_only:
        raise ValueError("该工程只有 PCB，缺少原理图，不能执行跨文档审计或工程变更")
    return index, files, board, pages


def review(index, before=None, protect=(), ground=("GND",), *, drc=False,pcb_scope=False):
    if protect and not before:
        raise ValueError("--protect requires --before")
    index, files, board, pages = inspect_project(index)
    root = Path(__file__).resolve().parent.parent/"skills"
    from layout_skill import SCRIPTS as scripts
    refs = scripts.parent/"references"
    sources = [root/s/"SKILL.md" for s in ("pcb", "pcb-lint")]+[scripts.parent/"SKILL.md"]
    sources += [refs/"acceptance.md", refs/"review-guidance.md"]
    sources += [scripts/(s+".py") for s in (*TOOLS, "composition", "cluster_review", "teardrop_cam")]
    hashes = {p.relative_to(root if p.is_relative_to(root) else scripts.parent.parent).as_posix():sha(p) for p in sources}
    blockers, gaps = [], []
    result = dict(design_files=files, skills=hashes, blockers=blockers, incomplete=gaps,
                  pages={}, release_ready=False, unverified=["ERC", "DRC", "CAM", "visual", "assembly"])
    parts = read(index)["parts"]
    result["parts"] = len(parts)
    try:
        data = audit(index,pcb_scope=pcb_scope)
        result["connectivity"] = {k:data[k] for k in ("summary", "issues", "passed")}
        result["connectivity"]["nc_candidates"] = [
            [i["ref"], i["pin"]] for i in data["issues"] if i.get("schematic") == "NC"
            and i.get("pcb") == ""]
        if not data["passed"]:
            blockers.append("schematic/PCB mismatch or insufficient evidence")
    except (ValueError, KeyError, TypeError) as exc:
        gaps.append(f"connectivity: {exc}")
    try:
        inventory=bom.inventory(index)
        result["lint"] = lint(parts, {r:v for r,v in inventory.items() if r in parts} if pcb_scope else inventory)
        if result["lint"]["SCH-05"]:
            blockers.append("SCH-05 missing supplier part")
    except (ValueError, KeyError, TypeError) as exc:
        gaps.append(f"BOM: {exc}")

    def run(name, path, *args):
        try:
            return invoke(scripts/(name+".py"), path, args)
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            gaps.append(f"{name} {path.name}: {exc}")
            return {}

    with tempfile.TemporaryDirectory() as tmp:
        for page in pages:
            if pcb_scope and not any(t=="ATTR" and o and o.get("key")=="Designator" and o.get("value") in parts for t,i,o in records(page,"SCH_PAGE")):continue
            rel = page.relative_to(index.parent).as_posix()
            entry = result["pages"][rel] = {}
            source = page
            raw = page.read_bytes()
            if raw.rstrip().endswith(b"||"):
                # Geometry-only interpretation. Never relax the electrical reader.
                source = Path(tmp)/page.name
                source.write_bytes(raw.rstrip()+b"|")
                entry["terminal_empty_record_assumed_deleted"] = True
                entry["geometry_input_sha256"] = sha(source)
            for name in TOOLS[:2]:
                entry[name] = run(name, source)
                entry[name].pop("path", None)

    used, disabled = layers(board)
    extra = []
    if before:
        old, old_files, old_board, _ = inspect_project(before)
        result["baseline_files"] = old_files
        used |= layers(old_board)[0]
        extra = ["--before", str(old_board)]
        if protect:
            extra += ["--protect", *protect]
        old_parts = read(old)["parts"]
        if protect:
            prior = protected_features(old_board, old_parts, protect)
            current = protected_features(board, parts, protect)
            result["protected_features"] = dict(before=prior, after=current)
            for net in protect:
                if prior[net] != current[net]:
                    blockers.append(f"protected placement or copper changed: {net}")

        def endpoints(snapshot, net):
            return sorted([r, p] for r, part in snapshot.items() for p, n in part["pins"].items() if n == net)
        for net in protect:
            if endpoints(old_parts, net) != endpoints(parts, net) or not endpoints(parts, net):
                blockers.append(f"protected pad endpoints changed or missing: {net}")
    result.update(signal_layers=sorted(used), disabled_layers_with_copper=disabled,
                  protected=list(protect), ground=list(ground))
    if disabled:
        blockers.append("copper on disabled signal layer")
    for name in TOOLS[2:]:
        args = ["--layers", *map(str, sorted(used)), "--ground", *ground, *extra] if name == "route_audit" else []
        result[name] = run(name, board, *args)
    routes = result["route_audit"]
    unrouted = not route_scope(board, set())["total"]
    result["routing"] = "unrouted" if unrouted else "geometry_present"
    failures = list(routes.get("failures", []))
    if unrouted and not protect and (not before or not route_scope(old_board, set())["total"]):
        failures = [f for f in failures if f not in ("no_signal_lines_in_selected_layers", "unusable_baseline")]
    blockers.extend(failures)
    if result["teardrop_review"].get("issues"):
        blockers.append("teardrop issues")
    if drc:
        from native_drc import attach
        try:
            attach(result, index, before)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            gaps.append(f"native DRC: {exc}")
    if routes and not unrouted and not failures and any(
            "protected" in str(issue) for issue in blockers):
        failures.append("protected changes")
    result["stages"] = dict(zip(STAGES, [
        "incomplete" if gaps else "review", "manual", "review",
        "blocked" if failures else "unrouted" if unrouted else "review",
        "review", ("incomplete" if gaps else "blocked" if blockers else "review") if drc else "unverified"]))
    if binding(index) != files or (before and binding(old) != old_files):
        raise ValueError("project changed during review")
    if any(sha(p) != hashes[p.relative_to(root if p.is_relative_to(root) else scripts.parent.parent).as_posix()] for p in sources):
        raise ValueError("skill changed during review")
    result["status"] = "blocked" if blockers else "incomplete" if gaps else "review"
    return result
