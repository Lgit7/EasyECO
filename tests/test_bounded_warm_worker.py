"""Anonymous public fixture and actual subprocess protocol tests (no native EDA)."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]/"app"
sys.path.insert(0,str(APP))
import dot_bridge as db
import full_skill_dot as dot
import prior_agent_candidate as w
from transaction import binding
from precision_cam_scope import choose

def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(db._json_bytes(value))
    return w.sha(path)

def h(value):return db._digest(value)

class PublicRejectedLayout:
    """Construct a rejected review for repository's named synthetic pair board.

    These reports/receipts are synthetic software fixtures, not native
    validation or manufacturing evidence. All data are generated in a temp
    directory; the loader still verifies all real bytes and actual pad poses.
    """
    def __init__(self,root):
        self.root=Path(root);self.old=self.root/"old";self.current=self.root/"new"
        shutil.copytree(APP/"examples"/"pair",self.root/"source")
        self.index=self.root/"source"/"pair.eprj3"
        self.pcbkey="pcb/board.epcb2"
        # Public minimal pair has no embedded footprint/UID. Give the invented
        # fixture the same synthetic pads/IDs before hashing any design bytes.
        board=self.index.parent/self.pcbkey
        def row(tag,ident,obj):return (json.dumps(dict(type=tag,id=ident))+"||"+json.dumps(obj)+"|\n").encode("utf8")
        prefix=b""
        for ref in ("J1","U1"):
            prefix+=row("DOCHEAD","fp-"+ref,dict(docType="FOOTPRINT",uuid="pkg-"+ref))
            for number,x in ((1,0),(2,3)):
                prefix+=row("PAD","e"+str(number),dict(layerId=1,num=str(number),centerX=x,centerY=0,padAngle=0,defaultPad=dict(padType="RECT",width=2,height=2)))
        suffix=b"".join(row("ATTR","uid-"+ref,dict(parentId=ref,key="Unique ID",value="synthetic-"+ref)) for ref in ("J1","U1"))
        board.write_bytes(prefix+board.read_bytes()+suffix)
        self.files=binding(self.index)
        source=db._source({"dot_source":str(self.index)},self.index)[1]
        self.source_sha=h(source);old_id="1"*32;new_id="2"*32;sid="3"*32
        policy={"route_engine":"specified"};self.policy_sha="4"*64
        skill_root=self.root/"synthetic-skill";files={}
        for name in ("SKILL.md","references/layout-routing.md","references/acceptance.md"):
            target=skill_root/name;target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text("Synthetic test only; no native or release evidence.",encoding="utf8")
            files[name]=w.sha(target)
        self.skill={"root":str(skill_root),"files":files}
        auth=dict(native=True,native_offline=True,operate_copies=True,publish=False)
        old_precision=choose(self.index,self.files,policy,4,explicit_dot=True,session_id=old_id,auth=auth)
        new_precision=choose(self.index,self.files,policy,4,explicit_dot=True,session_id=new_id,auth=auth)
        common=dict(mode="route",skill_plan="full_skill",until_minutes=60,policy_sha256=self.policy_sha,
                    skill_snapshot_sha256=h(self.skill["files"]),effective_policy_sha256=h(policy))
        old_scope=dict(common,pipeline_session_id=old_id,precision_cam_scope_sha256=old_precision["scope_sha256"])
        self.scope=dict(common,pipeline_session_id=new_id,precision_cam_scope_sha256=new_precision["scope_sha256"])
        self.scope_sha=h(old_scope)
        self.manifest=self.old/"dot-tasks"/"_workflows"/sid/"workflow.json"
        def preflight(proof):
            return dict(stage="preflight",status="passed",candidate=None,input_binding=self.files,output_binding=self.files,
                        evidence=dict(precision_cam_scope=proof,matched_pins=4))
        old_pre=write(self.old/"stages"/"00-preflight"/"stage-result.json",preflight(old_precision))
        self.current_preflight=self.current/"stages"/"00-preflight"/"stage-result.json"
        self.current_preflight_sha=write(self.current_preflight,preflight(new_precision))
        self.options=dict(current_preflight_path=self.current_preflight,current_preflight_sha256=self.current_preflight_sha)
        def task(stage,payload,result,schema,pos):
            wf=dict(session_id=sid,source_binding_sha256=self.source_sha,scope_sha256=self.scope_sha,stage=stage,
                    round=1,position=pos,previous_feedback_sha256=None)
            ident=dict(stage=stage,source=source,skill_instructions="Synthetic test only",payload=payload,
                       result_schema=schema,workflow=wf)
            input_sha=h(ident);job="%032x"%(pos+9)
            body=dict(protocol=db.PROTOCOL,job_id=job,input_sha256=input_sha,
                      created_utc="2026-01-01T00:00:00+00:00",expires_utc="2026-01-02T00:00:00+00:00",**ident)
            request_sha=h(body);template=db._template(job,ident,input_sha,request_sha)
            directory=self.old/"dot-tasks"/input_sha/job
            qp,rp=directory/"request.json",directory/"response.json"
            write(qp,dict(body,request_sha256=request_sha,response_template=template))
            write(rp,dict(template,result=result))
            history=dict(stage=stage,round=1,job_id=job,input_sha256=input_sha,request_sha256=request_sha,
                         request_path=str(qp),response_path=str(rp),workflow=wf,state="response_validated")
            receipt=dict(stage=stage,job_id=job,input_sha256=input_sha,request_sha256=request_sha,session_id=sid,
                         source_binding_sha256=self.source_sha,scope_sha256=self.scope_sha,round=1,position=pos,result_sha256=h(result))
            return history,receipt
        payload=dict(layout_binding_sha256=h(self.files),pcb_sha256=self.files[self.pcbkey],
                     components=[dict(ref="J1",fixed_pose=[10,5,0],orientations=[{"angle_deg":0}]),
                                 dict(ref="U1",fixed_pose=None,orientations=[{"angle_deg":0}])],
                     frames=[[0,0,100,100]])
        design=dict(layout_binding_sha256=payload["layout_binding_sha256"],candidates=[
            dict(name="candidate-"+str(i),frame_index=0,placements=[dict(ref="U1",x_mil=x,y_mil=5,angle_deg=0)],rationale="Synthetic pose")
            for i,x in enumerate([30,40,50],1)])
        proposals=dot.validate_layout(payload,design)
        plan,planid=task("plan",payload,design,dot.layout_schema(payload),1)
        croot=self.old/"stages"/"01-layout"/"candidate-1"/"Project"
        shutil.copytree(self.index.parent,croot)
        selected=croot/self.index.name
        pcb=croot/self.pcbkey;raw=pcb.read_bytes()
        assert raw.count(b'"x": 20, "y": 5')==1
        pcb.write_bytes(raw.replace(b'"x": 20, "y": 5',b'"x": 30, "y": 5',1))
        saved=binding(selected);after=saved[self.pcbkey]
        proposed=proposals[0]
        candidate=dict(candidate=str(selected),pcb_sha256=after,dot_candidate_name=proposed["name"],
                       positions=proposed["positions"],frame=proposed["frame"],power_quality={"rows":[]})
        lp=self.old/"stages"/"01-layout"/"stage-result.json"
        layout_sha=write(lp,dict(stage="layout",status="passed",candidate=str(selected),input_binding=self.files,
                                  output_binding=saved,evidence=dict(source_pcb_sha256=payload["pcb_sha256"],
                                  dot_plan_receipt=planid,native_baseline_verified=True,benchmark=None,selected=str(selected),candidates=[candidate])))
        facts=dict(pcb_sha256=after,layout_binding_sha256=h(saved),route_geometry_sha256="5"*64)
        review_payload=dict(layout_plan_receipt=planid,layout_report_sha256=layout_sha,selected_pcb_sha256=after,
                            route_geometry=facts,route_geometry_sha256=facts["route_geometry_sha256"])
        review_result=dict(revise=True,reason="Synthetic rejected guide",reviewed_layout_pcb_sha256=after,
                           reviewed_layout_binding_sha256=h(saved),route_geometry_sha256=facts["route_geometry_sha256"],route_paths=[])
        review,revid=task("review",review_payload,review_result,dot.review_schema(facts),2);review["revise"]=True
        route_sha=write(self.old/"stages"/"02-route"/"stage-result.json",
                        dict(stage="route",status="blocked",candidate=None,input_binding=saved,output_binding=saved,
                             evidence=dict(dot_review=dict(result=review_result,receipt=revid))))
        feedback=dict(stage_reports=[dict(stage="preflight",status="passed",candidate=None,report_sha256=old_pre),
                         dict(stage="layout",status="passed",candidate=str(selected),report_sha256=layout_sha),
                         dict(stage="route",status="blocked",candidate=None,report_sha256=route_sha)])
        self.pin=write(self.manifest,dict(protocol="easyeco-dot-workflow-v3",session_id=sid,state="cancelled",
                    source=source,source_binding_sha256=self.source_sha,scope=old_scope,scope_sha256=self.scope_sha,
                    current=None,history=[plan,review],rounds=[dict(round=1,status="rejected",stages_completed=["plan","review"],
                    stages_skipped=["audit"],feedback=feedback,feedback_sha256=h(feedback),best_candidate=dict(round=1,candidate=str(selected)))]))
        self.selected_pcb=after
    @property
    def args(self):return self.manifest,self.pin,self.index,self.index,self.scope
    def hashes(self):
        return {p.relative_to(self.root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
    def controller(self):
        return dot.FullSkillDot(self.index,self.index,self.current,self.policy_sha,self.skill,60,self.scope["pipeline_session_id"],
              effective_policy_sha256=self.scope["effective_policy_sha256"],precision_cam_scope_sha256=self.scope["precision_cam_scope_sha256"],
              prior_agent_candidate=self.manifest,prior_agent_manifest_sha256=self.pin,prior_agent_current_preflight_sha256=self.current_preflight_sha)

class WarmHistoryPublic(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="easyeco-public-warm-")
        self.addCleanup(tmp.cleanup);self.f=PublicRejectedLayout(tmp.name)
    def test_real_child_same_public_loader_seed(self):
        f=self.f;before=f.hashes()
        direct=w.load(*f.args,**f.options)
        children=[];real=subprocess.Popen
        def tracked(*args,**kwargs):
            proc=real(*args,**kwargs);children.append(proc);return proc
        with patch.object(w,"load",side_effect=AssertionError("in-process fallback")),patch("subprocess.Popen",side_effect=tracked):
            isolated=w.load_isolated(*f.args,**f.options)
        self.assertEqual(len(children),1);self.assertEqual(children[0].poll(),0)
        self.assertEqual(db._json_bytes(direct),db._json_bytes(isolated))
        self.assertEqual(isolated["positions_mil"],{"U1":[30,5,0]})
        self.assertEqual(isolated["selected_pcb_sha256"],f.selected_pcb)
        self.assertEqual(f.hashes(),before)
    def test_controller_positive_real_child_binds_seed(self):
        f=self.f;expected=w.load(*f.args,**f.options)
        with patch.object(w,"load",side_effect=AssertionError("in-process fallback")):
            controller=f.controller()
        self.assertEqual(db._json_bytes(controller.prior_agent_seed),db._json_bytes(expected))
        result=json.loads(Path(controller.manifest).read_bytes())
        self.assertEqual(result["scope"]["prior_agent_candidate_sha256"],h(expected))
        self.assertFalse((f.current/"stages"/"01-layout").exists())
    def test_worker_result_is_bound_to_fresh_job_and_public_seed_shape(self):
        f=self.f;seed=w.load(*f.args,**f.options)
        request=dict(manifest_sha256=f.pin,prior_scope_sha256=f.scope_sha,options={"round_number":None},nonce="1"*32)
        record=dict(protocol=w._WORK_RESULT,request_sha256=h(request),worker_pid=123,seed_sha256=h(seed),seed=seed)
        self.assertEqual(w._worker_result(db._json_bytes(record),request,123),seed)
        for key,value in (("worker_pid",124),("request_sha256","0"*64),("seed_sha256","0"*64),("extra","unexpected")):
            with self.subTest(key=key),self.assertRaises(ValueError):
                w._worker_result(db._json_bytes({**record,key:value}),request,123)
        with self.assertRaises(ValueError):
            w._worker_result(db._json_bytes(record),{**request,"nonce":"2"*32},123)
        bad={**seed,"unrecognized_optional":{}}
        with self.assertRaises(ValueError):
            w._worker_result(db._json_bytes({**record,"seed":bad,"seed_sha256":h(bad)}),request,123)
        with patch("subprocess.Popen") as spawn,self.assertRaisesRegex(ValueError,"unknown worker option"):
            w.load_isolated(*f.args,**f.options,unrecognized_option="must-refuse")
        spawn.assert_not_called()
    def test_changed_manifest_or_preflight_rejected_before_spawn(self):
        f=self.f
        f.current_preflight.write_bytes(f.current_preflight.read_bytes()+b" ")
        with patch("subprocess.Popen") as spawn,self.assertRaisesRegex(ValueError,"preflight"):
            w.load_isolated(*f.args,**f.options)
        spawn.assert_not_called()
        f.options["current_preflight_sha256"]=w.sha(f.current_preflight)
        f.manifest.write_bytes(f.manifest.read_bytes()+b" ")
        with patch("subprocess.Popen") as spawn,self.assertRaisesRegex(ValueError,"manifest"):
            w.load_isolated(*f.args,**f.options)
        spawn.assert_not_called()
    def test_real_child_rejects_invalid_historical_result(self):
        f=self.f;m=json.loads(f.manifest.read_bytes())
        p=Path(m["history"][1]["response_path"]);a=json.loads(p.read_bytes())
        a["result"]["reviewed_layout_pcb_sha256"]="0"*64
        write(p,a)
        for loader in (w.load,w.load_isolated):
            with self.subTest(loader=loader.__name__),self.assertRaises(ValueError):loader(*f.args,**f.options)
    def test_frozen_runtime_fails_closed(self):
        with patch.object(sys,"frozen",True,create=True),patch("subprocess.Popen") as spawn,self.assertRaisesRegex(ValueError,"frozen"):
            w.load_isolated(*self.f.args,**self.f.options)
        spawn.assert_not_called()
    def test_bad_child_cannot_reach_flow_or_layout_despite_stale_valid_receipts(self):
        f=self.f
        # Public history is genuinely accepted by the deep loader, but a stale
        # plan/review must not bypass a failed new subprocess.
        self.assertEqual(w.load(*f.args,**f.options)["selected_pcb_sha256"],f.selected_pcb)
        real=subprocess.Popen;before=f.hashes()
        for label,code in [("timeout","import time;time.sleep(20)"),
                           ("crash","raise SystemExit(9)"),("malformed","import sys;sys.stdin.buffer.read();sys.stdout.write('{}')"),
                           ("spawn",None)]:
            procs=[]
            def spawn(*args,**kwargs):
                if code is None:raise OSError("test spawn failure")
                proc=real([sys.executable,"-B","-c",code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,bufsize=0,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0));procs.append(proc)
                return proc
            with self.subTest(label=label),patch("subprocess.Popen",side_effect=spawn),patch.object(w,"_WORK_TIMEOUT",.4 if label=="timeout" else 6),patch.object(w,"load",side_effect=AssertionError("in-process fallback")) as fallback,patch.object(dot,"Flow",side_effect=AssertionError("Flow started")) as flow:
                with self.assertRaises((ValueError,OSError)):f.controller()
                flow.assert_not_called();fallback.assert_not_called()
            self.assertTrue(all(p.poll() is not None for p in procs))
            self.assertFalse((f.current/"dot-tasks").exists())
            self.assertFalse((f.current/"stages"/"01-layout").exists())
        self.assertEqual(f.hashes(),before)

class BoundedPipes(unittest.TestCase):
    def child(self,code):
        return subprocess.Popen([sys.executable,"-B","-c",code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,bufsize=0,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    def failure(self,code,data,seconds,error):
        with self.child(code) as p:
            start=time.monotonic()
            with self.assertRaisesRegex(ValueError,error):w._worker_exchange(p,data,seconds)
            self.assertIsNotNone(p.poll());self.assertLess(time.monotonic()-start,seconds+6)
    def test_stdout_overflow(self):
        self.failure("import os,time\nfor _ in range(130): os.write(1,b'x'*65536)\ntime.sleep(20)",b"x"*100000,5,"stdout.*limit")
    def test_stderr_overflow(self):
        self.failure("import os,time;os.write(2,b'x'*8192);time.sleep(20)",b"x"*100000,5,"stderr.*limit")
    def test_blocked_stdin(self):
        self.failure("import time;time.sleep(20)",b"x"*128000,.4,"timed out")
    def test_exact_caps_and_cap_plus_one(self):
        for fd,limit in ((1,w._WORK_OUT_CAP),(2,w._WORK_ERR_CAP)):
            code=f"import os;remain={limit};fd={fd}\nwhile remain:\n n=os.write(fd,b'v'*min(remain,65536));remain-=n"
            with self.subTest(fd=fd),self.child(code) as proc:
                output=w._worker_exchange(proc,b"",10)
                self.assertEqual(len(output[fd-1]),limit);self.assertEqual(output[2-fd],b"")
            self.failure(code+f"\nos.write({fd},b'!')",b"",10,"limit")
    def test_concurrent_input_output(self):
        code="import sys;sys.stdout.buffer.write(b'a'*1000000);sys.stdout.flush();sys.stderr.buffer.write(b'b'*3000);sys.stderr.flush();data=sys.stdin.buffer.read();sys.stdout.buffer.write(data);sys.stdout.flush()"
        with self.child(code) as proc:
            data=b'z'*128000
            self.assertEqual(w._worker_exchange(proc,data,10),(b'a'*1000000+data,b'b'*3000))
            self.assertEqual(proc.poll(),0)
    def test_canonical_json_rejects_duplicate_and_noncanonical(self):
        for raw in (b'{"seed":{},"seed":{}}',b'{ "x":1}',b'{"number":NaN}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):w._worker_json(raw,1024)

if __name__=="__main__":unittest.main(verbosity=2)
