"""Read-only ECO planner and regression checker."""
import argparse
import json
import sys
from pathlib import Path

from crosscheck import audit, impact
from native import decode, digest, read
from review import review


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


def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="action", required=True)
    for command, fields in {"impact": ["before", "target"], "audit": ["before"], "inspect": ["before"], "plan": ["before","target","mapping"],
                            "check": ["before","after","proposal"]}.items():
        parser = sub.add_parser(command)
        for field in fields:
            parser.add_argument(field)
    args = cli.parse_args()
    try:
        if args.action in ("audit", "impact"):
            result = audit(args.before) if args.action == "audit" else impact(args.before, args.target)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["passed"] else 1
        before = read(args.before)
        if args.action == "inspect":
            result = before
        elif args.action == "plan":
            result = plan(before, args.target, decode(Path(args.mapping).read_text(encoding="utf-8-sig")))
        else:
            proposal = decode(Path(args.proposal).read_text(encoding="utf-8-sig"))
            result = check(before, read(args.after), proposal)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1 if result.get("passed") is False else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
