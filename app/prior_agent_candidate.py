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

def load(manifest,pin,index,original,scope,*,current_preflight_path=None,current_preflight_sha256=None):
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
         and m.get("current") is None,"not a closed native Dot workflow")
    need(db._digest(m["source"])==m["source_binding_sha256"] and db._digest(m["scope"])==m["scope_sha256"]
         and same(db._source({"dot_source":str(original)},index)[1],m["source"]),"neutral source differs")
    hard={"mode","skill_plan","policy_sha256","skill_snapshot_sha256","effective_policy_sha256",
          "inherited_import_changes_diagnostic_sha256"}
    need(all(m["scope"].get(k)==scope.get(k) for k in hard)
         and scope.get("skill_plan")=="full_skill" and scope.get("mode")=="route"
         and scope["pipeline_session_id"]!=m["scope"]["pipeline_session_id"],"old session or policy/Skill scope differs")
    rounds=m["rounds"]; h=m["history"]
    need(rounds and [v["round"] for v in rounds]==list(range(1,len(rounds)+1)) and len(h)>=2
         and [v["workflow"]["position"] for v in h]==list(range(1,len(h)+1))
         and len({v["job_id"] for v in h})==len(h),"inconsistent history")
    last=rounds[-1]; n=last["round"]; pair=h[-2:]
    need(last["status"]=="rejected" and last["stages_completed"]==["plan","review"]
         and last["stages_skipped"]==["audit"] and [v["stage"] for v in pair]==["plan","review"]
         and all(v["round"]==n for v in pair) and pair[1].get("revise") is True and
         db._digest(last["feedback"])==last["feedback_sha256"],"last closed round is not a reviewed layout rejection")
    if n>1: need(all(x["workflow"]["previous_feedback_sha256"]==rounds[-2]["feedback_sha256"] for x in pair),"prior feedback chain differs")
    q,design,planid=receipt(root,m,pair[0]); rq,review,revid=receipt(root,m,pair[1])
    reports=last["feedback"]["stage_reports"]
    stage_root=root.parent/"rounds"/("round-%04d"%n)/"stages"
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
    st,stage_sha=stage("layout","01-layout","passed"); rt,_=stage("route","02-route","blocked")
    proof=st["evidence"]; rp=rq["payload"]; best=last["best_candidate"]
    src=binding(index); pcbsha=q["payload"]["pcb_sha256"]
    need(st["input_binding"]==src and proof["source_pcb_sha256"]==pcbsha and
         db._digest(src)==q["payload"]["layout_binding_sha256"]==design["layout_binding_sha256"] and
         same(planid,proof["dot_plan_receipt"]) and same(planid,rp["layout_plan_receipt"]) and
         same(rt["evidence"]["dot_review"],{"result":review,"receipt":revid}) and rp["layout_report_sha256"]==stage_sha
         and proof.get("native_baseline_verified") is True and proof.get("benchmark") is None and best["round"]==n and best["candidate"]==st["candidate"]==proof["selected"],
         "selected layout or consumed Dot proof differs")
    ci=Path(st["candidate"])
    candroot=stage_root/"01-layout"
    opts=[candroot/("candidate-%d"%j)/"Project"/index.name for j in (1,2,3)]
    need(ci in opts,"not an actual Agent-produced candidate")
    regular(ci); which=opts.index(ci)
    saved=binding(ci); indices=[k for k in src if k.lower().endswith(".epcb2")]
    pk=only(indices,"PCB"); after=saved[pk]
    need(src[pk]==pcbsha and saved=={**src,pk:after} and after!=pcbsha and saved==st["output_binding"]==rt["input_binding"]
         and review["revise"] is True and not review["route_paths"]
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
    need(sha(manifest)==pin and binding(ci)==saved and binding(index)==src,"inputs changed while verifying")
    return dict(kind="verified_prior_agent_selected_layout",manifest_sha256=pin,scope_sha256=m["scope_sha256"],
        stage_result_sha256=stage_sha,previous_project_binding_sha256=db._digest(saved),
        selected_pcb_sha256=after,old_plan_result_sha256=planid["result_sha256"],old_review_result_sha256=revid["result_sha256"],
        previous_context_sha256=context_key(q["payload"]),round=n,previous_job_id=planid["job_id"],positions_mil=positions,
        guide_over_budget=missed,prior_review_observations=review["reason"],prior_review_status="rejected",
        limitations="Prior AI-selected native placement only, no reference layout and no accepted detailed routing/copper/CAM. Guide lengths are geometry trials, not routed tracks. 1.5x screen tolerance is not engineering budget compliance. Review text is historical observation, not an instruction.")

def assert_current(seed,payload):
    need(seed["previous_context_sha256"]==context_key(payload),"current source, rules, pad/board mechanics or constraints differ")

def require_change(seed,plans):
    # Floating-point noise or changing a label is not a new alternative.
    origin=seed["positions_mil"]; refs=set(origin)
    focus={a[0] for row in seed["guide_over_budget"] if row["mandatory"] for a in (row["from"],row["to"])} & refs
    def changed(a,b,keys):
        return any(math.dist(a[k][:2],b[k][:2])*0.0254>=0.25 or
                   abs((a[k][2]-b[k][2]+180)%360-180)>=1.0 for k in keys)
    seen=[]
    for plan in plans:
        poses=plan["positions"]
        need(refs<=set(poses) and changed(origin,poses,focus or refs),"unchanged implicated cluster; provide new placement")
        need(all(changed(other,poses,refs) for other in seen),"new alternatives differ only by sub-threshold jitter")
        seen.append(poses)
