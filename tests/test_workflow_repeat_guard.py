"""Synthetic archive and binding regressions. Never manufacturing evidence."""
import copy,hashlib,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import workflow_repeat_guard as w

def sha_bytes(b):return hashlib.sha256(b).hexdigest()
class RepeatCapture(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).parent/".artifacts";root.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve();self.pad_id={"J1":{"pins":{"1":"VIN","2":"GND"}}}
        bindings={}
        for n in ("layout","route","copper/CopperCandidate"):
            p=base/n/"board.eprj3";p.parent.mkdir(parents=True);p.write_text("synthetic",encoding="utf8");bindings[p]={p.name:sha_bytes(str(n).encode())}
        lp=base/"layout/board.eprj3";rp=base/"route/board.eprj3";cp=base/"copper/CopperCandidate/board.eprj3"
        g=base/"copper/actual-cam.zip"; members={"Gerber_TopLayer.GTL":b"synthetic top","Gerber_BottomLayer.GBL":b"synthetic bottom","FlyingProbeTesting.json":b"{}"}
        with zipfile.ZipFile(g,"w") as z:
            for k,v in members.items():z.writestr(k,v)
        l=dict(layout_plan_sha256="1"*64,policy_sha256="2"*64,engine_sha256="3"*64,pad_identity_sha256=w._digest(self.pad_id))
        l["key"]=w._digest(l);self.key=l["key"]
        row=dict(status="retryable_geometry",neck_supported=False,net="VIN")
        ev=dict(input_binding=bindings[rp],candidate_binding=bindings[cp],repeat_copper_policy_sha256=l["policy_sha256"],repeat_copper_engine_sha256=l["engine_sha256"],
            post_gerber=dict(path=str(g),sha256=sha_bytes(g.read_bytes()),files={k:dict(bytes=len(v),sha256=sha_bytes(v)) for k,v in members.items()}),
            native_operation=dict(saved=True,rebuilt=2),session_identity_proof=dict(all_other_raw_fields_equal=True),post_native_netlist={"synthetic":True},
            post_drc=dict(state="passed",totalCount=0,failedItems=0,violations=[]),post_ratlines=dict(total=0,items=[],hasMore=False),
            cam={"after":dict(shorts=[],splits={},ground_root_count=1,probe_pins=2,orphan_area_mm2={"1":0.,"2":0.},power_regions=[row])},geometry_feedback=[row])
        self.stages=[dict(stage="layout",status="passed",candidate=str(lp),output_binding=bindings[lp],evidence=dict(repeat_copper_input=l)),
            dict(stage="route",status="passed",candidate=str(rp),output_binding=bindings[rp]),
            dict(stage="copper",status="needs_review",candidate=str(cp),input_binding=bindings[rp],output_binding=bindings[cp],evidence=ev,feedback=[dict(kind="retryable_geometry",message="Actual CAM power neck/keepout synthetic fixture")])]
        for obj,name,f in [(w,"binding",lambda p:bindings[p]),(w,"saved_identity",lambda p:(self.pad_id,{}))]:
            ctx=patch.object(obj,name,f);ctx.start();self.addCleanup(ctx.stop)
    def mutate(self,fn):
        r=copy.deepcopy(self.stages);fn(r);return w.captured_copper_blocker(r)
    def test_positive_skip_key(self):self.assertEqual(w.captured_copper_blocker(self.stages),self.key)
    def test_no_actual_failure_rejected(self):self.assertIsNone(self.mutate(lambda r:r[2]["evidence"].update(geometry_feedback=[])))
    def test_wrong_archive_member_hash_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"]["post_gerber"]["files"]["Gerber_TopLayer.GTL"].update(sha256="9"*64)))
    def test_wrong_archive_member_size_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"]["post_gerber"]["files"]["Gerber_TopLayer.GTL"].update(bytes=999)))
    def test_missing_orphan_layer_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"]["cam"]["after"].update(orphan_area_mm2={})))
    def test_mismatched_strategy_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"].update(repeat_copper_policy_sha256="9"*64)))
    def test_mismatched_engine_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"].update(repeat_copper_engine_sha256="9"*64)))
    def test_wrong_pad_rejected(self):
        def change(r):
            l=r[0]["evidence"]["repeat_copper_input"];l["pad_identity_sha256"]="9"*64;l["key"]=w._digest({k:v for k,v in l.items() if k!="key"})
        self.assertIsNone(self.mutate(change))
    def test_native_failure_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"]["post_drc"].update(totalCount=1)))
    def test_not_clean_ratlines_rejected(self):
        self.assertIsNone(self.mutate(lambda r:r[2]["evidence"]["post_ratlines"].update(total=1)))
    def test_approved_copper_is_not_captured_blocker(self):
        self.assertIsNone(self.mutate(lambda r:r[2].update(status="passed")))
    def test_missing_engine_disables_skip_not_pipeline(self):
        import skill_pipeline as sp
        with patch.object(sp,"layout_plan_signature",return_value="a"*64),patch.object(sp,"copper_repeat_engine_sha256",return_value=None):
            self.assertIsNone(sp.copper_repeat_input({},Path("not-a-real-pcb"),{}))
    def test_mechanical_dependency_changes_engine_or_disables_skip(self):
        import skill_pipeline as sp, importlib.util
        from types import SimpleNamespace
        original = importlib.util.find_spec
        def fake_spec(name):
            return SimpleNamespace(origin=str(Path('synthetic')/(name+'.py')))
        def missing_spec(name):
            return None if name=='static_mechanical' else fake_spec(name)
        def hash_version(path):
            return sha_bytes(path.name.encode())
        def changed(path):
            return '9'*64 if path.name=='static_mechanical.py' else hash_version(path)
        with patch.object(importlib.util,'find_spec',side_effect=fake_spec):
            with patch.object(sp,'file_sha',side_effect=hash_version): first=sp.copper_repeat_engine_sha256()
            with patch.object(sp,'file_sha',side_effect=changed): second=sp.copper_repeat_engine_sha256()
        self.assertIsNotNone(first); self.assertIsNotNone(second); self.assertNotEqual(first,second)
        with patch.object(importlib.util,'find_spec',side_effect=missing_spec),patch.object(sp,'file_sha',side_effect=hash_version):
            self.assertIsNone(sp.copper_repeat_engine_sha256())
    def test_power_repour_dependency_content_changes_repeat_fingerprint(self):
        import skill_pipeline as sp, importlib.util
        from types import SimpleNamespace
        source=Path(__file__).resolve().parents[1]/'app'/'power_repour_binding.py'
        # Real byte-content hashing on an isolated temporary copy; never
        # change the checked-out helper or pretend to run an EDA engine.
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent/'.artifacts') as directory:
            fixture=Path(directory)/source.name
            fixture.write_bytes(source.read_bytes())
            def fake_spec(name):
                return SimpleNamespace(origin=str(fixture if name=='power_repour_binding' else Path('synthetic')/(name+'.py')))
            def hash_version(path):
                return sha_bytes(path.read_bytes()) if path==fixture else sha_bytes(path.name.encode())
            with patch.object(importlib.util,'find_spec',side_effect=fake_spec),patch.object(sp,'file_sha',side_effect=hash_version):
                first=sp.copper_repeat_engine_sha256()
                fixture.write_bytes(fixture.read_bytes()+b"\n# synthetic dependency revision\n")
                second=sp.copper_repeat_engine_sha256()
            self.assertIsNotNone(first);self.assertIsNotNone(second);self.assertNotEqual(first,second)
            self.assertEqual(source.read_bytes(),fixture.read_bytes().split(b"\n# synthetic dependency revision\n")[0])
            def missing_spec(name):
                return None if name=='power_repour_binding' else fake_spec(name)
            with patch.object(importlib.util,'find_spec',side_effect=missing_spec),patch.object(sp,'file_sha',side_effect=hash_version):
                self.assertIsNone(sp.copper_repeat_engine_sha256())
    def _finish_module_content_binds_completed_repeat_engine_key(self, name):
        import skill_pipeline as sp, importlib.util
        from types import SimpleNamespace
        source=Path(__file__).resolve().parents[1]/'app'/(name+'.py')
        original=source.read_bytes()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent/'.artifacts') as folder:
            fixture=Path(folder)/source.name
            missing=Path(folder)/('absent-'+source.name)
            fixture.write_bytes(original)
            def fake_spec(module):
                return SimpleNamespace(origin=str(fixture if module==name else Path('synthetic')/(module+'.py')))
            def hash_version(path):
                return sha_bytes(path.read_bytes()) if path in (fixture,missing) else sha_bytes(path.name.encode())
            with patch.object(importlib.util,'find_spec',side_effect=fake_spec),patch.object(sp,'file_sha',side_effect=hash_version):
                first=sp.copper_repeat_engine_sha256()
                fixture.write_bytes(original+b"\n# independent synthetic finish dependency revision\n")
                second=sp.copper_repeat_engine_sha256()
            self.assertIsNotNone(first);self.assertIsNotNone(second);self.assertNotEqual(first,second)
            self.assertEqual(source.read_bytes(),original)
            def absent_file(module):
                return SimpleNamespace(origin=str(missing)) if module==name else fake_spec(module)
            def absent_spec(module):
                return None if module==name else fake_spec(module)
            for resolver in (absent_file,absent_spec):
                with patch.object(importlib.util,'find_spec',side_effect=resolver),patch.object(sp,'file_sha',side_effect=hash_version):
                    self.assertIsNone(sp.copper_repeat_engine_sha256())

    def test_finish_stage_change_or_missing_disables_completed_repeat_reuse(self):
        self._finish_module_content_binds_completed_repeat_engine_key('skill_finish_stage')

    def test_finish_exec_change_or_missing_disables_completed_repeat_reuse(self):
        self._finish_module_content_binds_completed_repeat_engine_key('skill_finish_exec')

    def test_silk_owner_change_or_missing_disables_completed_repeat_reuse(self):
        self._finish_module_content_binds_completed_repeat_engine_key('silk_owner_planning')
if __name__=="__main__":unittest.main(verbosity=2)
