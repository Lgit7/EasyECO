"""Synthetic integration/rejection tests. No native processes or user projects."""
import sys,unittest,tempfile
from pathlib import Path as P
from unittest.mock import patch
import argparse
if __name__=='__main__':
    cli=argparse.ArgumentParser(add_help=False);cli.add_argument('--app')
    args,remaining=cli.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    if args.app:sys.path.insert(0,args.app)
if not any((P(str(x))/'via_neck_stage.py').is_file() for x in sys.path):sys.path.insert(0,str(P(__file__).resolve().parents[1]/'app'))
import via_neck_stage as n
import skill_copper_stage as c
class Hook(unittest.TestCase):
 def setUp(self):
  self.p=dict(source_pcb_sha256='a'*64,widths={'GND':12},clearance_mil=8,ground_nets=['GND'],copper_plan=dict(net='GND',layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[]),
    ground_via_rework=dict(authorized=True,pairs=[['D1.1','D2.1']],allowed_od_mil=[24,26],proof_margin_mm=.0152,clearance_margin_mm=.004))
  self.w=self.p['ground_via_rework'];self.ctx=dict(policy=self.p,source_index='x',index_binding={'b':'y'},source_binding={'b':'y'},stage_dir='z',authorization=dict(native=True,native_offline=True,operate_copies=True,publish=False,external_ai=False))
 def validate(self):
  with patch.object(n,'plain_hash',return_value='a'*64),patch.object(n,'inspect_project',return_value=(None,None,'file')),patch.object(n,'read',return_value={'parts':{'D1':{'pins':{'1':'GND','2':'X'}},'D2':{'pins':{'1':'GND'}}}}):
   return n.validate(self.p,'x')
 def test_authorized_bound(self):self.assertEqual(self.validate(),self.w)
 def test_disabled(self):self.p.pop('ground_via_rework');self.assertIsNone(n.validate(self.p,'x'))
 def test_missing_permission(self):self.w['authorized']=False;self.assertRaises(ValueError,self.validate)
 def test_not_bool(self):self.w['authorized']=1;self.assertRaises(ValueError,self.validate)
 def test_source_stale(self):self.p['source_pcb_sha256']='b'*64;self.assertRaises(ValueError,self.validate)
 def test_not_ground(self):self.w['pairs']=[['D1.2','D2.1']];self.assertRaises(ValueError,self.validate)
 def test_duplicate(self):self.w['pairs']+=[['D2.1','D1.1']];self.assertRaises(ValueError,self.validate)
 def test_no_implicit_size(self):self.w['allowed_od_mil']=[];self.assertRaises(ValueError,self.validate)
 def test_positive_margin(self):self.w['proof_margin_mm']=.00001;self.assertRaises(ValueError,self.validate)
 def test_standard_default_no_eco(self):
  baseline={'status':'needs_review'}
  with patch.object(c,'_normal_copper',return_value=baseline) as normal,patch.object(n,'rework') as repair:
   self.assertIs(c.run('x',dict(policy={})),baseline);normal.assert_called_once();repair.assert_not_called()
 def test_explicit_hook(self):
  baseline={'status':'needs_review','evidence':{}}
  with patch.object(c,'_normal_copper',return_value=baseline) as normal,patch.object(n,'validate',return_value=self.w),patch.object(n,'rework',return_value={'status':'needs_review','candidate_index':'new'}) as repair:
   self.assertEqual(c.run('x',self.ctx)['candidate_index'],'new');normal.assert_called_once();repair.assert_called_once_with('x',self.ctx,baseline)
 def test_fails_before_native_if_policy_incomplete(self):
  with patch.object(c,'_normal_copper') as native,patch.object(n,'validate',side_effect=ValueError('unauthorized')):
   self.assertRaises(ValueError,c.run,'x',self.ctx);native.assert_not_called()
 def test_reject_no_native_authorization(self):
  ctx=dict(self.ctx,authorization={});baseline=dict(status='needs_review',evidence={},issues=['prior'],candidate_index='base')
  with patch.object(n,'binding',return_value={'b':'y'}),patch.object(n,'validate',return_value=self.w):
   got=n.rework('x',ctx,baseline);self.assertEqual(got['candidate_index'],'base');self.assertEqual(got['issues'],['prior']);self.assertEqual(got['evidence']['ground_via_rework']['state'],'rejected_kept_baseline')
 def test_reject_combination(self):
  baseline=dict(status='needs_review',evidence={'rail_trial':{'status':'x'}},issues=['prior'],candidate_index='base')
  with patch.object(n,'binding',return_value={'b':'y'}),patch.object(n,'validate',return_value=self.w):
   got=n.rework('x',self.ctx,baseline);self.assertIn('cannot combine',got['evidence']['ground_via_rework']['reason'])
 def test_alias_escape(self):
  with tempfile.TemporaryDirectory() as t:
   root=P(t);folder=root/'scope';folder.mkdir();outside=root/'outside';outside.write_text('x')
   self.assertRaises(ValueError,n.bound_path,outside,folder)
 def test_baseline_modified_blocks(self):
  baseline=dict(status='needs_review',diagnostic_safe=True,evidence={'candidate_binding':{'b':'y'}},issues=['prior'],candidate_index='base')
  def b(path):
   if str(path)=='base':
    calls.append(1);return {'b':'y'} if len(calls)==1 else {'b':'z'}
   return {'b':'y'}
  calls=[]
  with patch.object(n,'binding',side_effect=b),patch.object(n,'validate',return_value=self.w),patch.object(n,'bound_path',return_value=P('base')),patch.object(n,'live',return_value={}):
   with patch.object(P,'mkdir',side_effect=OSError('test rejection')):
    got=n.rework('x',self.ctx,baseline);self.assertEqual(got['status'],'blocked');self.assertNotIn('candidate_index',got)
if __name__=='__main__':unittest.main()
