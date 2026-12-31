"""Software-only real file-handoff tests. Synthetic responses, no native or live AI."""
import argparse
import copy
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

REPO=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(add_help=False)
parser.add_argument("--app",default=str(REPO/"app"))
options,args=parser.parse_known_args()
sys.path.insert(0,options.app)
sys.argv=[sys.argv[0],*args]

from full_skill_dot import FullSkillDot,layout_schema,validate_layout,obj,BOOL
from full_route_intent import validate
import dot_bridge as bridge
import dot_flow_runtime as runtime
import layout_skill
from transaction import binding

class Intent(unittest.TestCase):
    def test_explicit_dot_requires_no_precomputed_route_or_api(self):
        self.assertEqual(validate({"route_engine":"specified"},dot_authorized=True)["route_engine"],"specified")
        for candidate in (
            {"route_engine":"local"},{"route_engine":"hybrid"},{"route_engine":"freerouting"},
            {"route_engine":"specified","route_paths":[]},
            {"route_engine":"specified","route_paths_pcb_sha256":"a"*64},
            {"route_engine":"specified","preserve_layout":True},
            {"route_engine":"specified","layout_benchmark":"old"},
            {"route_engine":"specified","prefer_verified_benchmark":True},
        ):
            with self.subTest(candidate=candidate),self.assertRaises(ValueError):validate(candidate,dot_authorized=True)
        with self.assertRaises(ValueError):validate({"route_engine":"specified"},dot_authorized=True,api_fingerprint="a"*64)
        with self.assertRaises(ValueError):validate({"route_engine":"specified"})
        self.assertEqual(validate({})["route_engine"],"local")
    def test_exact_candidate_pose_schema(self):
        payload=dict(layout_binding_sha256="a"*64,frames=[[0,0,2000,2000]]*3,components=[
            dict(ref="J1",fixed_pose=None,orientations=[dict(angle_deg=0),dict(angle_deg=90)]),
            dict(ref="J2",fixed_pose=[400,500,0],orientations=[dict(angle_deg=0)])])
        result=dict(layout_binding_sha256="a"*64,candidates=[
            dict(name="candidate-"+str(i),frame_index=i,placements=[
                dict(ref="J1",x_mil=200+i*50,y_mil=200,angle_deg=0)],rationale="actual fixture")
            for i in range(3)])
        self.assertEqual(len(validate_layout(payload,result)),3)
        self.assertEqual(validate_layout(payload,result)[0]["positions"]["J2"],(400,500,0))
        for changed in ("fixed","rotation","repeated","duplicate","sha","extra"):
            bad=copy.deepcopy(result)
            row=bad["candidates"][1]
            if changed=="fixed":row["placements"][0]["ref"]="J2"
            elif changed=="rotation":row["placements"][0]["angle_deg"]=45
            elif changed=="repeated":row["placements"][0]["x_mil"]=200.0
            elif changed=="duplicate":row["name"]=bad["candidates"][0]["name"]
            elif changed=="sha":bad["layout_binding_sha256"]="b"*64
            else:row["approved"]=True
            with self.subTest(changed=changed),self.assertRaises(ValueError):validate_layout(payload,bad)

class Handoff(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="full-dot-controller-")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        source=self.root/"source";shutil.copytree(Path(options.app)/"examples"/"pair",source)
        self.index=source/"pair.eprj3"
        self.original=binding(self.index)
        self.run=self.root/"run";self.run.mkdir()
        self.patches=[patch.object(runtime.Flow,"_read_commands",lambda self:None),
                      patch.object(runtime,"POLL",.01),patch.object(runtime,"STABLE_TICKS",2)]
        for p in self.patches:p.start();self.addCleanup(p.stop)
        # Use actual public Skill instruction bytes; this fixture tests the
        # controller, not unavailable installed/private Skill scripts.
        skill=Path(options.app).resolve().parent/"skills"/"pcb-schematic-layout"
        import hashlib
        snapshot=dict(root=str(skill),files={p.relative_to(skill).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in skill.rglob("*") if p.is_file() and p.suffix in (".md",".py",".json")})
        self.dot=FullSkillDot(self.index,self.index,self.run,"a"*64,snapshot,-1,"b"*32)
        self.addCleanup(self.dot.finish,"failed","test fixture ended")
    def answer(self,stage,payload,schema,result,mutate=None):
        errors=[]
        def writer():
            try:
                expire=time.monotonic()+12
                while time.monotonic()<expire:
                    m=json.loads(Path(self.dot.manifest).read_text("utf8"))
                    cur=m.get("current")
                    if m["state"]=="waiting" and cur["stage"]==stage and not Path(cur["response_path"]).exists():
                        req=bridge._read(Path(cur["request_path"]),bridge.MAX_REQUEST)
                        assert req["payload"]==bridge._normal(payload)
                        response=dict(req["response_template"],result=result)
                        if mutate:mutate(response)
                        bridge._write_new(Path(cur["response_path"]),response,bridge.MAX_RESPONSE)
                        return
                    time.sleep(.01)
                raise RuntimeError("real waiting manifest not issued")
            except BaseException as exc:
                errors.append(exc);self.dot.flow.commands.put("cancel")
        t=threading.Thread(target=writer,daemon=True);t.start()
        try:return self.dot.request(stage,payload,schema,"fixture response")
        finally:
            t.join(13)
            if errors:raise errors[0]
    def test_actual_round_and_fresh_rejection_feedback(self):
        payload={"current_source":self.original}
        result,p=self.answer("plan",payload,obj({"choice":BOOL}),{"choice":True})
        self.assertEqual(p["position"],1)
        result,r=self.answer("review",payload,obj({"revise":BOOL}),{"revise":False})
        self.assertEqual(r["position"],2)
        result,a=self.answer("audit",payload,obj({"accept":BOOL}),{"accept":False})
        self.assertEqual(a["position"],3)
        row=self.dot.record(False,{"actual_fixture_failure":"known"},None,True,True)
        self.assertEqual(row["stages_completed"],["plan","review","audit"])
        self.assertEqual(row["status"],"rejected")
        self.assertEqual(self.dot.flow.round,2)
        result,p2=self.answer("plan",dict(payload,previous=row["feedback_sha256"]),obj({"choice":BOOL}),{"choice":False})
        self.assertEqual(p2["round"],2)
        self.assertEqual(p2["position"],4)
        self.assertNotEqual(p2["job_id"],p["job_id"])
        self.assertEqual(self.original,binding(self.index))
    def test_invalid_actual_response_stops(self):
        with self.assertRaises(runtime.DotFlowStopped):
            self.answer("plan",{},obj({"choice":BOOL}),{"choice":True},lambda r:r.update(job_id="f"*32))
        self.assertEqual(self.dot.flow.state,"invalid_response")
        self.assertEqual(self.dot.flow.history,[])
    def test_typed_round_and_position_metadata_cannot_compare_as_numbers(self):
        # True == 1 in Python and 1.0 == 1; the protocol demands the
        # exact canonical JSON metadata before any response is validated.
        with self.assertRaises(runtime.DotFlowStopped):
            self.answer("plan",{},obj({"choice":BOOL}),{"choice":True},lambda r:r["workflow"].update(round=True,position=1.0))
        self.assertEqual(self.dot.flow.state,"invalid_response")
        self.assertEqual(self.dot.flow.history,[])
    def test_mutated_verified_response_never_reused(self):
        self.answer("plan",{},obj({"choice":BOOL}),{"choice":True})
        p=Path(self.dot.flow.history[0]["response_path"])
        r=json.loads(p.read_text("utf8"));r["result"]["choice"]=False;p.write_text(json.dumps(r),"utf8")
        with self.assertRaisesRegex(ValueError,"response changed"):self.dot.check()
    def test_local_policy_edit_while_waiting_rejects_before_validated(self):
        policy=self.root/"policy.json";policy.write_text("original","utf8")
        def guard():
            if policy.read_text("utf8")!="original":raise ValueError("actual policy changed")
        self.dot.local_guard=guard
        def mutate(response):
            policy.write_text("changed","utf8")
        with self.assertRaisesRegex(ValueError,"actual policy changed"):
            self.answer("plan",{},obj({"choice":BOOL}),{"choice":True},mutate)
        self.assertEqual(self.dot.flow.history,[])
    def test_staged_input_edit_while_waiting_rejects_before_validated(self):
        staged=self.root/"staged";shutil.copytree(self.index.parent,staged)
        idx=staged/self.index.name;self.dot.bind(idx)
        def mutate(response):idx.write_bytes(idx.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"Actual staged geometry changed"):
            self.answer("plan",{},obj({"choice":BOOL}),{"choice":True},mutate)
        self.assertEqual(self.dot.flow.history,[])
    def test_policy_cannot_supply_internal_dot_receipt(self):
        import skill_pipeline as pipeline
        p=self.root/"policy.json"
        base=dict(route_engine="specified",width_mil=6,clearance_mil=6,ground_nets=["GND"])
        p.write_text(json.dumps(base),"utf8")
        self.assertEqual(pipeline.policy_load(p,self.index,dot_authorized=True)[0],base)
        for key in ("dot_route_plan","dot_authorized","dot_dir","dot_full_minutes","dot_layout_request"):
            p.write_text(json.dumps(dict(base,**{key:"fixture"})),"utf8")
            with self.subTest(key=key),self.assertRaises(ValueError):
                pipeline.policy_load(p,self.index,dot_authorized=True)
    def test_original_source_changes_stop(self):
        self.dot.bind(self.index)
        self.index.write_bytes(self.index.read_bytes()+b" ")
        with self.assertRaises(ValueError):self.dot.check()

if __name__=="__main__":unittest.main()
