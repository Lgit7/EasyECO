"""Synthetic control-flow/capture consistency only, never native board approval."""
import copy, json, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
from native_authority import _hash
from native_drc import summarize
from import_changes_diagnostic import diagnose
from transaction import binding
from pcb_review import inspect_project
from inherited_import_gate import verify, HOLD

def captures(p):
    def export(device):
        return json.dumps({'version':'2.0.0','projectId':p,'components':{
            'unit':{'props':{'Designator':'R1','Unique ID':'unit','Device':device,
                             'Name':'synthetic','Footprint':'package'},
                    'pinInfoMap':{'1':{'number':'1','net':'SIG'}}}},'designRule':{}})
    return dict(source=export('symbol'),layout=export('footprint'))

def finding():
    return dict(ruleName='Import Changes',errorType='Netlist Error',layerIds=[],
                position={'x':0,'y':0},obj1='',obj1Type='Schematic Netlist',
                obj2Type='PCB Netlist',explanation='synthetic finding',globalIndex='err0')

def raw_results(more=()):
    records=[finding(),*more]
    return dict(sch=[dict(type='warn',rule='ATTRMATCHCODE',primitives=[{'primitiveId':'synthetic'}])],
                pcb=dict(state='failed',failedItems=0,totalCount=len(records),
                         violations=records,groups=[{'synthetic':True}]))

def report(index,c,more=()):
    d=binding(index)
    proof={'kind':'fresh native JLCEDA connectivity only','passed':True,
           'project_id':(json.loads(c['source'])if isinstance(c['source'],str)else c['source'])['projectId'],'schematic_parts':1,'pcb_parts':1,
           'matched_pins':1,'nets':1,'differences':[],'by_field':{},
           'mapping_sha256':'a'*64,'schematic_export_sha256':_hash(c['source']),
           'pcb_export_sha256':_hash(c['layout']),'documents':{'board':'synthetic','pages':['p']},
           'tool':{'cli_sha256':'b'*64,'cli_path':'synthetic','bridge_version':'synthetic','verified':True},
           'design_files':d,'reopened_files':d,'original_source':{'synthetic':True}}
    out=dict(design_files=d,reopened_files=d,changed_on_open=[],documents=proof['documents'],
             results=raw_results(more),native_authority=proof,
             readback=dict(pcb_equal=True,schematic_equal=True,bom_equal=True),
             netlists={k:proof[k] for k in ('schematic_parts','pcb_parts','matched_pins','differences','by_field')})
    out['import_changes_diagnostic']=diagnose(c['source'],c['layout'],out['results'],proof)
    return out

class InheritedGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=Path(self.tmp.name)
        for name in ('reference','neutral'):
            shutil.copytree(ROOT/'examples/pair',p/name)
        self.a=p/'reference/pair.eprj3';self.b=p/'neutral/pair.eprj3'
        board=inspect_project(self.b)[2]
        # Byte-changing but structurally valid saved PCB fixture; no private board.
        board.write_bytes(board.read_bytes()+b'\n')
        self.ac=captures('old');self.bc=captures('new')
        self.ar=report(self.a,self.ac)
        self.br=report(self.b,self.bc,[{'errorType':'No Connection','ruleName':'synthetic open'}])
        self.af=binding(self.a);self.bf=binding(self.b)
        # Only the external authority boundary is mocked; gate comparisons below
        # operate on actual saved files and structured synthetic checker results.
        self.patches=[
            patch('inherited_import_gate.require_current',side_effect=lambda p,proof,**kw:proof),
            patch('inherited_import_gate.reconcile',side_effect=lambda p,*a,**kw:
                  {k:v for k,v in (self.ar if p==self.a else self.br)['native_authority'].items()
                   if k not in ('documents','tool','design_files','reopened_files','original_source')}),
            patch('inherited_import_gate.saved_identity',return_value=({'R1':{'pins':{'1':'SIG'}}},{}))]
        for item in self.patches:item.start();self.addCleanup(item.stop)
    def run_gate(self):
        return verify(self.a,self.b,self.ar,self.br,self.ac,self.bc,original_files=self.af,
                      current_files=self.bf,session_id='synthetic-session',policy_sha256='c'*64)
    def test_exact_inherited_only_is_diagnostic_not_pass(self):
        v=self.run_gate()
        self.assertEqual(v['state'],'needs_review');self.assertIs(v['diagnostic_only'],True)
        self.assertFalse(v['release_ready']);self.assertFalse(v['manufacturing_approval'])
        self.assertEqual(v['original_pcb_findings'],self.ar['results']['pcb']['violations'])
        self.assertEqual(v['current_pcb_findings'],self.br['results']['pcb']['violations'])
        self.assertEqual(v['original_schematic_findings'],self.ar['results']['sch'])
        self.assertEqual(v['current_schematic_findings'],self.br['results']['sch'])
        self.assertEqual(v['current_binding'],self.bf)
        self.assertFalse(summarize(self.br)['clean'])
        self.assertIn('HOLD',HOLD)
    def test_actual_raw_native_json_object_return_also_supported(self):
        self.ac={k:json.loads(v) for k,v in self.ac.items()}
        self.bc={k:json.loads(v) for k,v in self.bc.items()}
        self.ar=report(self.a,self.ac)
        self.br=report(self.b,self.bc,[{'errorType':'No Connection','ruleName':'synthetic open'}])
        self.assertEqual(self.run_gate()['state'],'needs_review')
    def test_new_warn_and_nonopen_pcb_or_changed_finding_rejected(self):
        for mut in ('new_warn','changed_warn','new_pcb','other_netlist','multiple','changed_object','missing_hit','old_open'):
            with self.subTest(mut=mut):
                a,b=copy.deepcopy(self.ar),copy.deepcopy(self.br)
                if mut=='new_warn':self.br['results']['sch'].append({'rule':'NEW','type':'warn'})
                elif mut=='changed_warn':self.br['results']['sch'][0]['primitives'][0]['primitiveId']='changed'
                elif mut=='new_pcb':self.br['results']['pcb']['violations'].append({'errorType':'Safe Spacing'})
                elif mut=='other_netlist':self.br['results']['pcb']['violations'][0]['ruleName']='Other'
                elif mut=='multiple':self.br['results']['pcb']['violations'].append(finding())
                elif mut=='changed_object':self.br['results']['pcb']['violations'][0]['obj1']='changed'
                elif mut=='missing_hit':self.br['results']['pcb']['violations'].pop(0)
                elif mut=='old_open':self.ar['results']['pcb']['violations'].append({'errorType':'No Connection'})
                for rr in (self.ar,self.br):rr['results']['pcb']['totalCount']=len(rr['results']['pcb']['violations'])
                with self.assertRaises(ValueError):self.run_gate()
                self.ar,self.br=a,b
    def test_missing_or_mismatched_proof_or_source_fails_closed(self):
        for mut in ('capture','readback','report_binding','schema','tool','report_diagnosis','raw_properties','proof_mapping','actual_file_change','missing_authority'):
            with self.subTest(mut=mut):
                a,b,c=copy.deepcopy(self.ar),copy.deepcopy(self.br),copy.deepcopy(self.bc)
                board=inspect_project(self.b)[2];before=board.read_bytes()
                if mut=='capture':self.bc.pop('layout')
                elif mut=='readback':self.br['readback']['pcb_equal']=False
                elif mut=='report_binding':self.br['reopened_files']={}
                elif mut=='schema':self.br['results']['pcb']['groups']=[]
                elif mut=='tool':self.br['native_authority']['tool']['bridge_version']='different'
                elif mut=='report_diagnosis':self.br['import_changes_diagnostic']['state']='fabricated'
                elif mut=='raw_properties':
                    v=json.loads(self.bc['layout']);v['components']['unit']['props']['Name']='different'
                    self.bc['layout']=json.dumps(v);self.br['native_authority']['pcb_export_sha256']=_hash(self.bc['layout'])
                elif mut=='proof_mapping':self.br['native_authority']['mapping_sha256']='d'*64
                elif mut=='actual_file_change':board.write_bytes(before+b'\n')
                elif mut=='missing_authority':self.br.pop('native_authority')
                try:
                    with self.assertRaises(ValueError):self.run_gate()
                finally:
                    board.write_bytes(before);self.ar,self.br,self.bc=a,b,c

    def test_pipeline_explicit_opt_in_and_unchanged_default(self):
        import contextlib,types
        import skill_pipeline as sp, layout_skill as ls, skill_study_evidence as study
        import precision_cam_scope as precision
        path=Path(self.tmp.name)
        policy=path/'policy.json'
        policy.write_text(json.dumps(dict(width_mil=10,clearance_mil=8,ground_nets=["GND"],
                     route_engine="local",power_copper_plan=[])),encoding='utf8')
        calls=[];stage_calls=[]
        imp=sp.importlib.import_module
        def native(p,**kw):
            calls.append((p,kw.get("original_source"),"export_capture" in kw))
            if "export_capture" in kw:kw["export_capture"].update(self.ac if p==self.a else self.bc)
            return copy.deepcopy(self.ar if p==self.a else self.br)
        def layout(p,context):
            stage_calls.append(context["diagnostic"])
            return dict(status="blocked",issues=["synthetic geometric HOLD"],evidence={},candidate_index=p,
                   feedback=[dict(kind="engineering_blocker",source_stage="layout",
                                  message="synthetic geometry blocked",refs=[],nets=[],metrics={})])
        def import_module(n,*a,**kw):
            return types.SimpleNamespace(run=layout) if n=="skill_layout_stage" else imp(n,*a,**kw)
        with contextlib.ExitStack() as ex:
            for obj,name,f in [
              (sp,"native_run",native),
              (sp,"require_current",lambda *a,**kw:self.br["native_authority"]),
              (sp,"saved_identity",lambda p:({"R1":{"pins":{"1":"SIG"}}},{})),
              (ls,"snapshot",lambda:{"test":True}),
              (ls,"prepare",lambda *a,**kw:{"test":True}),
              (study,"capture",lambda *a,**kw:{"test":True}),
              (study,"unchanged",lambda *a,**kw:None),
              (study,"stage_reference",lambda *a,**kw:{"test":True}),
              (precision,"choose",lambda *a,**kw:{"status":"not_selected","scope_sha256":"a"*64}),
              (sp.importlib,"import_module",import_module),
            ]:ex.enter_context(patch.object(obj,name,f))
            default=path/'default';default.mkdir()
            r=sp.execute(self.b,default,policy)
            self.assertEqual(r["state"],"blocked")
            self.assertEqual(r["stages"][0]["stage"],"preflight")
            self.assertNotIn("inherited_import_changes_diagnostic",r)
            self.assertEqual(calls,[(self.b,self.b,False)])
            self.assertEqual(stage_calls,[])
            forbidden=path/'forbidden';forbidden.mkdir()
            with self.assertRaises(ValueError):
                sp.execute(self.b,forbidden,policy,diagnostic_inherited_import_changes=self.a)
            self.assertEqual(len(calls),1)
            # Production entry obtains both reports directly in this invocation.
            # This test's native boundary is explicitly synthetic.
            authorized=path/'authorized';authorized.mkdir()
            r=sp.execute(self.b,authorized,policy,diagnostic=True,diagnostic_inherited_import_changes=self.a)
            self.assertEqual(calls[1:],[(self.b,self.b,True),(self.a,self.a,True)])
            self.assertEqual(r["stages"][0]["status"],"needs_review")
            self.assertEqual(stage_calls,[True])
            self.assertTrue(r["diagnostic"])
            self.assertNotEqual(r["state"],"ready_for_user_review")
            self.assertFalse(r["release_ready"]);self.assertFalse(r["published"])
            self.assertIn(HOLD,r["issues"])
            pre=Path(r["inherited_import_changes_diagnostic"]["receipt"])
            self.assertTrue(pre.is_file())
            self.assertEqual(json.loads(pre.read_text("utf8"))["current_native_summary"]["pcb"],
                             {"Netlist Error":1,"No Connection":1})
            self.assertEqual(binding(self.a),self.af);self.assertEqual(binding(self.b),self.bf)

if __name__=='__main__':unittest.main()
