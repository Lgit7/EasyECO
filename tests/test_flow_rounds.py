"""Independent real Flow round-state regression, no native or external AI."""
import argparse, hashlib, json, time, traceback, sys, uuid
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument("--app",default=str(Path(__file__).resolve().parents[1]/"app" if (Path(__file__).resolve().parents[1]/"app").is_dir() else Path(__file__).resolve().parents[1]));opts=p.parse_args()
APP=Path(opts.app).resolve(strict=True);ROOT=Path(__file__).resolve().parent/".artifacts"/("rounds-"+uuid.uuid4().hex[:12]);ROOT.mkdir(parents=True)
sys.path.insert(0,str(APP))
import dot_bridge as b, dot_flow_runtime as f
from transaction import binding
f.Flow._read_commands=lambda self:None
f.POLL=.001;f.STABLE_TICKS=2;f.RECHECK=0;f.HEARTBEAT=600
schema={
    "plan":{"type":"object","required":["reason","priority","widths","ground","plans"],"additionalProperties":False,"properties":{"reason":{"type":"string"},"priority":{"type":"array"},"widths":{"type":"object"},"ground":{"type":"array"},"plans":{"type":"array"}}},
    "review":{"type":"object","required":["index","revise","note"],"additionalProperties":False,"properties":{"index":{"type":"integer"},"revise":{"type":"boolean"},"note":{"type":"string"}}},
    "audit":{"type":"object","required":["accept","note"],"additionalProperties":False,"properties":{"accept":{"type":"boolean"},"note":{"type":"string"}}}}
fixtures=[]
def mk(rev,mode):
    root=ROOT/str(len(fixtures)+1);root.mkdir()
    d=root/"project";d.mkdir();idx=d/"board.eprj3";idx.write_bytes(b"QA index");(d/"board.epcb2").write_bytes(b"QA board data")
    scope=dict(mode=mode,max_revisions=rev,skill_plan="global",targets=[],width=6,clearance=6,board_width=76,board_height=58,edge_mm=3,intent_sha256="a"*64,skill_sha256="b"*64)
    flow=f.Flow({"dot_dir":str(root/"tasks"),"dot_wait":True},idx,scope,60)
    fixtures.append((idx,binding(idx),flow,scope))
    return flow
def obj(stage,ok=True):
    if stage=="plan":return dict(reason="synthetic plan",priority=["LEG"],widths={},ground=["GND"],plans=[])
    if stage=="review":return dict(index=0,revise=not ok,note="LEG too long" if not ok else "candidate review okay")
    if stage=="audit":return dict(accept=ok,note="missing LEG or shorts" if not ok else "synthetic local audit satisfied")
def step(flow,stage,ok=True,payload=None):
    captured=[];original=f.emit
    def emit(k,d):
        if k=="ERROR":flow.cancelled=True
        if k!="PENDING":return
        req=b._read(Path(d["request_path"]),b.MAX_REQUEST)
        assert req["source"]==flow.identity
        assert req["request_sha256"]==b._digest({x:v for x,v in req.items() if x not in ("response_template","request_sha256")})
        assert req["response_template"]["workflow"]==req["workflow"]
        assert req["workflow"]["round"]==flow.round
        assert d["round"]==flow.round and d["max_rounds"]==flow.max_rounds
        r=req["response_template"].copy();r["result"]=obj(stage,ok)
        captured.append((req,d));p=Path(d["response_path"])
        assert not p.exists(),"new job reused existing response"
        b._write_new(p,r,b.MAX_RESPONSE)
    f.emit=emit
    try:out=flow.wait_stage("synthetic skill",payload or {"mode":flow.scope["mode"]},stage,schema[stage])
    finally:f.emit=original
    assert out==obj(stage,ok)
    assert len(captured)==1
    return captured[0]
def round_steps(flow,review_ok=True,audit_ok=True):
    reqs=[]
    for stage in flow.stages:
        reqs.append(step(flow,stage,review_ok if stage=="review" else audit_ok if stage=="audit" else True))
    return reqs
def record(flow,accepted,cont,tag="one",best=None):
    feedback={"reason":"review LEG too long" if not accepted else "local candidate okay","metrics":{"hpwl_mm":120 if tag=="one" else 90},"tag":tag}
    return flow.record_round(accepted=accepted,feedback=feedback,best_candidate=best,continue_rework=cont)
def refuse(fn):
    try:fn()
    except (b.DotBridgeError,ValueError,TypeError,KeyError,OSError,AssertionError):return
    raise AssertionError("unexpected acceptance")
def complete(flow,ok):
    f._ACTIVE=flow
    try:
        if ok:f.check_active()
        else:refuse(f.check_active)
    finally:f._ACTIVE=None

def test_place_retry():
    flow=mk(1,"place");a=round_steps(flow,False)
    record(flow,False,True)
    assert flow.round==2
    complete(flow,False)
    c=round_steps(flow,True)
    assert set(x[0]["job_id"] for x in a).isdisjoint(x[0]["job_id"] for x in c)
    assert a[0][0]["input_sha256"]!=c[0][0]["input_sha256"]
    rr=flow.record("running","")
    assert rr["history"][0]["round"]==1 and rr["history"][-1]["round"]==2
    assert rr["rounds"][0]["feedback_sha256"]==b._digest(rr["rounds"][0]["feedback"])
    record(flow,True,False,"two")
    complete(flow,True)
    refuse(lambda:step(flow,"plan"))
def test_route_two_retries():
    flow=mk(2,"route")
    for n in range(1,4):
        round_steps(flow,True,n==3)
        record(flow,n==3,n<3,str(n))
        complete(flow,n==3)
    assert len(flow.history)==9 and len({h["job_id"] for h in flow.history})==9
    assert [h["round"] for h in flow.history]==[1]*3+[2]*3+[3]*3
    refuse(lambda:step(flow,"plan"))
def test_exhausted():
    flow=mk(1,"place")
    round_steps(flow,False);record(flow,False,True)
    round_steps(flow,False)
    refuse(lambda:record(flow,False,True,"two"))
    record(flow,False,False,"two")
    complete(flow,False)
    refuse(lambda:step(flow,"plan"))
def test_review_rejected_cannot_complete():
    flow=mk(1,"place");round_steps(flow,False)
    refuse(lambda:record(flow,True,False))
    complete(flow,False)
def test_audit_rejected_cannot_complete():
    flow=mk(1,"route");round_steps(flow,True,False)
    refuse(lambda:record(flow,True,False))
    complete(flow,False)
def test_skipped():
    flow=mk(1,"route");step(flow,"plan")
    refuse(lambda:record(flow,True,False))
    record(flow,False,True)
    assert flow.round==2
    m=flow.record("running","")
    assert m["rounds"][0]["stages_completed"]==["plan"]
    assert m["rounds"][0]["stages_skipped"]==["review","audit"]
    round_steps(flow,True,True);record(flow,True,False,"two")
    complete(flow,True)
def test_no_first_plan():
    flow=mk(1,"place");refuse(lambda:record(flow,False,True));assert flow.round==1
def test_no_duplicate_record():
    flow=mk(2,"place");round_steps(flow,False);record(flow,False,True)
    refuse(lambda:record(flow,False,True,"two"))
    assert flow.round==2
def test_wrong_after_advance():
    flow=mk(1,"place");round_steps(flow,False);record(flow,False,True)
    refuse(lambda:step(flow,"review"))
def test_fresh_feedback_binds_second():
    flow=mk(1,"place");round_steps(flow,False);record(flow,False,True)
    req,d=step(flow,"plan")
    m=flow.record("running","")
    assert req["workflow"].get("feedback_sha256")==m["rounds"][0]["feedback_sha256"] or req["workflow"].get("previous_feedback_sha256")==m["rounds"][0]["feedback_sha256"],(req["workflow"],m["rounds"])
def verify_sources():
    for idx,base,flow,scope in fixtures: assert binding(idx)==base and flow.scope==scope
cases=[]
for name,fn in (("place_retry_then_success",test_place_retry),("route_two_retries_then_success",test_route_two_retries),("exhausted_cap",test_exhausted),("review_reject_cannot_complete",test_review_rejected_cannot_complete),("audit_reject_cannot_complete",test_audit_rejected_cannot_complete),("local_failure_skips_only_unrun",test_skipped),("no_round_without_plan",test_no_first_plan),("no_duplicate_round_record",test_no_duplicate_record),("wrong_stage_after_advance",test_wrong_after_advance),("fresh_feedback_bound",test_fresh_feedback_binds_second),("sources_unchanged",verify_sources)):
    try:fn();print("PASS",name,flush=True);cases.append(dict(case=name,passed=True))
    except Exception as e:print("FAIL",name,repr(e),flush=True);cases.append(dict(case=name,passed=False,error=repr(e),trace=traceback.format_exc()))
report=dict(app=str(APP),cases=cases,passed=sum(x["passed"] for x in cases),total=len(cases),native_eda=False,external_ai=False,synthetic=True)
(ROOT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
print("REPORT",ROOT/"report.json","PASS",report["passed"],"TOTAL",report["total"])
sys.exit(0 if report["passed"]==report["total"] else 1)
