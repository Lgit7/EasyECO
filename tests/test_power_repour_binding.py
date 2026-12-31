"""Synthetic geometry/rejection tests; actual native replay is separate."""
import unittest,copy,json
from unittest.mock import patch
from shapely.geometry import Polygon,box,Point
from power_repour_binding import cache_witness,unique_owners,prove_neck,native_pairs,bind_changed_power
from collections import Counter
MM=.0254
def square_path():
    return [['M',0.,0.],['L',40.,0.],['L',40.,40.],['L',0.,40.],['L',0.,0.],['Z']]
def fixture():
    path=square_path();xy=[tuple(v*MM for v in p[1:]) for p in path[:-1]]
    group={'mode':'solid','width':0.,'paths':[path]}
    cache={'category':'cached','groups':[group]}
    pour={'pourType':{'pourType':'SOLID','fineness':8},'keepIsland':False}
    ops=[('region',(tuple(xy),))]+[('L',a,b,.2032) for a,b in zip(xy,xy[1:])]
    return cache,pour,ops
def actual_objects():
    return [dict(name='J.1',net='PWR',center=(0.,0.),kind='PTH',supported=True,layers={1,2}),dict(name='J.2',net='PWR',center=(2.,0.),kind='PTH',supported=True,layers={1,2})]
class Cases(unittest.TestCase):
 def test_exact_cache_geometry(self):
    c,p,ops=fixture();self.assertEqual(cache_witness(ops,c,p,1e-6)['actual_atoms'],5)
    c2,p2,ops2=fixture();ops2[1]=('L',ops2[1][2],ops2[1][1],ops2[1][3]);self.assertEqual(cache_witness(ops2,c2,p2,1e-6)['filled_groups'],1)
 def test_no_unmatched_or_remote_atom(self):
    c,p,ops=fixture()
    for o in (ops+[('L',(4.,4.),(5.,4.),.2032)],ops[:-1],ops[:-1]+[ops[1]],ops[:-1]+[('L',(1.,2.),(1.,3.),.2032)]):
        with self.assertRaises(ValueError):cache_witness(o,c,p,1e-6)
 def test_wrong_width_endpoint_layer_shape(self):
    c,p,ops=fixture();q=list(ops);q[1]=('L',ops[1][1],ops[1][2],.254)
    with self.assertRaises(ValueError):cache_witness(q,c,p,1e-6)
    q=list(ops);q[1]=('L',(.000002,0),ops[1][2],.2032)
    with self.assertRaises(ValueError):cache_witness(q,c,p,1e-6)
    q=list(ops);q[0]=('region',(tuple(box(0,0,1.1,1.1).exterior.coords),))
    with self.assertRaises(ValueError):cache_witness(q,c,p,1e-6)
 def test_no_unknown_fixed_bank_or_cache(self):
    c,p,ops=fixture()
    for bad in (dict(p,keepIsland=True),dict(p,pourType={'pourType':'GRID','fineness':8})):
        with self.assertRaises(ValueError):cache_witness(ops,c,bad,1e-6)
    with self.assertRaises(ValueError):cache_witness(ops,{'category':'cached','groups':[]},p,1e-6)
 def test_physical_neck_full_route(self):
    obj=actual_objects();key=frozenset((x['name'],x['net']) for x in obj);root=box(-.4,-.4,2.4,.4)
    self.assertTrue(all(x['connected_all_anchors'] for x in prove_neck(key,[root,root],obj,[[(0,0),(2,0)]],.5)))
    for bad in (box(-.4,-.245,2.4,.245),root.difference(box(.9,-.5,1.1,.5)),root.difference(box(.95,-.4,1.05,.01))):
        with self.assertRaises(ValueError):prove_neck(key,[root,bad],obj,[[(0,0),(2,0)]],.5)
    with self.assertRaises(ValueError):prove_neck(key,[root,root],obj,[[(0,0),(1,0)]],.5)
 def test_unique_root(self):
    op=('L',(0.,0.),(1.,0.),.2);a=frozenset([('A.1','PWR')]);b=frozenset([('B.1','signal')])
    self.assertEqual(unique_owners([op],{a:box(-1,-1,2,1)})[op],a)
    for roots in ({b:box(5,5,7,7)},{a:box(-1,-1,2,1),b:box(-1,-1,2,1)}):
        with self.assertRaises(ValueError):unique_owners([op],roots)
 def test_native_identity(self):
    p={'netName':'PWR','layerId':1,'path':[[0,0,'L',40,0]],'name':'fixed'}
    k=json.dumps(['POURED','p'],separators=(',',':'))
    a={('POUR','p'):p,('POURED',k):{'pourFill':[{'id':'old'}]}}
    b={('POUR','p'):p,('POURED',k):{'pourFill':[{'id':'new'}]}}
    def get(ix):return ix,{},ix,[]
    def records(ix,kind):return [(t,i,b[t,i] if ix=='B' else a[t,i]) for (t,i) in (b if ix=='B' else a)]
    with patch('pcb_review.inspect_project',side_effect=get),patch('native.records',side_effect=records),patch('skill_copper_stage.region_model',return_value=({},None)):
        pair,_=native_pairs('A','B',a);self.assertTrue(pair['PWR',1]['changed'])
        # Definition mutation is never repour authority.
        old=b[('POUR','p')];b[('POUR','p')]=dict(old,path=[[0,0,'L',50,0]])
        with self.assertRaises(ValueError):native_pairs('A','B',a)
        b[('POUR','p')]=old
        b.pop(('POURED',k))
        with self.assertRaises(ValueError):native_pairs('A','B',a)
 def test_unauthorized_power_or_wrong_layer(self):
    a=('L',(0.,0.),(1.,0.),.2);b=('L',(0.,0.),(1.,0.),.25)
    key=frozenset([('J.1','PWR'),('J.2','PWR')]);r={key:box(-1,-1,3,1)}
    scope={('PWR',1):{'changed':True,'parent':'p'}}
    with patch('power_repour_binding.native_pairs',return_value=(scope,[{},{}])):
        for policy in ({},{'power_copper_plan':[{'net':'OTHER','layer':1}]},{'power_copper_plan':[{'net':'PWR','layer':2}]},{'power_copper_plan':[{'net':'PWR','layer':1,'anchors':[['J','1']]}]}):
            with self.assertRaises(ValueError):bind_changed_power(None,None,{},policy,None,1,[r]*4,[('Copper',a)],[('Copper',b)],box(10,10,11,11),[],actual_objects(),'GND',1e-6)
    scope[('PWR',1)]['changed']=False
    with patch('power_repour_binding.native_pairs',return_value=(scope,[{},{}])):
        with self.assertRaises(ValueError):bind_changed_power(None,None,{}, {},None,1,[r]*4,[('Copper',a)],[('Copper',b)],box(10,10,11,11),[],actual_objects(),'GND',1e-6)
 def test_remote_area_or_unknown_root(self):
    old=('L',(0.,0.),(1.,0.),.2);new=('L',(0.,0.),(1.,0.),.25)
    key=frozenset([('J.1','PWR'),('J.2','PWR')]);a={key:box(-.4,-.4,2.4,.4)};b={key:box(-.4,-.4,2.6,.4)}
    scope={('PWR',1):{'changed':True,'parent':'p'}}
    with patch('power_repour_binding.native_pairs',return_value=(scope,[{},{}])):
        with self.assertRaises(ValueError):bind_changed_power(None,None,{}, {},None,1,[a,a,b,b],[('Copper',old)],[('Copper',new)],box(10,10,11,11),[],actual_objects(),'GND',1e-6)
 def test_aggregate_root_budget_not_per_net_waiver(self):
    pa=frozenset([('J.1','PWR')]);ga=frozenset([('G.1','GND')])
    a={pa:box(0,0,1,1),ga:box(3,0,4,1)}
    b={pa:box(0,0,1.0003,1),ga:box(3,0,4.0003,1)}
    old=[('Copper',('L',(.3,.5),(.7,.5),.2)),('Copper',('L',(3.3,.5),(3.7,.5),.2))]
    new=[('Copper',('L',(.3,.5),(.7,.5),.21)),('Copper',('L',(3.3,.5),(3.7,.5),.21))]
    scope={('PWR',1):{'changed':True,'parent':'p'},('GND',1):{'changed':True,'parent':'g'}}
    with patch('power_repour_binding.native_pairs',return_value=(scope,[{},{}])):
        with self.assertRaisesRegex(ValueError,'sum of per-root'):bind_changed_power(None,None,{}, {},None,1,[a,a,b,b],old,new,box(10,10,11,11),[],actual_objects(),'GND',1e-6)
 def test_multiple_same_net_roots_rejected(self):
    a=('L',(0.,0.),(1.,0.),.2);b=('L',(0.,0.),(1.,0.),.25)
    k1=frozenset([('J.1','PWR')]);k2=frozenset([('J.2','PWR')]);r={k1:box(-1,-1,2,1),k2:box(3,-1,4,1)}
    with patch('power_repour_binding.native_pairs',return_value=({('PWR',1):{'changed':True,'parent':'p'}},[{},{}])):
        with self.assertRaisesRegex(ValueError,'not a unique'):bind_changed_power(None,None,{}, {},None,1,[r]*4,[('Copper',a)],[('Copper',b)],box(10,10,11,11),[],actual_objects(),'GND',1e-6)
if __name__=='__main__':unittest.main()
