import argparse,pathlib,sys
_cli=argparse.ArgumentParser(add_help=False);_cli.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parents[1]/'app'))
_args,_rest=_cli.parse_known_args();sys.argv=[sys.argv[0],*_rest];sys.path.insert(0,_args.app)
import unittest,math,copy
from via_neck_bound import policy_values,usable_bounds,unique_names,layers
from via_neck_flash import flashes
class Strict(unittest.TestCase):
 def setUp(self):
  self.p=dict(ground_nets=['GND'],widths={'GND':12},clearance_mil=8,copper_plan=dict(net='GND',layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[]))
 def go(self,p=None):return policy_values(p or self.p,.0152,.004,[24,26])
 def test_nominal(self):self.assertAlmostEqual(self.go()[0],.3048)
 def test_boolean_width(self):self.p['widths']['GND']=True;self.assertRaises(ValueError,self.go)
 def test_boolean_clearance(self):self.p['clearance_mil']=True;self.assertRaises(ValueError,self.go)
 def test_boolean_edge(self):self.p['copper_plan']['edge_clearance_mm']=True;self.assertRaises(ValueError,self.go)
 def test_bad_numbers(self):
  for n in [None,float('nan'),float('inf'),-1,0,'8']:
   p=copy.deepcopy(self.p);p['clearance_mil']=n;self.assertRaises(ValueError,self.go,p)
 def test_layer_ambiguity(self):
  for a in [[1.,2],[True,2],[1,1,2],{1,2},[1,3]]:self.assertRaises(ValueError,layers,a)
 def test_size_list_even_if_no_edit(self):
  for a in [[True,26],[24,float('nan')],[26,24],[24,24],[]]:self.assertRaises(ValueError,policy_values,self.p,.0152,.004,a)
 def test_box_reversals_and_zero(self):
  for bb in [[4,1,2,3],[1,1,2,1],[1,1,float('nan'),3],[0,0,True,2],[0,0,1],[0,0,float('inf'),1]]:
   self.assertRaises(ValueError,usable_bounds,{'layer':1,'bounds_mm':bb})
 def test_box_wrong_layer(self):self.assertRaises(ValueError,usable_bounds,{'layer':True,'bounds_mm':[0,0,1,1]})
 def test_box_extra_shape_fields(self):self.assertRaises(ValueError,usable_bounds,{'layer':1,'bounds_mm':[0,0,1,1],'not_modeled':'x'})
 def test_good_box(self):self.assertEqual(usable_bounds({'layer':2,'bounds_mm':[0,0,1,1]}).area,1)
 def test_folded_zip_collision(self):
  for n in ['Drill_PTH_Through_Via.DRL','Drill_NPTH_Through.DRL','Gerber_TopLayer.GTL']:
   self.assertRaises(ValueError,unique_names,[n,n.lower()]);self.assertRaises(ValueError,unique_names,[n,n])
 def test_zip_nested(self):
  for n in ['a/b','a\\b','../one','']:self.assertRaises(ValueError,unique_names,[n])
 def test_two_flash_sections(self):
  raw=b'G04 Layer: TopLayer*\nG04 Scale: 100 percent, Rotated: No, Reflected: No*\n%MOMM*%\n%FSLAX45Y45*%\n%ADD13C,0.65*%\nG04 Pad Start*\nG04 Pad End*\nG04 Via Start*\nG54D13*\nX100000Y100000D03*\nG04 Via End*\n'
  rows=flashes(raw,1);self.assertEqual((rows[0][0],rows[0][2]),('Via',(1.,1.)))
  for bad in [raw.replace(b'G54D13*',b'%LPC*%\nG54D13*'),raw.replace(b'%MOMM*%',b'%MOIN*%'),raw.replace(b'G04 Via Start*',b'%LMX*%\nG04 Via Start*')]:self.assertRaises(ValueError,flashes,bad,1)
if __name__=='__main__':unittest.main()
