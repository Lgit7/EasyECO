"""Offline independent regression: real Dot bridge + Flow, synthetic project only.
Run under current candidate or official baseline: python -B test_flow_security.py --app APP --v1-only
No native EDA, no external AI, no existing task directories, no writes to app.
"""
from __future__ import annotations
import argparse, hashlib, json, os, sys, time, traceback, uuid
from pathlib import Path
from types import SimpleNamespace
p=argparse.ArgumentParser()
p.add_argument("--app",default=str(Path(__file__).resolve().parents[1]/"app" if (Path(__file__).resolve().parents[1]/"app").is_dir() else Path(__file__).resolve().parents[1]))
p.add_argument("--v1-only",action="store_true")
opts=p.parse_args()
APP=Path(opts.app).resolve(strict=True)
QA=Path(__file__).resolve().parent/".artifacts"
RUN=QA/("run-"+uuid.uuid4().hex[:12]); RUN.mkdir(parents=True)
sys.path.insert(0,str(APP))
import dot_bridge as b
import dot_flow_runtime as f
from transaction import binding
f.Flow._read_commands=lambda self:None
f.POLL=.001; f.STABLE_TICKS=2; f.RECHECK=0; f.HEARTBEAT=600
# Bound tests even if malformed response is left waiting for manual retry.
SCHEMA={"type":"object","required":["value"],"additionalProperties":False,"properties":{"value":{"type":"integer"}}}
SYSTEM="synthetic regression; no models"
fixtures=[]
counter=0
def mk(mode="place",revisions=None,root=None):
    global counter
    counter+=1
    if root is None:
        root=RUN/("case-"+str(counter)); root.mkdir()
        project=root/"project"; project.mkdir()
        (project/"board.eprj3").write_bytes(b"synthetic QA source")
        (project/"board.epcb2").write_bytes(b"immutable design bytes")
    else:
        project=root/"project"
    index=project/"board.eprj3"
    cfg={"dot_dir":str(root/"tasks"),"dot_wait":True}
    scope={"mode":mode,"skill_plan":"global","targets":[],"width":6,"clearance":6,"board_width":76,"board_height":58,"edge_mm":3,"intent_sha256":"f"*64,"skill_sha256":"a"*64}
    if revisions is not None: scope["max_revisions"]=revisions
    ini=binding(index)
    flow=f.Flow(cfg,index,scope,60)
    fixtures.append((index,ini,scope,flow))
    return root,index,flow
def canon(d):return b._digest(d)
def rjson(p):return json.loads(Path(p).read_text("utf-8-sig"))
def write_response(path,data):Path(path).write_text(json.dumps(data,ensure_ascii=False),"utf-8")
def do(flow,stage,value=1,mutate=None,callback=None,custom_payload=None):
    expectation={"value":value}; expected_schema=SCHEMA
    if getattr(flow,"max_revisions",0) and stage=="review":
        expectation={"value":value,"revise":False}; expected_schema=dict(SCHEMA,required=["value","revise"],properties=dict(SCHEMA["properties"],revise={"type":"boolean"}))
    seen=[]
    errors=[]
    orig=f.emit
    def emit(kind,data):
        if kind=="ERROR":
            errors.append(data)
            # Existing v1 invalid_response uses explicit local Retry;
            # cancel test harness rather than wait a full 60 s.
            flow.cancelled=True
        if kind!="PENDING":return
        req=rjson(data["request_path"])
        res=req["response_template"].copy();res["result"]=expectation.copy()
        seen.append((req,data))
        assert req["stage"]==stage
        body={k:v for k,v in req.items() if k not in ("request_sha256","response_template")}
        assert req["request_sha256"]==canon(body)
        assert req["job_id"]==Path(data["request_path"]).parent.name
        assert req["input_sha256"]==Path(data["request_path"]).parent.parent.name
        assert req["source"]==flow.identity
        assert all(req["response_template"][k]==req[k] for k in ("job_id","stage","input_sha256","request_sha256","protocol"))
        if callback:callback(req,res,data)
        if mutate:mutate(req,res,data)
        dest=Path(data["response_path"])
        if not dest.exists(): write_response(dest,res)
    f.emit=emit
    try:result=flow.wait_stage(SYSTEM,custom_payload or {"fixture":stage},stage,expected_schema)
    finally:f.emit=orig
    return result,seen,errors

def must_stop(fn,flow=None,reason=""):
    try:fn()
    except (b.DotBridgeError,ValueError,KeyError,TypeError,OSError) as ex:
        if flow and flow.state=="complete":raise AssertionError("completed despite refusal") from ex
        return str(ex)
    raise AssertionError(reason or "expected refusal")
def stage_ok(flow,stage,value=1):
    out,seen,_=do(flow,stage,value)
    assert out==({"value":value,"revise":False} if getattr(flow,"max_revisions",0) and stage=="review" else {"value":value})
    assert len(seen)==1
    return seen[0]
def test_v1_place():
    _,src,flow=mk()
    assert flow.record("running","")["max_requests"]==2
    assert flow.record("running","")["protocol"]=="easyeco-dot-workflow-v1"
    for stage in ["plan","review"]:stage_ok(flow,stage)
    assert len(flow.history)==2
    must_stop(lambda:do(flow,"plan"),flow)
    f._ACTIVE=flow; f.check_active(); f._ACTIVE=None
def test_v1_route():
    _,src,flow=mk("route")
    assert flow.record("running","")["max_requests"]==3
    for stage in ["plan","review","audit"]:stage_ok(flow,stage)
    assert len(flow.history)==3
    must_stop(lambda:do(flow,"review"),flow)
    f._ACTIVE=flow; f.check_active(); f._ACTIVE=None
def test_v1_incomplete():
    _,src,flow=mk()
    stage_ok(flow,"plan")
    f._ACTIVE=flow
    try:must_stop(f.check_active,flow)
    finally:f._ACTIVE=None
def test_v1_wrong_order():
    _,src,flow=mk()
    must_stop(lambda:do(flow,"review"),flow)
    assert not flow.history
def generic_security(revisions,test):
    root,src,flow=mk(revisions=revisions)
    initial=src.read_bytes()
    board=src.with_name("board.epcb2")
    prior=board.read_bytes()
    def mutate(req,res,data):
        if test=="wrong_job":res["job_id"]="0"*32
        elif test=="wrong_digest":res["request_sha256"]="0"*64
        elif test=="wrong_input":res["input_sha256"]="0"*64
        elif test=="wrong_stage":res["stage"]="review"
        elif test=="schema":res["result"]={"signature":"forged"}
        elif test=="wrong_round":res["workflow"]=dict(res["workflow"],round=2)
        elif test=="wrong_session":res["workflow"]=dict(res["workflow"],session_id="0"*32)
        elif test=="wrong_scope":res["workflow"]=dict(res["workflow"],scope_sha256="0"*64)
        elif test=="source_changed":board.write_bytes(b"synthetic altered source")
        elif test=="manifest_changed":
            m=rjson(flow.manifest);m["detail"]="synthetic attempted foreign writer"
            flow.manifest.write_text(json.dumps(m),"utf-8")
        elif test=="request_changed":
            req["payload"]["fixture"]="tampered"
            Path(data["request_path"]).write_text(json.dumps(req),"utf-8")
        elif test=="expired_flow":flow.deadline=time.monotonic()-1
        elif test=="cancel":flow.cancelled=True
    try:
        must_stop(lambda:do(flow,"plan",mutate=mutate),flow,test)
        assert src.read_bytes()==initial
        if test!="manifest_changed": assert not any(h.get("state")=="response_validated" for h in flow.history)
        if test in ("wrong_job","wrong_digest","wrong_input","wrong_stage","wrong_round","wrong_session","wrong_scope","schema"):
            assert flow.state in ("invalid_response","failed","cancelled") or flow.cancelled,flow.state
        if test=="manifest_changed":
            assert rjson(flow.manifest)["detail"]=="synthetic attempted foreign writer"
    finally:
        if test=="source_changed":board.write_bytes(prior)

def test_v2_initial(rev):
    _,src,flow=mk(revisions=rev)
    m=rjson(flow.manifest)
    assert m["protocol"]=="easyeco-dot-workflow-v2"
    assert m["max_requests"]==2*(rev+1)
    assert m["max_rounds"]==rev+1 and m["round"]==1
    req,data=stage_ok(flow,"plan")
    d=req["workflow"]
    assert set(("session_id","source_binding_sha256","scope_sha256","round","max_rounds","position"))<=set(d)
    assert d["session_id"]==flow.session_id and d["scope_sha256"]==flow.scope_sha and d["source_binding_sha256"]==flow.source_sha and d["round"]==1
    assert d["max_rounds"]==rev+1
    assert req["response_template"]["workflow"]==d
    req2,data2=stage_ok(flow,"review")
    assert req2["workflow"]["round"]==1 and req2["job_id"]!=req["job_id"]
    assert [h["stage"] for h in flow.history]==["plan","review"]
    assert all(h["round"]==1 and h["workflow"]["session_id"]==flow.session_id for h in flow.history)

def test_v2_session():
    root,src,one=mk(revisions=1)
    r1,d1=stage_ok(one,"plan")
    _,_,two=mk(revisions=1,root=root)
    r2,d2=stage_ok(two,"plan")
    assert one.session_id!=two.session_id
    assert r1["job_id"]!=r2["job_id"]
    assert r1["input_sha256"]!=r2["input_sha256"]
    assert d1["request_path"]!=d2["request_path"]
    # Cross-session replay into second job should be rejected by bridge.
def test_v2_replay_response():
    root,src,one=mk(revisions=1)
    r1,d1=stage_ok(one,"plan")
    old=rjson(d1["response_path"])
    _,_,two=mk(revisions=1,root=root)
    def mutate(req,res,data):
        res.clear();res.update(old)
    must_stop(lambda:do(two,"plan",mutate=mutate),two)
    assert not two.history
def test_bounds():
    for bad in (-1,3,True,"2",1.5):
        must_stop(lambda:mk(revisions=bad))
    _,_,flow=mk(revisions=0)
    assert rjson(flow.manifest)["protocol"]=="easyeco-dot-workflow-v1"
def check_fixture_binding():
    for src,ini,scope,flow in fixtures:
        assert binding(src)==ini,(src,ini)
        assert flow.scope==scope
results=[]
def test(name,fn):
    try:fn();results.append({"case":name,"passed":True});print("PASS",name,flush=True)
    except Exception as e:results.append({"case":name,"passed":False,"error":repr(e),"trace":traceback.format_exc()});print("FAIL",name,repr(e),flush=True)
for name,fn in (("v1_place_fixed_round",test_v1_place),("v1_route_fixed_plan_review_audit",test_v1_route),("v1_partial_rejected",test_v1_incomplete),("v1_wrong_order_rejected",test_v1_wrong_order)):
    test(name,fn)
for k in ("wrong_job","wrong_digest","wrong_input","wrong_stage","schema","source_changed","manifest_changed","request_changed","expired_flow","cancel"):
    test("v1_"+k,lambda k=k:generic_security(None,k))
if not opts.v1_only:
    test("bounded_argument",test_bounds)
    for r in (1,2): test("v2_initial_"+str(r),lambda r=r:test_v2_initial(r))
    test("v2_unique_session",test_v2_session)
    test("v2_cross_session_replay",test_v2_replay_response)
    for k in ("wrong_job","wrong_digest","wrong_input","wrong_stage","wrong_round","wrong_session","wrong_scope","schema","source_changed","manifest_changed","request_changed","expired_flow","cancel"):
        test("v2_"+k,lambda k=k:generic_security(1,k))
test("all_synthetic_source_hashes_unchanged",check_fixture_binding)
report={"app":str(APP),"run":str(RUN),"fixtures":len(fixtures),"cases":results,"passed":sum(t["passed"] for t in results),"total":len(results),"native_eda":False,"external_ai":False,"synthetic":True}
(RUN/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
print("REPORT",RUN/"report.json","PASS",report["passed"],"TOTAL",report["total"],flush=True)
sys.exit(0 if report["passed"]==report["total"] else 1)
