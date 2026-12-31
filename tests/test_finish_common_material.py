"""Exact common active material proof tests, synthetic only."""
import unittest
from collections import Counter
from shapely.geometry import box,Polygon
from finish_gerber_bounds import shape
from finish_common_material import remote_changed_upper,check_owner_identity,matched_locals,raw_sets,stable_scope

STEP=1e-6

def reg(x0,y0,x1,y1):
    pts=((x0,y0),(x1,y0),(x1,y1),(x0,y1),(x0,y0))
    return ('region',(pts,))

def ops(*atoms,tag='Copper'):
    return Counter((tag,a) for a in atoms)

class StrictCancellation(unittest.TestCase):
    def test_identical_actual_arc_cancels_only_exact_tag(self):
        a=('CCW',(1.,0.),(0.,1.000003),(0.,0.),.2032)
        lo,hi=shape(a)
        # A single unchanged ambiguous-radius arc has different envelopes
        # but identical realized material in both versions. Actual raw
        # identity is required, not replacing any changed raw geometry.
        self.assertFalse(hi.difference(lo.buffer(STEP*.999,quad_segs=16)).is_empty)
        r=remote_changed_upper(ops(a),ops(a),lo,lo,Polygon(),STEP)
        self.assertEqual(r['exact_common_atoms'],1)
        self.assertTrue(r['new_minus_old']['nonlocal_residual_empty'])
        with self.assertRaises(ValueError):
            remote_changed_upper(ops(a,tag='Copper'),ops(a,tag='Track'),lo,lo,Polygon(),STEP)
    def test_true_remote_nanometre_spur_remains_strict_hold(self):
        a=reg(0,0,1,1);b=reg(1,0.4,1+2*STEP,.400001)
        lo,_=shape(a);lo2,_=shape(b)
        self.assertLess(shape(b)[1].area,.0005) # tiny area is never a waiver
        with self.assertRaisesRegex(ValueError,'real remote edge'):
            remote_changed_upper(ops(a),ops(a,b),lo,lo.union(lo2),Polygon(),STEP)
        # Real same-root addition entirely in allowed taper locality.
        self.assertTrue(remote_changed_upper(ops(a),ops(a,b),lo,lo.union(lo2),box(.9,.3,1.1,.5),STEP)['new_minus_old']['nonlocal_residual_empty'])
    def test_real_1p414nm_diagonal_like_old361_not_common(self):
        # The known older actual geometry had a genuine sqrt(2) nm shift
        # of an edge support. This synthetic tiny corner shift stays HOLD.
        a=reg(0.,0.,1.,1.);b=reg(STEP,STEP,1.+STEP,1.+STEP)
        lo,_=shape(a);lo2,_=shape(b)
        with self.assertRaisesRegex(ValueError,'real remote edge'):
            remote_changed_upper(ops(a),ops(b),lo,lo2,Polygon(),STEP)
    def test_active_width_or_position_diff_not_near_cancelled(self):
        a=('L',(1.,0.),(2.,0.),.2);b=('L',(1.,0.),(2.,0.),.200006)
        lo,_=shape(a);lo2,_=shape(b)
        with self.assertRaisesRegex(ValueError,'real remote edge'):
            remote_changed_upper(ops(a),ops(b),lo,lo2,Polygon(),STEP)
    def test_duplicate_active_tagged_atom_not_cancellable(self):
        a=reg(0.,0.,1.,1.);lo,_=shape(a)
        with self.assertRaises(ValueError):remote_changed_upper(ops(a,a),ops(a,a),lo,lo,Polygon(),STEP)
    def test_non_positive_or_unknown_active_material_never_cancels(self):
        a=reg(0.,0.,1.,1.);lo,_=shape(a)
        for tag in ('Clear','Negative','Unknown'):
            with self.subTest(tag=tag),self.assertRaises(ValueError):
                remote_changed_upper(ops(a,tag=tag),ops(a,tag=tag),lo,lo,Polygon(),STEP)
    def test_common_hash_deterministic_and_distinguishes_metadata(self):
        a=reg(0.,0.,1.,1.);b=reg(0.2,0.2,.4,.4);lo,_=shape(a)
        r=remote_changed_upper(ops(a,b),ops(b,a),lo,lo,Polygon(),STEP)
        self.assertEqual(r['exact_common_atoms'],2)
        self.assertEqual(r['exact_common_tagged_sha256'],remote_changed_upper(ops(b,a),ops(a,b),lo,lo,Polygon(),STEP)['exact_common_tagged_sha256'])
        self.assertNotEqual(r['exact_common_tagged_sha256'],remote_changed_upper(ops(a),ops(a),lo,lo,Polygon(),STEP)['exact_common_tagged_sha256'])

class PhysicalOwner(unittest.TestCase):
    def setUp(self):
        self.a=reg(0,0,1,1);self.b=reg(0,0,2,2)
        self.k=frozenset({('J1.1','GND')});self.other=frozenset({('J2.1','GND')})
        self.c={self.a:('GND','parent-A')};self.o={self.a:self.k}
        self.scopes={('GND',1):{'parent':'parent-A','changed':True}};self.geo={'GND':{}}
    def test_exact_same_parent_and_root(self):
        check_owner_identity(self.c,self.c,self.o,self.o,self.scopes,self.geo,1)
    def test_wrong_parent_same_shape_or_changed_physical_root_rejected(self):
        for c,o in (({self.a:('GND','parent-B')},self.o),(self.c,{self.a:self.other}),
                    ({self.a:('PWR','parent-A')},{self.a:frozenset({('J1.1','PWR')})})):
            with self.subTest(c=c,o=o),self.assertRaises(ValueError):
                check_owner_identity(self.c,c,self.o,o,self.scopes,self.geo,1)
    def test_changed_atom_needs_actual_changed_declared_same_id_cache(self):
        after={self.b:('GND','parent-A')};owners={self.b:self.k}
        check_owner_identity(self.c,after,self.o,owners,self.scopes,self.geo,1)
        for scope in ({}, {('GND',1):{'parent':'parent-A','changed':False}},
                      {('GND',1):{'parent':'parent-B','changed':True}}):
            with self.subTest(scope=scope),self.assertRaises(ValueError):
                check_owner_identity(self.c,after,self.o,owners,scope,self.geo,1)
    def test_wrong_actual_root_even_if_identical_raw_shape(self):
        a=self.a;root={self.k:box(-1,-1,2,2)}
        actual=[('Copper',a)];mapped={('region','PWR',0):(a,(0,))}
        with self.assertRaises(ValueError):raw_sets(actual,root,mapped,{'PWR':{'parent':'X'}})
    def test_old_361_scope_absent_no_common_branch(self):
        self.assertIsNone(stable_scope(None,None,None,{},None))
        self.assertIsNone(stable_scope(None,None,None,{},dict(stage='copper',evidence={})))
    def test_larger_locality_cannot_be_supplied_for_remote_waiver(self):
        g=box(1,1,1.5,1.5)
        x=dict(id='a',geometry=g,layer=1,net='GND')
        with self.assertRaises(ValueError):matched_locals([x],[x],[],{},'GND',.452,box(-20,-20,20,20))

if __name__=='__main__':unittest.main()

