"""Independent synthetic fixture axis validation tests; no original private boards."""
import argparse,pathlib,sys,unittest,copy
p=argparse.ArgumentParser(add_help=False);p.add_argument('--app',required=True);a,args=p.parse_known_args();sys.path.insert(0,str(pathlib.Path(a.app).resolve()));sys.argv=[sys.argv[0]]+args
from static_mechanical import axis_binding,axis_body_issue,axis_records,MM
class TestMultipleAxes(unittest.TestCase):
 def setUp(self):
  self.rules=[dict(ref='U1',footprint='a',center_mm=[10,-10],radius_mm=3,tolerance_mm=.1,evidence='synthetic mechanical'),dict(ref='U2',footprint='b',center_mm=[30,-10],radius_mm=3,tolerance_mm=.1,evidence='synthetic mechanical')]
  self.parts={r['ref']:dict(x=r['center_mm'][0]/MM,y=r['center_mm'][1]/MM,layerId=1) for r in self.rules}; self.fps={'U1':'a','U2':'b'}; self.locked=set(self.parts);self.frame=(0,-20/MM,40/MM,0)
 def axes(self,r=None):return axis_binding(self.rules if r is None else r,self.parts,self.fps,self.locked,self.frame)
 def box(self,x,y):return((x-1)/MM,(y-1)/MM,(x+1)/MM,(y+1)/MM)
 def test_legacy_single_unchanged(self):
  a=self.axes(self.rules[0]);self.assertIsInstance(a,dict);self.assertEqual(len(axis_records(a)),1);self.assertTrue(axis_body_issue(a,'R1',self.box(10,-10)))
 def test_two_locked_distinct(self):
  a=self.axes();self.assertEqual(len(a),2);self.assertTrue(axis_body_issue(a,'R1',self.box(30,-10)));self.assertFalse(axis_body_issue(a,'U2',self.box(30,-10)));self.assertTrue(axis_body_issue(a,'U2',self.box(10,-10)));self.assertFalse(axis_body_issue(a,'R1',self.box(20,-10)))
 def test_unlocked_or_wrong_footprint(self):
  self.locked.remove('U2')
  with self.assertRaisesRegex(ValueError,'locked top'):self.axes()
  self.locked.add('U2');self.fps['U2']='wrong'
  with self.assertRaisesRegex(ValueError,'locked top'):self.axes()
 def test_duplicate_empty_or_overlap(self):
  with self.assertRaisesRegex(ValueError,'empty'):self.axes([])
  with self.assertRaisesRegex(ValueError,'duplicate'):self.axes([self.rules[0],self.rules[0]])
  self.rules[1]['center_mm']=[14,-10];self.parts['U2']['x']=14/MM
  with self.assertRaisesRegex(ValueError,'overlapping'):self.axes()
 def test_mismatch_second_center(self):
  self.parts['U2']['x']=31/MM
  with self.assertRaisesRegex(ValueError,'locked sensor does not match'):self.axes()
if __name__=='__main__':unittest.main()
