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

def finish_diagnostic(stage_path,stage_pin,qa_path,qa_pin,copper_binding,index_name):
    """Independent standalone finish; history only, never a consumed workflow stage."""
    from native_authority import saved_identity
    from bom import inventory
    from native import read as native_read
    stage_path=check_pin(stage_path,stage_pin); qa_path=check_pin(qa_path,qa_pin)
    q=read(qa_path,db.MAX_REQUEST); st=read(stage_path,16*1024*1024); ev=st["evidence"]
    root=stage_path.parent/"standalone-finish"
    ci=regular(root/"input"/index_name); fi=regular(Path(st["candidate_index"]))
    pk=only([k for k in copper_binding if k.endswith(".epcb2")],"copper PCB")
    cs=copper_binding[pk]; after=binding(fi); fs=after[pk]
    cap0=ev["finish_input_capture"]; candidate=ev["finish_candidate"];cap1=candidate["native_capture"]
    comp=ev["actual_finish_comparison"]
    need(Path(st["index"])==ci and fi.parent.parent==root and fi!=ci
         and st["status"]=="needs_review" and st["diagnostic_safe"] is False
         and binding(ci)==copper_binding==ev["index_binding"]==comp["before_binding"]==cap0["design_files"]
         and cs==ev["pcb_sha256"]==candidate["input_pcb_sha256"]==cap0["pcb_sha256"]
         and Path(candidate["candidate_index"])==fi and after=={**copper_binding,pk:fs}==candidate["candidate_binding"]==comp["after_binding"]==cap1["design_files"]
         and fs==candidate["candidate_pcb_sha256"]==cap1["pcb_sha256"] and fs!=cs
         and cap0["gerber_sha256"]==comp["before_gerber_sha256"] and cap1["gerber_sha256"]==comp["after_gerber_sha256"]
         and saved_identity(ci)==saved_identity(fi) and inventory(ci)==inventory(fi) and native_read(ci)["parts"]==native_read(fi)["parts"],
         "standalone finish is not the same saved copper placement and real diagnostic output")
    # Verify exact actual capture archives and report bytes within this explicitly
    # nominated standalone task only. Never scan other workflows or source projects.
    candidates=[p for p in root.glob("native-evidence-*/capture-receipt.json")]
    for cap in (cap0,cap1):
        hits=[p for p in candidates if same(read(p,db.MAX_RESPONSE),cap)]
        d=only(hits,"standalone native capture").parent
        for name,key in (("native-gerber.zip","gerber_sha256"),("native-drc.json","drc_sha256"),
                         ("native-component-pad-map.json","pad_map_sha256"),("native-netlists.json","netlists_sha256")):
            need(sha(regular(d/name))==cap[key],"standalone raw native capture changed")
        if cap is cap1:need(d==Path(candidate["artifact_dir"]),"standalone final artifact location differs")
    verified_status=re.fullmatch("[A-Z_]*VERIFIED_([1-9][0-9]*)_ACTUAL_ADDITIVE_CONTACTS_REVIEW_HOLD_REMAINS",q["status"])
    verified_count=q["ledger_counts"]["verified_actual_added_copper"]
    need(verified_status is not None and int(verified_status.group(1))==verified_count==sum(q["teardrops"].values())==len(comp["teardrop_created"])
         and q["stage_sha"]==stage_pin and q["stage_status"]=="needs_review" and q["diagnostic_safe"] is False
         and q["manufacturing_approval"] is False and q["native_and_manufacturing_gate_remain"] is True
         and len(q["raw_drc_readbacks"])==2
         and all(r["candidate_sha"]==c["pcb_sha256"] and r["archive_sha"]==c["gerber_sha256"]
                 and r["reopened_binding_matches"] is True for r,c in zip(q["raw_drc_readbacks"],(cap0,cap1)))
         and q["actual_fixed_silk_unchanged"] is True,"independent finish diagnostic identity/gates differ")
    take=lambda o,ks:{k:o[k] for k in ks if k in o}
    label=q["label_diagnostic"]
    need(sha(stage_path)==stage_pin and sha(qa_path)==qa_pin and binding(ci)==copper_binding and binding(fi)==after,
         "standalone diagnostic changed while reading")
    return dict(scope="Independent rejected standalone finish after same copper input; not a consumed Dot stage; not final native/visual/manufacturing approval",
        stage_sha256=stage_pin,independent_qa_sha256=qa_pin,input_pcb_sha256=cs,finish_pcb_sha256=fs,
        before_gerber_sha256=cap0["gerber_sha256"],after_gerber_sha256=cap1["gerber_sha256"],
        teardrop_verified_counts=q["teardrops"],ledger_counts=q["ledger_counts"],actual_silk_moved=q["actual_silk_moved"],
        actual_silk_overlap_mm2=q["actual_silk_overlap"],label_diagnostic=take(label,("scope","authority_result","preview_window_suspects","ambiguous_mm2","unassigned_mm2")),
        quality_recommendation=q["quality_recommendation"],remaining_native_and_manufacturing_gate=True)

def progressed_copper(stage,stage_root,index,target,route_bind,route_sha,cu,cu_sha,facts,finish_args):
    from native import read as native_read
    from pcb_review import inspect_project
    from native_authority import saved_identity
    from bom import inventory
    from mechanical_locator import locators
    pk=only([k for k in route_bind if k.endswith(".epcb2")],"route PCB")
    cp=regular(stage_root/"03-copper"/"CopperCandidate"/index.name); cb=binding(cp); cs=cb[pk]
    e=cu["evidence"]; n=e["native_empty_net_normalization"]
    ft,fsha=stage("finish","04-finish","needs_review"); fi=regular(stage_root/"04-finish"/"input"/index.name); fb=binding(fi)
    need(cu["status"]=="needs_review" and Path(cu["candidate"])==cp and cb==cu["output_binding"]==e["candidate_binding"]
         and cb=={**route_bind,pk:cs} and cs!=route_sha and cu["input_binding"]==route_bind
         and saved_identity(cp)==saved_identity(target) and inventory(cp)==inventory(target)
         and native_read(cp)["parts"]==native_read(target)["parts"] and locators(cp)==locators(target)
         and Path(ft["candidate"])==fi and fb==ft["input_binding"]==ft["output_binding"]==cb
         and ft["evidence"]["index_binding"]==cb and ft["evidence"]["pcb_sha256"]==cs,
         "saved copper and held finish must be the same own routed placement and unchanged non-PCB source")
    need(n["status"]=="verified_only_empty_net_metadata" and n["source_binding"]==route_bind and n["candidate_binding"]==cb
         and n["explicit_nc"] is False and n["unknown_design_intent_unchanged"] is True and n["manufacturing_approval"] is False,
         "native copper identity exception not proven or changed floating intent")
    ark={}
    for tag,filename in (("pre","before-copper.zip"),("post","after-copper.zip")):
        f=regular(stage_root/"03-copper"/filename);h=sha(f);v=e[tag+"_gerber"]
        need(Path(v["path"])==f and h==v["sha256"]==cu["artifacts"][filename]==n[tag+"_gerber_sha256"],"actual native copper Gerber binding differs")
        ark[tag]=h
    need(cu["artifacts"]["CopperCandidate/"+pk]==cs,"saved copper artifact digest differs")
    audit_c=only([x for x in facts if x["stage"]=="copper"],"audited actual copper")
    audit_f=only([x for x in facts if x["stage"]=="finish"],"audited held finish")
    need(audit_c["output_binding"]==audit_f["output_binding"]==cb and
         all(same(audit_c["evidence"][k],e[k]) for k in ("cam","actual_copper","native_operation","candidate_binding","joint_copper_bank_findings"))
         and audit_f["evidence"]["pcb_sha256"]==cs and audit_f["evidence"]["index_binding"]==cb,
         "independent audit did not see actual saved copper and held finish")
    cam=e["cam"]["after"]; ret=e["pour_return_diagnostic"];take=lambda x,names:{k:x[k] for k in names if k in x}
    need(ret["pcb_binding"]==cb and ret["cam_sha256"]==ark["post"] and ret["electrical_return_verified"] is False
         and ret["release_authorized"] is False,"actual return evidence scope changed")
    history=dict(scope="Actual prior saved copper identity checked and physical CAM measured; needs_review, independently rejected; not final manufacturing evidence",
        pcb_sha256=cs,copper_report_sha256=cu_sha,finish_report_sha256=fsha,gerber_sha256=ark["post"],identity_evidence=n["status"],
        totals=take(cam,("probe_pins","logical_probe_pins","via_count","ground_root_count","reference_net","ground_area_mm2","copper_area_mm2","orphan_area_mm2")),
        shorts_count=len(cam["shorts"]),split_net_count=len(cam["splits"]),
        reference_projection={k:take(v,("length_mm","opposite_ground_projection_mm","uncovered_mm","near_pth_mm","away_from_pth_mm")) for k,v in cam["reference_projection"].items()},
        keepout_actual=[take(x,("ref","layer","overlap_mm2","status")) for x in cam["keepout_actual"]],
        power_regions=[take(x,("net","layer","added_mm2","total_area_mm2","trial_min_neck_mm","neck_connected_lower_bound_mm","status","caveat")) for x in cam["power_regions"]],
        compact_bank_rejections=[take(x,("kind","refs","nets","message")) for x in e["joint_copper_bank_findings"]],
        return_status=ret["status"],thermal_status=e["thermal_review"],finish_blockers=ft["issues"],
        finish_before_legend={k:take(v,("overlap_mm2","minimum_separation_mm","scope")) for k,v in ft["evidence"]["before_legend"].items()})
    if any(x is not None for x in finish_args):
        need(all(x is not None for x in finish_args),"standalone finish stage and independent QA require separate exact digest pins")
        history["independent_standalone_finish"]=finish_diagnostic(*finish_args,cb,index.name)
    need(binding(cp)==cb and binding(fi)==cb,"historical copper or held finish changed while verifying")
    return fi,cb,history

def routed_history(stage,stage_root,index,layout,layout_binding,review,rq,revid,m,last,aq,audit,audid,cam_path,cam_pin,finish_args=(None,None,None,None)):
    from native import records,read as native_read
    from pcb_review import inspect_project
    from native_authority import saved_identity
    from bom import inventory
    from mechanical_locator import locators
    rt,rt_sha=stage("route","02-route","passed")
    cstatus=only([r["status"] for r in last["feedback"]["stage_reports"] if r["stage"]=="copper"],"copper status")
    progressed=cstatus=="needs_review"
    need(cstatus=="blocked" or (progressed and last["round"]==1),"only explicit first completed saved-copper diagnostic round is currently supported")
    need(progressed or not any(x is not None for x in finish_args),"standalone finish feedback requires actual held copper and finish")
    need(not progressed or (cam_path is None and cam_pin is None),"use pinned saved-stage physical CAM for actual held copper")
    cu,cu_sha=stage("copper","03-copper",cstatus)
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
    if progressed:
        audit_index,audit_bind,copper_history=progressed_copper(stage,stage_root,index,target,route_bind,route_sha,cu,cu_sha,facts,finish_args)
        audit_board=inspect_project(audit_index)[2]; audit_sha=audit_bind[pk]
    else:
        audit_board=board; audit_bind=route_bind; audit_sha=route_sha
    need(audit["accept"] is False and db._digest(audit)==audid["result_sha256"] and db._digest(dict(result=audit,receipt=audid))==last["feedback"]["audit_result_sha256"]
         and audit["candidate_pcb_sha256"]==ap["candidate_pcb_sha256"]==audit_sha
         and ap["candidate_binding_sha256"]==db._digest(audit_bind)
         and db._digest(facts)==ap["stage_evidence_sha256"]==audit["stage_evidence_sha256"],
         "actual independent audit is not a rejected audit of this routing result")
    reports=last["feedback"]["stage_reports"]
    need([(p["stage"],p["status"],p["report_sha256"]) for p in facts]==
         [(p["stage"],p["status"],p["report_sha256"]) for p in reports],"audit used different stage reports")
    rr=only([x for x in facts if x["stage"]=="route"],"audited actual route")
    need(rr["output_binding"]==route_bind and same(rr["evidence"]["attempts"],ev["attempts"])
         and same(rr["evidence"]["route_plan"],plan) and (progressed or (cu["output_binding"] is None and cu["candidate"] is None)),
         "audit did not bind genuine accepted route and rejected copper")
    physical=[dict(type=t,id=i,body=o) for t,i,o in records(audit_board,"PCB")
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
    if progressed:result["actual_copper_and_held_finish"]=copper_history
    if cam_path is not None or cam_pin is not None:
        need(cam_path is not None and cam_pin is not None,"independent rejected CAM path and pin both required")
        result["independent_rejected_cam"]=diagnostic_cam(cam_path,cam_pin,cu,cu_sha,stage_root,index.name,route_sha,m["scope"]["effective_policy_sha256"])
    need(binding(target)==route_bind,"actual historical route changed while reading")
    return result

def load(manifest,pin,index,original,scope,*,current_preflight_path=None,current_preflight_sha256=None,
         round_number=None,rejected_cam_path=None,rejected_cam_sha256=None,finish_history_stage=None,finish_history_stage_sha256=None,
         finish_history_qa=None,finish_history_qa_sha256=None):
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
    finish_args=(finish_history_stage,finish_history_stage_sha256,finish_history_qa,finish_history_qa_sha256)
    need(advanced or (rejected_cam_path is None and rejected_cam_sha256 is None and not any(x is not None for x in finish_args)),"physical feedback requires explicit completed round")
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
    actual_history=routed_history(stage,stage_root,index,ci,saved,review,rq,revid,m,last,aq,audit,audid,rejected_cam_path,rejected_cam_sha256,finish_args) if advanced else None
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

# One-shot source-runtime verifier. Keep the historical load() above unchanged:
# the subprocess changes memory lifetime, not which historical facts pass.
_WORK_REQUEST="easyeco-warm-history-request-v1"
_WORK_RESULT="easyeco-warm-history-result-v1"
_WORK_IN_CAP=128*1024
_WORK_OUT_CAP=4*1024*1024
_WORK_ERR_CAP=4096
_WORK_TIMEOUT=120
_WORK_PINS=(("current_preflight_path","current_preflight_sha256"),
            ("rejected_cam_path","rejected_cam_sha256"),
            ("finish_history_stage","finish_history_stage_sha256"),
            ("finish_history_qa","finish_history_qa_sha256"))
_WORK_OPTIONS={k for pair in _WORK_PINS for k in pair}|{"round_number"}
_WORK_HASHES={"manifest_sha256","scope_sha256","stage_result_sha256","previous_project_binding_sha256",
              "selected_pcb_sha256","old_plan_result_sha256","old_review_result_sha256","previous_context_sha256"}
_WORK_SEED_REQUIRED=_WORK_HASHES|{"kind","round","previous_job_id","positions_mil","guide_over_budget",
                               "prior_review_observations","prior_review_status","limitations"}
_WORK_SEED_OPTIONAL={"prior_actual_route_and_rejection"}

def _worker_json(raw,cap):
    import json
    need(type(raw) is bytes and 0<len(raw)<=cap,"worker IPC byte limit")
    value=json.loads(raw.decode("utf8"),object_pairs_hook=db._pairs,parse_constant=db._no_constant)
    need(type(value) is dict and db._json_bytes(value)==raw,"worker IPC JSON not canonical")
    return value

def _worker_witness(req):
    manifest=check_pin(req["manifest"],req["manifest_sha256"])
    m=read(manifest,db.MAX_REQUEST)
    need(m.get("scope_sha256")==req["prior_scope_sha256"],"worker historical scope changed")
    original,index=regular(req["original"]),regular(req["index"])
    options=req["options"]
    need(type(options) is dict and set(options)==_WORK_OPTIONS,"worker options differ")
    need(options["round_number"] is None or type(options["round_number"]) is int,"worker round invalid")
    pins={}
    for path_key,hash_key in _WORK_PINS:
        p,s=options[path_key],options[hash_key]
        if p is None and s is None and path_key!="current_preflight_path":
            continue
        need(type(p) is str and type(s) is str and re.fullmatch("[0-9a-f]{64}",s),"worker evidence pin invalid")
        need(sha(regular(p))==s,"worker "+path_key+" changed")
        pins[path_key]=s
    return dict(source=db.project_binding({"dot_source":str(original)},index),scope_sha256=db._digest(req["scope"]),
                manifest_sha256=sha(manifest),evidence=pins,verifier_sha256=sha(Path(__file__).resolve(strict=True)))

def _worker_result(raw,req,pid):
    row=_worker_json(raw,_WORK_OUT_CAP)
    need(set(row)=={"protocol","request_sha256","worker_pid","seed_sha256","seed"} and
         row["protocol"]==_WORK_RESULT and type(row["worker_pid"]) is int and row["worker_pid"]==pid and
         row["request_sha256"]==db._digest(req),"worker response not bound to this child/request")
    seed=row["seed"]
    need(type(seed) is dict and _WORK_SEED_REQUIRED<=seed.keys()<=_WORK_SEED_REQUIRED|_WORK_SEED_OPTIONAL and
         row["seed_sha256"]==db._digest(seed),"worker seed fields/digest differ")
    need(all(type(seed[k]) is str and re.fullmatch("[0-9a-f]{64}",seed[k]) for k in _WORK_HASHES)
         and seed["manifest_sha256"]==req["manifest_sha256"] and seed["scope_sha256"]==req["prior_scope_sha256"]
         and seed["kind"]=="verified_prior_agent_selected_layout"
         and type(seed["round"]) is int and seed["round"]>=1 and req["options"]["round_number"] in (None,seed["round"])
         and type(seed["previous_job_id"]) is str and re.fullmatch("[0-9a-f]{32}",seed["previous_job_id"]),
         "worker seed identity differs")
    need(type(seed["positions_mil"]) is dict and all(type(k) is str and bool(k) and type(v) is list and len(v)==3
        and all(type(x) in (int,float) and math.isfinite(x) for x in v) for k,v in seed["positions_mil"].items())
        and type(seed["guide_over_budget"]) is list and all(type(v) is dict for v in seed["guide_over_budget"])
        and type(seed["prior_review_observations"]) is str and type(seed["limitations"]) is str
        and seed["prior_review_status"] in ("rejected","trial_routed_audit_rejected")
        and (seed["prior_review_status"]=="trial_routed_audit_rejected")==("prior_actual_route_and_rejection" in seed)
        and all(type(seed[k]) is dict for k in seed.keys()&_WORK_SEED_OPTIONAL),"worker seed values differ")
    return seed

def _worker_exchange(proc,request,seconds):
    """Read at most cap+1 bytes per pipe. One deadline includes writes and reads."""
    import threading,time
    deadline=time.monotonic()+seconds
    errors=[];short_input=[];buffers={}
    wake=threading.Event()
    def drain(label,pipe,cap):
        data=bytearray();buffers[label]=data
        try:
            while len(data)<=cap:
                chunk=pipe.read(min(65536,cap+1-len(data)))
                if not chunk:break
                data.extend(chunk)
                if len(data)>cap:
                    errors.append(label+" limit exceeded");break
        except Exception:errors.append(label+" pipe failed")
        finally:wake.set()
    def feed():
        try:
            pending=memoryview(request)
            while pending:
                count=proc.stdin.write(pending)
                if not count:raise BrokenPipeError("incomplete input")
                pending=pending[count:]
        except (OSError,ValueError):short_input.append(True)
        except Exception:errors.append("input pipe failed")
        finally:
            try:proc.stdin.close()
            except (OSError,ValueError):short_input.append(True)
            wake.set()
    threads=[threading.Thread(target=drain,args=("stdout",proc.stdout,_WORK_OUT_CAP),daemon=True),
             threading.Thread(target=drain,args=("stderr",proc.stderr,_WORK_ERR_CAP),daemon=True),
             threading.Thread(target=feed,daemon=True)]
    started=[]
    try:
        for t in threads:t.start();started.append(t)
        while True:
            need(not errors,"worker "+("; ".join(errors)))
            need(time.monotonic()<deadline,"worker timed out")
            if proc.poll() is not None and not any(t.is_alive() for t in started):
                need(not errors,"worker "+("; ".join(errors)))
                need(proc.returncode!=0 or not short_input,"worker input incomplete")
                return bytes(buffers["stdout"]),bytes(buffers["stderr"])
            wake.wait(max(0,min(.02,deadline-time.monotonic())));wake.clear()
    finally:
        # Never terminate any process other than the one returned by this Popen.
        if proc.poll() is None:
            try:proc.kill()
            except OSError:
                if proc.poll() is None:raise
        reap_deadline=time.monotonic()+5
        proc.wait(timeout=max(0,reap_deadline-time.monotonic()))
        for t in started:t.join(max(0,reap_deadline-time.monotonic()))
        need(not any(t.is_alive() for t in started),"worker pipes not closed after reap")
        for channel in (proc.stdin,proc.stdout,proc.stderr):channel.close()

def _worker_main():
    import os,sys
    try:
        need(sys.argv[1:]==["--warm-worker"],"unsupported worker command")
        req=_worker_json(sys.stdin.buffer.read(_WORK_IN_CAP+1),_WORK_IN_CAP)
        need(set(req)=={"protocol","nonce","manifest","manifest_sha256","prior_scope_sha256","scope",
                        "index","original","options","witness"} and req["protocol"]==_WORK_REQUEST
             and type(req["nonce"]) is str and db.HEX.fullmatch(req["nonce"]) and type(req["scope"]) is dict
             and _worker_witness(req)==req["witness"],"worker request or evidence changed")
        seed=load(req["manifest"],req["manifest_sha256"],req["index"],req["original"],req["scope"],**req["options"])
        need(_worker_witness(req)==req["witness"],"worker evidence changed during validation")
        raw=db._json_bytes(dict(protocol=_WORK_RESULT,request_sha256=db._digest(req),worker_pid=os.getpid(),
                                seed_sha256=db._digest(seed),seed=seed))
        need(len(raw)<=_WORK_OUT_CAP,"worker result byte limit")
        sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()
        return 0
    except Exception as exc:
        sys.stderr.buffer.write((type(exc).__name__+": "+str(exc)).encode("utf8","replace")[:1024])
        return 1

def load_isolated(manifest,pin,index,original,scope,**options):
    """Verify the exact original history in a new source Python process; no cache/fallback."""
    import os,subprocess,sys,uuid
    need(set(options)<=_WORK_OPTIONS,"unknown worker option")
    need(not getattr(sys,"frozen",False),"warm worker needs source Python runtime; frozen executable unsupported")
    normal={k:options.get(k) for k in _WORK_OPTIONS}
    for path_key,_ in _WORK_PINS:
        if normal[path_key] is not None:normal[path_key]=str(Path(normal[path_key]))
    old=read(check_pin(manifest,pin),db.MAX_REQUEST)
    req=dict(protocol=_WORK_REQUEST,nonce=uuid.uuid4().hex,manifest=str(Path(manifest)),manifest_sha256=pin,
             prior_scope_sha256=old["scope_sha256"],index=str(Path(index)),original=str(Path(original)),
             scope=db._normal(scope),options=normal)
    req["witness"]=_worker_witness(req);raw=db._json_bytes(req)
    need(len(raw)<=_WORK_IN_CAP,"worker request byte limit")
    script=Path(__file__).resolve(strict=True);python=Path(sys.executable)
    if python.name.lower()=="pythonw.exe":python=python.with_name("python.exe")
    need(script.suffix==".py" and script.is_file() and python.is_file(),"worker source runtime unavailable")
    proc=subprocess.Popen([str(python),"-B","-X","utf8",str(script),"--warm-worker"],cwd=script.parent,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    out,err=_worker_exchange(proc,raw,_WORK_TIMEOUT)
    need(type(proc.pid) is int and proc.pid!=os.getpid() and proc.returncode==0 and not err,
         "history worker failed: "+err[:1024].decode("utf8","replace"))
    seed=_worker_result(out,req,proc.pid)
    need(_worker_witness(req)==req["witness"],"worker evidence changed before adoption")
    return seed

if __name__=="__main__":
    raise SystemExit(_worker_main())
