"""Bound reference hints and explicit teardrop scope, NOT a technical signoff."""
from pathlib import Path
from collections import Counter
import hashlib,json,math
APP=Path(__file__).resolve().parent
ROLES={"bypass","bridge","inductor","load","series","shunt"}
FILES=("study_rules.py","functional.py","role_bins.py","study.json")

def sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def capture(root=None):
    # This public receipt binds ONLY the sanitized hints and their implementation.
    # Do not include filenames, source-map hashes, absolute paths or private docs.
    root=Path(APP if root is None else root)
    from study_rules import load
    from role_bins import DISTANCE
    data=load(root/"study.json")
    if not data:raise ValueError("missing or empty sanitized study profile")
    if set(DISTANCE)!=ROLES or any(type(x) is not int or x not in (1,2,4,8,16,32) for x in DISTANCE.values()):
        raise ValueError("invalid sanitized role distance hints")
    hashes={name:sha(root/name) for name in FILES}
    payload=dict(hashes=hashes,net_families=sorted(data),role_families=sorted(DISTANCE),
                 scope="sanitized coarse hints only; not electrical rules or physical evidence")
    payload["id"]=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return payload

def unchanged(expected,root=None):
    if capture(root)!=expected:raise ValueError("study profile changed during full Skill flow")

def lookup_summary(reference,nets,pairs,authorization,root=None):
    # The portable package intentionally excludes both developer-only files.
    # No private source paths, images, board names, counts per board or hashes
    # are returned to the ledger. Local lookup only, never an external AI call.
    root=Path(APP if root is None else root)
    if not all((root/n).is_file() for n in ("study_private.py","study_sources.json")):
        return dict(status="portable_sanitized_only",map_count=0,visual_reviewed=False)
    if authorization.get("external_ai") is not False or authorization.get("operate_copies") is not True:
        return dict(status="local_lookup_not_authorized",map_count=0,visual_reviewed=False)
    try:
        from study_private import lookup,allowed_views
        local=lookup(reference,nets,pairs)
        # Reuse existing local directory checks. Do not expose the view data.
        count=sum(1 for _,_ in allowed_views(local))
        return dict(status="local_reference_maps_located" if count else "local_reference_maps_missing",
                    map_count=count,visual_reviewed=False,
                    next_action="locally review matching sample layout/trace and candidate images; no automatic visual claim")
    except (KeyError,ValueError,TypeError,ImportError,OSError):
        # Do not serialise err/error paths from private reference storage.
        return dict(status="local_lookup_unavailable",map_count=0,visual_reviewed=False)

def layout_reference(profile,model,selected,authorization):
    from study_rules import family,load
    selected=selected or {}
    pairs=selected.get("pin_pairs",[])
    families=load(APP/"study.json")
    net_names=list(selected.get("net_spans_mm",{}))
    return dict(profile_id=profile["id"],input_pcb_sha256=sha(model["pcb"]),
                selected_pcb_sha256=selected.get("pcb_sha256"),selection_study_cost=selected.get("study_cost"),
                recognized_named_nets=sum(family(n)!="other" and family(n) in families for n in net_names),
                total_selected_nets=len(net_names),
                functional_pairs=len(pairs),pairs_with_role_hint=sum(p.get("template") in ROLES and p.get("reference_mm") is not None for p in pairs),
                role_counts=dict(Counter(p.get("template") or "unknown" for p in pairs)),
                local_lookup=lookup_summary(model["reference"],sorted(model["known"]),pairs,authorization),
                status="ranking_hints_applied_visual_not_verified",
                caution="anonymous/unverified net names do not imply functional classification; hints never relax native DRC or user policy")

def route_reference(evidence):
    """Read actual stage route trial metrics; report feedback, not a new solver."""
    from study_rules import family,load
    profile=load(APP/"study.json")
    rows=[]
    for item in evidence.get("attempts",[]):
        metrics=item.get("netstats")
        if not isinstance(metrics,dict):metrics=item.get("critical_metrics",{}).get("netstats",{})
        values=[]
        for net,m in sorted(metrics.items()):
            k=family(net)
            if k=="other" or k not in profile:continue
            length=m.get("length_mm"); vias=m.get("via_count")
            if type(length) not in (int,float) or not math.isfinite(length) or length<0 or type(vias) is not int or vias<0:
                raise ValueError("invalid returned physical route metric")
            span,count=profile[k]
            values.append(dict(net=net,family=k,length_mm=round(length,3),vias=vias,hint_mm=span,hint_vias=count,
                               review=length>2*span or vias>count+1))
        rows.append(dict(name=item.get("name"),candidate_pcb_sha256=item.get("pcb_sha256"),sampled_named_nets=len(values),total_returned_nets=len(metrics),
                         hints=values,flag_count=sum(x["review"] for x in values)))
    return dict(attempts=rows,selected=evidence.get("selected"),
                status="actual_trial_metrics_for_review_not_another_route_attempt",
                retry_recommendation="if selected or rejected trials exceed role/reference hints, inspect actual failing pads; retain failed candidate and do not promote all-at-once comparison",
                applied_to_solver_retry=False)

def stage_reference(profile,key,evidence,in_files,out_files):
    """Pipeline hook: bind proven hint configuration across all stages."""
    unchanged(profile)
    item=dict(profile_id=profile["id"],stage=key,input_binding=in_files,output_binding=out_files,
              reference_effect="ranking-hint and review only; not release authorization")
    if key=="layout":
        layout=evidence.get("study_reference",{})
        if layout and layout.get("profile_id")!=profile["id"]:raise ValueError("layout study evidence from different profile")
        item["layout"]=layout
    elif key=="route":
        item["route_metrics"]=route_reference(evidence)
    else:item["reference_effect"]="same frozen profile carried forward; no new geometry check"
    return item

def teardrop_coverage(board,inv,native):
    from native import records
    copper=Counter()
    for t,i,o in records(board,"PCB"):
        if o and t in ("POUR","POURED","FILL","REGION","COPPER","PLANE","SOLIDREGION"):copper[t]+=1
    counts=Counter(x.get("kind","unknown") for x in inv.get("candidates",[]))
    listed={k:counts[k] for k in ("via","SMD","PTH","width")}
    unknown=sum(v for k,v in counts.items() if k not in listed)
    power_via=sum(x.get("kind")=="via" and x.get("net") in ("+5V","VEE") for x in inv.get("candidates",[]))
    active=bool(copper)
    return dict(geometry_candidates=listed,unknown_candidates=unknown,unreviewed_candidates=sum(counts.values()),
                omitted_geometry=len(inv.get("omitted",[])),existing_native_teardrops=native.get("total"),
                independently_verified_contact_dispositions=0,active_or_complex_copper_records=dict(copper),
                isolated_via_trial_possible_to_screen=not active and power_via>0,
                narrow_via_trial_screen_count=power_via,auto_generation_called=False,
                status="manual_review_required",
                scope="Counts are candidate contacts only, not native/CAM proof. The existing two-layer +5V/VEE via trial has additional shape, netlist and CAM gates; never call it on active/complex copper.")
