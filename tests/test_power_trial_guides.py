import copy,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
from power_trial_guides import selected_guides
class Guides(unittest.TestCase):
 def setUp(self):
  self.p={'net':'v','from':['A','1'],'to':['B','3']};self.s={'power_pin_geometry':{'pairs':[{'members':['A','B']}]},'pcb_sha256':'a'*64,'trial_paths':[{'status':'geometry_trial','pair':self.p,'layer':1,'vias':0,'path_mil':[[0,0],[2,2],[4,2]],'length_mm':(2*2**.5+2)*.0254}]}
  self.r=dict(pcb_sha256='a'*64,route_geometry_sha256='b'*64,bounds_mm=[-.1,-.1,1.,1.],target_nets=['v'],rules={'net_layers':{'v':[1]}},pads=[dict(des='A',num='1',net='v',layers=['TopLayer'],center=[0,0]),dict(des='B',num='3',net='v',layers=['TopLayer'],center=[.1016,.0508])]);self.run0=lambda:selected_guides(self.s,self.r,[self.p],'c'*64)
 def test_true_bound_guide(self):
  z=self.run0();self.assertEqual(1,len(z['local_guides']));self.assertEqual([.1016,.0508],z['local_guides'][0]['vertices_mm'][-1]);self.assertNotIn('route_paths',z)
 def test_changed_board_rejected(self):
  self.r['pcb_sha256']='d'*64
  with self.assertRaises(ValueError):self.run0()
 def test_no_nonbuck(self):
  del self.s['power_pin_geometry'];self.assertIsNone(self.run0())
 def test_partial_not_presented_as_completed(self):
  bad=copy.deepcopy(self.s['trial_paths'][0]);bad['status']='not_routed_by_bounded_trial';self.s['trial_paths'].append(bad);self.assertEqual(1,self.run0()['omitted']['no local path'])
 def test_unknown_physical_pad(self):
  self.r['pads'].append(dict(self.r['pads'][0]));self.assertFalse(self.run0()['local_guides'])
 def test_wrong_unit(self):
  self.s['trial_paths'][0]['path_mil'][-1]=[.1016,.0508];self.assertFalse(self.run0()['local_guides'])
 def test_wrong_layer(self):
  self.s['trial_paths'][0]['layer']=2;self.assertFalse(self.run0()['local_guides'])
 def test_length_mismatch(self):
  self.s['trial_paths'][0]['length_mm']+=1;self.assertFalse(self.run0()['local_guides'])
 def test_unlisted_boundary(self):
  self.assertFalse(selected_guides(self.s,self.r,[],'c'*64)['local_guides'])
 def test_numeric_layer_not_official_native_layer(self):
  self.r['pads'][0]['layers']=[1];self.assertFalse(self.run0()['local_guides'])
 def test_only_actual_bottom_when_requested(self):
  self.s['trial_paths'][0]['layer']=2;self.r['rules']['net_layers']['v']=[2]
  for p in self.r['pads']:p['layers']=['BottomLayer']
  self.assertEqual(2,self.run0()['local_guides'][0]['layer'])
 def test_no_duplicates(self):
  self.s['trial_paths']*=2;self.assertEqual(1,self.run0()['omitted']['duplicate pair'])
if __name__=='__main__':unittest.main()

