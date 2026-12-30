import unittest,copy,sys
from pathlib import Path
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(add_help=False)
 parser.add_argument('--app',type=Path,default=Path(__file__).resolve().parents[1]/'app')
 options,rest=parser.parse_known_args()
 sys.path.insert(0,str(options.app.resolve(strict=True)))
 sys.argv[1:]=rest
import single_driver_fanout as h
class Test(unittest.TestCase):
 def setUp(self):
  pairs=[]; parts={}; orient={}
  def part(r,pins):parts[r]={'pins':dict(pins)}
  ns=['BYP','DG','DRV','CP','A','B','C','D']
  part('IC5',[(str(i+1),n) for i,n in enumerate(ns)])
  def pad(i,n):return dict(pin=str(i+1),net=n,xy=((i%4-1.5)*16.,40 if i<4 else -40))
  orient['IC5']={0:{'box':(-48,-52,48,52),'pads':[pad(i,n) for i,n in enumerate(ns)]}}
  for rf,nn,pp in [('C15',['BYP','DG'],[1,2]),('C17',['CP','DRV'],[4,3]),('J7',['A','B','C','D'],[5,6,7,8])]:
   part(rf,[(str(i+1),n) for i,n in enumerate(nn)])
   orient[rf]={0:{'box':(-20,-15,20,15),'pads':[dict(pin=str(i+1),net=n,xy=(i*8.,0.)) for i,n in enumerate(nn)]}}
   for i,(n,p) in enumerate(zip(nn,pp)):pairs.append({'net':n,'from':['IC5',str(p)],'to':[rf,str(i+1)]})
  self.m={'parts':parts,'o':orient,'ports':{'J7':{'kind':'vertical'}},'fixed':{},'ground':['DG'],'known':set(ns)}
  self.p={'critical_pairs':pairs,'power_copper_plan':[{'net':'DRV'}]}
 def test_valid(self):self.assertEqual(h.infer(self.m,self.p)[0],'IC5')
 def test_other_active(self):self.m['parts']['U3']={'pins':{}};self.assertIsNone(h.infer(self.m,self.p))
 def test_multiple_physical_atoms(self):self.m['o']['IC5'][0]['pads'].append(dict(self.m['o']['IC5'][0]['pads'][1]));self.assertIsNone(h.infer(self.m,self.p))
 def test_intervening_pin(self):self.m['o']['IC5'][0]['pads'].append({'pin':'9','net':'NC','xy':(-16.,40)});self.assertIsNone(h.infer(self.m,self.p))
 def test_wrong_net(self):self.p['critical_pairs'][0]['net']='D';self.assertIsNone(h.infer(self.m,self.p))
 def test_one_armed(self):self.p['critical_pairs'].pop(0);self.assertIsNone(h.infer(self.m,self.p))
 def test_missing_rail_binding(self):self.p['power_copper_plan']=[];self.assertIsNone(h.infer(self.m,self.p))
 def test_noncollinear(self):self.m['o']['IC5'][0]['pads'][0]['xy']=(-24,39);self.assertIsNone(h.infer(self.m,self.p))
 def test_side_connector(self):self.m['ports']['J7']['kind']='side';self.assertIsNone(h.infer(self.m,self.p))
 def test_edge_connector(self):self.m['ports']['J7']['vertical_edge']='left';self.assertIsNone(h.infer(self.m,self.p))
 def test_locked(self):self.m['fixed']={'C17':(1,2,0)};self.assertIsNone(h.infer(self.m,self.p))
 def test_mechanical(self):self.m['static_mechanical']=[{}];self.assertIsNone(h.infer(self.m,self.p))
 def test_dupe_net_connector(self):self.p['critical_pairs']=self.p['critical_pairs'][:6];self.assertIsNone(h.infer(self.m,self.p))
 def test_standard_stage_explicit_pairs(self):
  geom={'power_copper_plan':self.p['power_copper_plan'],'edge_mm':2}
  merged=h.stage_rules(geom,dict(self.p,command='not a rule',approved=True))
  self.assertNotIn('critical_pairs',geom); self.assertNotIn('command',merged);self.assertNotIn('approved',merged)
  self.assertIsNone(h.infer(self.m,geom));self.assertIsNotNone(h.infer(self.m,merged))
 def test_standard_stage_does_not_infer_unauthorized_pairs(self):
  self.assertIsNone(h.infer(self.m,h.stage_rules(self.p,{})))
 def test_reverse_edges(self):
  for z in self.p['critical_pairs']:z['to'],z['from']=z['from'],z['to']
  self.assertIsNotNone(h.infer(self.m,self.p))
 def test_multiple_ground_mechanical_and_blocked_models_skip(self):
  for name,value in [('domain_layout',{'region':1}),('assembly_envelopes',[{}]),('missing',['X']),('ground',['DG','PG']),('reference',{'blocked':['A']})]:
   self.assertIsNone(h.infer(dict(self.m,**{name:value}),self.p))
 def test_explicit_unsupported_policy_skips_without_copying_authorizations(self):
  for name,value in [('ground_nets',['A','B']),('keepout_plan',[{}]),('zones',[{}]),('mechanical_keepouts',[{}]),('external_module_envelope',{'body':1}),('differential_pairs',[{}]),('route_paths',[{}]),('lock_routes',True),('route_engine','freerouting'),('copper_plan',{'excluded_regions_mm':[{}]})]:
   q=dict(self.p,**{name:value})
   self.assertEqual(h.stage_rules({},q)['critical_pairs'],[])
 def test_repeated_pair_or_self_endpoint_refused(self):
  a=copy.deepcopy(self.p['critical_pairs'][0]);a['from'],a['to']=a['to'],a['from']
  for b in (a,dict(a,**{'to':a['from']})):
   self.assertIsNone(h.infer(self.m,dict(self.p,critical_pairs=self.p['critical_pairs']+[b])))
 def test_pair_shape_and_unknown_or_nonstring_endpoint_refused(self):
  for bad in (None, {}, [], [1], [{'net':True,'from':['IC5','1'],'to':['C15','1']}], [dict(self.p['critical_pairs'][0],**{'to':['C15',1]})]):
   self.assertIsNone(h.infer(self.m,dict(self.p,critical_pairs=bad)))
  m=dict(self.m,known=self.m['known']-{'A'})
  self.assertIsNone(h.infer(m,self.p))
 def test_peer_physical_lands_not_just_logical_pin_map(self):
  self.m['o']['C15'][0]['pads'][0]['net']='OTHER'
  self.assertIsNone(h.infer(self.m,self.p))
  self.m['o']['C15'][0]['pads'][0]['net']='BYP'
  self.m['o']['C15'][0]['pads'].append(dict(self.m['o']['C15'][0]['pads'][0]))
  self.assertIsNone(h.infer(self.m,self.p))
 def test_reuse_fingerprint_records_helper_contents_and_absence(self):
  from skill_pipeline import copper_repeat_engine_sha256
  from unittest.mock import patch
  from tempfile import TemporaryDirectory
  from types import SimpleNamespace
  with TemporaryDirectory() as td:
   root=Path(td);common=root/'rest.py';common.write_bytes(b'common');(root/'LocalGrid.exe').write_bytes(b'inert bytes')
   x=root/'single_driver_fanout.py';x.write_bytes(b'first')
   def origin(name):return SimpleNamespace(origin=str(x if name=='single_driver_fanout' else common))
   with patch('importlib.util.find_spec',side_effect=origin):
    a=copper_repeat_engine_sha256();self.assertTrue(a);x.write_bytes(b'second');self.assertNotEqual(a,copper_repeat_engine_sha256());x.unlink();self.assertIsNone(copper_repeat_engine_sha256())
   with patch('importlib.util.find_spec',side_effect=lambda name: None if name=='single_driver_fanout' else origin(name)):
    self.assertIsNone(copper_repeat_engine_sha256())

if __name__=='__main__':unittest.main()