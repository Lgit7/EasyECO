"""Independent V3 real handoff protocol regression, synthetic projects only.
Actual Flow/bridge, no EDA, no external AI, no actual user workflow access.
"""
from pathlib import Path
import argparse,json,sys,time,traceback,uuid
p=argparse.ArgumentParser();p.add_argument("--app",required=True);o=p.parse_args()
APP=Path(o.app).resolve(strict=True);ROOT=Path(__file__).resolve().parent/".artifacts"/("v3-flow-"+uuid.uuid4().hex[:12]);ROOT.mkdir(parents=True)
sys.path.insert(0,str(APP))
import dot_flow_runtime as f,dot_bridge as b
from transaction import binding
f.Flow._read_commands=lambda self:None
f.POLL=.001;f.STABLE_TICKS=2;f.RECHECK=0;f.HEARTBEAT=600
S={"type":"object","additionalProperties":True}
fixtures=[]
def mk(mode="place",minutes=30,rev=0,scope_extra=None,seconds=None):
 root=ROOT/uuid.uuid4().hex[:8];root.mkdir()
 d=root/"project";d.mkdir();idx=d/"board.eprj3";idx.write_bytes(b"QA original index");(d/"board.epcb2").write_bytes(b"QA original geometry")
 scope=dict(mode=mode,skill_plan="global",targets=[],width=6,clearance=6,board_width=76,board_height=58,edge_mm=3,intent_sha256="a"*64,skill_sha256="b"*64)
 if minutes:scope["until_minutes"]=minutes
 if rev:scope["max_revisions"]=rev
 if scope_extra:scope.update(scope_extra)
 flow=f.Flow({"dot_dir":str(root/"tasks"),"dot_wait":True},idx,scope,seconds if seconds is not None else (minutes*60 if minutes else 60))
 fixtures.append((idx,binding(idx),flow,scope))
 return flow
def params(stage,ok):
 if stage=="plan":return {"reason":"fixture planning","priority":["LEG"],"widths":{},"ground":["GND"],"plans":[]}
 if stage=="review":return {"index":0,"revise":not ok,"note":"LEG excessive" if not ok else "synthetic accepted"}
 return {"accept":ok,"note":"synthetic actual route metrics"}
def step(flow,stage,ok=True,mutate=None):
 captures=[];old=f.emit
 def emit(kind,d):
  if kind=="ERROR":flow.cancelled=True
  if kind!="PENDING":return
  q=Path(d["request_path"]);r=b._read(q,b.MAX_REQUEST)
  assert r["request_sha256"]==b._digest({k:v for k,v in r.items() if k not in ("request_sha256","response_template")})
  assert r["workflow"]==r["response_template"]["workflow"] and r["source"]==flow.identity
  w=r["workflow"];m=b._read(flow.manifest,256_000)
  assert w["session_id"]==flow.session_id and w["round"]==flow.round and w["stage"]==stage
  assert w["max_rounds"] is None and w["until_minutes"]==flow.scope["until_minutes"]
  assert w["deadline_utc"]==m["expires_utc"] and w["position"]==len(flow.history)+1
  assert m["protocol"]=="easyeco-dot-workflow-v3" and m["max_requests"] is None and m["max_rounds"] is None
  assert m["current"]["workflow"]==w and m["source_binding_sha256"]==w["source_binding_sha256"] and m["scope_sha256"]==w["scope_sha256"]
  assert d["round"]==flow.round and d["max_rounds"] is None and d["count"] is None
  res=r["response_template"].copy();res["result"]=params(stage,ok)
  dest=Path(d["response_path"]);assert not dest.exists(),"reused existing job response"
  captures.append((r,d))
  if mutate:mutate(r,res,d,flow)
  if not dest.exists():b._write_new(dest,res,b.MAX_RESPONSE)
 f.emit=emit
 try:result=flow.wait_stage("fixture skill",{"task":flow.scope["mode"]},stage,S)
 finally:f.emit=old
 assert result==params(stage,ok) and len(captures)==1
 return captures[0]
def record(flow,ok,cont,progress=True,streak=0):
 return flow.record_round(accepted=ok,feedback={"reason":"fixture actual review","material_progress":progress,"no_progress_streak":streak},best_candidate=None,continue_rework=cont)
def stages(flow,review_ok,audit_ok=True):
 return [step(flow,s,review_ok if s=="review" else audit_ok if s=="audit" else True) for s in flow.stages]
def refusal(fn):
 try:fn()
 except (b.DotBridgeError,ValueError,KeyError,TypeError,OSError):return
 raise AssertionError("unexpected acceptance")
def active(flow,ok):
 f._ACTIVE=flow
 try:
  if ok:f.check_active()
  else:refusal(f.check_active)
 finally:f._ACTIVE=None
def test_more_than_3():
 flow=mk("route",minutes=30)
 oldjobs=set();oldinput=set()
 for n in range(1,6):
  captured=stages(flow,n==5,n==5)
  for req,d in captured:
   assert req["job_id"] not in oldjobs and req["input_sha256"] not in oldinput
   oldjobs.add(req["job_id"]);oldinput.add(req["input_sha256"])
   if n>1:assert req["workflow"]["previous_feedback_sha256"]==flow.rounds[-1]["feedback_sha256"]
  record(flow,n==5,n<5)
  active(flow,n==5)
 assert len(flow.history)==15 and len(flow.rounds)==5
 refusal(lambda:step(flow,"plan"))
def test_3_stalls():
 flow=mk()
 stages(flow,False);record(flow,False,True)
 for n in range(1,4):
  stages(flow,False)
  if n==3:refusal(lambda:record(flow,False,True,False,n))
  record(flow,False,n<3,False,n)
 assert len(flow.rounds)==4
 active(flow,False);refusal(lambda:step(flow,"plan"))
def test_streak_reset():
 flow=mk()
 for n,(progress,streak) in enumerate([(True,0),(False,1),(False,2),(True,0),(False,1),(False,2),(False,3)],1):
  stages(flow,False)
  record(flow,False,n<7,progress,streak)
 assert len(flow.rounds)==7
def test_streak_forgery():
 flow=mk();stages(flow,False);record(flow,False,True)
 stages(flow,False);refusal(lambda:record(flow,False,True,False,0))
 refusal(lambda:record(flow,False,True,True,1))
 record(flow,False,True,False,1)
def test_timeout():
 flow=mk();stages(flow,False);record(flow,False,True)
 flow.deadline=time.monotonic()-1
 refusal(lambda:step(flow,"plan"))
def test_cancel():
 flow=mk();step(flow,"plan");flow.cancelled=True;refusal(lambda:step(flow,"review"))
def test_stale():
 flow=mk();flow.last_heartbeat=time.monotonic()-301;refusal(lambda:step(flow,"plan"))
def test_bad_budget():
 for v in (-2,1,29,31,121,True,"60"):
  refusal(lambda v=v:mk(scope_extra={"until_minutes":v},seconds=1800))
 refusal(lambda:mk(minutes=30,rev=1))
 refusal(lambda:mk(minutes=30,seconds=1799))
 # V2 scope cannot silently expand after fixed stage budget.
 flow=mk(minutes=0,rev=1)
 refusal(lambda:f.Flow(flow.config,flow.project,dict(flow.scope,until_minutes=30),1800))
def test_explicit_automatic_scope():
 refusal(lambda:mk(scope_extra={"until_minutes":-1},seconds=f.MAX_SECONDS-1))
 refusal(lambda:mk(minutes=0,rev=1,scope_extra={"until_minutes":-1},seconds=f.MAX_SECONDS))
 flow=mk(scope_extra={"until_minutes":-1},seconds=f.MAX_SECONDS)
 captured=stages(flow,False)
 assert flow.until_minutes==-1 and flow.max_rounds is None
 assert len(captured)==2 and captured[0][0]["job_id"]!=captured[1][0]["job_id"]
 assert captured[0][0]["workflow"]["until_minutes"]==-1
 record(flow,False,False,False,1)
 assert flow.rounds[-1]["status"]=="rejected"
 refusal(lambda:step(flow,"plan"))
def test_review_reject():
 flow=mk();stages(flow,False);refusal(lambda:record(flow,True,False))
def test_audit_reject():
 flow=mk("route");stages(flow,True,False);refusal(lambda:record(flow,True,False))
def test_wrong_phase():
 flow=mk();refusal(lambda:step(flow,"review"));step(flow,"plan");refusal(lambda:step(flow,"plan"))
def test_falsified_round_feedback():
 flow=mk();step(flow,"plan");record(flow,False,True)
 assert flow.rounds[0]["stages_completed"]==["plan"]
 assert flow.rounds[0]["stages_skipped"]==["review"]
 refusal(lambda:record(flow,False,True))
def tamper(kind):
 flow=mk("route");idx=Path(flow.project);board=idx.with_name("board.epcb2");orig=board.read_bytes()
 def mutate(req,res,d,flow):
  if kind=="digest":res["request_sha256"]="0"*64
  elif kind=="wrong_round":res["workflow"]=dict(res["workflow"],round=99)
  elif kind=="wrong_scope":res["workflow"]=dict(res["workflow"],scope_sha256="0"*64)
  elif kind=="expired_deadline":res["workflow"]=dict(res["workflow"],deadline_utc="2000-01-01T00:00:00+00:00")
  elif kind=="stage":res["stage"]="review"
  elif kind=="manifest":
   m=json.loads(flow.manifest.read_text("utf8"));m["scope"]["until_minutes"]=120;flow.manifest.write_text(json.dumps(m),"utf8")
  elif kind=="source":board.write_bytes(b"changed fixture")
  elif kind=="request":
   q=Path(d["request_path"]);data=json.loads(q.read_text("utf8"));data["payload"]["task"]="tamper";q.write_text(json.dumps(data),"utf8")
 try:
  refusal(lambda:step(flow,"plan",mutate=mutate))
  assert not flow.history
 finally:
  if kind=="source":board.write_bytes(orig)
def test_existing_reply_not_overwritten():
 flow=mk()
 def mutate(req,res,d,flow):
  p=Path(d["response_path"]);p.write_text('{"stale":true}',"utf8")
  flow._fixture_response=p
 refusal(lambda:step(flow,"plan",mutate=mutate))
 assert flow._fixture_response.read_text("utf8")=='{"stale":true}'
def test_source_integrity():
 for idx,before,flow,scope in fixtures:
  assert binding(idx)==before and flow.scope==scope
checks=[("more_than_three_rounds_15_receipts",test_more_than_3),("three_consecutive_stalls_stop",test_3_stalls),("progress_resets_streak",test_streak_reset),("forged_streak_rejected",test_streak_forgery),("deadline",test_timeout),("cancel",test_cancel),("stale_watch",test_stale),("invalid_budget_and_v2_expansion",test_bad_budget),("negative_review",test_review_reject),("negative_audit",test_audit_reject),("wrong_stage",test_wrong_phase),("local_failure_skips_unrun_only",test_falsified_round_feedback),("existing_response_not_overwritten",test_existing_reply_not_overwritten)]
checks += [("tamper_"+k,lambda k=k:tamper(k)) for k in ("digest","wrong_round","wrong_scope","expired_deadline","stage","manifest","source","request")]
checks += [("synthetic_source_integrity",test_source_integrity),("explicit_automatic_scope",test_explicit_automatic_scope)]
rows=[]
for name,fn in checks:
 try:fn();print("PASS",name,flush=True);rows.append({"case":name,"passed":True})
 except Exception as e:print("FAIL",name,repr(e),flush=True);rows.append({"case":name,"passed":False,"error":repr(e),"trace":traceback.format_exc()})
report=dict(app=str(APP),passed=sum(x["passed"] for x in rows),total=len(rows),cases=rows,synthetic=True,native_eda=False,external_ai=False)
(ROOT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
print("REPORT",ROOT/"report.json","PASS",report["passed"],"TOTAL",report["total"])
sys.exit(0 if report["passed"]==report["total"] else 1)
