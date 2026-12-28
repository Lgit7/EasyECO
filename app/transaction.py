"""Publish a verified project copy, never edit the input directory."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import sys
import subprocess

from edit import prepare
from native import read
from output_paths import project_entries,copy_project,allowed_destination


def publish(stage, dest):
    # Windows rename already rejects existing directories. On POSIX an
    # ordinary rename can silently replace an empty destination.
    if os.name == "nt":
        stage.rename(dest)
        return
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(dest), 1)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(os.fsencode(stage), os.fsencode(dest), 4)
    else:
        raise OSError("no atomic no-replace rename available")
    if result:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def manifest(root):
    root=Path(root).resolve(strict=True)
    result = {}
    for path in project_entries(root):
        info = path.lstat()
        if path.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("linked project entries are unsupported")
        if path.is_dir():
            if path.name == ".git":
                raise ValueError("select a dedicated EDA project directory")
            continue
        if not path.is_file():
            raise ValueError("special project entries are unsupported")
        with path.open("rb") as stream:
            result[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def binding(index):
    """Bind the plan to the actual saved design, ignoring temporary/log files."""
    index = Path(index)
    names = {".eprj3", ".epcb2", ".esch2", ".epan2", ".ecfg", ".evar"}
    return {k: v for k, v in manifest(index.parent).items()
            if Path(k).suffix.lower() in names}


def unbind(index, proposal, *, required=False):
    if not isinstance(proposal, dict):
        raise ValueError("expected plan object")
    if "design_files" not in proposal:
        if required:
            raise ValueError("regenerate a project plan from .eprj3 before applying")
        return proposal
    if proposal.get("version") != 2 or proposal["design_files"] != binding(index):
        raise ValueError("project file mismatch; regenerate and review the plan")
    return dict({k: v for k,v in proposal.items() if k != "design_files"}, version=1)


def validate(path):
    exe = shutil.which("lceda-pro")
    if not exe:
        raise OSError("lceda-pro missing from PATH; use --preview only for offline inspection")
    try:
        proc = subprocess.run([exe, "format", "validate", "--file", str(path),
                               "--max-problems", "10"], capture_output=True, timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise OSError("native validation timed out") from exc
    payload = json.loads(proc.stdout)
    value = payload.get("value") or {}
    summary = value.get("summary") or {}
    passed = (proc.returncode == 0 and payload.get("ok") is True
              and value.get("ok") is True and summary.get("error") == 0)
    return dict(passed=passed, summary=summary, problems=value.get("problems", []),
                error=payload.get("error"))


def apply(index, proposal, destination, planner, verifier, *, preview=False, credentials=None):
    index = Path(index).resolve(strict=True)
    source = index.parent
    dest = Path(destination).absolute()
    if os.path.lexists(dest) or not allowed_destination(source,dest):
        raise ValueError("output must be a new directory outside the source")
    if index.suffix.lower() != ".eprj3" or len(list(source.glob("*.eprj3"))) != 1:
        raise ValueError("select a dedicated single-project folder")
    if source == source.parent:
        raise ValueError("invalid source root")
    if not dest.parent.is_dir():
        raise ValueError("output parent must exist")
    from swap_eligibility import check_files
    qualification=check_files(index,proposal,credentials)
    initial = manifest(source)
    if planner(read(index), proposal["target"], proposal["mapping"]) != unbind(index, proposal):
        raise ValueError("stale or modified plan")
    with tempfile.TemporaryDirectory(prefix=".easyeco-", dir=dest.parent) as tmp:
        stage = Path(tmp)/"project"
        copy_project(source,stage)
        if manifest(stage) != initial:
            raise ValueError("source changed during copy")
        candidate = stage/index.name
        docs = prepare(candidate, proposal)
        expected = dict(initial)
        for doc in docs:
            key = doc.path.relative_to(stage).as_posix()
            raw = b"".join(doc.changes.get(i, line) for i, line in enumerate(doc.lines))
            expected[key] = hashlib.sha256(raw).hexdigest()
            doc.save()
        if check_files(index,proposal,credentials)!=qualification:
            raise ValueError("换脚授权在执行期间发生变化")
        result = verifier(index, candidate, proposal)
        if not result["passed"]:
            return dict(published=False, passed=False, verification=result)
        validation = {}
        if not preview:
            for doc in docs:
                key = doc.path.relative_to(stage).as_posix()
                validation[key] = validate(doc.path)
            if not all(item["passed"] for item in validation.values()):
                return dict(passed=False, published=False, native=validation, verification=result)
        if manifest(stage) != expected or manifest(source) != initial:
            raise ValueError("unexpected staged changes or concurrent source edit")
        report = dict(qualification=qualification,release_ready=False,plan=proposal, verification=result, preview=preview, native=validation,
                      changes={k:dict(before=v,after=expected[k]) for k,v in initial.items()
                               if v != expected[k]}, status="offline preview only" if preview else "format checked; native ERC/DRC required")
        name = "easyeco-report.json"
        version = 1
        while (stage/name).exists():
            version += 1
            name = f"easyeco-report-{version}.json"
        with (stage/name).open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
        if os.path.lexists(dest):
            raise FileExistsError("output appeared during validation")
        if check_files(index,proposal,credentials)!=qualification or manifest(source)!=initial:
            raise ValueError("换脚证据或源工程已变化")
        publish(stage, dest)
    return dict(published=True, passed=True, project=str(dest/index.name), report_file=str(dest/name), **report)
