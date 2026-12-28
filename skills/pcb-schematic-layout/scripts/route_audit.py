"""Read-only EasyEDA Pro .epcb2 route and pour triage. See references/acceptance.md."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import sys


def board(path):
    data = path.read_bytes()
    active = False
    count = 0
    rows = {}
    for raw in data.decode("utf-8-sig").splitlines():
        if not raw.strip():
            continue
        head, body = raw.split("||", 1)
        h = json.loads(head)
        kind = h["type"]
        if kind == "DOCHEAD":
            active = json.loads(body.rstrip("|"))["docType"] == "PCB"
            count += int(active)
            continue
        if not active or kind not in {"LINE", "VIA", "POUR", "POURED", "ARC", "POLY", "FILL"}:
            continue
        key = kind, h["id"]
        if not body.rstrip("|"):
            rows.pop(key, None)
        else:
            rows[key] = json.loads(body.rstrip("|"))
    if count != 1 or not rows:
        raise ValueError("Expected one populated PCB document per input")
    return hashlib.sha256(data).hexdigest(), rows


def merged(spans):
    # Fixed precision CAD coordinates. Union only collinear intervals on the same layer and net.
    groups = collections.defaultdict(list)
    for layer, a, b in spans:
        length = math.dist(a, b)
        if not length:
            continue
        dx, dy = [(v-u)/length for u, v in zip(a, b)]
        offset = a[1]*dx - a[0]*dy
        key = layer, round(dx, 7), round(dy, 7), round(offset, 5)
        groups[key].append((a[0]*dx+a[1]*dy, length, a, b))
    for key, parts in groups.items():
        end = -math.inf
        for pos, size, a, b in sorted(parts):
            if pos > end + 1e-6:
                if end != -math.inf:
                    yield end-start, key[0], first, last
                start, first = pos, a
            if pos+size > end:
                end, last = pos+size, b
        yield end-start, key[0], first, last


def snapshot(path, args):
    digest, rows = board(path)
    lines = collections.defaultdict(list)
    vias = collections.Counter()
    geometry = collections.defaultdict(list)
    fills, pours, other = set(), [], collections.Counter()
    failures, review = [], []
    for (kind, uid), v in rows.items():
        n, layer = v.get("netName"), v.get("layerId")
        if kind == "POURED":
            if any(f.get("path") and f.get("fill") for f in v.get("pourFill", [])):
                fills.add(json.loads(uid)[1])
        elif kind == "POUR":
            pours.append(dict(id=uid, layer=layer, net=n, keep_island=v.get("keepIsland")))
        elif n and kind == "VIA":
            vias[n] += 1
            geometry[n].append((kind, v["centerX"], v["centerY"], v["viaDiameter"],
                                v["holeDiameter"], v.get("viaType"), v.get("startLayer"), v.get("endLayer")))
        elif n and kind == "LINE" and layer in args.layers:
            a, b = sorted(tuple(round(v[k+c]*0.0254, 7) for c in "XY") for k in ("start", "end"))
            lines[n].append((layer, a, b))
            geometry[n].append((kind, layer, a, b, v["width"]))
            if a == b:
                review.append(["zero_length", n, uid])
        elif n and layer in args.layers and kind in ("ARC", "FILL", "POLY"):
            other[kind] += 1
            geometry[n].append((kind, json.dumps(v, sort_keys=True)))
    if not lines:
        failures.append("no_signal_lines_in_selected_layers")
    if other:
        review.append(["measure_separately", dict(other)])
    for p in pours:
        p["generated"] = p["id"] in fills
        if not p["generated"]:
            failures.append(["unbuilt_pour", p["layer"], p["net"], p["id"]])
        if p["keep_island"] is not False:
            review.append(["check_islands", p["layer"], p["net"]])
    for layer in (1, 2):
        if not any(p["layer"] == layer and p["net"] in args.ground and p["generated"] for p in pours):
            review.append(["verify_outer_ground_or_exception", layer])
    nets = {}
    for n in sorted(geometry):
        runs = sorted(merged(lines[n]), reverse=True)
        nets[n] = dict(line_mm=round(sum(math.dist(a,b) for _,a,b in lines[n]), 4),
                       vias=vias[n], max_straight_mm=round(runs[0][0], 4) if runs else 0,
                       geometry_sha256=hashlib.sha256(json.dumps(sorted(geometry[n], key=str)).encode()).hexdigest())
        for size, layer, a, b in runs:
            if size > args.long_mm + 1e-6:
                review.append(["long_straight", n, layer, round(size, 4), a, b])
    return dict(sha256=digest, pours=pours, nets=nets, review=review, failures=failures,
                line_mm=round(sum(v["line_mm"] for v in nets.values()), 3), vias=sum(vias.values()))


def audit(args):
    result = snapshot(args.board, args)
    if args.before:
        old = snapshot(args.before, args)
        result["baseline"] = {k:old[k] for k in ("sha256", "line_mm", "vias", "failures")}
        if "no_signal_lines_in_selected_layers" in old["failures"]:
            result["failures"].append("unusable_baseline")
        delta = {}
        for n in sorted(old["nets"].keys() | result["nets"].keys() | set(args.protect)):
            a, b = old["nets"].get(n), result["nets"].get(n)
            if n in args.protect and (not a or not b or a != b):
                result["failures"].append(["protected_net_changed_or_missing", n])
            if not a or not b:
                result["review"].append(["added_or_removed", n])
            if a != b:
                delta[n] = dict(before=a, after=b)
                if a and b and (b["line_mm"] > a["line_mm"] + .001 or b["vias"] > a["vias"]):
                    result["review"].append(["regression", n, round(b["line_mm"]-a["line_mm"], 4),
                                             b["vias"]-a["vias"]])
        result["changes"] = delta
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--protect", nargs="+", default=[])
    parser.add_argument("--layers", nargs="+", type=int, default=[1, 2])
    parser.add_argument("--ground", nargs="+", default=["GND"])
    parser.add_argument("--long-mm", type=float, default=10)
    args = parser.parse_args()
    if args.protect and not args.before:
        parser.error("--protect requires --before")
    if not math.isfinite(args.long_mm) or args.long_mm <= 0:
        parser.error("invalid length")
    try:
        result = audit(args)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        print(json.dumps({"input_error": str(exc)}), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    sys.exit(2 if result["failures"] else int(bool(result["review"])))
