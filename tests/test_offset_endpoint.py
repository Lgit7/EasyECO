import pathlib,argparse,sys
p=argparse.ArgumentParser(add_help=False)
p.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parent.parent/'app'))
opt,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,opt.app)
"""Synthetic off-center endpoint containment and same actual copper checks."""
import sys,unittest
from pathlib import Path
from shapely.geometry import box,Point
from shapely.ops import unary_union
from skill_finish_exec import offset_endpoint_witness,make_taper
class OffsetEndpoint(unittest.TestCase):
    def setUp(self):
        self.contact=dict(kind='SMD',contact='endpoint',net='SIGNAL',layer=1)
        self.target=dict(supported=True,net='SIGNAL',layers={1},center=(0.,0.),target_geometry=box(-.7,-.5,.7,.5))
        self.center=(.25,.05)
    def test_actual_inside_measured_shoulder(self):
        off=offset_endpoint_witness(self.contact,self.target,self.center,box(-.8,-.6,2,.6))
        self.assertGreater(off,.003)
        g=make_taper(self.center,(1.8,.05),self.target['target_geometry'],.15,'SMD')
        self.assertGreater(g.area,.01)
    def test_outside_edge_or_other_net_rejected(self):
        for c in (dict(self.contact,contact='edge'),dict(self.contact,net='OTHER'),dict(self.contact,layer=2),dict(self.contact,kind='width')):
            with self.assertRaises(ValueError):offset_endpoint_witness(c,self.target,self.center)
        for loc in ((.7,0.),(.8,0.),(0.,.5)):
            with self.assertRaises(ValueError):offset_endpoint_witness(self.contact,self.target,loc)
    def test_unsupported_eccentric_or_slot_rejected(self):
        with self.assertRaises(ValueError):offset_endpoint_witness(self.contact,dict(self.target,supported=False),self.center)
    def test_actual_contact_root_must_span_pad_and_endpoint(self):
        for g in (box(-.1,-.1,.1,.1),box(.2,0.,.4,.2)):
            with self.assertRaises(ValueError):offset_endpoint_witness(self.contact,self.target,self.center,g)
    def test_two_disconnected_copper_shapes_are_not_one_root(self):
        separate=unary_union([box(-.06,-.06,.06,.06),box(.20,0,.32,.10)])
        self.assertTrue(separate.covers(Point(0,0)) and separate.covers(Point(*self.center)))
        with self.assertRaises(ValueError):offset_endpoint_witness(self.contact,self.target,self.center,separate)
    def test_missing_width_or_short_neck_remains_rejected(self):
        offset_endpoint_witness(self.contact,self.target,self.center)
        for endpoint,w in [((.3,.05),.15),((.4,.05),.15),((1.8,.05),0)]:
            with self.assertRaises(ValueError):make_taper(self.center,endpoint,self.target['target_geometry'],w,'SMD')
if __name__=='__main__':unittest.main(verbosity=2)
