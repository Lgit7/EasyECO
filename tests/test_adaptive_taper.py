import pathlib,argparse,sys
p=argparse.ArgumentParser(add_help=False)
p.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parent.parent/'app'))
opt,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,opt.app)
import unittest
from unittest.mock import patch
from shapely.geometry import box
import skill_finish_exec as s
from copy import deepcopy

def obj(i,shape,net='A',layer=1,gain=None):
    return dict(id=i,geometry=shape,gain=shape if gain is None else gain,layer=layer,net=net,expected_add_mm2=(shape if gain is None else gain).area)
def c(i):
    return dict(kind='SMD',target='Y.'+str(i),track='T'+str(i),contact='endpoint',layer=1,net='A',end_mm=[float(i),0.])
def row(i,decision,ident=None):
    q=dict(c(i),decision=decision,reason='initial')
    if ident:q['id']=ident
    return q
def arr(i,shape):
    return dict(obj(str(i),shape),kind='SMD',candidate_contact=c(i))

class Shapes(unittest.TestCase):
    def setUp(self):
        self.a=obj('a',box(0,0,1,1));self.b=obj('b',box(2,0,3,1))
    def test_improved(self):self.assertTrue(s.compatible_shape(self.b,[self.a],.2))
    def test_retains_identifier(self):self.b['id']='a';self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_contact_on_other_layer(self):
        self.b.update(layer=2,gain=self.a['geometry'],geometry=self.a['geometry']);self.assertTrue(s.compatible_shape(self.b,[self.a],.2))
    def test_touching_existing_gain(self):self.b.update(gain=box(1,0,2,1));self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_distinct_gain_but_foreign_too_close(self):
        self.b.update(net='B',geometry=box(1.05,0,2,1));self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_wrong_net_empty(self):self.b['net']='';self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_no_overlapping_dirty_geometry(self):self.b['gain']=box(0,0,0,0);self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_missing_positive_gain(self):self.b['expected_add_mm2']=.0009;self.assertFalse(s.compatible_shape(self.b,[self.a],.2))
    def test_nan_clearance(self):
        with self.assertRaises(ValueError):s.compatible_shape(self.b,[self.a],float('nan'))
    def test_min_shoulder_same_for_every_profile(self):
        for i in range(5):
            with self.assertRaisesRegex(ValueError,'shoulder'):s.make_taper((0,0),(2,0),box(-.3,-.105,.3,.105),.2,'SMD',i)
    def test_unknown_profile(self):
        with self.assertRaisesRegex(ValueError,'profile'):s.make_taper((0,0),(2,0),box(-.3,-.3,.3,.3),.2,'SMD',-1)
    def test_narrower_variants_keep_actual_min_weld(self):
        t=box(-.4,-.5,.4,.5);g=[s.make_taper((0,0),(3,0),t,.2,'SMD',i) for i in range(5)]
        self.assertEqual([x.area for x in g],sorted([x.area for x in g],reverse=True));self.assertTrue(all(x.is_valid for x in g))

class Preserve(unittest.TestCase):
    def fake(self,idx,cam,policy,inv,proof,i):
        sel=[arr(1,box(0,0,1,1))]
        l=[row(1,'planned_not_verified','1'),row(2,'unresolved'),row(3,'no_useful_copper'),row(4,'unresolved')]
        if i:
            for number,shape in [(2,box(2,0,3,1)),(3,box(3.5,0,4.5,1)),(4,box(.5,.5,1.5,1.5))]:
                sel.append(arr(number,shape));l[number-1].update(id=str(number),decision='planned_not_verified')
        return sel,dict(contact_ledger=l)
    def test_only_adds_unresolved_no_conflict_never_overwrites(self):
        with patch.object(s,'_plan_profile',self.fake):items,ledger=s.plan(None,None,{},None,None)
        self.assertEqual([q['id'] for q in items],['1','2']);self.assertEqual(ledger['adaptive_ids'],['2'])
        self.assertEqual(ledger['counts'],{'planned_not_verified':2,'unresolved':1,'no_useful_copper':1})
        self.assertEqual(ledger['contact_ledger'][1]['initial_failure'],'initial')
    def test_ambiguous_initial_ledger_rejected(self):
        def fake(*args):
            q,l=self.fake(*args);l['contact_ledger'].append(dict(l['contact_ledger'][0]));return q,l
        with patch.object(s,'_plan_profile',fake),self.assertRaisesRegex(ValueError,'ambiguous'):s.plan(None,None,{},None,None)
    def test_changed_contact_set_rejected(self):
        def fake(*args):
            q,l=self.fake(*args)
            if args[-1]:l['contact_ledger'][0]['net']='B'
            return q,l
        with patch.object(s,'_plan_profile',fake),self.assertRaisesRegex(ValueError,'changed'):s.plan(None,None,{},None,None)

if __name__ == '__main__':
    unittest.main(verbosity=2)
