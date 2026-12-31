"""Synthetic stage binding and evidence-transport tests, not real CAM signoff."""
import copy
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box,Polygon
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import skill_finish_exec as finish
import skill_release_stage as release
import skill_copper_stage as copper
from transaction import binding
from skill_finish_stage import sha

class SyntheticCapture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.policy={'ground_nets':['GND'],'critical_nets':['SIGNAL'],'clearance_mil':8}
        self.strict_graph={'issues':{},'component_pad_anchors':2,'actual_plated_drills':1,'native_pth_expected':1,'layers':{'1':2,'2':2}}
        self.graph={'shorts':[],'splits':{},'ground_root_count':1,'components':2,'probe_pins':2,
            'plated_holes':1,'plated_slots':{},'via_count':0,'orphan_area_mm2':{'1':0.,'2':0.},
            'reference_projection':{'SIGNAL':dict(length_mm=4.,opposite_ground_projection_mm=2.,
                uncovered_mm=2.,near_pth_mm=1.75,away_from_pth_mm=.25)}}
        self.a=self.capture('before')
        self.b=self.capture('after')
    def capture(self,name):
        d=self.root/name;d.mkdir();idx=d/'Fixture.eprj3';idx.write_text('{}')
        b=d/'Fixture.epcb2';b.write_text('synthetic '+name)
        native=self.root/(name+'-native');native.mkdir()
        cam=native/'native-gerber.zip';cam.write_bytes(b'synthetic '+name.encode())
        files=binding(idx)
        padmap=[{'ref':'H1','pads':[{'pin':'1'}]},{'ref':'H2','pads':[{'pin':'1'}]}]
        report={'design_files':files,'reopened_files':files,'changed_on_open':[],
                'summary':{'unchanged_readback':True,'clean':False,'schematic':{'warn':1},'pcb':{}},
                'flylines':0,'pad_map_errors':[],
                'results':{'pcb':dict(state='passed',totalCount=0,failedItems=0,violations=[]),'sch':{'warn':1}}}
        (native/'native-component-pad-map.json').write_text(json.dumps(padmap))
        (native/'native-drc.json').write_text(json.dumps(report))
        (native/'native-netlists.json').write_text(json.dumps({'synthetic':True}))
        rc={'design_files':files,'pcb_sha256':sha(b),'gerber_sha256':sha(cam),
          'pad_map_sha256':sha(native/'native-component-pad-map.json'),'netlists_sha256':sha(native/'native-netlists.json'),
          'drc_sha256':sha(native/'native-drc.json'),'component_count':2,'pad_count':2,'flylines':0,
          'gerber_members':['a.GTL','a.GBL','a.GTS','a.GBS','a.GTO','a.GBO','a.GKO','Drill_PTH_Through.DRL']}
        (native/'capture-receipt.json').write_text(json.dumps(rc))
        return idx,b,cam,rc
    def inspected(self,index):
        for i,b,c,r in (self.a,self.b):
            if Path(index)==i:return i,binding(i),b,[]
        raise ValueError('unexpected synthetic index')
    def strict(self,cap):
        i,b,c,r=cap
        return dict(self.strict_graph,pcb_sha256=r['pcb_sha256'],gerber_sha256=r['gerber_sha256'])
    def invoke(self,cap=None,graph=None,strict=None,receipt=None,archive=None,capture_directory=None,stage_directory=None):
        cap=cap or self.b
        i,b,c,r=cap;graph=graph or self.graph
        land=box(0,0,5,5)
        strict=strict if strict is not None else self.strict(cap)
        with patch.object(finish,'inspect_project',side_effect=self.inspected),\
             patch.object(copper,'region_model',return_value=({'copper_layers':[1,2]},land)),\
             patch.object(copper,'cam_capture',return_value=(copy.deepcopy(graph),{}, {}, {})) as parser:
            output=release.reference_projection_capture(i,b,archive or c,receipt or r,self.policy,strict,
                capture_directory=capture_directory or c.parent,stage_directory=stage_directory or c.parent.parent)
            parser.assert_called_once_with(i,archive or c,self.policy,land,
                projection_binding={'design_files':r['design_files'],'gerber_sha256':r['gerber_sha256']})
        return output
    def test_fresh_final_capture_diagnostic_not_source_warning_waiver(self):
        result=self.invoke()
        self.assertEqual(result['graph'],self.graph)
        self.assertEqual(result['gerber_sha256'],self.b[3]['gerber_sha256'])
        self.assertNotEqual(result['gerber_sha256'],self.a[3]['gerber_sha256'])
        self.assertFalse(result['electrical_return_verified']);self.assertFalse(result['manufacturing_approval'])
        self.assertEqual(result['graph']['reference_projection']['SIGNAL']['uncovered_mm'],2.)
        self.assertEqual(result['graph']['reference_projection']['SIGNAL']['away_from_pth_mm'],.25)
    def test_wrong_capture_or_prior_connectivity_cannot_be_reused(self):
        for kw in ({'receipt':self.a[3]},{'archive':self.a[2]},{'strict':self.strict(self.a)},
                   {'strict':dict(self.strict(self.b),issues={'split_nets':[1]})},
                   {'strict':dict(self.strict(self.b),component_pad_anchors=3)}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):self.invoke(**kw)
    def test_missing_or_changed_export_artifact_rejects_without_new_receipt(self):
        for name in ('native-component-pad-map.json','native-netlists.json','native-drc.json','capture-receipt.json'):
            p=self.b[2].parent/name;raw=p.read_bytes();p.write_text('{}')
            try:
                with self.subTest(name=name),self.assertRaises(ValueError):self.invoke()
            finally:p.write_bytes(raw)
    def test_exact_graph_requires_no_short_split_orphan_and_full_inventory(self):
        for changes in (dict(shorts=[['OTHER','SIGNAL']]),dict(splits={'SIGNAL':2}),
                        dict(ground_root_count=2),dict(components=1),dict(probe_pins=1),
                        dict(plated_holes=0),dict(orphan_area_mm2={'1':.001,'2':0.})):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.invoke(graph=dict(self.graph,**changes))
    def test_raw_gap_not_removed_or_broken_attribution_credit(self):
        for changes in (dict(uncovered_mm=0.),dict(near_pth_mm=3.),dict(away_from_pth_mm=-1.),
                        dict(opposite_ground_projection_mm=4.)):
            g=copy.deepcopy(self.graph);g['reference_projection']['SIGNAL'].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.invoke(graph=g)
    def test_previous_release_capture_not_new_even_when_pcb_same(self):
        # A different archive on the same PCB is not bound by the receipt.
        c=self.b[2];new=c.with_name('alternate.zip');new.write_bytes(b'another native export')
        with self.assertRaises(ValueError):self.invoke(archive=new)
        # Even an older full matching local receipt + graph for the exact
        # same PCB cannot masquerade as the current release stage export.
        import shutil
        olddir=self.root/'different-stage'/'old-native';olddir.parent.mkdir()
        shutil.copytree(c.parent,olddir)
        oldcam=olddir/c.name;oldcam.write_bytes(b'earlier captured archive')
        rc=dict(self.b[3],gerber_sha256=sha(oldcam))
        (olddir/'capture-receipt.json').write_text(json.dumps(rc))
        prior_graph=dict(self.strict(self.b),gerber_sha256=rc['gerber_sha256'])
        with self.assertRaisesRegex(ValueError,'not the current release stage export'):
            self.invoke(receipt=rc,archive=oldcam,strict=prior_graph)
        with self.assertRaisesRegex(ValueError,'not the current release stage export'):
            self.invoke(receipt=rc,archive=oldcam,strict=prior_graph,capture_directory=olddir)
    def test_strict_slot_graph_uses_exact_round_and_slot_inventory(self):
        slot={'H1_1':((1.,2.),(3.,2.),.6)}
        g=dict(self.graph,plated_holes=0,plated_slots=slot)
        strict=self.strict(self.b)
        strict.pop('layers')
        strict.update(source_slot_drills=slot,source_round_drills={},plated_slots=slot,copper_area_mm2={'1':4.,'2':4.})
        self.assertEqual(self.invoke(graph=g,strict=strict)['graph']['plated_slots'],slot)
        bad=dict(strict,source_slot_drills={'OTHER_1':slot['H1_1']})
        with self.assertRaises(ValueError):self.invoke(graph=g,strict=bad)
    def test_finish_before_after_each_bound_and_delta_unchanged(self):
        i,b,c,r=self.a; j,d,e,s=self.b
        shape={1:box(0,0,5,5),2:box(0,0,5,5)}
        g=self.graph
        with patch.object(finish,'inspect_project',side_effect=self.inspected),\
             patch.object(finish,'records',return_value=[]),\
             patch.object(finish,'region_model',return_value=({},shape[1])),\
             patch.object(finish,'cam_capture',return_value=(copy.deepcopy(g),shape,{},{})) as parser:
            output=finish.verify_delta(i,j,c,e,[],self.policy,r,s)
            self.assertEqual(parser.call_count,2)
            for call,cap in zip(parser.call_args_list,(self.a,self.b)):
                self.assertEqual(call.kwargs['projection_binding'],{'design_files':cap[3]['design_files'],'gerber_sha256':cap[3]['gerber_sha256']})
            self.assertEqual(output['before_cam'],g);self.assertEqual(output['after_cam'],g)
            self.assertEqual(output['before_gerber_sha256'],r['gerber_sha256'])
            self.assertEqual(output['after_gerber_sha256'],s['gerber_sha256'])
            self.assertEqual(sum(x['added_mm2']+x['removed_mm2'] for x in output['layer_deltas'].values()),0.)
    def test_finish_mutated_after_capture_cannot_label_old_result_as_new(self):
        i,b,c,r=self.a;j,d,e,s=self.b;shape={1:box(0,0,5,5),2:box(0,0,5,5)}
        def change(*args,**kw):
            if args[0]==j:e.write_bytes(b'different manufacture zip')
            return copy.deepcopy(self.graph),shape,{},{}
        with patch.object(finish,'inspect_project',side_effect=self.inspected),\
             patch.object(finish,'records',return_value=[]),\
             patch.object(finish,'region_model',return_value=({},shape[1])),\
             patch.object(finish,'cam_capture',side_effect=change):
            with self.assertRaisesRegex(ValueError,'stale'):finish.verify_delta(i,j,c,e,[],self.policy,r,s)
    def test_finish_wrong_receipt_never_runs_geometry(self):
        i,b,c,r=self.a;j,d,e,s=self.b
        with patch.object(finish,'inspect_project',side_effect=self.inspected),patch.object(finish,'cam_capture') as parser:
            with self.assertRaisesRegex(ValueError,'stale'):finish.verify_delta(i,j,c,e,[],self.policy,r,r)
            parser.assert_not_called()
    def test_finish_planning_also_uses_exact_preceding_receipt(self):
        i,b,c,r=self.a;shape=box(0,0,5,5)
        with patch.object(finish,'inspect_project',side_effect=self.inspected),\
             patch.object(finish,'region_model',return_value=({'copper_layers':[1,2]},shape)),\
             patch.object(finish,'cam_capture',return_value=(dict(self.graph,shorts=[['a','b']]),{}, {}, {})) as parser:
            with self.assertRaisesRegex(ValueError,'not clean'):finish._plan_profile(i,c,self.policy,{},r)
            parser.assert_called_once_with(i,c,self.policy,shape,
                projection_binding={'design_files':r['design_files'],'gerber_sha256':r['gerber_sha256']})
    def test_release_run_adds_fresh_projection_evidence_without_promoting_warning(self):
        i,b,c,r=self.b
        skill=self.root/'skill';skill.mkdir();(skill/'SKILL.md').write_text('synthetic')
        stage=self.root/'run';stage.mkdir()
        report=json.loads((c.parent/'native-drc.json').read_text())
        graph=self.strict(self.b)
        projection={'scope':'synthetic only','graph':self.graph,'manufacturing_approval':False}
        with patch.object(release,'checked',return_value=(i,r['design_files'],b,[],skill)),\
             patch.object(release,'native_export',return_value=(c,report,r,c.parent)),\
             patch.object(release,'script',return_value={'exit':0,'result':{}}),\
             patch.object(release,'both_side_legend',return_value={'top':{'overlap_mm2':0},'bottom':{'overlap_mm2':0}}),\
             patch.object(release,'milled_legend',return_value=[]),patch.object(release,'cam_face_preview',return_value={}),\
             patch.object(release,'cam_connectivity',return_value=graph),\
             patch.object(release,'reference_projection_capture',return_value=projection) as reader:
            context={'policy':self.policy,'stage_dir':stage,'authorization':dict(native=True,native_offline=True,operate_copies=True)}
            result=release.run(i,context)
            reader.assert_called_once_with(i,b,c,r,self.policy,graph,capture_directory=c.parent,stage_directory=stage)
            self.assertEqual(result['status'],'blocked')
            self.assertEqual(result['evidence']['reference_projection_capture'],projection)
            reader.side_effect=ValueError('synthetic stale final CAM')
            failed=release.run(i,context)
            self.assertEqual(failed['status'],'blocked')
            self.assertNotIn('reference_projection_capture',failed['evidence'])
            self.assertTrue(any(f['kind']=='evidence_blocker' and 'reference projection' in f['message'] for f in failed['feedback']))

if __name__=='__main__':
    unittest.main(verbosity=2)
