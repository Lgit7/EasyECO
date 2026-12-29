"""Synthetic regression for physically proven post-route collision retry."""
import copy,sys,unittest
from pathlib import Path
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(add_help=False)
 parser.add_argument('--app',type=Path,default=Path(__file__).resolve().parents[1]/'app')
 options,rest=parser.parse_known_args()
 sys.path.insert(0,str(options.app.resolve(strict=True)))
 sys.argv[1:]=rest
from shapely.geometry import Polygon,LineString,box
from power_witness_bank import fit_trial_bank
class BankCollisionTests(unittest.TestCase):
 def setUp(self):
  pts=[(1.,1.),(5.,1.),(5.,4.)]; prior=dict(net='VSUP',layer=1,status='geometry_supported_prospective',bank_geometry_supported=True,issues=[],scope='prospective_geometry_not_copper_or_electrical_proof',strategy='rectangular_anchor_bank',boundary_mm=list(box(.5,.5,5.5,4.5).exterior.coords),anchors=[dict(ref=f'P{i}',pin='1',xy_mm=p) for i,p in enumerate(pts)])
  self.prior=prior;self.raw=copy.deepcopy(prior);self.guard=box(.45,3.,1.65,5.)
  self.kw=dict(prior=prior,centres=[dict(ref=a['ref'],pin='1',xy=a['xy_mm']) for a in prior['anchors']],route=LineString(pts),allowed=box(0,0,7,6),foreign_guard=self.guard,pad_guard=Polygon(),width=1.,neck=.35,single_explicit_rail=True)
 def call(self,**k):return fit_trial_bank(**dict(self.kw,**k))
 def test_physically_verified_shadow_accepts_legal_refit(self):
  g,e=self.call(); self.assertIsNotNone(g,e);self.assertEqual(e['original_preflight_status'],self.prior['status']);self.assertEqual(e['route_coverage'],1);self.assertFalse(g.interiors);self.assertLessEqual(g.intersection(self.guard).area,1e-8);self.assertEqual(self.prior,self.raw)
 def test_seed_without_physical_collision_is_not_retried(self):
  g,e=self.call(foreign_guard=box(5.8,3,6,4));self.assertIsNone(g);self.assertIn('did not fail',e['reason'])
 def test_cannot_erase_signal_crossing_main_copper(self):
  g,e=self.call(foreign_guard=box(2.8,.95,3.2,1.05));self.assertIsNone(g)
 def test_unknown_status_never_enters(self):
  g,e=self.call(prior=dict(self.prior,status='accepted'));self.assertIsNone(g)
 def test_missing_real_preflight_does_not_enter(self):
  for x in [False,1,None]:
   with self.subTest(x=x):self.assertIsNone(self.call(prior=dict(self.prior,bank_geometry_supported=x))[0])
 def test_foreign_error_string_alone_does_not_enter(self):
  fake=dict(self.prior,issues=['prospective bank conflicts with actual foreign route copper and clearance']);self.assertIsNone(self.call(prior=fake)[0])
 def test_wrong_terminal_and_wrong_scope_do_not_enter(self):
  vs=list(self.kw['centres']);vs[0]=dict(vs[0],xy=(1.4,1.))
  self.assertIsNone(self.call(centres=vs)[0]);self.assertIsNone(self.call(prior=dict(self.prior,scope='certificate'))[0])
 def test_incomplete_or_non_simple_seed(self):
  for nodes in [[],[(.5,.5),(5.5,4.5),(.5,4.5),(5.5,.5),(.5,.5)]]:
   with self.subTest(nodes=nodes):self.assertIsNone(self.call(prior=dict(self.prior,boundary_mm=nodes))[0])
 def test_multirail_priority_or_sensitive_net_not_reinterpreted(self):
  self.assertIsNone(self.call(single_explicit_rail=False)[0]);self.assertIsNone(self.call(prior=dict(self.prior,net='SW'))[0])
 def test_frame_cut_and_forged_strategy_do_not_enter(self):
  self.assertIsNone(self.call(allowed=box(.75,.75,6,6))[0]);self.assertIsNone(self.call(prior=dict(self.prior,strategy='unverified'))[0])
if __name__=='__main__':unittest.main()
