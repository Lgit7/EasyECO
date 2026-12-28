"""Recover known missing native fields and verified drawing assets on a new copy."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from output_paths import copy_project,allowed_destination
import shutil
import sys
import tempfile
import subprocess

from bom import inventory
from crosscheck import audit
from diagnose import scan, evidence, compare
from native import read, decode
from transaction import manifest, publish

DEFAULTS = {("TEXT","strikeout"): False, ("PREFERENCE","preferenceConfig"): "",
            ("PRIMITIVE","display"): True}


def asset_store(paths):
    store = {}
    for path in paths:
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                left, right = line.strip().split("||",1)
                header = decode(left)
                if header["type"] != "BLOB":
                    continue
                content = decode(right.removesuffix("|"))["content"]
                key = hashlib.sha256(content.encode()).hexdigest()
                if key == header["id"] and content.startswith("data:image/"):
                    store[key] = content
    return store


def encode(header, data):
    return (json.dumps(header,separators=(",",":")) + "||" +
            json.dumps(data,ensure_ascii=False,separators=(",",":")) + "|\n").encode()


def repair_file(path, diagnostics, store):
    rows = path.read_bytes().splitlines(keepends=True)
    need = set()
    changes = Counter()
    for problem in evidence(diagnostics):
        if problem["severity"] != "error":
            continue
        n = problem["fileLine"] - 1
        if n < 0 or n >= len(rows):
            raise ValueError("bad diagnostic line")
        prefix, raw = rows[n].split(b"||",1)
        head = decode(prefix.decode("utf-8-sig"))
        obj = decode(raw.decode().strip().removesuffix("|"))
        if head["type"] != problem["type"] or head.get("id") != problem.get("id"):
            raise ValueError("diagnostic record changed")
        field = problem["field"]
        key = head["type"],field
        if problem["code"] == "SCHEMA_REQUIRED" and key in DEFAULTS and field not in obj:
            obj[field] = DEFAULTS[key]
            suffix = raw[len(raw.rstrip(b"| \r\n\t")):]
            rows[n] = prefix+b"||"+json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()+suffix
            changes[field] += 1
        elif problem["code"] == "REF_DANGLING" and key == ("OBJ","content"):
            content = obj["content"]
            if not content.startswith("blob:") or content[5:] not in store:
                raise ValueError("missing exact image asset; supply a matching --assets file")
            need.add(content[5:])
            changes["blob_reference"] += 1
        else:
            raise ValueError(f"unsupported error: {problem['code']} {key}")
    if need:
        docs = []
        for i,line in enumerate(rows):
            if line.strip():
                left,right = line.decode("utf-8-sig").strip().split("||",1)
                if decode(left)["type"] == "DOCHEAD":
                    docs.append((i,decode(right.removesuffix("|"))))
        if any(doc["docType"] == "BLOB" for _,doc in docs):
            raise ValueError("existing BLOB container requires manual merge")
        pages = [(i,doc) for i,doc in docs if doc["docType"] == "SCH_PAGE"]
        if len(pages) != 1:
            raise ValueError("expected a single schematic page")
        i, page = pages[0]
        header = dict(page,docType="BLOB",uuid="BLOB")
        block = [encode(dict(type="DOCHEAD",ticket=1),header)]
        for ticket, key in enumerate(sorted(need),2):
            if hashlib.sha256(store[key].encode()).hexdigest() != key:
                raise ValueError("asset content mismatch")
            block.append(encode(dict(type="BLOB",ticket=ticket,id=key),
                                dict(filename="",content=store[key])))
        rows[i:i] = block
    for item in diagnostics["problems"]:
        if (item["code"] == "COMPANION_MISSING" and item.get("docType") == "SCH_PAGE"
                and "CANVAS" in item.get("message","") and item.get("docUuid")):
            matches = []
            for n,line in enumerate(rows):
                if not line.strip():
                    continue
                left,right = line.decode("utf-8-sig").strip().split("||",1)
                if decode(left)["type"] == "DOCHEAD":
                    doc = decode(right.removesuffix("|"))
                    if doc.get("uuid")==item["docUuid"] and doc["docType"]=="SCH_PAGE":
                        matches.append(n)
            if len(matches)!=1 or matches[0]+2>=len(rows):
                raise ValueError("ambiguous canvas location")
            n=matches[0]+1
            if decode(rows[n].split(b"||")[0].decode())["type"]!="META":
                raise ValueError("missing page metadata")
            rows.insert(n+1,encode(dict(type="CANVAS",ticket=1,id="CANVAS"),
                                   dict(originX=0,originY=0,yAxisDirection="up")))
            changes["canvas"]+=1
    if changes:
        path.write_bytes(b"".join(rows))
    return dict(changes)


def repair(index, out, assets):
    index = index.resolve(strict=True)
    src = index.parent
    out = out.absolute()
    if index.suffix.lower() != ".eprj3" or len(list(src.glob("*.eprj3"))) != 1:
        raise ValueError("expected one dedicated project folder")
    if out.exists() or out.is_symlink() or not allowed_destination(src,out):
        raise ValueError("choose an unused destination outside the source")
    initial = manifest(src)
    store = asset_store(assets)
    with tempfile.TemporaryDirectory(dir=out.parent,prefix=".repair-") as work:
        stage = Path(work)/"candidate"
        copy_project(src,stage)
        if manifest(stage) != initial:
            raise ValueError("unstable source")
        revised = stage/index.name
        files = {}
        for path in sorted(stage.rglob("*")):
            if path.suffix.lower() not in (".epcb2",".esch2") or not path.is_file():
                continue
            old = scan(path)
            counts = repair_file(path,old,store)
            new = scan(path)
            diff = compare(old,new)
            if not diff["passed"] or diff["introduced"]:
                raise ValueError(f"{path.name}: new diagnostics or outstanding errors")
            files[path.relative_to(stage).as_posix()] = dict(
                edits=counts,before=old["summary"],after=new["summary"])
        if not files or read(index)!=read(revised) or inventory(index)!=inventory(revised):
            raise ValueError("PCB or BOM changed")
        baseline, final = audit(index), audit(revised)
        if baseline != final or not final["passed"]:
            raise ValueError("schematic evidence changed or incomplete")
        if initial != manifest(src):
            raise ValueError("concurrent source change")
        data = dict(files=files,source_unchanged=True,network_check=final["summary"])
        with (stage/"format-repair.json").open("x",encoding="utf8") as report:
            json.dump(data,report,indent=2)
        publish(stage,out)
    return data


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("index",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--assets",type=Path,action="append",default=[])
    args=parser.parse_args()
    try:
        print(json.dumps(repair(args.index,args.out,args.assets),indent=2))
    except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
