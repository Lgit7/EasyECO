"""Synthetic native-import diagnostics; no real project or external native calls."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from import_changes_diagnostic import diagnose
from native_authority import _hash
import native_drc as nd
import native_authority as na

def raw(device='symbol-device',net='GND'):
    return {'version':'2.0.0','projectId':'synthetic-project','components':{'id1':{'props':{'Designator':'R1','Unique ID':'id1','Device':device,'Name':'100nF','Footprint':'synthetic-footprint'},'pinInfoMap':{'1':{'number':'1','net':net},'2':{'number':'2','net':'VIN'}}}}}
def authority(s,p):
    return {'passed':True,'kind':'fresh native JLCEDA connectivity only','project_id':s['projectId'],'schematic_parts':1,'pcb_parts':1,'matched_pins':2,'differences':[],'by_field':{},'schematic_export_sha256':_hash(s),'pcb_export_sha256':_hash(p)}
def drc(import_error=True):
    hit={'errorType':'Netlist Error','ruleName':'Import Changes','explanation':'synthetic fixture'}
    return {'sch':[{'rule':'ATTRMATCHCODE','type':'warn','primitives':[]}],'pcb':{'state':'failed' if import_error else 'passed','totalCount':1 if import_error else 0,'failedItems':0,'violations':[hit] if import_error else []}}
class Diagnostic(unittest.TestCase):
    def setUp(self):self.s=raw();self.p=raw('footprint-device');self.a=authority(self.s,self.p);self.r=drc()
    def assertBlocked(self,v): self.assertEqual(v['state'],'not_diagnosed');self.assertFalse(v['release_ready'])
    def test_observed_not_causal_nor_approved(self):
        z=diagnose(self.s,self.p,self.r,self.a);self.assertEqual(z['state'],'native_import_changes_observed');self.assertEqual(z['property_difference_counts'],{'Device':1});self.assertTrue(z['all_actual_pin_nets_and_ref_equal']);self.assertFalse(z['release_ready']);self.assertIn('not proof',z['scope'])
    def test_real_error_even_no_device_diff(self):
        z=diagnose(self.s,self.s,self.r,authority(self.s,self.s));self.assertEqual(z['state'],'native_import_changes_observed');self.assertNotIn('Device',z['property_difference_counts']);self.assertFalse(z['release_ready'])
    def test_clean_native_not_diagnosed(self):self.assertIsNone(diagnose(self.s,self.p,drc(False),self.a))
    def test_missing_or_malformed_native_result_has_no_import_observation(self):
        for r in (None,{}, {'pcb':{}},{'pcb':{'violations':[None]}}):
            with self.subTest(r=r):self.assertIsNone(diagnose(self.s,self.p,r,self.a))
    def test_non_import_error_ignored(self):
        r=copy.deepcopy(self.r);r['pcb']['violations'][0]['ruleName']='Other';self.assertIsNone(diagnose(self.s,self.p,r,self.a))
    def test_missing_or_false_authority(self):
        for a in (None, dict(self.a,passed=False),dict(self.a,kind='other')):self.assertBlocked(diagnose(self.s,self.p,self.r,a))
    def test_wrong_project_receipt_rejected(self):self.assertBlocked(diagnose(self.s,self.p,self.r,dict(self.a,project_id='other')))
    def test_wrong_counts_and_nonempty_authority_differences_rejected(self):
        for key,value in [('schematic_parts',2),('pcb_parts',0),('matched_pins',3),('matched_pins',True),('differences',[{'net':'wrong'}])]:
            with self.subTest(key=key,value=value):self.assertBlocked(diagnose(self.s,self.p,self.r,dict(self.a,**{key:value})))
    def test_actual_mutation_rejected_by_capture_hash(self):self.assertBlocked(diagnose(self.s,raw('footprint-device','OTHER'),self.r,self.a))
    def test_fresh_hashes_not_enough_if_raw_pair_different(self):
        p=raw('footprint-device','OTHER');self.assertBlocked(diagnose(self.s,p,self.r,authority(self.s,p)))
    def test_two_raw_different_project_ids_rejected(self):
        p=dict(self.p,projectId='other');self.assertBlocked(diagnose(self.s,p,self.r,authority(self.s,p)))
    def test_bad_pin_or_uid_rejected_even_with_hashes(self):
        p=copy.deepcopy(self.p);p['components']['id1']['pinInfoMap']['1']['number']='9';self.assertBlocked(diagnose(self.s,p,self.r,authority(self.s,p)))
        p=copy.deepcopy(self.p);p['components']['id1']['props']['Unique ID']='other';self.assertBlocked(diagnose(self.s,p,self.r,authority(self.s,p)))
    def test_strict_raw_text_hash_preserved(self):
        s=json.dumps(self.s);p=json.dumps(self.p);a=dict(self.a,schematic_export_sha256=_hash(s),pcb_export_sha256=_hash(p));self.assertEqual(diagnose(s,p,self.r,a)['state'],'native_import_changes_observed');self.assertBlocked(diagnose(s,p+' ',self.r,a))
    def exercise_real_python_entry(self,authority_enabled=True,import_error=True):
        # Only the CLI/native build primitives are mocked. The public run() itself
        # must return the same actual DRC result and session cleanup despite diagnostics.
        root=Path(__file__).resolve().parent/'.artifacts';root.mkdir(exist_ok=True);base=Path(tempfile.mkdtemp(dir=root));self.addCleanup(__import__('shutil').rmtree,base);idx=base/'synthetic.eprj3';idx.write_text('{}',encoding='utf8');files={'synthetic.eprj3':'0'*64};board=base/'pcb/board';page=base/'sch/page';authority_value=self.a;result=drc(import_error);calls=[];tmp_factory=tempfile.TemporaryDirectory
        def cli(*args):
            calls.append(args[0]);
            if args[0]=='open':return {'path':args[2],'headless':True,'sessionId':'synthetic-session'}
            if args[0]=='invoke':return {**copy.deepcopy(result),'source':copy.deepcopy(self.s),'layout':copy.deepcopy(self.p)}
            if args[0]=='session':return {}
            raise AssertionError(args)
        audit_result={'summary':{'synthetic':True},'schematic':{}}
        with patch.object(nd,'inspect_project',return_value=(idx,files,board,[page])),patch.object(nd,'uuid',side_effect=lambda p,k:k),patch.object(nd,'copy_project'),patch.object(nd,'binding',return_value=files),patch.object(nd,'cli',side_effect=cli),patch.object(nd,'authority_tool',return_value={'verified':True}),patch.object(nd,'compare_exports',return_value={}),patch.object(nd,'audit',return_value=audit_result),patch.object(nd,'read',return_value={'parts':{}}),patch.object(nd,'inventory',return_value={}),patch.object(na,'build',return_value=authority_value),patch.object(nd.tempfile,'TemporaryDirectory',side_effect=lambda **kw:tmp_factory(dir=base,**kw)):
            capture={};report=nd.run(idx,netlist_authority=authority_enabled,export_capture=capture)
        self.assertEqual(calls,['open','invoke','session']);self.assertEqual(report['results'],result);self.assertEqual(report['design_files'],files);self.assertEqual(capture,{'source':self.s,'layout':self.p});self.assertEqual(idx.read_text(encoding='utf8'),'{}');return report
    def test_actual_entry_retains_real_blocker_and_diagnostic(self):
        report=self.exercise_real_python_entry();self.assertEqual(report['results']['pcb']['totalCount'],1);self.assertEqual(report['import_changes_diagnostic']['state'],'native_import_changes_observed');self.assertFalse(report['import_changes_diagnostic']['release_ready'])
    def test_actual_entry_no_authority_not_diagnosed(self):
        report=self.exercise_real_python_entry(authority_enabled=False);self.assertBlocked(report['import_changes_diagnostic']);self.assertEqual(report['results']['pcb']['totalCount'],1)
    def test_actual_entry_no_real_import_no_diagnostic(self):
        report=self.exercise_real_python_entry(import_error=False);self.assertNotIn('import_changes_diagnostic',report)
if __name__=='__main__':unittest.main(verbosity=2)
