"""Pure synthetic geometry, self-contained aside from application modules."""
# Run directly from a checkout, or point at an alternate isolated app directory.
import sys
from pathlib import Path
if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(add_help=False)
    ap.add_argument('--app',type=Path,default=Path(__file__).resolve().parents[1]/'app')
    local,rest=ap.parse_known_args()
    sys.path.insert(0,str(local.app.resolve(strict=True)))
    sys.argv[1:]=rest
import unittest,copy
from shapely.geometry import LineString,MultiLineString,Polygon,box
from power_witness_bank import fit_trial_bank,SUPPORTED_REASON

class RailTest(unittest.TestCase):
    def setUp(self):
        pts=[(1.,1.),(5.,1.),(5.,4.)]
        self.p=dict(net='VRAIL',layer=1,status='unresolved',bank_geometry_supported=False,issues=[SUPPORTED_REASON],scope='prospective_geometry_not_copper_or_electrical_proof',anchors=[dict(ref='P'+str(i),pin='1',xy_mm=xy) for i,xy in enumerate(pts)])
        self.c=[dict(ref=a['ref'],pin=a['pin'],xy=a['xy_mm']) for a in self.p['anchors']]
        self.kw=dict(prior=self.p,centres=self.c,route=LineString(pts),allowed=box(0,0,7,6),foreign_guard=Polygon(),pad_guard=Polygon(),width=1.,neck=.35,single_explicit_rail=True)
    def go(self,**changes):return fit_trial_bank(**dict(self.kw,**changes))
    def test_positive(self):
        g,p=self.go();self.assertIsNotNone(g);self.assertEqual(p['hard_guard_overlap_mm2'],0);self.assertTrue(g.is_valid);self.assertFalse(g.interiors);self.assertTrue(p['original_route_unchanged']);self.assertIn('required',p['scope'])
    def test_guard_is_cut_not_bridged(self):
        # Opposite edge touches foreign clearance but must not destroy route.
        obstacle=box(2.8,2.8,3.4,5.8)
        g,p=self.go(pad_guard=obstacle);self.assertIsNotNone(g);self.assertAlmostEqual(g.intersection(obstacle).area,0)
    def test_existing_foreign_track_or_pad_inside_required_width_prevents(self):
        for k in ('foreign_guard','pad_guard'):
            with self.subTest(k=k):
                self.assertIsNone(self.go(**{k:box(2,1.1,3,1.3)})[0])
    def test_board_or_keepout_fail(self):self.assertIsNone(self.go(allowed=box(0,0,4.9,6))[0])
    def test_unbound_source_or_bad_meta_fail(self):
        for p in (dict(self.p,net='SW_NODE'),dict(self.p,issues=['missing same-net pad']),dict(self.p,scope='unknown'),dict(self.p,bank_geometry_supported=True)):
            self.assertIsNone(self.go(prior=p)[0])
    def test_multi_rail_not_arbitrated(self):self.assertIsNone(self.go(single_explicit_rail=False)[0])
    def test_wrong_anchor(self):
        c=copy.deepcopy(self.c);c[0]['xy']=(1.01,1.0);self.assertIsNone(self.go(centres=c)[0])
    def test_duplicate_or_unknown_anchors(self):
        self.assertIsNone(self.go(centres=self.c+self.c[:1])[0]);self.assertIsNone(self.go(centres=self.c[:-1])[0])
    def test_empty_witness_or_unknown_guard(self):
        self.assertIsNone(self.go(route=LineString())[0]);self.assertIsNone(self.go(pad_guard=None)[0]);self.assertIsNone(self.go(foreign_guard=LineString([(9,9),(10,10)]))[0])
    def test_disconnected_witness(self):
        r=MultiLineString([[(1,1),(5,1)],[(5,1.05),(5,4)]]);self.assertIsNone(self.go(route=r)[0])
    def test_complexity_cap(self):
        r=MultiLineString([[(1+i*.01,1),(1+(i+1)*.01,1)] for i in range(400)]+[[(5,1),(5,4)]]);self.assertIsNone(self.go(route=r)[0])
    def test_realised_pad_adapter(self):
        from power_witness_bank import fit_native_pad_row_bank
        mm=.0254
        pads=[dict(ref=a['ref'],pin=a['pin'],net='VRAIL',layers=[1,2],xy=[t/mm for t in a['xy']],box=[(a['xy'][0]-.1)/mm,(a['xy'][1]-.1)/mm,(a['xy'][0]+.1)/mm,(a['xy'][1]+.1)/mm]) for a in self.c]
        args={k:v for k,v in self.kw.items() if k!='pad_guard'}
        def call(ps):return fit_native_pad_row_bank(**args,pad_rows=ps,clearance_mil=8)
        self.assertIsNotNone(call(pads)[0]);self.assertIsNone(call(pads[1:])[0]);self.assertIsNone(call(pads+pads[:1])[0])
        ob=dict(ref='PX',pin='1',net='',layers=[1],xy=[2.4/mm,1.16/mm],box=[2.3/mm,1.1/mm,2.5/mm,1.2/mm])
        self.assertIsNone(call(pads+[ob])[0]);self.assertIsNotNone(call(pads+[dict(ob,layers=[2])])[0])
    def test_offgrid_corner_invasions_fail_even_when_valid_simple(self):
        from power_witness_bank import verify_observed_shape
        q=.0001*.0254;route=LineString([(1,1),(5,1)]);a=[dict(xy=(1,1)),dict(xy=(5,1))];allowed=box(0,0,6,2)
        self.assertTrue(verify_observed_shape(box(.1,.5,5.9,1.5),allowed,route,a,1,.35))
        with self.assertRaisesRegex(ValueError,'clearance domain'):verify_observed_shape(box(.1,.5,6+q/3,1.5),allowed,route,a,1,.35)
        with self.assertRaisesRegex(ValueError,'required routed witness'):verify_observed_shape(box(.1,.5,5.9,1.1),allowed,route,a,1,.35)
    def test_saved_precision_guard_independent(self):
        from power_witness_bank import verify_saved_witness
        d=box(0,0,6,2); proof=dict(strategy='post_route_verified_anchor_bank',net='VRAIL',layer=1,region_names=['X'],width_mm=1,min_neck_mm=.35,anchors=[dict(xy=(1,1)),dict(xy=(5,1))],route_polylines=[[(1,1),(5,1)]],bank_realization={'physical_domain_wkb':d.wkb_hex})
        reg=dict(name='X');po=dict(net='VRAIL',layer=1,groups=[{'paths':[[]]}])
        self.assertTrue(verify_saved_witness([proof],reg,po,box(.1,.5,5.9,1.5)))
        with self.assertRaisesRegex(ValueError,'clearance domain'):verify_saved_witness([proof],reg,po,box(.1,.5,6.0000001,1.5))
        with self.assertRaisesRegex(ValueError,'identity/ring'):verify_saved_witness([proof],reg,dict(po,layer=2),box(.1,.5,5.9,1.5))
        self.assertIsNone(verify_saved_witness([proof],dict(name='Other'),po,box(0,0,8,3)))
    def test_no_hole_fill(self):
        # Four guards force an enclosed interior island through the compact zone; rejection
        # or exact disjoint shapes are valid, but never erase the physical exclusion.
        g,_=self.go(pad_guard=box(3.9,1.7,4.1,1.9))
        if g is not None:self.assertAlmostEqual(g.intersection(box(3.9,1.7,4.1,1.9)).area,0);self.assertFalse(g.interiors)
if __name__=='__main__':unittest.main()
