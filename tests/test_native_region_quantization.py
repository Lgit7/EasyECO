"""Source-only loss-of-precision regression; no native or manufacturing claims."""
import argparse,pathlib,sys
_flags=argparse.ArgumentParser(add_help=False);_flags.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parents[1]/'app'))
_args,_rest=_flags.parse_known_args();sys.argv=[sys.argv[0],*_rest];sys.path.insert(0,_args.app)
import unittest
from shapely.geometry import Polygon,box,LineString,Point
from native_region_quantization import serializable_region,STEP,_ring

class PrecisionTest(unittest.TestCase):
 def setUp(self):
  self.ok=box(-1,-1,2,2); self.route=LineString([(.1,.2),(.9,.2)])
  self.anchors=[{'xy':(.1,.2)},{'xy':(.9,.2)}]
 def spur(self,steps=1):
  x=round(.5/STEP)*STEP;y=round(.5/STEP)*STEP
  # Deliberately round A,C to (x,y) but B to (x,y+step).
  return Polygon([(0,0),(1,0),(1,1),(x+STEP*.17,y),(x,y+steps*STEP),(x-STEP*.17,y),(0,1)])
 def runq(self,p,allowed=None,route=None,anchors=None):
  return serializable_region(p,self.ok if allowed is None else allowed,self.route if route is None else route,self.anchors if anchors is None else anchors)
 def test_valid_unchanged(self):
  p=box(0,0,1,1); a,proof=self.runq(p); self.assertIs(p,a);self.assertIsNone(proof)
 def test_one_quantum_spike(self):
  p=self.spur();self.assertTrue(p.is_valid);self.assertFalse(Polygon(_ring(p)).is_valid)
  out,r=self.runq(p);self.assertTrue(Polygon(_ring(out)).is_valid);self.assertEqual(r['removed_vertices'],2)
 def test_rotation_seam(self):
  p=self.spur();pt=list(p.exterior.coords)[:-1]; out,r=self.runq(Polygon(pt[4:]+pt[:4]));self.assertTrue(Polygon(_ring(out)).is_valid);self.assertEqual(r['removed_vertices'],2)
 def test_not_large_spike(self):
  with self.assertRaisesRegex(ValueError,'not a unique'):self.runq(self.spur(15))
 def test_original_invalid(self):
  with self.assertRaisesRegex(ValueError,'invalid source'):self.runq(Polygon([(0,0),(1,1),(0,1),(1,0)]))
 def test_not_hole(self):
  with self.assertRaisesRegex(ValueError,'invalid source'):self.runq(box(0,0,1,1).difference(box(.1,.1,.2,.2)))
 def test_guard(self):
  with self.assertRaisesRegex(ValueError,'constraints'):self.runq(self.spur(),self.ok.difference(box(.1,.1,.11,.11)))
 def test_wrong_way_source_trace(self):
  p=self.spur();out,_=self.runq(p)
  # Use genuine original-only copper sliver next to retracted microtip.
  snapped=Polygon(_ring(out));lost=p.difference(snapped); tip=lost.representative_point()
  self.assertTrue(p.covers(tip));self.assertFalse(snapped.covers(tip))
  with self.assertRaisesRegex(ValueError,'constraints'):self.runq(p,route=tip)
 def test_anchor(self):
  p=self.spur();out,_=self.runq(p);tip=p.difference(Polygon(_ring(out))).representative_point()
  with self.assertRaisesRegex(ValueError,'anchors'):self.runq(p,anchors=[{'xy':tip.coords[0]}])
if __name__=='__main__': unittest.main(verbosity=2)
