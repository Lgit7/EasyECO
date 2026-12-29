"""Selection-only diagnostics for coupled layout/routing/copper rounds.
No measurement here is a release gate or proof of electrical return current.
"""
import math


def measure(v):
    return float(v) if type(v) in (int, float) and math.isfinite(v) and v >= 0 else None


def copper_rank(evidence):
    """Compute quality from raw CAM evidence previously checked by stage gates; not an independent capture verifier.

    Compare only like-for-like stage depth (outer rank).  Unknown physical
    return support is explicitly penalized rather than rewarded for trace removal.
    """
    cam = evidence.get('cam', {}).get('after', {})
    if not cam or not evidence.get('post_gerber', {}).get('sha256') or not evidence.get('candidate_binding'):
        return (1, 0.0)
    projections = cam.get('reference_projection', {})
    if not isinstance(projections, dict) or not projections:
        return (1, 0.0)
    score = 0.0
    expected = evidence.get("joint_quality_expected", {})
    expected_nets = set(expected.get("critical_nets", projections))
    unknown = len(expected_nets-set(projections))
    for n,x in projections.items():
        if n not in expected_nets:
            unknown += 1
            continue
        if not isinstance(x, dict):
            unknown += 1
            continue
        total, gap = measure(x.get('length_mm')), measure(x.get('uncovered_mm'))
        covered = measure(x.get('opposite_ground_projection_mm'))
        # Keep raw terminal gaps and replaced paths in the denominator; a pure
        # pour with no actual path support is unknown, not a zero-gap result.
        if total is None or total <= .005 or gap is None or covered is None or abs(total - gap - covered) > .008:
            unknown += 1
            continue
        # A diagnostic must not excuse malformed terminal gap evidence.
        if "near_pth_mm" in x or "away_from_pth_mm" in x:
            near,away=measure(x.get("near_pth_mm")),measure(x.get("away_from_pth_mm"))
            if near is None or away is None or abs(near+away-gap)>.008:
                unknown += 1
                continue
        score += 4.0 * gap + 5.0 * gap / total
    rows=cam.get("power_regions", [])
    known_power={p.get("net") for p in rows if isinstance(p,dict)}
    unknown += len(set(expected.get("power_nets", known_power))-known_power)
    for p in rows:
        if not isinstance(p,dict) or p.get('neck_supported') is not True or p.get('added_supported') is not True:
            unknown += 1
    return unknown, score


def copper_score(evidence):
    """Legacy/readable scalar diagnostic (not used for ordering candidates)."""
    unknown, score = copper_rank(evidence)
    return None if unknown and not evidence.get("post_gerber", {}).get("sha256") else unknown*50.0+score


def route_quality_findings(evidence, policy, parts):
    """Advisory local feedback only, grounded in actual selected route geometry."""
    rows=[x for x in evidence.get("attempts",[]) if x.get("name")==evidence.get("selected")]
    if len(rows)!=1 or rows[0].get("errors")!=[]:
        return []
    stats = rows[0].get('netstats', {})
    relevant = set(policy.get('critical_nets', [])) | {p['net'] for p in policy.get('power_copper_plan', []) if isinstance(p, dict) and 'net' in p}
    relevant -= set(policy.get('ground_nets', []))
    findings = []
    for net in sorted(relevant & set(stats)):
        s = stats[net]
        length, minimum = measure(s.get('length_mm')), measure(s.get('pad_center_mst_mm'))
        if length is None or minimum is None or minimum <= .005 or length < 1.8 * minimum or length-minimum < 2.0:
            continue
        refs = sorted(r for r,p in parts.items() if net in p.get('pins',{}).values())
        if len(refs) < 2:
            continue
        findings.append(dict(kind='retryable_geometry', source_stage='route', refs=refs, nets=[net],
            message='Actual critical/power route has substantial geometric detour; locally align verified anchors and compare a new independently routed layout without relaxing clearance',
            metrics=dict(route_length_mm=length, pad_center_mst_mm=minimum, length_over_mst=length/minimum, scope='routing geometry only, not field or carrier-current proof')))
    return findings
