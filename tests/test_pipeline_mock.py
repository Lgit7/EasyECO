"""Mock-stage control-flow regression: not PCB electrical/manufacturing evidence."""
from pathlib import Path
import argparse,copy,hashlib,json,sys,unittest,tempfile,shutil,types,contextlib,os
from unittest.mock import patch
REPO=Path(__file__).resolve().parents[1]
ROOT=REPO/"tests"/".artifacts";ROOT.mkdir(exist_ok=True)
ORIGINAL=REPO/"app"/"examples"/"pair"
def hashes(root):return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
EXPECTED=hashes(ORIGINAL)

def move_component(index,delta):
    from pcb_review import inspect_project
    p=inspect_project(index)[2]
    lines=p.read_text(encoding="utf-8-sig").splitlines()
    active=False;changed=False
    for n,l in enumerate(lines):
        if "||" not in l:continue
        header,body=l.split("||",1);h=json.loads(header)
        if h["type"]=="DOCHEAD":
            active=json.loads(body.rstrip("|"))["docType"]=="PCB"
        if active and h["type"]=="COMPONENT" and body not in ('""|','|'):
            obj=json.loads(body.rstrip("|"));obj["x"]+=delta
            lines[n]=header+"||"+json.dumps(obj,ensure_ascii=False,separators=(",",":"))+"|"
            changed=True;break
    assert changed
    p.write_text("\n".join(lines)+"\n",encoding="utf8")
def feedback(kind="retryable_geometry"):
    return {"kind":kind,"source_stage":"layout","message":"synthetic QA targeted feedback; never an approval","refs":["J1"],"nets":["TX"],"metrics":{"gap_mm":8.0}}
class ControlFlow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="mock-flow-",dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name);self.source=self.dir/"source";shutil.copytree(ORIGINAL,self.source)
        self.index=self.source/"pair.eprj3";self.start=hashes(self.source)
        self.policy=self.dir/"policy.json";self.policy.write_text(json.dumps(dict(width_mil=10,clearance_mil=8,ground_nets=["GND"],route_engine="local",power_copper_plan=[]),ensure_ascii=False),encoding="utf8")
        self.out=self.dir/"run";self.out.mkdir()
    def verify_source(self):
        self.assertEqual(hashes(self.source),self.start)
        self.assertEqual(hashes(ORIGINAL),EXPECTED)
    def execute(self,handler):
        import skill_pipeline as sp, layout_skill as ls, skill_study_evidence as study
        raw=sp.importlib.import_module
        calls=[]
        def stage(index,ctx):
            calls.append((index,copy.deepcopy(ctx.get("iteration_feedback")),ctx.get("iteration_index")))
            if len(calls)>10:raise RuntimeError("QA failsafe: unbounded blind retry")
            return handler(index,ctx,len(calls))
        def imp(name,*a,**kw):
            if name=="skill_layout_stage":return types.SimpleNamespace(run=stage)
            if name in ("skill_route_stage","skill_copper_stage","skill_finish_stage","skill_release_stage"):
                raise RuntimeError("QA test attempted unsupported mock downstream")
            return raw(name,*a,**kw)
        # Only prove control-flow, authorization/binding, and candidate preservation.
        # Native/EDA evidence is mocked because this test intentionally constructs failing geometry.
        with contextlib.ExitStack() as ex:
            for obj,name,f in [
                (sp,"native_run",lambda *a,**k:{"native_authority":{}}),
                (sp,"require_current",lambda *a,**k:{"matched_pins":4}),
                (sp,"summarize",lambda *a,**k:{"schematic":{},"pcb":{}}),
                (sp,"saved_identity",lambda p:("mock-id",{})),
                (ls,"snapshot",lambda:{"qa_mock":True}),
                (ls,"prepare",lambda *a,**k:{"qa_mock":True}),
                (ls,"placement",lambda *a,**k:{"qa_mock":True}),
                (study,"capture",lambda *a,**k:{"id":"qa_mock"}),
                (study,"unchanged",lambda *a,**k:None),
                (study,"stage_reference",lambda *a,**k:{"qa_mock":True}),
                (sp.importlib,"import_module",imp),
            ]:ex.enter_context(patch.object(obj,name,f))
            r=sp.execute(self.index,self.out,self.policy)
        self.verify_source()
        self.assertFalse(r["release_ready"]);self.assertFalse(r["published"])
        self.assertNotEqual(r["state"],"ready_for_user_review")
        self.assertNotIn("QA failsafe",json.dumps(r,ensure_ascii=False))
        self.assertEqual(sum(x["status"]=="passed" for x in r["stages"]),r["stage_pass_count"])
        return r,calls
    def test_engineering_blocker_no_blind_retry(self):
        def step(p,c,n):
            return dict(status="blocked",issues=["missing verified current"],evidence={"mock":True},candidate_index=p,feedback=[feedback("engineering_blocker")])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),1,[(x[2],str(x[0])) for x in calls])
    def test_feedback_reaches_fresh_restart_and_stops_on_evidence(self):
        def step(p,c,n):
            # Fresh source, not already-mutated candidate.
            self.assertEqual(hashes(p.parent),self.start)
            if n==1:
                move_component(p,1.0)
                return dict(status="blocked",issues=["mock geometry"],evidence={"mock":True},candidate_index=p,feedback=[feedback()])
            self.assertTrue(c.get("iteration_feedback"))
            self.assertIn("J1",json.dumps(c["iteration_feedback"]))
            move_component(p,2.0)
            return dict(status="blocked",issues=["mock missing actual reference visual evidence"],evidence={"mock":True},candidate_index=p,feedback=[feedback("evidence_blocker")])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),2)
        self.assertEqual(len(r["rounds"]),2)
        self.assertNotEqual(calls[0][0],calls[1][0])
    def test_duplicate_geometry_terminates(self):
        def step(p,c,n):
            move_component(p,1.0)
            return dict(status="blocked",issues=["mock geometry repeats"],evidence={"mock":True},candidate_index=p,feedback=[feedback()])
        r,calls=self.execute(step)
        self.assertGreaterEqual(len(calls),2)
        self.assertLess(len(calls),8)
        self.assertGreaterEqual(len(r["rounds"]),2)
    def test_json_equivalent_policy_coordinates_preserve_scope(self):
        policy=json.loads(self.policy.read_text(encoding="utf8"))
        policy["route_probe"]=[{"path_mil":[[1.0,2.0],[3.0,4.0]]}]
        self.policy.write_text(json.dumps(policy),encoding="utf8")
        def step(p,c,n):
            # Native geometry points can be tuples; same JSON scope must not be rejected.
            return dict(status="blocked",issues=["fixture remains blocked"],
                        evidence={"mock":True},candidate_index=p,
                        policy_updates={"route_probe":[{"path_mil":[(1.0,2.0),(3.0,4.0)]}]},
                        feedback=[feedback("engineering_blocker")])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),1)
        self.assertEqual(r["stages"][-1]["issues"],["fixture remains blocked"])
        self.assertFalse(r["release_ready"])

    def test_json_changed_policy_coordinates_still_rejected(self):
        policy=json.loads(self.policy.read_text(encoding="utf8"))
        policy["route_probe"]=[{"path_mil":[[1.0,2.0],[3.0,4.0]]}]
        self.policy.write_text(json.dumps(policy),encoding="utf8")
        def step(p,c,n):
            return dict(status="blocked",issues=["fixture remains blocked"],
                        evidence={"mock":True},candidate_index=p,
                        policy_updates={"route_probe":[{"path_mil":[(1.0,2.0),(5.0,4.0)]}]},
                        feedback=[feedback("engineering_blocker")])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),1)
        self.assertIn("route_probe",str(r["stages"][-1]["issues"]))
        self.assertNotEqual(r["stages"][-1]["issues"],["fixture remains blocked"])
        self.assertFalse(r["release_ready"])

    def test_geometry_signature_content_not_path(self):
        import skill_pipeline as sp
        b=self.dir/"copy";shutil.copytree(self.source,b)
        p=b/self.index.name
        first=sp.geometry_signature(self.index);second=sp.geometry_signature(p)
        self.assertEqual(first,second)
        move_component(p,3.0)
        self.assertNotEqual(first,sp.geometry_signature(p))
        self.verify_source()

    def test_unknown_refs_nets_wrong_stage_and_nan_reject(self):
        import skill_pipeline as sp
        base=feedback()
        for bad in (dict(base,refs=["ZZZ999"]),dict(base,nets=["fake_rail"]),dict(base,source_stage="finish"),dict(base,metrics={"distance":float("nan")}),dict(base,kind="approved")):
            with self.subTest(bad=bad):
                with self.assertRaises((ValueError,TypeError)):
                    sp.normalize_feedback("layout",{"status":"blocked","issues":["fixture"],"feedback":[bad]}, {}, {"J1"}, {"TX"})
        clean=sp.normalize_feedback("layout",{"status":"blocked","issues":["fixture"],"feedback":[base,base]}, {}, {"J1"}, {"TX"})
        self.assertEqual(len(clean),1)
        default=sp.normalize_feedback("layout",{"status":"blocked","issues":[]}, {}, {"J1"}, {"TX"})
        self.assertEqual(default[0]["kind"],"evidence_blocker")
    def test_nonmaterial_improvement_stops(self):
        import skill_pipeline as sp
        self.assertFalse(sp.material_improvement((0,0,1,99.99),(0,0,1,100)))
        self.assertTrue(sp.material_improvement((0,0,1,99),(0,0,1,100)))
        self.assertTrue(sp.material_improvement((-1,0,9,999),(0,0,1,1)))
        def step(p,c,n):
            move_component(p,float(n))
            return dict(status="blocked",issues=["mock geometry no objective improvement"],evidence={"mock":True},candidate_index=p,feedback=[feedback()])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),4)
    def test_mixed_retry_and_engineering_blocker_stops(self):
        def step(p,c,n):
            return dict(status="blocked",issues=["geometry plus unknown current"],evidence={"mock":True},candidate_index=p,feedback=[feedback(),feedback("engineering_blocker")])
        r,calls=self.execute(step)
        self.assertEqual(len(calls),1)

    def test_copper_and_finish_scope_disallow_unlisted_changes(self):
        import skill_pipeline as sp
        a=[("REGION","r1",{"flags":[5]}),("POUR","p1",{"netName":"GND"}),
           ("POURED","p1c",{"pourFill":[1]}),("LINE","e1",{"netName":"GND","width":10})]
        tear=("TEARDROP","t1",{"netName":"GND","layerId":1,"path":[1,2,"L",3,4]})
        extra_region=("REGION","r2",{"flags":[3,5]})
        def gate(stage,b,evidence=None):
            with patch.object(sp,"read",return_value={"parts":{"U1":{}}}),patch.object(sp,"records",side_effect=lambda f,k:iter(a if f=="old" else b)):
                return sp.protected_scope(stage,"old","new","idx1","idx2",evidence=evidence)
        gate("finish",a)
        gate("finish",a+[tear],{"teardrop_created":[{"id":"t1","body":tear[2],"actual_added_mm2":.02}]})
        gate("copper",a+[extra_region],{"keepout_created":[{"id":"r2","native_sha256":sp.digest(extra_region[2])}]})
        bad_region=[("REGION","r1",{"flags":[3]}),*a[1:]]
        bad_fill=a+[("FILL","f1",{"netName":"TX"})]
        changed_cache=copy.deepcopy(a);changed_cache[2]=("POURED","p1c",{"pourFill":[2]})
        wrong_proof={"teardrop_created":[{"id":"t1","body":tear[2],"actual_added_mm2":0}]}
        for stage,b,e in (
           ("finish",bad_region,{}),("copper",bad_region,{}),
           ("finish",bad_fill,{}),("finish",a+[tear],{}),
           ("finish",a+[tear],wrong_proof),
           ("finish",changed_cache,{}),
           ("copper",a+[extra_region],{}),
           ("copper",a+[extra_region],{"keepout_created":[{"id":"r2","native_sha256":"0"*64}]}),
           ("finish",changed_cache,{"teardrop_repour":[{"id":"p1c","before_sha256":sp.digest(a[2][2]),"after_sha256":sp.digest(changed_cache[2][2])}]}),
        ):
            with self.subTest(stage=stage,payload=b,evidence=e):
                with self.assertRaises((ValueError,KeyError,TypeError)):
                    gate(stage,b,e)

    def test_all_mock_geometric_stages_cannot_override_evidence_blocker(self):
        import skill_pipeline as sp, layout_skill as ls, skill_study_evidence as study
        raw=sp.importlib.import_module
        calls=[]
        def imp(name,*a,**kw):
            if name.startswith("skill_") and name.endswith("_stage"):
                key=name[len("skill_"):-len("_stage")]
                def runner(index,ctx):
                    calls.append(key)
                    fb=[feedback("evidence_blocker")] if key=="layout" else []
                    return dict(status="passed",issues=[],evidence={"mock_geometry_only":True},candidate_index=index,feedback=fb)
                return types.SimpleNamespace(run=runner)
            return raw(name,*a,**kw)
        # This intentionally mocked fixture only tests final control flow. It is
        # not native or electrical proof. No physical board is modified.
        synthetic=[("LINE","e1",{"netName":"GND"}),("POUR","p1",{"netName":"GND"}),("POURED",'["POURED","p1"]',{"pourFill":[1]})]
        with contextlib.ExitStack() as ex:
            for obj,name,f in [
                (sp,"native_run",lambda *a,**k:{"native_authority":{}}),
                (sp,"require_current",lambda *a,**k:{"matched_pins":4}),
                (sp,"summarize",lambda *a,**k:{"schematic":{},"pcb":{}}),
                (sp,"saved_identity",lambda p:("mock-id",{})),
                (sp,"require_pair",lambda *a,**k:{}),
                (sp,"require_candidate_drc",lambda *a,**k:{"mock":True}),
                (sp,"validate",lambda *a,**k:{"passed":True}),
                (sp,"records",lambda *a,**k:iter(synthetic)),
                (sp,"evidence_gate",lambda *a,**k:None),
                (ls,"snapshot",lambda:{"qa_mock":True}),
                (ls,"prepare",lambda *a,**k:{"qa_mock":True}),
                (ls,"placement",lambda *a,**k:{"qa_mock":True}),
                (study,"capture",lambda *a,**k:{"id":"qa_mock"}),
                (study,"unchanged",lambda *a,**k:None),
                (study,"stage_reference",lambda *a,**k:{"qa_mock":True}),
                (sp.importlib,"import_module",imp),
            ]:ex.enter_context(patch.object(obj,name,f))
            r=sp.execute(self.index,self.out,self.policy)
        self.verify_source()
        self.assertEqual(calls,["layout","route","copper","finish","release"])
        self.assertEqual(r["state"],"needs_review")
        self.assertFalse(r["release_ready"]);self.assertFalse(r["published"])
        self.assertEqual(r["stage_pass_count"],6)
        self.assertEqual(len(r["rounds"]),1)

def main():
    p=argparse.ArgumentParser();p.add_argument("--app",type=Path,required=True);args=p.parse_args()
    sys.path.insert(0,str(args.app.resolve()))
    return not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ControlFlow)).wasSuccessful()
if __name__=="__main__":raise SystemExit(main())
