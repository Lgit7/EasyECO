"""Native checks on a disposable offline copy. Never operate on a user session."""
from collections import Counter
import json
from pathlib import Path
from output_paths import copy_project
import shutil
import subprocess
import sys
import tempfile

from native import decode, read
from crosscheck import audit
from bom import inventory
from pcb_review import inspect_project
from transaction import binding

CODE = """
for (let i=0; i<30; i++) {
  if (await eda.dmt_Project.waitForReady()) break;
  if (i===29) throw Error("project not ready");
  await new Promise(resolve=>setTimeout(resolve,500));
}
const {pages, board} = __CLI__.args;
async function open(id) {
  const tab = await eda.dmt_EditorControl.openDocument(id);
  if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab)) throw Error("document not ready "+id);
}
for (const id of pages) await open(id);
const sch = await eda.sch_Drc.check(true, false, true);
const source = await eda.sch_Netlist.getNetlist('JLCEDA');
await open(board);
const pcb = await eda.pcb_Drc.checkDetailed({includeGroups:true});
const layout = await eda.pcb_Net.getNetlist('JLCEDA');
return {sch,pcb,source,layout};
"""


def _win_command_units(cmd):
    # CreateProcessW counts UTF-16 code units including the final NUL.
    return len(subprocess.list2cmdline(cmd).encode("utf-16-le")) // 2 + 1


def cli(*args, overflow_source=None):
    exe = shutil.which("lceda-pro")
    if not exe:
        raise OSError("lceda-pro missing")
    cmd = [exe, *args]
    options = {}
    if (overflow_source is not None and sys.platform == "win32"
            and _win_command_units(cmd) > 32767):
        if (len(args) < 5 or args[0] != "invoke" or args[-4] != "--args"
                or args[-2] != "--code"):
            raise ValueError("unexpected native stdin invocation")
        # One native invocation, never retry a timed-out or partially executed edit.
        cmd = [*cmd[:-4], "--code-file", "-"]
        if _win_command_units(cmd) > 32767:
            raise ValueError("native invocation still exceeds the Windows command limit")
        options["input"] = overflow_source().encode("utf-8")
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=150, **options)
    except subprocess.TimeoutExpired as exc:
        raise OSError("native check timeout") from exc
    response = json.loads(proc.stdout)
    if proc.returncode or response.get("ok") is not True:
        raise ValueError(str(response.get("error"))[:900])
    return response["value"]


def uuid(path, kind):
    ids = []
    for line in path.read_text("utf-8-sig").splitlines():
        if not line.strip():
            continue
        head, body = line.split("||", 1)
        if decode(head)["type"] == "DOCHEAD":
            doc = decode(body.removesuffix("|"))
            if doc["docType"] == kind:
                ids.append(doc["uuid"])
    if len(ids) != 1 or not ids[0]:
        raise ValueError("ambiguous document identity")
    return ids[0]


def compare_exports(source, layout, saved, *, pcb_scope=False):
    """Compare native JLCEDA 2.0 exports and require independent disk coverage."""
    def parse(data):
        if data["version"] != "2.0.0" or not data["components"]:
            raise ValueError("unsupported or empty native netlist")
        parts = {}
        for uid, item in data["components"].items():
            props = item["props"]
            ref = props["Designator"]
            if not ref or ref in parts or not uid or props.get("Unique ID") != uid:
                raise ValueError("ambiguous native designator or Unique ID")
            pins = {}
            for key, pin in item["pinInfoMap"].items():
                if not key or pin["number"] != key or not isinstance(pin["net"], str):
                    raise ValueError("ambiguous native pin number or network")
                pins[key] = pin["net"]
            parts[ref] = dict(uid=uid, footprint=props["Footprint"], pins=pins)
        return parts

    a, b = decode(source), decode(layout)
    if not a.get("projectId") or a["projectId"] != b["projectId"]:
        raise ValueError("native exports from different projects")
    sch, pcb = parse(a), parse(b)
    if (pcb.keys() != saved.keys() or any(pcb[r]["pins"] != saved[r]["pins"]
            or pcb[r]["footprint"] != saved[r]["footprint"] for r in pcb)):
        raise ValueError("PCB export does not cover the saved board")
    if pcb_scope:sch={r:v for r,v in sch.items() if r in saved}
    findings = []
    matched = 0
    for ref in sorted(sch.keys() | pcb.keys()):
        left, right = sch.get(ref, {}), pcb.get(ref, {})
        for field in ("uid", "footprint"):
            if left.get(field) != right.get(field):
                findings.append(dict(ref=ref, field=field, schematic=left.get(field), pcb=right.get(field)))
        x, y = left.get("pins", {}), right.get("pins", {})
        for key in sorted(x.keys() | y.keys()):
            if x.get(key) != y.get(key):
                findings.append(dict(ref=ref, pin=key, field="net", schematic=x.get(key), pcb=y.get(key)))
            else:
                matched += 1
    return dict(schematic_parts=len(sch), pcb_parts=len(pcb), matched_pins=matched,
                differences=findings, by_field=dict(Counter(i["field"] for i in findings)))


def authority_tool():
    """Identity of the fresh official CLI/bridge, not a downloaded report."""
    from conversion_cache import version_fingerprint
    native = version_fingerprint()
    status = cli("doctor")
    version = status.get("bridgeVersion") if isinstance(status,dict) else None
    if not isinstance(version,str) or not version or not all(status.get(k) is True
            for k in ("connected","versionMatch","resultChannel")):
        raise ValueError("native authority: official bridge/version not verified")
    return dict(cli_sha256=native["cli_sha256"],cli_path=native["cli_path"],
                bridge_version=version,verified=True)


def run(index, *, export_capture=None,pcb_scope=False,netlist_authority=False,original_source=None):
    index, files, board, pages = inspect_project(index)
    if len({p.parent for p in pages}) != 1:
        raise ValueError("one schematic required")
    proof=None
    tool_before=tool_after=None
    original_identity=None
    if netlist_authority and original_source is not None:
        from dot_bridge import project_binding
        original_identity=project_binding({"dot_source":str(original_source)},index)
    args = dict(board=uuid(board,"PCB"), pages=[uuid(p,"SCH_PAGE") for p in pages])
    if len(set(args["pages"])) != len(pages):
        raise ValueError("duplicate pages")
    with tempfile.TemporaryDirectory(prefix="easyeco-drc-") as tmp:
        copy = Path(tmp)/"copy"/index.name
        copy_project(index.parent,copy.parent)
        if binding(copy) != files:
            raise ValueError("copy mismatch")
        from task_feedback import progress
        progress("原生核对 1/3 · 已核对副本，打开离线会话")
        session = cli("open", "--path", str(copy), "--mode", "offline", "--headless")
        sid = str(session["sessionId"])
        try:
            if Path(session["path"]).resolve() != copy.resolve() or not session["headless"]:
                raise ValueError("unexpected native session")
            if netlist_authority:tool_before=authority_tool()
            progress("原生核对 2/3 · 等待原生检查回执")
            result = cli("invoke","--session",sid,"--timeout","120000","--args",json.dumps(args),
                         "--code",CODE)
            if netlist_authority:tool_after=authority_tool()
        finally:
            cli("session","close","--session",sid)
        progress("原生核对 3/3 · 回读副本与比对网表")
        after = binding(copy)
        source, layout = result.pop("source", None), result.pop("layout", None)
        if export_capture is not None:
            export_capture.update(source=source, layout=layout)
        try:
            exports = compare_exports(source, layout, read(index)["parts"],pcb_scope=pcb_scope)
        except (TypeError, KeyError, AttributeError, ValueError) as exc:
            exports = dict(error=str(exc))
        try:
            original, reopened = audit(index,pcb_scope=pcb_scope), audit(copy,pcb_scope=pcb_scope)
            readback = dict(summary=reopened["summary"], pcb_equal=read(index)==read(copy),
                            schematic_equal=original["schematic"]==reopened["schematic"],
                            bom_equal=inventory(index)==inventory(copy))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            readback = dict(error=str(exc))
        if binding(copy) != after:
            raise ValueError("reopened copy changed during readback")
        if binding(index) != files:
            raise ValueError("native session changed design files")
        if netlist_authority:
            from native_authority import build
            if tool_before!=tool_after:
                raise ValueError("native authority: CLI binary or bridge version changed during export")
            if original_source is not None and original_identity!=project_binding({"dot_source":str(original_source)},index):
                raise ValueError("native authority: original input changed during export")
            proof=build(index,source,layout,design_files=files,reopened_files=after,documents=args,
                        tool=tool_after,pcb_scope=pcb_scope,original_source=original_source)
            # Replace only the incomplete old parser comparison. Preserve raw
            # native ERC/DRC results, local readback, evidence and all later gates.
            exports={k:proof[k] for k in ("schematic_parts","pcb_parts","matched_pins","differences","by_field")}
            exports["authority"]="strict fresh native paired netlist"

    changed = sorted(k for k in files.keys() | after.keys() if files.get(k) != after.get(k))
    report=dict(design_files=files, reopened_files=after, changed_on_open=changed,
                documents=args, results=result, readback=readback, netlists=exports)
    if proof is not None:report["native_authority"]=proof
    from import_changes_diagnostic import diagnose as diagnose_import_changes
    observed=diagnose_import_changes(source,layout,result,proof)
    if observed is not None:report["import_changes_diagnostic"]=observed
    return report


def summarize(report):
    results = report["results"]
    sch, pcb = results["sch"], results["pcb"]
    if not isinstance(sch, list) or not isinstance(pcb, dict):
        raise ValueError("missing detailed native results")
    for item in sch:
        if (not isinstance(item, dict) or not item.get("rule")
                or item.get("type") not in ("fatalError", "error", "warn")):
            raise ValueError("unknown schematic result")
    violations = pcb["violations"]
    if (not isinstance(violations, list) or pcb["totalCount"] != len(violations)
            or pcb["failedItems"] != 0 or not pcb.get("groups")
            or pcb["state"] != ("failed" if violations else "passed")
            or any(not isinstance(v, dict) or not v.get("errorType") for v in violations)):
        raise ValueError("incomplete or inconsistent PCB DRC")
    readback = report["readback"]
    consistent = all(readback.get(k) is True for k in ("pcb_equal","schematic_equal","bom_equal"))
    return dict(schematic=dict(Counter(i["type"] for i in sch)),
                pcb=dict(Counter(i["errorType"] for i in violations)),
                unchanged_readback=consistent, clean=consistent and not sch and not violations
                and report["netlists"].get("differences") == [])


def compare(old, new):
    """Use multiset differences. Matching counts can hide different objects."""
    if old["documents"]["board"] != new["documents"]["board"] or (
            sorted(old["documents"]["pages"]) != sorted(new["documents"]["pages"])):
        raise ValueError("DRC document identities changed")
    def signatures(report):
        summarize(report)
        entries = [("sch", item) for item in report["results"]["sch"]]
        entries.extend(("pcb", {k:v for k,v in item.items() if k != "globalIndex"})
                       for item in report["results"]["pcb"]["violations"])
        return Counter(json.dumps(pair, sort_keys=True) for pair in entries)
    a, b = signatures(old), signatures(new)
    return dict(added=[json.loads(s) for s in sorted((b-a).elements())],
                removed=[json.loads(s) for s in sorted((a-b).elements())],
                retained=sum((a & b).values()))


def attach(report, index, before=None):
    """Keep native failures separate from offline evidence and ECO eligibility."""
    runs = report["native_drc"] = {}
    for key, path, expected in (("candidate",index,"design_files"),("baseline",before,"baseline_files")):
        if path is None:
            continue
        item = runs[key] = run(path)
        if item["design_files"] != report[expected]:
            raise ValueError("native/offline baseline mismatch")
        item["summary"] = summarize(item)
        if "error" in item["netlists"]:
            report["incomplete"].append(f"{key} native netlists: {item['netlists']['error']}")
        elif key == "candidate" and item["netlists"]["differences"]:
            report["blockers"].append("native netlist differences")
    if before:
        runs["delta"] = compare(runs["baseline"],runs["candidate"])
    summary = runs["candidate"]["summary"]
    if not summary["unchanged_readback"]:
        report["incomplete"].append("native readback changed or could not be verified")
    for name, label, code in (("schematic","ERC","SCH-01"),("pcb","DRC","PCB-01")):
        report["unverified"].remove(label)
        report.setdefault("lint", {})[code] = summary[name] or "no reported violations"
        if summary[name]:
            report["blockers"].append(code+" native findings")
    if before and not runs["baseline"]["summary"]["unchanged_readback"]:
        report["incomplete"].append("native baseline readback mismatch")
    if before and runs["delta"]["added"]:
        report["blockers"].append("native findings introduced")
