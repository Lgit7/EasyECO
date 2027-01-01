"""Synthetic software checks only; these do not approve a physical board."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import prior_agent_candidate as w
import full_skill_dot as d
import dot_bridge as bridge

def seed():
    return {"positions_mil":{"A":[0,0,0],"B":[100,0,0],"LED":[5,5,0]},
            "guide_over_budget":[{"mandatory":True,"from":["A","1"],"to":["B","1"]}]}
def plans(nos):
    return [{"positions":{"A":[v,0,0],"B":[100,0,0],"LED":[5,5,0]}} for v in nos]

class Prior(unittest.TestCase):
    def test_engineering_limits_not_the_screen(self):
        rows=[{"net":"X","role":"return","mandatory":True,"from":["A","1"],"to":["B","1"],
               "budget_mm":8,"trial_length_mm":x} for x in [None,8,10,12.1]]
        o=w.geometry_feedback(rows)
        self.assertEqual([(v["excess_mm"],v["within_1p5x_screen_only"]) for v in o],[(2,True),(4.1,False)])
    def test_change_required(self):
        for vs in ([0,20,50],[1,20,50],[20,20,50],[20,20.02,50]):
            with self.subTest(vs=vs),self.assertRaises(ValueError):w.require_change(seed(),plans(vs))
        w.require_change(seed(),plans([20,40,60]))
    def test_unrelated_led_movement_is_not_rework(self):
        p=plans([0])[0];p["positions"]["LED"][1]+=50
        with self.assertRaises(ValueError):w.require_change(seed(),[p])
    def test_grounded_context_not_feedback(self):
        p={"components":[{"ref":"A","pins":{"1":"G"}}],"rules":{"w":6},"feedback":[]}
        s={"previous_context_sha256":w.context_key(p)}
        w.assert_current(s,{**p,"feedback":["previous feedback"]})
        for x in ({"rules":{"w":7}},{"frames":[1]},{"components":[]},{"physical_rounded_outline":{"r":2}}):
            with self.subTest(k=list(x)),self.assertRaises(ValueError):w.assert_current(s,{**p,**x})
    def test_stable_terminal_digest(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"workflow.json";p.write_bytes(b"{}")
            h=w.sha(p);self.assertEqual(w.check_pin(p,h),p)
            p.write_bytes(b'{ }')
            with self.assertRaises(ValueError): w.check_pin(p,h)
    def test_unconsumed_not_read(self):
        h={"stage":"plan","job_id":"a"*32,"input_sha256":"b"*64,"state":"waiting","round":1,
           "workflow":{"stage":"plan","round":1}}
        with self.assertRaisesRegex(ValueError,"unconsumed"):w.receipt(Path("."),{},h)
    def test_cross_session_rejected(self):
        m={k:k for k in ("session_id","source_binding_sha256","scope_sha256")}
        h={"stage":"plan","job_id":"a"*32,"input_sha256":"b"*64,"state":"response_validated","round":1,
           "workflow":{**m,"session_id":"something-else","stage":"plan","round":1}}
        with self.assertRaisesRegex(ValueError,"unconsumed"):w.receipt(Path("."),m,h)
    def test_task_location(self):
        m={k:k for k in ("session_id","source_binding_sha256","scope_sha256")}
        h={"stage":"plan","job_id":"a"*32,"input_sha256":"b"*64,"state":"response_validated","round":1,
           "workflow":{**m,"stage":"plan","round":1},"request_path":"other/request.json","response_path":"other/response.json"}
        with self.assertRaisesRegex(ValueError,"escaped"):w.receipt(Path("."),m,h)
    def test_current_plan_request_is_not_replayed(self):
        from types import SimpleNamespace
        facts={"board":"v"}; baseline=bridge._digest(facts)
        p={"layout_binding_sha256":baseline,"components":[{"ref":"A","fixed_pose":None}],"frames":[[0,0,100,100]]}
        s={"previous_context_sha256":w.context_key(p),**seed()}
        ctl=object.__new__(d.FullSkillDot); ctl.prior_agent_seed=s; ctl.prior_round=None
        ctl.bind=lambda index:facts
        captured=[]
        class Waiting(Exception):pass
        def request(stage,payload,schema,instructions):
            captured.append((stage,payload,schema)); raise Waiting()
        ctl.request=request
        with patch.object(d,"layout_payload",return_value=copy.deepcopy(p)),self.assertRaises(Waiting):
            ctl.plan("current",{},[],[],{},[],facts)
        self.assertEqual(captured[0][0],"plan");self.assertEqual(captured[0][1]["prior_agent_candidate"],s)
        self.assertNotIn("result",captured[0][1]);self.assertNotIn("response",captured[0][1])
        self.assertEqual(captured[0][2]["properties"]["candidates"]["minItems"],3)

class PrecisionAcrossFreshSessions(unittest.TestCase):
    def pair(self):
        from precision_cam_scope import SCHEMA,digest
        files={"pcb":"hash","sch":"hash"}
        def make(session):
            r=dict(schema=SCHEMA,session_id=session,source_design_files=files,
                effective_policy_sha256="a"*64,origin="explicit_full_skill_dot",status="not_selected",
                reason="unsupported scope",native_authority_matched_pins=2)
            r["scope_sha256"]=digest(r)
            scope=dict(pipeline_session_id=session,precision_cam_scope_sha256=r["scope_sha256"],
                       effective_policy_sha256="a"*64)
            stage=dict(stage="preflight",status="passed",input_binding=files,output_binding=files,
                       evidence={"matched_pins":2,"precision_cam_scope":r})
            return stage,scope
        return make("1"*32),make("2"*32),files
    def test_semantic_equivalent_distinct_receipts(self):
        (a,x),(b,y),files=self.pair()
        self.assertNotEqual(x["precision_cam_scope_sha256"],y["precision_cam_scope_sha256"])
        w.compare_precision(a,x,b,y,files)
        with self.assertRaises(ValueError):w.compare_precision(a,x,a,y,files)
    def test_semantic_difference_fail_closed_even_with_matching_hash(self):
        from precision_cam_scope import digest
        for key,value in [("reason","different"),("source_design_files",{}),("origin","legacy_workflow"),
                          ("effective_policy_sha256","x"),("native_authority_matched_pins",4),
                          ("capability",{"different":True}),("status","selected")]:
            with self.subTest(field=key):
                (a,x),(b,y),files=self.pair()
                r=b["evidence"]["precision_cam_scope"];r[key]=value
                r["scope_sha256"]=digest({k:v for k,v in r.items() if k!="scope_sha256"})
                y["precision_cam_scope_sha256"]=r["scope_sha256"]
                with self.assertRaises(ValueError):w.compare_precision(a,x,b,y,files)

if __name__=="__main__":unittest.main()
