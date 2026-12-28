"""Bounded feedback for global offline routing. Work on fresh scratch boards."""
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

def rank(result):
    rejected=result.get("ai_policy",{}).get("audit",{}).get("accept") is False
    return (bool(rejected or result["clearance_hits"] or result.get("audit_failures") or result["right_angles"]),
            result["clearance_hits"],len(result["failed"]),bool(result.get("audit_failures")),rejected,result["right_angles"],
            round(sum(p["mm"] for p in result.get("pin_pairs",[])),2),
            sum(x["review"] for x in result["study_review"]),result["via_count"],result["length_mm"])

def run(pcb,args,attempt):
    if getattr(args,"dot_wait",False) and getattr(args,"dot_max_revisions",0):
        return dot_rework(pcb,args,attempt)
    visual=getattr(args,"visual_rework",False)
    if visual and not (args.mode=="route" and args.skill_plan=="global" and args.geometry_preview and getattr(args,"use_ai",False)):
        raise ValueError("图像返工仅适用于已启用 AI 的整板布线预览")
    if args.mode!="route" or args.skill_plan!="global" or (getattr(args,"use_ai",False) and not visual):
        return attempt(pcb,args)
    rounds=[]
    best=None
    focus=[]
    with TemporaryDirectory() as folder:
        trial=Path(folder)/pcb.name
        total=2 if visual else 3
        for i in range(total):
            trial.write_bytes(pcb.read_bytes())
            opts=copy(args)
            opts.targets=list(args.targets)
            opts.retry=i
            opts.router_margin=(.1,.65,1.25)[i] if best and best[2]["clearance_hits"] else .1
            opts.focus=focus
            if visual:
                opts.router_margin=.1
                if i:
                    import json
                    last=best[2]
                    opts.rework_notes=json.dumps(dict(
                        instruction="Revise previous plan using trial evidence and visual audit. Explain component moves and net ordering. Preserve fixed components, explicit dimensions and minimum widths.",
                        plan=last["ai_policy"]["plan"],index=last["ai_policy"]["review"]["index"],
                        audit=last["ai_policy"]["audit"]["note"],focus=focus,conflicts=last["conflicts_mm"],
                        corners=last["corner_points"][:32],pins=last["pin_pairs"],paths=last["paths_mm"]),ensure_ascii=False)
                    opts.previous_plan=last["ai_policy"]["plan"]
            # A failed trial can inform another trial but cannot enable publication.
            opts.geometry_preview=True
            print(f"EASYECO_PROGRESS 整板试布 {i+1}/{total}",file=sys.stderr,flush=True)
            try:
                result=attempt(trial,opts)
            except ValueError as exc:
                if best is None:raise
                rounds.append(dict(error=str(exc)[:160]))
                break
            key=rank(result)
            rounds.append(dict(failed=len(result["failed"]),clearance=result["clearance_hits"],
                               board_mm=result.get("board_mm"),corners=result["right_angles"],audit=bool(result.get("audit_failures")),
                               vias=result["via_count"],mm=result["length_mm"],focus=focus,
                               margin_mil=opts.router_margin,repacked=bool(result.get("compact"))))
            if visual:rounds[-1]["review"]=result["ai_policy"]["audit"]["note"]
            if best is None or key<best[0]:
                best=(key,i,result,opts,trial.read_bytes())
            if not key[0] and not result["failed"]:break
            focus=list(dict.fromkeys(result["failed"]+result.get("affected",[])+[x["net"] for x in result["study_review"] if x["review"]]))
    _,selected,result,opts,data=best
    result.update(rounds=rounds,selected_round=selected+1)
    if visual and rounds[-1].get("error"):
        result["limitations"]+=" 图像返工未完成，请重新复核"
    if not args.geometry_preview and (result["limitations"] or rank(result)[0] or result["failed"]):
        raise ValueError(result["limitations"] or "试布未通过")
    args.targets=opts.targets
    args.reference=opts.reference
    args.study_nets=opts.study_nets
    if visual:args.ai_policy=opts.ai_policy
    pcb.write_bytes(data)
    return result


def _picked(result):
    policy=result.get("ai_policy",{})
    idx=policy.get("review",{}).get("index",0)
    metrics=result.get("metrics",[])
    return metrics[idx] if type(idx) is int and 0<=idx<len(metrics) else {}


def _pin_cost(result):
    values=[float(x["mm"]) for x in result.get("pin_pairs",[])]
    return round(sum(values),3),round(max(values,default=0),3)


def _quality(result,mode,critical_names=()):
    # Objective metrics are independent of the review's textual approval.
    # Do not promote degraded geometry merely because another agent says yes.
    selected=_picked(result)
    pin_sum,pin_max=_pin_cost(result)
    if mode=="place":
        critical=[selected.get("critical",{}).get(n,float("inf")) for n in critical_names]
        if any(not __import__("math").isfinite(v) for v in critical):
            raise ValueError("Missing prior critical-net geometry")
        return (len(selected.get("narrow",[])),round(sum(critical),3),
                round(max(critical,default=0),3),pin_sum,pin_max,
                round(float(selected.get("hpwl_mm",result.get("after_mil",0)*.0254)),3))
    return (int(result.get("clearance_hits",0)),len(result.get("failed",[])),
            bool(result.get("audit_failures")),int(result.get("right_angles",0)),
            len(selected.get("narrow",[])),pin_sum,pin_max,
            round(float(result.get("length_mm",0)),3),int(result.get("via_count",0)))


def _compact_feedback(result,mode,key,reason):
    # The actual checked values (not generated claims) are retained in the
    # manifest. Bounded excerpts name the evidence that must be repaired.
    policy=result.get("ai_policy",{})
    picked=_picked(result)
    candidate=dict(index=policy.get("review",{}).get("index",0),
                   board_mm=result.get("board_mm"),score=list(key),
                   geometry_sha256=policy.get("geometry"),
                   reviewed=policy.get("review",{}).get("revise") is False)
    if mode=="route":candidate["route_audit_accepted"]=policy.get("audit",{}).get("accept") is True
    feedback=dict(reason=reason[:1000],candidate=candidate,
                   review=policy.get("review",{}).get("note","")[:1200],
                   audit=policy.get("audit",{}).get("note","")[:1200],
                   warnings=result.get("limitations","")[:1500],
                   narrow=picked.get("narrow",[])[:64],
                   critical=sorted(picked.get("critical",{}).items(),key=lambda row:-row[1])[:16],
                   pin_pairs=sorted(result.get("pin_pairs",[]),key=lambda row:-row["mm"])[:12])
    if mode=="route":
        feedback.update(failed=result.get("failed",[])[:64],
                        clearance_hits=result.get("clearance_hits"),
                        audit_failure_count=len(result.get("audit_failures",[]) or []),
                        right_angles=result.get("right_angles"),
                        corners=result.get("corner_points",[])[:16],
                        conflicts=result.get("conflicts_mm",[])[:12],
                        focus=list(dict.fromkeys(result.get("failed",[])+result.get("affected",[])))[:64],
                        vias=result.get("via_count"),length_mm=result.get("length_mm"))
    return feedback,candidate


def dot_rework(pcb,args,attempt):
    """Only the authorized Dot preview may iterate across immutable rounds.

    All local work is on a fresh scratch board, no automatic file publishing.
    Each round reuses the existing real planner and route trial gates.
    """
    import json
    import dot_flow_runtime as flow
    from dot_bridge import DotBridgeError
    revisions=args.dot_max_revisions
    if (type(revisions) is not int or revisions not in (1,2) or not args.geometry_preview
            or not getattr(args,"use_ai",False) or not getattr(args,"skill_plan",None)
            or args.mode not in ("place","route") or getattr(args,"approved_ai",None)
            or getattr(args,"visual_rework",False)):
        raise ValueError("Bounded Dot revisions require an explicitly authorized read-only AI preview")
    best=None
    rounds=[]
    lock_board=None
    critical_names=None
    feedback={}
    previous_plan=None
    seen=set()
    last_reason="No candidate"
    source_bytes=pcb.read_bytes()
    with TemporaryDirectory() as folder:
        trial=Path(folder)/pcb.name
        for round_no in range(1,revisions+2):
            trial.write_bytes(source_bytes)
            opts=copy(args)
            opts.targets=list(args.targets)
            opts.rework_board_mm=lock_board
            if round_no>1:
                # Real review + local objective feedback not a new authority.
                # The exact source and user policy remain fixed in Flow.scope.
                opts.rework_notes=json.dumps(dict(
                    instruction="Revise actual last candidate and local evidence. Preserve source, fixed references, first selected board dimensions, minimum widths and return nets. Avoid repeating the rejected placement or routing. Repair the named issues first.",
                    feedback=feedback,previous_plan=previous_plan),ensure_ascii=False)
                opts.previous_plan=previous_plan
                opts.focus=feedback.get("focus",[])
            print(f"EASYECO_PROGRESS Dot bounded round {round_no}/{revisions+1}",file=sys.stderr,flush=True)
            try:
                result=attempt(trial,opts)
            except DotBridgeError:
                # Cancellation, expiry, invalid or tampered bindings are
                # terminal, never trigger another job or a fallback backend.
                raise
            except ValueError as exc:
                last_reason=str(exc)[:1000]
                if flow._ACTIVE is None:raise
                started=bool(flow._ACTIVE.round_history())
                actual=getattr(opts,"ai_policy",{}) or {}
                previous_plan=actual.get("plan",previous_plan)
                # A valid reviewed layout may exist even when its route trial
                # errors before returning metrics. Freeze that chosen frame as
                # well, without claiming a completed routing/audit result.
                if lock_board is None and actual.get("plan"):
                    chosen=actual.get("review",{}).get("index")
                    plans=actual["plan"].get("plans",[])
                    if type(chosen) is int and 0<=chosen<len(plans):
                        size=plans[chosen].get("size")
                        if (isinstance(size,list) and len(size)==2
                                and all(type(v) in (int,float) and 1<=v<=3000 for v in size)):
                            lock_board=list(size)
                feedback=dict(reason=last_reason,local_error=True,board_mm=lock_board,
                              review=actual.get("review",{}).get("note","")[:1200],
                              note="Local candidate evaluation failed; no geometry/audit is claimed")
                # If no actual work stage was accepted, stop; a preflight
                # failure cannot authorize a new Dot plan.
                # Identical local failure on successive rounds constitutes
                # no evidence of progress. Do not spend the remaining jobs.
                no_progress=bool(rounds and rounds[-1]["feedback"].get("local_error")
                                 and rounds[-1]["feedback"].get("reason")==last_reason)
                can_retry=started and not no_progress and round_no<=revisions
                summary=best[4] if best else None
                if not started and best is None:raise
                row=flow.record_round(accepted=False,feedback=feedback,
                                      best_candidate=summary,continue_rework=can_retry)
                rounds.append(row)
                if can_retry:continue
                break
            policy=result.get("ai_policy",{})
            review=policy.get("review",{})
            audit=policy.get("audit",{})
            board=result.get("board_mm")
            if board and lock_board is None:
                lock_board=list(board)
            board_changed=(not isinstance(board,(list,tuple)) or len(board)!=2 or lock_board is None
                           or any(abs(a-b)>.004 for a,b in zip(board,lock_board)))
            if critical_names is None:critical_names=tuple(sorted(_picked(result).get("critical",{})))
            key=_quality(result,args.mode,critical_names)
            geom=policy.get("geometry")
            repeated=geom in seen
            seen.add(geom)
            # A decrease in vias alone is not a valid promotion; compare
            # actual routing failures, clearance, angles, pin spans and length.
            progress_key=key[:-1] if args.mode=="route" else key
            best_key=(best[0][:-1] if args.mode=="route" else best[0]) if best else None
            worsened=best_key is not None and progress_key>=best_key
            # Revision can never waive a negative independent response or any
            # physical route issue. For layout, existing preview warnings
            # still block the usual approval path.
            route_bad=args.mode=="route" and (
                audit.get("accept") is not True or not result.get("segments")
                or bool(result.get("failed") or result.get("clearance_hits")
                        or result.get("right_angles") or result.get("audit_failures")))
            local_bad=bool(result.get("limitations"))
            accepted=bool(review.get("revise") is False and not route_bad and not local_bad
                          and geom and not repeated and not worsened and not board_changed)
            reason=("Round independently reviewed and local preview checks satisfied" if accepted else
                    "Board size changed from frozen frame; do not promote" if board_changed else
                    "No objective improvement or repeated geometry" if repeated or worsened else
                    "Independent review, routing audit or local preview constraints rejected this round")
            feedback,summary=_compact_feedback(result,args.mode,key,reason)
            if not board_changed and not repeated and (best is None or progress_key<best_key):
                best=(key,result,opts,trial.read_bytes(),summary,round_no)
            previous_plan=policy.get("plan")
            can_retry=not accepted and not repeated and not worsened and not board_changed and round_no<=revisions
            row=flow.record_round(accepted=accepted,feedback=feedback,best_candidate=best[4] if best else None,
                                  continue_rework=can_retry)
            rounds.append(row)
            last_reason=reason
            if accepted:
                best=(key,result,opts,trial.read_bytes(),summary,round_no)
                break
            if not can_retry:break
    if best is None:
        raise ValueError("Dot rework stopped without an actual candidate: "+last_reason)
    _,result,opts,data,summary,selected_round=best
    accepted=rounds[-1]["status"]=="accepted"
    result.update(rounds=rounds,selected_round=selected_round,
                  rework_status="accepted" if accepted else "failed",
                  rework_error="" if accepted else last_reason,
                  published=False,release_ready=False)
    args.targets=opts.targets
    args.reference=opts.reference
    args.study_nets=opts.study_nets
    if accepted:args.ai_policy=opts.ai_policy
    else:
        # Return the best actual snapshot for inspection, never policy usable
        # to replay the rejected result as an approved engineering copy.
        result.pop("ai_policy",None)
        result["limitations"]=(result.get("limitations","")+"; bounded Dot rework rejected; read-only best candidate").strip("; ")
    pcb.write_bytes(data)
    return result
