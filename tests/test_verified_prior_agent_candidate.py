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

def physical_payload():
    def comp(ref):
        return {"ref":ref,"fixed_pose":None,"orientations":[
            {"angle_deg":0,"box":[-10,-5,10,5],"pads":[{"pin":"1","net":"X","layers":[1],"box":[-5,-3,5,3],"xy":[0,0]}]}]}
    return {"components":[comp(r) for r in ("A","B","LED")],"rules":{"width_mil":6,"clearance_mil":6}}

class Prior(unittest.TestCase):
    def test_engineering_limits_not_the_screen(self):
        rows=[{"net":"X","role":"return","mandatory":True,"from":["A","1"],"to":["B","1"],
               "budget_mm":8,"trial_length_mm":x} for x in [None,8,10,12.1]]
        o=w.geometry_feedback(rows)
        self.assertEqual([(v["excess_mm"],v["within_1p5x_screen_only"]) for v in o],[(2,True),(4.1,False)])
    def test_change_required(self):
        for vs in ([0,20,50],[1,20,50],[20,20,50],[20,20.02,50]):
            with self.subTest(vs=vs),self.assertRaises(ValueError):w.require_change(seed(),plans(vs),physical_payload())
        w.require_change(seed(),plans([20,40,60]),physical_payload())
    def test_nonendpoint_real_geometry_is_hypothesis_not_pass(self):
        p=plans([0])[0];p["positions"]["LED"][1]+=50
        evidence=w.require_change(seed(),[p],physical_payload())[0]
        self.assertEqual(evidence["kind"],"obstacle_or_route_hypothesis")
        self.assertEqual(evidence["mandatory_endpoints_moved"],[])
        self.assertEqual(evidence["material_envelope_shift_mil"],{"LED":50})
        self.assertIn("Fresh placement, routing and independent review required",evidence["interpretation"])
    def test_subcorridor_unrelated_movement_is_not_rework(self):
        p=plans([0])[0];p["positions"]["LED"][1]+=11.999
        with self.assertRaises(ValueError):w.require_change(seed(),[p],physical_payload())
    def test_symmetrical_rotation_cannot_disguise_same_geometry(self):
        p=plans([0])[0];p["positions"]["LED"][2]=180
        payload=physical_payload();payload["components"][-1]["orientations"].append(
            {**payload["components"][-1]["orientations"][0],"angle_deg":180})
        with self.assertRaises(ValueError):w.require_change(seed(),[p],payload)
    def test_cutoff_derived_from_route_geometry(self):
        payload=physical_payload()
        p=plans([12])[0];self.assertEqual(w.require_change(seed(),[p],payload)[0]["minimum_change_mil"],12)
        payload["rules"]["clearance_mil"]=7
        with self.assertRaises(ValueError):w.require_change(seed(),[p],payload)
    def test_fixed_pose_cannot_change(self):
        payload=physical_payload();payload["components"].append({"ref":"NPTH","fixed_pose":[9,9,0]})
        p=plans([20])[0];p["positions"]["NPTH"]=[9,10,0]
        with self.assertRaises(ValueError):w.require_change(seed(),[p],payload)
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


    def test_provisional_silk_payload_unknown_preserves_review_targets(self):
        facts={"board":"v"}; baseline=bridge._digest(facts)
        p={"layout_binding_sha256":baseline,"components":[{"ref":"A","fixed_pose":None}],"frames":[[0,0,100,100]]}
        seed_data={"previous_context_sha256":w.context_key(p),**seed()}
        ctl=object.__new__(d.FullSkillDot);ctl.prior_agent_seed=seed_data;ctl.prior_round=None;ctl.bind=lambda index:facts
        class Waiting(Exception):pass
        captured=[]
        def request(stage,payload,schema,instructions):
            captured.append(payload);raise Waiting()
        ctl.request=request
        feedback=[{"source_stage":"finish","message":"silk mask overlap","refs":["A"]}]
        for value in (None,[],{"requirements":None},{}):
            q=copy.deepcopy(p)
            q["silk_reservation_planning"]=value
            with patch.object(d,"layout_payload",return_value=q),self.assertRaises(Waiting):
                ctl.plan("current",{},[],[],{},feedback,facts)
            plan=captured[-1]["silk_reservation_planning"]
            self.assertTrue(plan["planning_error"]);self.assertTrue(plan["unsupported"]);self.assertEqual(plan["requirements"],{})
            self.assertEqual(plan["prior_actual_preview_window_suspects"],["A"])
            self.assertEqual(captured[-1]["prior_agent_candidate"],seed_data)
            self.assertNotIn("reserved_count",plan)
        # A valid inventory remains unmodified except new focus and instruction.
        q=copy.deepcopy(p);q["silk_reservation_planning"]={"requirements":{"A":{"reservation_mm":[2.5,1.2]}},"unsupported":[]}
        with patch.object(d,"layout_payload",return_value=q),self.assertRaises(Waiting):
            ctl.plan("current",{},[],[],{},feedback,facts)
        plan=captured[-1]["silk_reservation_planning"]
        self.assertEqual(plan["requirements"],{"A":{"reservation_mm":[2.5,1.2]}})
        self.assertEqual(plan["prior_actual_preview_window_suspects"],["A"]);self.assertNotIn("planning_error",plan)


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


class ExplicitCompletedRound(unittest.TestCase):
    def make_manifest(self):
        h=[]; rounds=[];prev=None
        for n in (1,2):
            feedback={"round":n,"state":"blocked"}
            row=dict(round=n,status="rejected",stages_completed=["plan","review","audit"],stages_skipped=[],
                     feedback=feedback,feedback_sha256=bridge._digest(feedback))
            for stage in ("plan","review","audit"):
                i=len(h)+1
                h.append(dict(round=n,stage=stage,job_id=("%032x"%i),state="response_validated",
                    workflow=dict(position=i,previous_feedback_sha256=prev),revise=False))
            rounds.append(row);prev=row["feedback_sha256"]
        return dict(state="timeout",history=h,rounds=rounds,current=None,
                    session_id="a"*32,source_binding_sha256="b"*64,scope_sha256="c"*64)
    def test_explicit_completed_audited_round(self):
        m=self.make_manifest()
        self.assertEqual(w.selected_round(m,2)[0]["round"],2)
        for n in (0,3,None):
            with self.assertRaises(ValueError):w.selected_round(m,n)
    def test_waiting_or_missing_history_refuses(self):
        for field in ("waiting","audit","unconsumed","feedback","position"):
            with self.subTest(field=field):
                m=self.make_manifest()
                if field=="waiting":m["state"]="waiting"
                elif field=="audit":m["rounds"][1]["stages_completed"]=["plan","review"]
                elif field=="unconsumed":m["history"][-1]["state"]="waiting"
                elif field=="feedback":m["history"][-1]["workflow"]["previous_feedback_sha256"]="bad"
                elif field=="position":m["history"][-1]["workflow"]["position"]=5
                with self.assertRaises(ValueError):w.selected_round(m,2)
    def test_timed_out_unanswered_next_round_never_consumed(self):
        m=self.make_manifest()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);i="d"*64;j="e"*32;f=root/i/j/"response.json"
            f.parent.mkdir(parents=True)
            wf=dict(stage="plan",round=3,position=7,previous_feedback_sha256=m["rounds"][-1]["feedback_sha256"],
                    **{k:m[k] for k in ("session_id","source_binding_sha256","scope_sha256")})
            m["current"]=dict(stage="plan",round=3,job_id=j,input_sha256=i,response_path=str(f),workflow=wf)
            self.assertEqual(w.selected_round(m,2,root)[0]["round"],2)
            with self.assertRaises(ValueError):w.selected_round(m,3,root)
            f.write_bytes(b'{}')
            with self.assertRaises(ValueError):w.selected_round(m,2,root)

class ProgressedCopperHold(unittest.TestCase):
    def test_quarantined_later_round_not_used_for_saved_copper(self):
        last={"round":3,"feedback":{"stage_reports":[{"stage":"copper","status":"needs_review"}]}}
        def stage(*args):return {},'unused'
        with self.assertRaisesRegex(ValueError,"only explicit first completed"):
            w.routed_history(stage,None,None,None,None,None,None,None,None,last,None,None,None,None,None)
    def test_copper_blocked_has_no_finish_diagnostic(self):
        last={"round":2,"feedback":{"stage_reports":[{"stage":"copper","status":"blocked"}]}}
        def stage(*args):return {},'unused'
        with self.assertRaisesRegex(ValueError,"requires actual held copper"):
            w.routed_history(stage,None,None,None,None,None,None,None,None,last,None,None,None,None,None,("fake",None,None,None))

if __name__=="__main__":unittest.main()
