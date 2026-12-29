import copy, math, sys, unittest
from pathlib import Path
import argparse
_parser=argparse.ArgumentParser(add_help=False);_parser.add_argument("--app",type=Path,default=Path(__file__).resolve().parents[1]/"app")
_args,_remaining=_parser.parse_known_args();sys.argv=[sys.argv[0],*_remaining]
sys.path.insert(0,str(_args.app))
from skill_route_stage import restored_ses_width,validated_route_width_scale
from trace_finish import chamfer, corners
class SESGridTest(unittest.TestCase):
 def setUp(self): self.q=.0254/1000; self.meta=dict(unit="mil",denominator=1000,mm_per_count=self.q)
 def test_minimum_outward_in_both_width_classes(self):
  for n in (.15,.3):
   target=math.ceil(n/self.q)*self.q
   for w in (math.floor(n/self.q)*self.q, target):
    self.assertEqual(restored_ses_width(w,n,self.meta),target)
 def test_wider_intentionally_sized_copper_never_reduced(self):
  for t in (6012,12071,20000):
   self.assertEqual(restored_ses_width(t*self.q,.15,self.meta),t*self.q)
 def test_unknown_resolution_does_not_invent_new_width(self):
  for meta in ({},None,dict(self.meta,unit="mm"),dict(self.meta,denominator=10000),dict(self.meta,mm_per_count=0),dict(self.meta,mm_per_count=1e-4)):
   self.assertEqual(restored_ses_width(5904*self.q,.15,meta),.15)
 def test_off_grid_wider_geometry_unchanged(self):self.assertEqual(restored_ses_width(.165123,.15,self.meta),.165123)
 def test_off_grid_narrower_conserves_preexisting_user_min(self):self.assertEqual(restored_ses_width(.140123,.15,self.meta),.15)
 def test_invalid_input_rejected(self):
  for bad in (0,-1,True,float("nan"),float("inf"),"0.2"):
   for pair in ((bad,.15),(.15,bad)):
    with self.assertRaises(ValueError):restored_ses_width(*pair,self.meta)
 def test_no_extra_tick_on_exact_grid(self):
  for t in (1,5906,10502,12000,19111):self.assertEqual(restored_ses_width(t*self.q,t*self.q,self.meta),t*self.q)
 def test_fresh_grid_corners_physical_but_not_arbitrary_width_tapers(self):
  def line(a,b,w):return dict(net="N",layer="TopLayer",x1=a[0],y1=a[1],x2=b[0],y2=b[1],w=w)
  def turn(u,v):return [line((0,0),(1,0),u),line((1,0),(1,1),v)]
  old=turn(.15,5906*self.q);self.assertEqual(chamfer(old,[],[],.15),0)
  actual=turn(restored_ses_width(5905*self.q,.15,self.meta),restored_ses_width(5906*self.q,.15,self.meta))
  self.assertEqual(chamfer(actual,[],[],.15),1);self.assertFalse(list(corners(actual,[])));self.assertTrue(all(t["w"]>=.15 for t in actual))
  wider=turn(restored_ses_width(5905*self.q,.15,self.meta),restored_ses_width(6000*self.q,.15,self.meta))
  self.assertEqual(chamfer(wider,[],[],.15),0)
 def test_true_route_scope_two_matching_headers(self):
  f=validated_route_width_scale
  self.assertEqual(f('(session test (placement (resolution mil 1000)) (routes (resolution mil 1000) (network_out)))',self.meta),self.meta)
 def test_conflicting_sections_refused_before_applying_geometry(self):
  with self.assertRaises(ValueError):validated_route_width_scale('(session x (placement (resolution mil 1000)) (routes (resolution um 1000)))',self.meta)
 def test_label_comment_and_only_placement_do_not_attest_routed_width(self):
  for text in ('(session x (placement (resolution mil 1000)) (routes (net x)))','(session x (routes (net "(resolution mil 1000)")))','(session x (routes ;(resolution mil 1000)\n(net x)))','(session x (routes (lib (resolution mil 1000))))','(session x (routes (resolution mil 1000) (resolution mil 1000)))'):
   self.assertEqual(validated_route_width_scale(text,self.meta),{})
 def test_unbalanced_or_unverified_resolution_never_enables_roundup(self):
  for text in ('(session x (routes (resolution mil 1000))','(session x (routes (resolution mm 1000)))','(session x (routes (resolution mil 1000extra)))'):
   self.assertEqual(validated_route_width_scale(text,self.meta),{})
 def test_exactly_one_file_expression(self):
  self.assertEqual(validated_route_width_scale('(session x (routes (resolution mil 1000))) (other)',self.meta),{})
 def test_resolution_fields_cannot_be_nested(self):
  for x in ('(resolution (ignored) mil 1000)','(resolution mil (ignored) 1000)','(resolution mil 1000 (ignored))'):
   self.assertEqual(validated_route_width_scale('(session x (routes '+x+'))',self.meta),{})
 def test_no_trailing_or_leading_unquoted_root_text(self):
  good='(session x (routes (resolution mil 1000)))'
  for x in (good+' trailing','x '+good,good+' "unterminated data',good+'   ('):
   self.assertEqual(validated_route_width_scale(x,self.meta),{})
 def test_nested_prefix_cannot_create_resolution_or_scope_tag(self):
  for bad in ('(session x (routes ((ignored) resolution mil 1000)))',
              '(session x ((ignored) routes (resolution mil 1000)))',
              '((ignored) session x (routes (resolution mil 1000)))'):
   self.assertEqual(validated_route_width_scale(bad,self.meta),{})
if __name__=="__main__":unittest.main()