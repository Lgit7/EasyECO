"""Bounded, content-addressed native conversion baselines. Never edit a baseline."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from project_input import ROOT, MIN_FREE, ARCHIVE_LIMIT, SQLITE_LIMIT, no_sidecars, sha, progress, output_documents, saved_project, import_parent

SCHEMA = 1
MAX_BYTES = 1024 ** 3
MAX_ENTRIES = 20
LOCK_TIMEOUT = 360
MAX_PENDING_STAGES = 20
STAGE_MARKER = "owned-stage.json"
KEY = re.compile(r"[0-9a-f]{64}\Z")


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def assert_plain(path, directory=True):
    mode = path.lstat()
    if stat.S_ISLNK(mode.st_mode) or getattr(mode, "st_file_attributes", 0) & 0x400:
        raise ValueError("Cache does not follow links or reparse points")
    if directory and not stat.S_ISDIR(mode.st_mode) or not directory and not stat.S_ISREG(mode.st_mode):
        raise ValueError("Invalid cache filesystem object")


def tree(root, hashes=True):
    assert_plain(root)
    files = {}
    def walk(base):
        for p in sorted(base.iterdir()):
            s = p.lstat()
            if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
                raise ValueError("Unexpected link in native project/cache")
            if stat.S_ISDIR(s.st_mode):
                walk(p)
            elif stat.S_ISREG(s.st_mode):
                files[p.relative_to(root).as_posix()] = [s.st_size, sha(p)] if hashes else s.st_size
            else:
                raise ValueError("Unexpected file type in cache")
    walk(root)
    return files


def root_path():
    return import_parent(None).parent/"conversion-cache-v1"


def remove_owned(path, root):
    # Only our direct, explicitly named cache/staging directory. Never follow links.
    if path.parent.resolve() != root.resolve() or path.name in ("", ".", ".."):
        raise ValueError("Refusing to remove outside conversion cache")
    if not (KEY.fullmatch(path.name) or path.name.startswith("stage-")):
        raise ValueError("Invalid owned cache directory")
    tree(path, hashes=False)
    shutil.rmtree(path)


@contextmanager
def cache_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    assert_plain(root)
    lock = root / "cache.lock"
    if lock.exists():
        assert_plain(lock, False)
    with lock.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if not stream.tell():
            stream.write(b"0"); stream.flush()
        t = time.monotonic()
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() - t >= LOCK_TIMEOUT:
                    raise TimeoutError("Conversion cache busy; retry when the other import completes")
                time.sleep(.2)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def free_guard(path, need=0):
    if shutil.disk_usage(path).free < MIN_FREE + need:
        raise ValueError("Cache volume does not have enough space for an independent conversion copy")


def source_fingerprint(source):
    suffix = source.suffix.lower()
    if suffix in (".eprj2", ".eprj"):
        no_sidecars(source)
    before = source.stat()
    if not 16 <= before.st_size <= (SQLITE_LIMIT if suffix in (".eprj2", ".eprj") else ARCHIVE_LIMIT):
        raise ValueError("Invalid source size for conversion")
    digest = sha(source)
    after = source.stat()
    if suffix in (".eprj2", ".eprj"):
        no_sidecars(source)
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise ValueError("Source changed while hashing; save and close it first")
    return {"source_sha256": digest, "size": before.st_size, "suffix": suffix, "name": source.name}


def version_fingerprint():
    exe = shutil.which("lceda-pro")
    if not exe:
        raise OSError("Native lceda-pro CLI is unavailable; cannot verify conversion version")
    executable = Path(exe).resolve(strict=True)
    before = executable.stat()
    binary = sha(executable)
    after = executable.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("Native CLI changed while hashing")
    return {"schema": SCHEMA, "cli_path": str(executable), "cli_sha256": binary,
            "code": {name: sha(ROOT/name) for name in ("project_input.py", "conversion_cache.py", "native.py", "pcb_review.py")}}


def check_source(source, declared):
    if source_fingerprint(source) != declared:
        raise ValueError("Original source changed during cached conversion; refusing stale project")


def conversion_provenance(stage, source, declared, docs):
    # Preserve the official evidence before removing transient archives/copies.
    imports=list(stage.rglob("import-evidence.json"))
    if len(imports)!=1:
        raise ValueError("Missing or ambiguous official import evidence")
    m=json.loads(imports[0].read_text("utf8"))
    if m.get("document_ids")!=docs or m.get("source_unchanged") is not True:
        raise ValueError("Official import evidence did not match native document IDs")
    result={"archive_sha256":m["sha256"],"document_ids":docs,
            "transfer_mode":m.get("transfer_mode"),"source_hash_checked_by_client":m.get("source_hash_checked_by_client"),
            "source_unchanged":True,"temporary_native_artifacts_not_retained":True}
    if source.suffix.lower() in (".eprj", ".eprj2"):
        legacy=list(stage.rglob("legacy-conversion-evidence.json"))
        if len(legacy)!=1:
            raise ValueError("Missing or ambiguous official SQLite conversion evidence")
        v=json.loads(legacy[0].read_text("utf8"))
        if (v.get("source_sha256")!=declared["source_sha256"] or v.get("archive_sha256")!=result["archive_sha256"]
                or v.get("document_ids")!=docs or v.get("source_unchanged") is not True):
            raise ValueError("Official SQLite conversion evidence did not match source and archive")
        result["legacy_format"]=v["legacy_format"];result["source_evidence"]=v["source_evidence"]
    elif result["archive_sha256"]!=declared["source_sha256"]:
        raise ValueError("Official archive conversion source hash mismatch")
    return result


def cleanup_stage(stage,root):
    # Native Windows client can retain a handle briefly even after its own
    # session is destroyed. Keep an ownership marker until every child is gone.
    if stage.parent.resolve()!=root.resolve() or not stage.name.startswith("stage-"):
        raise ValueError("Not an owned conversion staging directory")
    marker=stage/STAGE_MARKER
    assert_plain(marker,False)
    if json.loads(marker.read_text("utf8")).get("owner")!="EasyECO-conversion-cache":
        raise ValueError("Unrecognized staging directory ownership")
    for attempt in range(3):
        try:
            tree(stage,hashes=False)
            for p in stage.iterdir():
                if p==marker:continue
                if p.is_dir():shutil.rmtree(p)
                else:p.unlink()
            marker.unlink();stage.rmdir();return True
        except OSError:
            time.sleep(.2*(attempt+1))
    if marker.exists():os.utime(marker,None)
    progress("原生程序仍占用独立临时副本；已保留待清理目录，不影响工作副本打开")
    return False


def reap_pending(root):
    # Called only under the global lock. Only marked stages made by ourselves,
    # older than two minutes, are eligible. Never kill or close external EDA.
    pending=[];retried=False
    for p in root.iterdir():
        marker=p/STAGE_MARKER
        if not p.name.startswith("stage-") or not p.is_dir() or not marker.is_file():continue
        try:
            assert_plain(p);assert_plain(marker,False)
            if json.loads(marker.read_text("utf8")).get("owner")!="EasyECO-conversion-cache":continue
            if not retried and time.time()-marker.stat().st_mtime>120:
                retried=True
                if cleanup_stage(p,root):continue
            pending.append(p)
        except (ValueError,OSError):
            continue
    if len(pending)>=MAX_PENDING_STAGES or sum(sum(tree(p,hashes=False).values()) for p in pending)>MAX_BYTES//2:
        raise ValueError("Conversion staging cleanup is pending; close native editor sessions using those temporary copies and retry")


def check_native(project, index):
    # Hash of all native files plus a fresh inventory and strict PCB readback.
    if Path(index).name != index or Path(index).suffix.lower() != ".eprj3":
        raise ValueError("Invalid cached project index")
    idx = saved_project(project / index)
    docs = sorted([list(x) for x in output_documents(idx)])
    from pcb_review import inspect_project
    from native import read
    _, _, board, pages = inspect_project(idx, allow_pcb_only=True)
    read(board, allow_empty=not pages, allow_blank=True)
    return idx, docs


def validate_entry(entry, identity):
    assert_plain(entry)
    if set(p.name for p in entry.iterdir()) != {"manifest.json", "project"}:
        raise ValueError("Unexpected cache entry files")
    manifest = entry/"manifest.json"
    assert_plain(manifest,False)
    if manifest.stat().st_size > 8*1024**2:
        raise ValueError("Oversized cache manifest")
    m = json.loads(manifest.read_text("utf8"))
    if not isinstance(m,dict):
        raise ValueError("Invalid cache manifest object")
    name=m.get("project_name")
    if not isinstance(name,str) or Path(name).name!=name or name in ("", ".", ".."):
        raise ValueError("Invalid cache project folder name")
    if m.get("identity") != identity or m.get("key") != entry.name:
        raise ValueError("Cache identity mismatch")
    project = entry/"project"
    actual = tree(project)
    if not actual or actual != m.get("files"):
        raise ValueError("Cached native file tree/hash mismatch")
    idx, docs = check_native(project, m["index"])
    if docs != m.get("document_ids"):
        raise ValueError("Cached native document identity mismatch")
    proof=m.get("conversion",{})
    if not isinstance(proof,dict):
        raise ValueError("Invalid cache conversion provenance object")
    if (proof.get("document_ids")!=docs or proof.get("source_unchanged") is not True
            or not isinstance(proof.get("archive_sha256"),str) or not KEY.fullmatch(proof["archive_sha256"])):
        raise ValueError("Cached official conversion provenance is missing or invalid")
    source=identity["source"]
    if source["suffix"] in (".eprj", ".eprj2"):
        if proof.get("legacy_format")!=source["suffix"] or not proof.get("source_evidence"):
            raise ValueError("Cached official SQLite provenance mismatch")
    elif proof["archive_sha256"]!=source["source_sha256"]:
        raise ValueError("Cached official archive hash mismatch")
    return idx, m


def evict(root, additional):
    # Unknown user files never count as a deletable cache entry. Any reparse
    # point or unexpected type fails closed. Files of active GUI work copies
    # are outside this directory and are never evicted.
    entries=[]
    for p in root.iterdir():
        if not KEY.fullmatch(p.name):
            continue
        sizes=tree(p,hashes=False)
        entries.append((p.stat().st_mtime_ns,p,sum(sizes.values())))
    total=sum(x[2] for x in entries)
    if additional>MAX_BYTES:
        return False
    entries.sort()
    while entries and (total+additional>MAX_BYTES or len(entries)>=MAX_ENTRIES):
        _,p,size=entries.pop(0)
        remove_owned(p,root)
        total -= size
    return total+additional<=MAX_BYTES and len(entries)<MAX_ENTRIES


def clone_for_work(idx, m, source, output, hit):
    parent = import_parent(output)
    parent.mkdir(parents=True, exist_ok=True)
    assert_plain(parent)
    need=sum(x[0] for x in m["files"].values())
    free_guard(parent, need)
    work=Path(tempfile.mkdtemp(prefix="load-",dir=parent))
    name=m.get("project_name",idx.parent.name)
    if Path(name).name!=name or name in ("", ".", ".."):
        raise ValueError("Invalid cached project folder name")
    dst=work/name
    shutil.copytree(idx.parent,dst)
    if tree(dst)!=m["files"]:
        raise ValueError("Independent working copy differs from verified baseline")
    fresh,docs=check_native(dst,idx.name)
    if docs!=m["document_ids"]:
        raise ValueError("Independent working copy document identity mismatch")
    check_source(source,m["identity"]["source"])
    evidence={"source":str(source),"source_sha256":m["identity"]["source"]["source_sha256"],
              "source_unchanged":True,"cache_key":m["key"],"cache_hit":hit,
              "cache_schema":SCHEMA,"native_index":str(fresh),"document_ids":docs,
              "files":m["files"],"version":m["identity"]["version"],"conversion":m.get("conversion",{}),"independent_work_copy":True}
    (work/"conversion-cache-evidence.json").write_bytes(json_bytes(evidence))
    return fresh


def resolve_cached(source, output, converter):
    source=Path(source).resolve(strict=True)
    declared=source_fingerprint(source)
    identity={"source":declared,"version":version_fingerprint()}
    key=hashlib.sha256(json_bytes(identity)).hexdigest()
    root=root_path(); entry=root/key
    with cache_lock(root):
        check_source(source,declared)
        if entry.exists():
            try:
                idx,m=validate_entry(entry,identity)
            except (ValueError,OSError,KeyError,TypeError) as exc:
                progress("\u8f6c\u6362\u7f13\u5b58\u6821\u9a8c\u5931\u8d25\uff0c\u5c06\u91cd\u65b0\u539f\u751f\u8f6c\u6362: "+str(exc)[:200])
                remove_owned(entry,root)
            else:
                progress("\u8f6c\u6362\u7f13\u5b58\u547d\u4e2d\uff0c\u5df2\u6821\u9a8c\u6587\u4ef6\u548c\u6587\u6863\u8eab\u4efd\uff1b\u521b\u5efa\u72ec\u7acb\u5de5\u4f5c\u526f\u672c")
                result=clone_for_work(idx,m,source,output,True)
                os.utime(entry,None)
                return result
        progress("\u8f6c\u6362\u7f13\u5b58\u672a\u547d\u4e2d\uff0c\u6267\u884c\u539f\u751f\u79bb\u7ebf\u8f6c\u6362")
        reap_pending(root)
        free_guard(root)
        stage=Path(tempfile.mkdtemp(prefix="stage-",dir=root))
        (stage/STAGE_MARKER).write_bytes(json_bytes({"owner":"EasyECO-conversion-cache","key":key}))
        try:
            idx=Path(converter(source,stage)).resolve(strict=True)
            if not idx.is_relative_to(stage.resolve()):
                raise ValueError("Import did not create an isolated staging project")
            check_source(source,declared)
            idx,docs=check_native(idx.parent,idx.name)
            files=tree(idx.parent)
            m={"identity":identity,"key":key,"index":idx.name,"project_name":idx.parent.name,"document_ids":docs,"files":files,
               "conversion":conversion_provenance(stage,source,declared,docs)}
            need=sum(x[0] for x in files.values())+len(json_bytes(m))
            result=clone_for_work(idx,m,source,output,False)
            # Cache publication occurs only after a readable independent copy
            # exists. Atomic rename prevents partial entries from being reused.
            if shutil.disk_usage(root).free>=MIN_FREE+need and evict(root,need):
                pending=stage/"entry";pending.mkdir();shutil.copytree(idx.parent,pending/"project")
                if tree(pending/"project")!=files:
                    raise ValueError("Staged conversion cache copy mismatch")
                (pending/"manifest.json").write_bytes(json_bytes(m))
                check_source(source,declared)
                os.replace(pending,entry)
            else:
                progress("\u8f6c\u6362\u7ed3\u679c\u8d85\u51fa\u6301\u4e45\u7f13\u5b58\u5bb9\u91cf\uff0c\u4ec5\u4fdd\u7559\u5f53\u524d\u5de5\u4f5c\u526f\u672c")
            return result
        finally:
            cleanup_stage(stage,root)
