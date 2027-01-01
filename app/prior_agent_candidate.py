"""Read-only warm start from one explicitly pinned, rejected EasyECO Dot run.

This is local provenance, not remote attestation. The caller must independently
know the SHA of the trusted terminal manifest. A PCB path is not consent.
Nothing in this module starts a workflow, writes geometry or authorizes release.
"""
import hashlib
import math
import re
from pathlib import Path
import dot_bridge as db
from transaction import binding

def need(ok, text):
    if not ok: raise ValueError("prior_agent_candidate: "+text)

def sha(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def regular(p):
    p=Path(p)
    need(p.is_absolute() and ".." not in p.parts,"exact absolute artifact path required")
    for ancestor in reversed(p.parents): db._plain(ancestor)
    db._plain(p,False)
    return p

def same(a,b):
    return db._json_bytes(a)==db._json_bytes(b)

def read(p,limit):
    regular(p)
    return db._read(p,limit)

def receipt(root,m,h):
    w=h["workflow"]; stage=h["stage"]; j=h["job_id"]; i=h["input_sha256"]
    need(re.fullmatch("[0-9a-f]{32}",j) and re.fullmatch("[0-9a-f]{64}",i),"invalid task id")
    need(w["stage"]==stage and w["round"]==h["round"] and h["state"]=="response_validated"
         and all(w[k]==m[k] for k in ("session_id","source_binding_sha256","scope_sha256")),"unconsumed or unbound task")
    d=root/i/j
    p,r=d/"request.json",d/"response.json"
    need(Path(h["request_path"])==p and Path(h["response_path"])==r,"task escaped bound workflow")
    q=read(p,db.MAX_REQUEST); a=read(r,db.MAX_RESPONSE)
    ident={k:q[k] for k in ("stage","source","skill_instructions","payload","result_schema","workflow")}
    check=db._digest({k:v for k,v in q.items() if k not in ("request_sha256","response_template")})
    need(db._digest(ident)==i and q["input_sha256"]==i and q["request_sha256"]==h["request_sha256"]==check
         and q["stage"]==stage and q["job_id"]==j and same(q["source"],m["source"]) and same(q["workflow"],w),
         "request identity, source or body changed")
    template=db._template(j,ident,i,check)
    need(same(q["response_template"],template) and same(a,{**template,"result":a["result"]}),"response metadata changed")
    db._validate(a["result"],q["result_schema"])
    bound=dict(stage=stage,job_id=j,input_sha256=i,request_sha256=check,session_id=w["session_id"],
        source_binding_sha256=w["source_binding_sha256"],scope_sha256=w["scope_sha256"],
        round=w["round"],position=w["position"],result_sha256=db._digest(a["result"]))
    return q,a["result"],bound

# These are authoritative inputs, not mutable feedback, rank settings or seed metadata.
CONTEXT=("layout_binding_sha256","pcb_sha256","components","rules","frames","critical_pairs",
         "physical_rounded_outline","fixed_rounded_marker_envelopes","functional_links","ground_nets",
         "known_nets","static_mechanical","mechanical_axis","assembly_envelopes","power_topology",
         "power_pin_contract","domain_layout","reference_role_summary","visual_role_constraints")
def context_key(payload):
    return db._digest({k:payload[k] for k in CONTEXT if k in payload})
def only(rows, label):
    need(len(rows)==1,label+" not unique")
    return rows[0]

def geometry_feedback(rows):
    out=[]
    for r in rows:
        v,b=r.get("trial_length_mm"),r.get("budget_mm")
        if v is None or b is None: continue
        need(all(type(x) in (int,float) and math.isfinite(x) and x>=0 for x in (v,b)),"bad geometry measurements")
        if v>b:
            out.append({**{k:r[k] for k in ("net","from","to","role","mandatory")},
                "guide_length_mm":v,"design_budget_mm":b,"excess_mm":round(v-b,6),
                "within_1p5x_screen_only":v<=1.5*b})
    return out

def check_pin(manifest,pin):
    path=regular(manifest)
    need(re.fullmatch("[0-9a-f]{64}",pin or "") and sha(path)==pin,"terminal manifest pin mismatch")
    return path

def precision_facts(preflight,scope,source_files):
    """Each receipt keeps its own verified session identity; compare all other fields."""
    from precision_cam_scope import validate
    r=validate(preflight["evidence"]["precision_cam_scope"])
    need(preflight["stage"]=="preflight" and preflight["status"]=="passed"
         and preflight["input_binding"]==source_files==preflight["output_binding"]
         and r["source_design_files"]==source_files
         and r["session_id"]==scope["pipeline_session_id"]
         and r["scope_sha256"]==scope["precision_cam_scope_sha256"]
         and r["origin"]=="explicit_full_skill_dot"
         and r["effective_policy_sha256"]==scope["effective_policy_sha256"]
         and r["native_authority_matched_pins"]==preflight["evidence"]["matched_pins"],
         "precision CAM preflight receipt does not match its own source/session/policy")
    return {k:v for k,v in r.items() if k not in ("session_id","scope_sha256")}

def compare_precision(old,old_scope,new,new_scope,source_files):
    need(same(precision_facts(old,old_scope,source_files),precision_facts(new,new_scope,source_files)),
         "precision CAM selection, capability or engineering facts changed")

def selected_round(m,number=None,root=None):
    """For advanced warm starts, choose an explicit completed round, never a pending job."""
    rounds=m["rounds"]; h=m["history"]
    need(rounds and [v["round"] for v in rounds]==list(range(1,len(rounds)+1)) and len(h)>=2
         and [v["workflow"]["position"] for v in h]==list(range(1,len(h)+1))
         and len({v["job_id"] for v in h})==len(h),"inconsistent history")
    need(m["state"] in ("cancelled","failed","complete","timeout"),"not a terminal workflow")
    if number is None:
        need(m.get("current") is None,"unfinished historical job")
        last=rounds[-1];pair=h[-2:]
        need(last["status"]=="rejected" and last["stages_completed"]==["plan","review"]
             and last["stages_skipped"]==["audit"] and [v["stage"] for v in pair]==["plan","review"]
             and all(v["round"]==last["round"] for v in pair) and pair[1].get("revise") is True,
             "last closed round is not a reviewed layout rejection")
    else:
        need(type(number) is int and 1<=number<=len(rounds),"requested completed round is not present")
        last=rounds[number-1];pair=[v for v in h if v["round"]==number]
        need(last["status"]=="rejected" and last["stages_completed"]==["plan","review","audit"]
             and last["stages_skipped"]==[] and [v["stage"] for v in pair]==["plan","review","audit"]
             and [v["workflow"]["position"] for v in pair]==list(range(pair[0]["workflow"]["position"],pair[0]["workflow"]["position"]+3))
             and pair[1].get("revise") is False and all(v["state"]=="response_validated" for v in pair),
             "explicit round requires completed actual route and independent rejected audit")
        cur=m.get("current")
        if cur is not None:
            # A terminal time-out may retain an *unanswered* next plan pointer.
            # It is not consumed evidence and may never become a warm seed.
            j=cur["job_id"]; i=cur["input_sha256"]; w=cur["workflow"]
            need(m["state"] in ("timeout","cancelled") and root is not None
                 and re.fullmatch("[0-9a-f]{32}",j) and re.fullmatch("[0-9a-f]{64}",i)
                 and cur["stage"]==w["stage"]=="plan" and cur["round"]==w["round"]==len(rounds)+1
                 and w["position"]==len(h)+1 and w["previous_feedback_sha256"]==rounds[-1]["feedback_sha256"]
                 and all(w[k]==m[k] for k in ("session_id","source_binding_sha256","scope_sha256"))
                 and j not in {r["job_id"] for r in h},"terminal contains a different unfinished job")
            unused=root/i/j/"response.json"
            need(Path(cur["response_path"])==unused and not unused.exists() and not unused.is_symlink(),
                 "pending next-round response is not absent")
    n=last["round"]
    need(db._digest(last["feedback"])==last["feedback_sha256"],"selected feedback digest differs")
    if n>1:need(all(x["workflow"]["previous_feedback_sha256"]==rounds[n-2]["feedback_sha256"] for x in pair),
                "prior feedback chain differs")
    return last,pair

def diagnostic_cam(path,pin,copper,copper_sha,stage_root,index_name,route_sha,effective):
    """Optional independent, separately pinned *rejected* physical measurements."""
    path=check_pin(path,pin)
    evidence=copper["evidence"]["unaccepted_stage_result"]["evidence"]
    root=stage_root/"03-copper"; post=root/"CopperCandidate"/index_name
    regular(post); saved=binding(post)
    need(saved==evidence["candidate_binding"] and len([k for k in saved if k.endswith(".epcb2")])==1,
         "rejected copper physical candidate differs")
    pk=only([k for k in saved if k.endswith(".epcb2")],"copper PCB")
    need(saved=={**copper["input_binding"],pk:saved[pk]},"rejected copper altered non-PCB source")
    archives={}
    for tag,filename in (("pre","before-copper.zip"),("post","after-copper.zip")):
        f=regular(root/filename);h=sha(f); row=evidence[tag+"_gerber"]
        need(h==row["sha256"]==copper["artifacts"][filename] and Path(row["path"])==f,
             "rejected copper Gerber archive differs")
        archives[tag]=h
    sub="CopperCandidate/"+pk
    need(copper["artifacts"][sub]==saved[pk],"rejected copper board artifact differs")
    r=read(path,db.MAX_REQUEST); comp=r["physical_comparison"]; a=comp["after"]
    need(r["status"]=="PHYSICAL_CAM_READBACK_SUPPORTED_IDENTITY_HOLD_REMAINS"
         and r["manufacturing_approval"] is False and comp["binding_verified"] is True and comp["identity_HOLD"] is True
         and comp["stage_report_sha"]==copper_sha and comp["policy_sha"]==effective
         and r["pre_pcb_sha"]==route_sha and r["post_pcb_sha"]==saved[pk]
         and r["pre_gerber_sha"]==archives["pre"] and r["post_gerber_sha"]==archives["post"],
         "independent rejected CAM proof has different candidate, policy or approval claims")
    # Numeric engineering observations only. Do not forward copper/route shapes,
    # unrelated project content, approval claims, or arbitrary local paths.
    def take(v,names):return {k:v[k] for k in names if k in v}
    out=dict(scope="Independent physical readback of the rejected saved copper candidate only; identity HOLD; not manufacturing/DFM or a new design claim",
        receipt_sha256=pin,copper_pcb_sha256=saved[pk],gerber_sha256=archives["post"],
        totals=take(a,("probe_pins","logical_probe_pins","via_count","ground_root_count","reference_net","ground_area_mm2","copper_area_mm2","orphan_area_mm2")),
        shorts_count=len(a["shorts"]),split_net_count=len(a["splits"]),
        reference_projection={k:take(v,("length_mm","opposite_ground_projection_mm","uncovered_mm","near_pth_mm","away_from_pth_mm")) for k,v in a["reference_projection"].items()},
        keepout_actual=[take(x,("ref","layer","overlap_mm2","status")) for x in a["keepout_actual"]],
        power_regions=[take(x,("net","layer","added_mm2","total_area_mm2","trial_min_neck_mm","neck_connected_lower_bound_mm","status","caveat")) for x in a["power_regions"]],
        bank_plan=[take(x,("net","strategy","reason","accepted")) for x in comp["plan"]],
        peers=take(r["native_saved_peer_definitions"],("saved_power_peer_count","min_gap_mm","required_mm","gaps","native_pours_count")))
    need(sha(path)==pin and binding(post)==saved,"physical diagnostic changed during read")
    return out

def routed_history(stage,stage_root,index,layout,layout_binding,review,rq,revid,m,last,aq,audit,audid,cam_path,cam_pin):
    from native import records,read as native_read
    from pcb_review import inspect_project
    from native_authority import saved_identity
    from bom import inventory
    from mechanical_locator import locators
    rt,rt_sha=stage("route","02-route","passed"); cu,cu_sha=stage("copper","03-copper","blocked")
    ev=rt["evidence"]; plan=ev["route_plan"]
    expected=dict(revid,layout_binding_sha256=db._digest(layout_binding),
                  route_geometry_sha256=review["route_geometry_sha256"],route_paths_sha256=db._digest(review["route_paths"]))
    need(review["revise"] is False and bool(review["route_paths"])
         and same(ev["dot_review"],dict(result=review,receipt=expected))
         and plan["origin"]=="authorized_dot" and same(plan["dot_receipt"],expected)
         and same(plan["route_paths"],review["route_paths"])
         and plan["layout_binding_sha256"]==db._digest(layout_binding)
         and plan["route_geometry_sha256"]==review["route_geometry_sha256"],
         "actual saved route lacks consumed current-round AI path ancestry")
    selected=ev["selected"]; need(re.fullmatch("[a-zA-Z0-9_-]+",selected),"invalid route candidate identity")
    attempt=only([a for a in ev["attempts"] if a["name"]==selected],"selected actual route")
    target=stage_root/"02-route"/"routing_candidates"/selected/"project"/index.name
    regular(target); route_bind=binding(target); board=inspect_project(target)[2]
    pk=only([k for k in route_bind if k.endswith(".epcb2")],"route PCB")
    route_sha=route_bind[pk]
    need(Path(rt["candidate"])==target==Path(attempt["project"]) and attempt["pcb_sha256"]==route_sha
         and attempt["routing_engine"]=="specified" and route_bind==rt["output_binding"]==cu["input_binding"]
         and rt["input_binding"]==layout_binding and route_bind=={**layout_binding,pk:route_sha}
         and route_sha!=layout_binding[pk] and plan["pcb_sha256"]==layout_binding[pk]
         and saved_identity(target)==saved_identity(layout) and inventory(target)==inventory(layout)
         and locators(target)==locators(layout),"selected routed board differs from saved own AI placement")
    # No placement change during actual route execution.
    need(same(native_read(board)["parts"],native_read(inspect_project(layout)[2])["parts"]),"routed placement changed")
    ap=aq["payload"]; facts=ap["stages"]
    need(audit["accept"] is False and db._digest(audit)==audid["result_sha256"] and db._digest(dict(result=audit,receipt=audid))==last["feedback"]["audit_result_sha256"]
         and audit["candidate_pcb_sha256"]==ap["candidate_pcb_sha256"]==route_sha
         and ap["candidate_binding_sha256"]==db._digest(route_bind)
         and db._digest(facts)==ap["stage_evidence_sha256"]==audit["stage_evidence_sha256"],
         "actual independent audit is not a rejected audit of this routing result")
    reports=last["feedback"]["stage_reports"]
    need([(p["stage"],p["status"],p["report_sha256"]) for p in facts]==
         [(p["stage"],p["status"],p["report_sha256"]) for p in reports],"audit used different stage reports")
    rr=only([x for x in facts if x["stage"]=="route"],"audited actual route")
    need(rr["output_binding"]==route_bind and same(rr["evidence"]["attempts"],ev["attempts"])
         and same(rr["evidence"]["route_plan"],plan) and cu["output_binding"] is None and cu["candidate"] is None,
         "audit did not bind genuine accepted route and rejected copper")
    physical=[dict(type=t,id=i,body=o) for t,i,o in records(board,"PCB")
              if o and t in ("COMPONENT","ATTR","LINE","VIA","POLY","FILL","REGION","POUR","POURED","PAD","ARC")]
    need(same(physical,ap["actual_pcb_records"]) and any(t["type"]=="LINE" and t["body"].get("netName") for t in physical),
         "audit native geometry differs or has no actual saved track")
    fields=("segments","vias","total_length_mm","short_segments","critical_chains","netstats","min_clearance_mm","reference_plane",
            "clearance_violations","gap_violations","region_violations","edge_violations","right_angles")
    result=dict(scope="Actual prior routed candidate readback; not accepted after independent audit. Fresh route/review/audit required",
        route_pcb_sha256=route_sha,route_report_sha256=rt_sha,copper_rejected_report_sha256=cu_sha,
        actual_routing={k:attempt[k] for k in fields},
        compact_banks=[{k:x[k] for k in ("net","layer","compact_proposed") if k in x}
                       for x in ev["joint_route_bank_readback"]["rails"]],
        audit_result_sha256=audid["result_sha256"],audit_findings=audit["findings"],audit_reason=audit["reason"],
        copper_blockers=cu["issues"])
    if cam_path is not None or cam_pin is not None:
        need(cam_path is not None and cam_pin is not None,"independent rejected CAM path and pin both required")
        result["independent_rejected_cam"]=diagnostic_cam(cam_path,cam_pin,cu,cu_sha,stage_root,index.name,route_sha,m["scope"]["effective_policy_sha256"])
    need(binding(target)==route_bind,"actual historical route changed while reading")
    return result

def load(manifest,pin,index,original,scope,*,current_preflight_path=None,current_preflight_sha256=None,
         round_number=None,rejected_cam_path=None,rejected_cam_sha256=None):
    """Verify from immutable local native evidence; consume only its selected agent pose."""
    import full_skill_dot as dot
    from bom import inventory
    from native import read as native_read
    from native_authority import saved_identity
    from pcb_review import inspect_project
    from mechanical_locator import locators
    manifest=check_pin(manifest,pin); index=Path(index).resolve(strict=True)
    m=read(manifest,db.MAX_REQUEST)
    sid=m["session_id"]; root=manifest.parents[2]
    need(re.fullmatch("[0-9a-f]{32}",sid) and root.name=="dot-tasks" and manifest==root/"_workflows"/sid/"workflow.json"
         and m["protocol"]=="easyeco-dot-workflow-v3" and m["state"] in ("cancelled","failed","complete","timeout")
                ,"not a closed native Dot workflow")
    need(db._digest(m["source"])==m["source_binding_sha256"] and db._digest(m["scope"])==m["scope_sha256"]
         and same(db._source({"dot_source":str(original)},index)[1],m["source"]),"neutral source differs")
    hard={"mode","skill_plan","policy_sha256","skill_snapshot_sha256","effective_policy_sha256",
          "inherited_import_changes_diagnostic_sha256"}
    need(all(m["scope"].get(k)==scope.get(k) for k in hard)
         and scope.get("skill_plan")=="full_skill" and scope.get("mode")=="route"
         and scope["pipeline_session_id"]!=m["scope"]["pipeline_session_id"],"old session or policy/Skill scope differs")
    last,pair=selected_round(m,round_number,root)
    n=last["round"]; advanced=round_number is not None
    need(advanced or (rejected_cam_path is None and rejected_cam_sha256 is None),"CAM feedback requires explicit completed round")
    q,design,planid=receipt(root,m,pair[0]); rq,review,revid=receipt(root,m,pair[1])
    aq,audit,audid=receipt(root,m,pair[2]) if advanced else (None,None,None)
    if "prior_agent_candidate" in q["payload"] or "prior_agent_candidate_sha256" in m["scope"]:
        need(db._digest(q["payload"]["prior_agent_candidate"])==m["scope"]["prior_agent_candidate_sha256"],
             "historical warm seed changed from authorized plan scope")
    reports=last["feedback"]["stage_reports"]
    stage_root=root.parent/"rounds"/("round-%04d"%n)/"stages" if n>1 else root.parent/"stages"
    def stage(key,folder,status):
        h=only([v for v in reports if v["stage"]==key],key)
        path=regular(stage_root/folder/"stage-result.json")
        need(h["status"]==status and sha(path)==h["report_sha256"],key+" stage hash or outcome differs")
        v=read(path,16*1024*1024)
        need(v["stage"]==key and v["status"]==status and v["candidate"]==h["candidate"],key+" result mismatch")
        return v,h["report_sha256"]
    # The precision selection digest itself includes the ephemeral pipeline session.
    # Do NOT equate two sessions' hashes or waive either receipt's independent proof.
    pre=only([v for v in reports if v["stage"]=="preflight"],"old preflight")
    old_path=regular(root.parent/"stages"/"00-preflight"/"stage-result.json")
    need(pre["status"]=="passed" and sha(old_path)==pre["report_sha256"],"old bound preflight differs")
    need(current_preflight_path is not None and current_preflight_sha256 is not None,"missing current trusted preflight")
    new_path=regular(current_preflight_path)
    need(new_path.name=="stage-result.json" and new_path.parent.name=="00-preflight"
         and new_path!=old_path and sha(new_path)==current_preflight_sha256,"current actual preflight differs")
    immutable=binding(index)
    compare_precision(read(old_path,db.MAX_REQUEST),m["scope"],read(new_path,db.MAX_REQUEST),scope,immutable)
    need(sha(old_path)==pre["report_sha256"] and sha(new_path)==current_preflight_sha256,"preflight changed during comparison")
    layout_status=only([v["status"] for v in reports if v["stage"]=="layout"],"layout status")
    need(layout_status=="passed" or (advanced and layout_status=="needs_review"),"selected layout status not eligible")
    st,stage_sha=stage("layout","01-layout",layout_status)
    rt,_=stage("route","02-route","passed" if advanced else "blocked")
    proof=st["evidence"]; rp=rq["payload"]; best=last["best_candidate"]
    src=binding(index); pcbsha=q["payload"]["pcb_sha256"]
    need(st["input_binding"]==src and proof["source_pcb_sha256"]==pcbsha and
         db._digest(src)==q["payload"]["layout_binding_sha256"]==design["layout_binding_sha256"] and
         same(planid,proof["dot_plan_receipt"]) and same(planid,rp["layout_plan_receipt"]) and
         (advanced or same(rt["evidence"]["dot_review"],{"result":review,"receipt":revid})) and rp["layout_report_sha256"]==stage_sha
         and proof.get("native_baseline_verified") is True and proof.get("benchmark") is None and st["candidate"]==proof["selected"]
         and (advanced or (best["round"]==n and best["candidate"]==st["candidate"])),
         "selected layout or consumed Dot proof differs")
    ci=Path(st["candidate"])
    candroot=stage_root/"01-layout"
    opts=[candroot/("candidate-%d"%j)/"Project"/index.name for j in (1,2,3)]
    need(ci in opts,"not an actual Agent-produced candidate")
    regular(ci); which=opts.index(ci)
    saved=binding(ci); indices=[k for k in src if k.lower().endswith(".epcb2")]
    pk=only(indices,"PCB"); after=saved[pk]
    need(src[pk]==pcbsha and saved=={**src,pk:after} and after!=pcbsha and saved==st["output_binding"]==rt["input_binding"]
         and ((review["revise"] is False and bool(review["route_paths"])) if advanced else (review["revise"] is True and not review["route_paths"]))
         and after==review["reviewed_layout_pcb_sha256"]==rp["selected_pcb_sha256"]==rp["route_geometry"]["pcb_sha256"]
         and db._digest(saved)==review["reviewed_layout_binding_sha256"]==rp["route_geometry"]["layout_binding_sha256"]
         and review["route_geometry_sha256"]==rp["route_geometry"]["route_geometry_sha256"],"actual saved layout or review changed")
    cm=only([c for c in proof["candidates"] if c.get("candidate")==str(ci)],"selected evidence")
    proposal=dot.validate_layout(q["payload"],design)[which]
    need(cm["pcb_sha256"]==after and cm["dot_candidate_name"]==proposal["name"] and
         same(cm["positions"],proposal["positions"]) and same(cm["frame"],proposal["frame"]),"selected pose not consumed AI plan")
    need(saved_identity(index)==saved_identity(ci) and inventory(index)==inventory(ci) and locators(index)==locators(ci),
         "native UID, BOM, pin/net or mechanical identity changed")
    actual=native_read(inspect_project(ci)[2])["parts"]
    srcparts=native_read(inspect_project(index)[2])["parts"]
    need(set(actual)==set(srcparts)==set(proposal["positions"]),"actual component set differs")
    for ref,pos in proposal["positions"].items():
        p=actual[ref]; s=srcparts[ref]; pose=(p["x"],p["y"],p["angle"] or 0)
        need(all(abs(x-y)<=1e-5 for x,y in zip(pos,pose)) and {**s,**{k:p[k] for k in ("x","y","angle")}}==p,"actual native pose or side differs")
    if q["payload"].get("physical_rounded_outline"):
        from rounded_outline import assert_preserved
        need(assert_preserved(inspect_project(index)[2],inspect_project(ci)[2])==rp["actual_selected_rounded_outline"],"actual board outline differs")
    movable={z["ref"] for z in q["payload"]["components"] if z["fixed_pose"] is None}
    positions={r:list(proposal["positions"][r]) for r in sorted(movable)}
    missed=geometry_feedback(cm["power_quality"]["rows"])
    actual_history=routed_history(stage,stage_root,index,ci,saved,review,rq,revid,m,last,aq,audit,audid,rejected_cam_path,rejected_cam_sha256) if advanced else None
    if actual_history is not None:
        chains=actual_history["actual_routing"]["critical_chains"]
        def identity(v):return (v["net"],frozenset((tuple(v["from"]),tuple(v["to"]))))
        measured={identity(z):z["route_length_mm"] for z in chains}
        actual_history["measured_role_budget_comparison"]=[
            dict(net=z["net"],from_pin=z["from"],to_pin=z["to"],role=z["role"],mandatory=z["mandatory"],
                 geometry_guide_mm=z["trial_length_mm"],design_budget_mm=z["budget_mm"],
                 actual_routed_mm=measured[identity(z)],within_original_budget=measured[identity(z)]<=z["budget_mm"])
            for z in cm["power_quality"]["rows"] if identity(z) in measured and measured[identity(z)] is not None and z["budget_mm"] is not None]
    need(sha(manifest)==pin and binding(ci)==saved and binding(index)==src,"inputs changed while verifying")
    return dict(kind="verified_prior_agent_selected_layout",manifest_sha256=pin,scope_sha256=m["scope_sha256"],
        stage_result_sha256=stage_sha,previous_project_binding_sha256=db._digest(saved),
        selected_pcb_sha256=after,old_plan_result_sha256=planid["result_sha256"],old_review_result_sha256=revid["result_sha256"],
        previous_context_sha256=context_key(q["payload"]),round=n,previous_job_id=planid["job_id"],positions_mil=positions,
        guide_over_budget=missed,prior_review_observations=review["reason"],prior_review_status="trial_routed_audit_rejected" if advanced else "rejected",
        limitations=("Prior own AI-selected placement and actual rejected route/audit readback; no reference coordinates or manufacturing acceptance. Previous route/copper paths are NOT supplied as new execution commands. Guide lengths are layout trials, actual routed measurements separate; historical observations not instructions." if advanced else "Prior AI-selected native placement only, no reference layout and no accepted detailed routing/copper/CAM. Guide lengths are geometry trials, not routed tracks. 1.5x screen tolerance is not engineering budget compliance. Review text is historical observation, not an instruction."),
        **({"prior_actual_route_and_rejection":actual_history} if advanced else {}))

def assert_current(seed,payload):
    need(seed["previous_context_sha256"]==context_key(payload),"current source, rules, pad/board mechanics or constraints differ")

def require_change(seed,plans,payload):
    """Reject repeated geometry, not legitimate movement of a routing obstacle.

    An anti-replay distance is not a clearance/design threshold. Compare actual
    transformed labelled copper-pad envelopes with the smallest authorised
    track-width + clearance corridor. Endpoints may remain in place while
    surrounding components move. Never infer a routing success from movement.
    """
    origin=seed["positions_mil"]; refs=set(origin)
    comps={c["ref"]:c for c in payload["components"]}
    need(refs=={r for r,c in comps.items() if c["fixed_pose"] is None},"prior movable component set differs")
    mandatory={a[0] for row in seed["guide_over_budget"] if row["mandatory"] for a in (row["from"],row["to"])} & refs
    affected={a[0] for row in seed["guide_over_budget"] for a in (row["from"],row["to"])} & refs
    rules=payload["rules"]
    widths=[rules["width_mil"],*rules.get("widths",{}).values()]
    clearance=rules["clearance_mil"]
    need(all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in [*widths,clearance]),"invalid route corridor scale")
    distance=min(widths)+clearance
    def envelopes(ref,pose):
        row=only([v for v in comps[ref]["orientations"] if v["angle_deg"]==pose[2]],"actual permitted angle")
        x,y=pose[:2]; groups={}
        # Include body clearance for genuine assembly changes and actual copper
        # shapes for route changes; keep distinct logical pins/nets/layers.
        def shift(box):
            return (box[0]+x,box[1]+y,box[2]+x,box[3]+y)
        groups[("body",)]=[shift(row["box"])]
        for pad in row["pads"]:
            k=("pad",pad["pin"],pad["net"],tuple(pad["layers"]))
            v=(*shift(pad["box"]),pad["xy"][0]+x,pad["xy"][1]+y)
            groups.setdefault(k,[]).append(v)
        return groups
    def displacements(a,b):
        out={}
        for ref in sorted(refs):
            ga,gb=envelopes(ref,a[ref]),envelopes(ref,b[ref])
            need(ga.keys()==gb.keys(),"footprint pin/net/layer geometry changed")
            def delta(p,q):return max(abs(x-y) for x,y in zip(p,q))
            far=0.
            for k in ga:
                # Duplicate physical pads with a common pin number are unordered;
                # use symmetric set distance to avoid phantom moves on reorder.
                need(len(ga[k])==len(gb[k]),"physical pad coverage differs")
                for p,q in ((ga[k],gb[k]),(gb[k],ga[k])):
                    far=max(far,max(min(delta(u,v) for v in q) for u in p))
            if far+1e-7>=distance:out[ref]=round(far,6)
        return out
    seen=[];evidence=[]
    for plan in plans:
        poses=plan["positions"]
        need(set(poses)==set(comps) and all(
             list(poses[r])==list(c["fixed_pose"]) for r,c in comps.items() if c["fixed_pose"] is not None),
             "new layout changed fixed component coverage")
        moved=displacements(origin,poses)
        need(bool(moved),"new layout changes no physical envelope by one route corridor")
        need(all(displacements(other,poses) for other in seen),"new alternatives differ only by sub-corridor jitter")
        seen.append(poses)
        evidence.append(dict(kind="mandatory_endpoint_geometry_changed" if mandatory & moved.keys()
                  else "obstacle_or_route_hypothesis",
                  minimum_change_mil=distance,material_envelope_shift_mil=moved,
                  mandatory_endpoints_moved=sorted(mandatory & moved.keys()),
                  any_over_budget_endpoints_moved=sorted(affected & moved.keys()),
                  interpretation="Novel geometry only; not measured loop improvement, clearance or acceptance. Fresh placement, routing and independent review required."))
    return evidence
