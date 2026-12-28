"""Run actual study_feedback.run with real Flow and mocked geometry attempt.
No EDA/model: responses are explicit fixtures using real request/template protocol.
"""
from pathlib import Path
from types import SimpleNamespace as NS
import argparse,json,hashlib,uuid,sys,tempfile,traceback
p=argparse.ArgumentParser();p.add_argument("--app",required=True);opts=p.parse_args()
APP=Path(opts.app).resolve(strict=True);ROOT=Path(__file__).resolve().parent/".artifacts"/("wrapper-"+uuid.uuid4().hex[:12]);ROOT.mkdir(parents=True)
sys.path.insert(0,str(APP))
import study_feedback as sf,dot_flow_runtime as f,dot_bridge as b
from transaction import binding
f.Flow._read_commands=lambda self:None
f.POLL=.001;f.STABLE_TICKS=2;f.RECHECK=0;f.HEARTBEAT=600
S={"type":"object","additionalProperties":True}
cases=[]
def run(name,mode,scenes,revisions=0,expect_accepted=False,round_count=None,expect_best=None,expect_none=False,minutes=30):
    root=ROOT/name;root.mkdir()
    d=root/"source";d.mkdir();idx=d/"board.eprj3";idx.write_bytes(b"fixture original")
    board=d/"board.epcb2";board.write_bytes(b"fixture source board")
    scratch=root/"working.epcb2";scratch.write_bytes(board.read_bytes())
    before=binding(idx);src=scratch.read_bytes()
    scope=dict(mode=mode,until_minutes=minutes,skill_plan="global",targets=[],width=6,clearance=6,board_width=None,board_height=None,edge_mm=3)
    cfg={"dot_dir":str(root/"tasks"),"dot_wait":True,"dot_wait_seconds":minutes*60,"dot_flow_scope":scope}
    f._ACTIVE=None
    args=NS(mode=mode,dot_wait=True,dot_max_revisions=0,dot_until_minutes=minutes,geometry_preview=True,use_ai=True,skill_plan="global",targets=[],board_width=None,board_height=None,edge_mm=3)
    n=0; requests=[]; feedback=[]
    def emit(kind,data):
        if kind=="ERROR" and f._ACTIVE:f._ACTIVE.cancelled=True
        if kind!="PENDING":return
        req=b._read(Path(data["request_path"]),b.MAX_REQUEST)
        stage=req["stage"];scene=scenes[n-1]
        if stage=="plan":result=dict(reason="test plan",plans=[],widths={},priority=["LEG"],ground=["GND"])
        elif stage=="review":result=dict(index=0,revise=scene.get("revise",False),note="LEG long")
        else:result=dict(accept=scene.get("audit",True),note="route audit")
        response=req["response_template"].copy();response["result"]=result
        b._write_new(Path(data["response_path"]),response,b.MAX_RESPONSE)
        requests.append((stage,req["workflow"]["round"],req["workflow"].get("previous_feedback_sha256"),req["payload"]))
    def attempt(trial,option):
        nonlocal n
        n+=1;scene=scenes[n-1]
        if scene.get("cancel"):f._ACTIVE.cancelled=True
        if scene.get("timeout"):f._ACTIVE.deadline=__import__("time").monotonic()-1
        assert trial.read_bytes()==src,"not fresh scratch geometry"
        if n>1:
            assert option.rework_board_mm==[76,58] if not scenes[0].get("fail") else option.rework_board_mm is None
            assert isinstance(option.rework_notes,str) and "feedback" in option.rework_notes
            feedback.append(json.loads(option.rework_notes))
        plan=f.structured(cfg,"skill",{"correction":getattr(option,"rework_notes","")},stage="plan",project=idx,schema=S)
        if scene.get("fail"):
            option.ai_candidate_failures=[{"index":0,"name":"bad fixture","reason":"local packing fail"}]
            raise ValueError(scene["fail"])
        review=f.structured(cfg,"skill",{"decision":plan},stage="review",project=idx,schema=S)
        audit=f.structured(cfg,"skill",{"decision":plan},stage="audit",project=idx,schema=S) if mode=="route" else {}
        geom=scene.get("geom",str(n)*64)
        option.ai_policy=dict(plan=plan,review=review,audit=audit,geometry=geom)
        score=scene.get("score",80)
        option.reference={};option.study_nets=["LEG"]
        trial.write_text("trial "+str(n),"utf-8")
        result=dict(board_mm=[76,58],limitations=scene.get("warning",""),metrics=[dict(index=0,narrow=["U1"]*scene.get("narrow",0),hpwl_mm=score,critical={"LEG":score})],pin_pairs=[dict(ref="R1",anchor="U1",mm=score)],ai_policy=option.ai_policy)
        if mode=="route":result.update(segments=scene.get("segments",1),failed=scene.get("failed",[]),clearance_hits=scene.get("clearance",0),audit_failures=scene.get("audit_failures",[]),right_angles=0,via_count=1,length_mm=score)
        return result
    old=f.emit;f.emit=emit
    try:
        try:out=sf.run(scratch,args,attempt)
        except ValueError as e:
            if not expect_none:raise
            assert scratch.read_bytes()==src and n==round_count
            assert all(row["feedback"].get("candidate_failures") for row in f._ACTIVE.rounds)
            return dict(rounds=n,source_hash_unchanged=binding(idx)==before,without_candidate=True)
        assert not expect_none,"unexpected candidate"
        assert (out["rework_status"]=="accepted")==expect_accepted,out
        assert n==round_count,(n,round_count)
        assert out["selected_round"]==expect_best,(out["selected_round"],expect_best)
        assert out["published"] is False and out["release_ready"] is False
        if expect_accepted: f.check_active()
        else:
            assert "ai_policy" not in out and "read-only" in out["limitations"]
            try:f.check_active()
            except b.DotBridgeError:pass
            else:raise AssertionError("failed best could complete")
        assert scratch.read_text("utf8")=="trial "+str(expect_best)
        return dict(rounds=n,requests=len(requests),source_hash_unchanged=binding(idx)==before,selected=expect_best,accepted=expect_accepted,feedback_count=len(feedback))
    finally:
        f.emit=old
        assert binding(idx)==before
        if f._ACTIVE is not None and f._ACTIVE.state not in ("cancelled","timeout"):
            f._ACTIVE.finish("failed" if not expect_accepted else "complete","synthetic test terminal")
        f._ACTIVE=None
def test(name,mode,scenes,**kw):
    try:r=run(name,mode,scenes,**kw);cases.append(dict(case=name,passed=True,result=r));print("PASS",name,r,flush=True)
    except Exception as e:cases.append(dict(case=name,passed=False,error=repr(e),trace=traceback.format_exc()));print("FAIL",name,repr(e),flush=True)
test("place_five_rounds_then_pass","place",[dict(score=100,revise=True),dict(score=90,revise=True),dict(score=80,revise=True),dict(score=70,revise=True),dict(score=60)],expect_accepted=True,round_count=5,expect_best=5)
test("place_three_stalls_stop","place",[dict(score=90,revise=True),dict(score=90,revise=True),dict(score=90,revise=True),dict(score=90,revise=True)],round_count=4,expect_best=1)
test("place_small_improvement_no_promotion","place",[dict(score=100,revise=True),dict(score=99.99),dict(score=99.98),dict(score=99.97)],round_count=4,expect_best=1)
test("place_repeated_geometry_no_promotion","place",[dict(score=100,revise=True,geom="a"*64),dict(score=90,geom="a"*64),dict(score=80,geom="a"*64),dict(score=70,geom="a"*64)],round_count=4,expect_best=1)
test("place_stalls_then_material","place",[dict(score=100,revise=True),dict(score=100,revise=True),dict(score=100,revise=True),dict(score=80,revise=True),dict(score=79)],expect_accepted=True,round_count=5,expect_best=5)
test("route_three_stalls_even_positive_audit","route",[dict(score=100,clearance=1),dict(score=100,clearance=1),dict(score=100,clearance=1),dict(score=100,clearance=1)],round_count=4,expect_best=1)
test("route_five_rounds_then_pass","route",[dict(score=100,audit=False),dict(score=90,audit=False),dict(score=80,audit=False),dict(score=70,audit=False),dict(score=60)],expect_accepted=True,round_count=5,expect_best=5)
test("repeat_three_local_errors","place",[dict(fail="can't pack"),dict(fail="can't pack"),dict(fail="can't pack")],round_count=3,expect_none=True)
test("cancel_preserve_last_recorded_best","place",[dict(score=90,revise=True),dict(cancel=True)],round_count=2,expect_best=1)
test("timeout_preserve_last_recorded_best","place",[dict(score=90,revise=True),dict(timeout=True)],round_count=2,expect_best=1)
report=dict(app=str(APP),passed=sum(c["passed"] for c in cases),total=len(cases),cases=cases,mocked_geometry=True,native_eda=False,external_ai=False)
(ROOT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
print("REPORT",ROOT/"report.json","PASS",report["passed"],"TOTAL",report["total"])
sys.exit(0 if report["passed"]==report["total"] else 1)
