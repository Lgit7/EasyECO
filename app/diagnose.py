"""Read-only native validation comparison for a candidate and its baseline."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from transaction import binding


def scan(path):
    command = ["lceda-pro", "format", "validate", "--file", str(path), "--max-problems", "1000"]
    result = subprocess.run(command, capture_output=True, timeout=120)
    payload = json.loads(result.stdout)
    if result.returncode or payload.get("ok") is not True:
        raise ValueError(f"native validator execution failed: {path.name}")
    return payload["value"]


def evidence(result):
    summary = result["summary"]
    records = result["problems"]
    counts = Counter(item["severity"] for item in records)
    if (set(counts)-{"error","warning","info"} or
            any(summary.get(k) != counts[k] for k in ("error","warning","info"))):
        raise ValueError("incomplete native diagnostics; cannot compare truncated results")
    if result["ok"] is not (counts["error"] == 0):
        raise ValueError("inconsistent native status")
    return records


def identity(item):
    # Byte offsets and line positions change when a previous record changes length.
    keys = ("severity","code","docUuid","docType","type","id","field","value","message")
    values = {key:item.get(key) for key in keys}
    if not item.get("id"):
        values["recordIndex"] = item.get("recordIndex")
    return json.dumps(values, sort_keys=True)


def subtract(left, right):
    remaining = Counter(map(identity,right))
    result = []
    for item in left:
        key = identity(item)
        if remaining[key]:
            remaining[key] -= 1
        else:
            result.append(item)
    return result


def compare(before, after):
    old, new = evidence(before), evidence(after)
    added, removed = subtract(new,old), subtract(old,new)
    return dict(before=before["summary"], after=after["summary"],
                introduced=added, resolved=removed, retained=len(new)-len(added),
                passed=after["ok"], current=[i for i in new if i["severity"] != "info"])


def diagnose(before, after):
    if before.suffix.lower() != ".eprj3" or after.suffix.lower() != ".eprj3":
        raise ValueError("expected two saved .eprj3 indexes")
    before, after = before.resolve(strict=True), after.resolve(strict=True)
    if before.parent == after.parent:
        raise ValueError("use separate project directories")
    old, new = binding(before), binding(after)
    def names(files):
        return {name for name in files if name.lower().endswith((".esch2",".epcb2"))}
    files = names(old)
    if not files or files != names(new):
        raise ValueError("cannot compare different document sets")
    if not all(any(name.lower().endswith(suffix) for name in files)
               for suffix in (".esch2",".epcb2")):
        raise ValueError("both schematic and PCB documents are required")
    reports = {}
    for name in sorted(files):
        first = scan(before.parent/name)
        second = scan(after.parent/name)
        reports[name] = dict(changed=old[name]!=new[name], **compare(first,second))
    if old != binding(before) or new != binding(after):
        raise ValueError("files changed during validation")
    return dict(passed=all(item["passed"] for item in reports.values()),
                introduced=sum(len(item["introduced"]) for item in reports.values()),
                resolved=sum(len(item["resolved"]) for item in reports.values()),
                errors=sum(item["after"]["error"] for item in reports.values()),
                files=reports, scope="native file format only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("before",type=Path)
    parser.add_argument("after",type=Path)
    args = parser.parse_args()
    try:
        report = diagnose(args.before,args.after)
        print(json.dumps(report,indent=2))
        sys.exit(int(not report["passed"]))
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(json.dumps(dict(error=str(error))),file=sys.stderr)
        sys.exit(2)
