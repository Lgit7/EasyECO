import unittest,math
from shapely.geometry import Point,LineString,box
from finish_paired_endpoint import centered_pair,recover
from skill_finish_exec import make_taper,compatible_shape
def row(p,n,decision,reason,id=None):
 return dict(kind='PTH',target=p,track='line',net='PWR',layer=1,end_mm=n,track_width_mm=.508,contact='endpoint',decision=decision,reason=reason,**({'id':id} if id else {}))
def sample():
 a=row('J.1',(0,0),'planned_not_verified','planned','a');b=row('J.2',(2.54,0),'unresolved','another contact already covers candidate gain')
 return a,b,[dict(id='a',expected_add_mm2=.19,candidate_contact=a)]
class EndpointTests(unittest.TestCase):
 def test_unpaired_unchanged(self):
    a,b,res=sample();self.assertIsNone(centered_pair('line',[a],res))
 def test_actual_profile_default_unchanged(self):
    g=Point(0,0).buffer(.85);a=make_taper((0,0),(2.54,0),g,.508,'PTH');b=make_taper((0,0),(2.54,0),g,.508,'PTH',max_length_mm=None);self.assertTrue(a.equals_exact(b,0))
 def test_non_doubling(self):
    a,b,res=sample();old,lim=centered_pair('line',[a,b],res);self.assertAlmostEqual(lim,1.25)
    pa=Point(0,0).buffer(.85);pb=Point(2.54,0).buffer(.85);original=pa.union(pb).union(LineString([(0,0),(2.54,0)]).buffer(.254));x=make_taper((0,0),(2.54,0),pa,.508,'PTH',max_length_mm=lim);y=make_taper((2.54,0),(0,0),pb,.508,'PTH',max_length_mm=lim)
    self.assertGreater(x.difference(original).area,.003);self.assertGreater(y.difference(original).area,.003);self.assertTrue(x.difference(original).disjoint(y.difference(original)));self.assertAlmostEqual(x.distance(y),.04)
 def test_distinct_target_layer_net_track(self):
    for key,v in [('target','J.1'),('net','other'),('layer',2),('track','other'),('kind','SMD'),('contact','side'),('track_width_mm',.2),('offset_endpoint_mm',.15),('reason','foreign target clearance')]:
        a,b,res=sample();b[key]=v;self.assertIsNone(centered_pair('line',[a,b],res),key)
 def test_full_existing_uniqueness(self):
    a,b,res=sample();self.assertIsNone(centered_pair('line',[a,b,b],res));self.assertIsNone(centered_pair('line',[a,b],res+res))
 def test_pad_width_cap(self):
    a=Point(0,0).buffer(.85)
    for lim in (-1,0,.1,.84,1.27,2,float('nan')):
        with self.assertRaises(ValueError):make_taper((0,0),(2.54,0),a,.508,'PTH',max_length_mm=lim)
 def test_failed_pair_does_not_evict(self):
    a,b,sel=sample();a0=dict(a);b0=dict(b);sel0=list(sel);aud={'contact_ledger':[a,b]};key=lambda c:c['target']
    out=recover(None,None,{'clearance_mil':8},{'candidates':[a,b]},None,sel,aud,lambda *a,**k:([],{}),lambda *a,**k:False,key)
    self.assertEqual(out,[]);self.assertEqual(sel,sel0);self.assertEqual(a,a0);self.assertEqual(b,b0)
 def test_foreign_or_reserved_gains(self):
    g=box(0,0,.2,.2);q=dict(id='q',expected_add_mm2=.04,net='A',layer=1,gain=g,geometry=g);h=box(.25,0,.45,.2)
    r=dict(id='r',net='B',layer=1,gain=h,geometry=h);self.assertFalse(compatible_shape(q,[r],.2))
    r=dict(r,net='A',gain=g,geometry=g);self.assertFalse(compatible_shape(q,[r],.2))
 def test_already_successful_no_replacement(self):
    a,b,res=sample();b['decision']='verified_actual_added_copper';self.assertIsNone(centered_pair('line',[a,b],res))
if __name__=='__main__':unittest.main()
