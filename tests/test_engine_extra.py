"""Isolated software regression: wrapper & CLI, mock only geometry engine.
Actual Flow/request validation is exercised by separate independent QA.
"""
import contextlib,hashlib,io,json,sys,types,unittest,argparse,tempfile,uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
repo=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(add_help=False);parser.add_argument("--app",default=str(repo/"app" if (repo/"app").is_dir() else repo)); opts,remaining=parser.parse_known_args()
sys.argv[1:]=remaining
artifact=Path(__file__).resolve().parent/".artifacts"/("engine-"+uuid.uuid4().hex[:12]);artifact.mkdir(parents=True)
tempfile.tempdir=str(artifact)
sys.path.insert(0,str(Path(opts.app).resolve(strict=True)))
import dot_flow_runtime as runtime,study_feedback as study,easyeco,ai_service

class Flow:
 def __init__(self):self.rounds=[]
 def round_history(self):return [{"stage":"plan"}]
 def record(self,accepted,feedback,best_candidate,continue_rework):
  row=dict(status="accepted" if accepted else "rejected",feedback=feedback,continue_rework=continue_rework,best_candidate=best_candidate)
  self.rounds.append(row);return row

def args(mode="place",revisions=2):
 return SimpleNamespace(mode=mode,dot_wait=True,dot_max_revisions=revisions,geometry_preview=True,use_ai=True,
                        skill_plan="global",targets=[],reference={},study_nets=[],visual_rework=False)

def result(trial,opts,round_no,*,board=(76,58),score=100,review_reject=True,audit_accept=True,
           digest=None,vias=20,failed=None):
 candidate=("candidate-"+str(round_no)).encode()
 trial.write_bytes(candidate)
 opts.reference={"r":round_no};opts.study_nets=["LEG"]
 opts.ai_policy={"review":{"index":0,"revise":review_reject,"note":"LEG prior real review"},
                 "plan":{"priority":["LEG"],"widths":{"LEG":8},"ground":["GND"]},
                 "geometry":digest or hashlib.sha256(candidate).hexdigest()}
 if opts.mode=="route":opts.ai_policy["audit"]={"accept":audit_accept,"note":"actual trial audit mock"}
 return dict(ai_policy=opts.ai_policy,board_mm=list(board),metrics=[dict(narrow=["C1"] if score>=100 else [],critical={"LEG":score},hpwl_mm=score)],
             pin_pairs=[{"mm":score,"net":"LEG","ref":"C1"}],segments=18,failed=failed or [],clearance_hits=0,right_angles=0,
             audit_failures=[],via_count=vias,length_mm=score,corner_points=[],conflicts_mm=[],affected=["LEG"],limitations="")

class Wrapper(unittest.TestCase):
 def execute(self,mode,rows,revisions=2):
  with TemporaryDirectory() as temp:
   board=Path(temp)/"board.epcb2";board.write_bytes(b"baseline")
   a=args(mode,revisions);flow=Flow();attempts=[]
   def attempt(pcb,opts):
    i=len(attempts);attempts.append((pcb.read_bytes(),opts))
    row=rows[i]
    if isinstance(row,Exception):raise row
    return result(pcb,opts,i+1,**row)
   with patch.object(runtime,"_ACTIVE",flow),patch.object(runtime,"record_round",flow.record):
    res=study.run(board,a,attempt)
   self.assertTrue(all(x[0]==b"baseline" for x in attempts))
   return res,board.read_bytes(),attempts,flow,a
 def test_feedback_and_success(self):
  res,board,attempts,flow,a=self.execute("place",[{},dict(score=80,review_reject=False)])
  self.assertEqual(res["rework_status"],"accepted")
  self.assertEqual(board,b"candidate-2")
  self.assertEqual(attempts[1][1].rework_board_mm,[76,58])
  feedback=json.loads(attempts[1][1].rework_notes)
  self.assertEqual(feedback["previous_plan"]["widths"]["LEG"],8)
  self.assertIn("LEG prior real review",feedback["feedback"]["review"])
  self.assertEqual(len(flow.rounds),2)
  self.assertEqual(a.ai_policy["review"]["revise"],False)
 def test_same_geometry_does_not_promote(self):
  res,board,attempts,flow,a=self.execute("place",[dict(digest="same"),dict(digest="same",score=80,review_reject=False)])
  self.assertEqual(res["rework_status"],"failed");self.assertEqual(board,b"candidate-1")
  self.assertNotIn("ai_policy",res);self.assertFalse(res["release_ready"]);self.assertEqual(len(attempts),2)
 def test_larger_board_not_promoted(self):
  res,board,attempts,flow,a=self.execute("place",[{},dict(board=[76,70],score=70,review_reject=False)])
  self.assertEqual(res["rework_status"],"failed");self.assertEqual(board,b"candidate-1")
  self.assertIn("Board size changed",res["rework_error"])
 def test_via_only_no_promotion(self):
  res,board,attempts,flow,a=self.execute("route",[dict(vias=96,audit_accept=False),dict(vias=67,review_reject=False)])
  self.assertEqual(res["rework_status"],"failed");self.assertEqual(board,b"candidate-1")
  self.assertIn("No objective",res["rework_error"])
 def test_route_negative_audit_rework(self):
  res,board,attempts,flow,a=self.execute("route",[dict(review_reject=False,audit_accept=False,failed=["LEG"]),dict(score=70,review_reject=False)])
  self.assertEqual(res["rework_status"],"accepted");self.assertEqual(board,b"candidate-2")
  self.assertIn("LEG",json.loads(attempts[1][1].rework_notes)["feedback"]["failed"])
 def test_best_retained_when_later_local_error(self):
  res,board,attempts,flow,a=self.execute("place",[{},ValueError("local constraint")],revisions=1)
  self.assertEqual(res["rework_status"],"failed");self.assertEqual(board,b"candidate-1")
  self.assertIn("local constraint",res["rework_error"]);self.assertEqual(len(flow.rounds),2)
 def test_budget_and_negative_review(self):
  res,board,attempts,flow,a=self.execute("place",[{},dict(score=90),dict(score=70)])
  self.assertEqual(res["rework_status"],"failed");self.assertEqual(res["selected_round"],3)
  self.assertEqual(len(attempts),3);self.assertFalse(res["published"])
  self.assertFalse(flow.rounds[-1]["continue_rework"])

class Cli(unittest.TestCase):
 def call(self,flagset,reply):
  fake=types.SimpleNamespace(execute=lambda a:reply)
  out,err=io.StringIO(),io.StringIO();states=[]
  argv=["easyeco.py","design","place","fixture.eprj3","destination","--skill-plan","global","--use-ai",
        "--geometry-preview",*flagset]
  with patch.object(sys,"argv",argv),patch.dict(sys.modules,{"design_flow":fake}),patch.object(ai_service,"load",lambda:{"mode":"dot"}),patch.object(runtime,"check_active",lambda:states.append("checked")),patch.object(runtime,"finish",lambda s,d:states.append(s)),patch.object(runtime,"finish_if_running",lambda:None),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
   status=easyeco.main()
  return status,out.getvalue(),err.getvalue(),states
 def test_failed_candidate_never_approval_path(self):
  reply={"before":{"fixture":"before"},"after":{"fixture":"candidate"},"edits":{"rework_status":"failed","rework_error":"needs work","ai_policy":{"bad":True}},"targets":[],"files":{"fixture":"sha"}}
  status,out,err,states=self.call(["--dot-wait","--dot-binding-sha","a"*64,"--dot-max-revisions","2"],reply)
  self.assertEqual(status,2);self.assertEqual(states,["failed"])
  data=json.loads(out);self.assertNotIn("after",data);self.assertNotIn("ai_policy",data["best_candidate"]["edits"])
  self.assertEqual(data["best_candidate"]["after"],reply["after"])
  self.assertTrue(data["best_candidate"]["read_only"]);self.assertFalse(data["release_ready"])
 def test_explicit_authorization(self):
  status,out,err,states=self.call(["--dot-max-revisions","2"],{})
  self.assertEqual(status,2);self.assertIn("explicitly authorized",err)
 def test_existing_v1_cli_path(self):
  reply={"before":{},"after":{"fixture":"candidate"},"edits":{}}
  status,out,err,states=self.call(["--dot-wait","--dot-binding-sha","a"*64],reply)
  self.assertEqual(status,0);self.assertEqual(json.loads(out),reply);self.assertEqual(states,["checked","complete"])

if __name__=="__main__":unittest.main(verbosity=2)
