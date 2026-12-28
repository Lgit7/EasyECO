"""Check a normalized component snapshot against an approved pin map."""


def review(before, after, target, approved):
    if not approved or target not in before or target not in after:
        return ["missing evidence"]
    errors = []
    for ref in sorted(set(before) | set(after)):
        if ref != target and (ref not in before or ref not in after or before[ref] != after[ref]):
            errors.append(f"locked: {ref}")
    if after[target].get("pins") != approved:
        errors.append(f"pin map: {target}")
    return errors
