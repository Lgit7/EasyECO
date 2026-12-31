"""Narrow controlled-repour unit gates. All fixtures synthetic; no native output or approval."""
import math,unittest,zipfile,tempfile
from pathlib import Path
from shapely.geometry import box
from controlled_copper_repour import (GRID,STEP,native_segment_bound,raw_stroke_bound,
                                     cache_geometry,map_copper,pair_cache_bounds,ring_matches,
                                     compare_inventory,check_layer_area,check_edge)
from derived_gerber_fs46 import LAYER_NAMES
from copper_initial_stability import proof_same

def square(dx=0.):
    pts=[(1+dx,1),(2+dx,1),(2+dx,2),(1+dx,2),(1+dx,1)]
    seg=[('L',a,b) for a,b in zip(pts,pts[1:])]
    region=('region',(tuple(pts),))
    return seg,region

def mapped(dx=0.,net='GND',parent='p',width=.2):
    seg,r=square(dx)
    G={net:dict(parent=parent,strokes={(0,0,i):(q,width) for i,q in enumerate(seg)},regions={0:{0:seg}})}
    O=[('Copper',r)]+[('Copper',(*q,width)) for q in seg]
    roots={frozenset({('J1.1',net)}):box(.5,.5,3,3)}
    return G,O,roots

class NativeBounds(unittest.TestCase):
    def test_line_grid_and_true_axial_shift(self):
        a=('L',(0.,0.),(1.,0.));b=('L',(.25*GRID,.25*GRID),(1+.25*GRID,.25*GRID))
        self.assertLess(native_segment_bound(a,b),GRID)
        for c in (('L',(0.,GRID),(1.,GRID)),('L',(2*GRID,0.),(1+2*GRID,0.)),('L',(0.,0.),(1.,.6*GRID))):
            with self.subTest(c=c),self.assertRaises(ValueError):native_segment_bound(a,c)
    def test_native_radius_centre_and_direction_hard(self):
        a=('CCW',(1.,0.),(0.,1.),(0.,0.),math.pi/2,1.)
        t=.25*GRID;b=('CCW',(1+t,t),(t,1+t),(t,t),math.pi/2,1.)
        self.assertLess(native_segment_bound(a,b),GRID)
        for x in (('CCW',(1+GRID,0.),(GRID,1.),(GRID,0.),math.pi/2,1.),
                  ('CCW',(1+GRID/4,0.),(0.,1+GRID/4),(0.,0.),math.pi/2,1+GRID/4),
                  ('CW',(1.,0.),(0.,1.),(0.,0.),-3*math.pi/2,1.)):
            with self.subTest(x=x),self.assertRaises(ValueError):native_segment_bound(a,x)
    def test_actual_annulus_and_aperture(self):
        a=('CCW',(1.,0.),(0.,1.),(0.,0.),.2);b=('CCW',(1.,0.),(0.,1+STEP),(0.,0.),.2)
        self.assertGreaterEqual(raw_stroke_bound(a,b),.9999*STEP)
        with self.assertRaises(ValueError):raw_stroke_bound(a,(*b[:-1],.20001))
        with self.assertRaises(ValueError):raw_stroke_bound(a,('CW',*b[1:]))
    def test_report_numeric_comparison_does_not_accept_missing_semantics(self):
        self.assertTrue(proof_same({'root':1,'area':1e-5},{'root':1,'area':1e-5+1e-12}))
        for b in ({'root':2,'area':1e-5},{'root':1},{'root':1,'area':1e-4},{'root':True,'area':1e-5}):
            self.assertFalse(proof_same({'root':1,'area':1e-5},b))

class OriginalPhysicalGates(unittest.TestCase):
    def test_old_per_net_and_total_area_with_reserve(self):
        m=dict(uncoupled_gain_upper=.0003,uncoupled_loss_upper=.0002)
        r=dict(gain_upper_mm2=.0002,loss_upper_mm2=.0001)
        check_layer_area(m,[r,r])
        with self.assertRaises(ValueError):check_layer_area(dict(m,uncoupled_gain_upper=.0005),[r])
        with self.assertRaises(ValueError):check_layer_area(m,[r,r,r])
        with self.assertRaises(ValueError):check_layer_area(m,[dict(r,gain_upper_mm2=.0005)])
        with self.assertRaises(ValueError):check_layer_area(dict(m,uncoupled_loss_upper=float('nan')),[r])
    def test_actual_root_spacing_edge_or_topology_does_not_become_controlled(self):
        from shapely import union_all
        from shapely.geometry import Point
        from finish_repour_proof import hard_graph
        outline=box(0,0,8,8);a=box(1,1,2,2);b=box(3,1,4,2);good=union_all([a,b])
        anchors=[('J1.1','GND',Point(1.5,1.5)),('J1.2','PWR',Point(3.5,1.5))]
        hard_graph((good,good,good,good),anchors,.254,.5,outline,exact_edge=.51)
        for changed in (union_all([a,b,box(5,5,5.1,5.1)]),
                        union_all([a,box(2.2,1,4,2)]),
                        union_all([a,b,box(2,1.2,3,1.8)])):
            with self.assertRaises(ValueError):hard_graph((good,good,changed,changed),anchors,.254,.5,outline,exact_edge=.51)
        from decimal import Decimal
        check_edge(Decimal('0.500000'),.5)
        with self.assertRaises(ValueError):check_edge(Decimal('0.499999'),.5)
    def test_unproved_geometry_neck_still_rejected(self):
        from shapely.geometry import Point
        from power_repour_binding import prove_neck
        anchors=frozenset({('A.1','PWR'),('B.1','PWR')})
        objs=[dict(name='A.1',center=(1.,1.)),dict(name='B.1',center=(3.,1.))]
        route=[[(1.,1.),(3.,1.)]]
        deep=box(.6,.6,3.4,1.4);narrow=box(.6,.8,3.4,1.2)
        prove_neck(anchors,(deep,deep),objs,route,.5)
        with self.assertRaises(ValueError):prove_neck(anchors,(deep,narrow),objs,route,.5)


class Ownership(unittest.TestCase):
    def test_complete_same_id_native_atom_and_region_pair(self):
        g,a,r=mapped();h,b,s=mapped(STEP)
        m,n=map_copper(a,r,g),map_copper(b,s,h)
        report=pair_cache_bounds(g,h,m,n)
        self.assertEqual(report['pair_count'],5)
        self.assertLess(report['actual_raw_displacement_upper_mm'],GRID)
    def test_omitted_duplicate_wrong_net_or_shape_rejected(self):
        g,a,r=mapped()
        for q in (a[1:],a+a[:1],a[:-1],a[:-1]+[('Copper',('L',(7.,7.),(7.,8.),.2))]):
            with self.subTest(q=q),self.assertRaises(ValueError):map_copper(q,r,g)
        with self.assertRaises(ValueError):map_copper(a,r,{'OTHER':g['GND']})
        ambiguous=dict(r);ambiguous[frozenset({('J2.1','OTHER')})]=next(iter(r.values()))
        with self.assertRaises(ValueError):map_copper(a,ambiguous,g)
    def test_same_parent_requires_full_topology_and_source_bound(self):
        g,a,r=mapped();m=map_copper(a,r,g)
        for args in (dict(dx=3*GRID),dict(dx=STEP,parent='different'),dict(dx=STEP,width=.20001)):
            h,b,s=mapped(**args);n=map_copper(b,s,h)
            with self.subTest(args=args),self.assertRaises(ValueError):pair_cache_bounds(g,h,m,n)
        with self.assertRaises(ValueError):pair_cache_bounds(g,g,m,{k:v for k,v in m.items() if k[0]!='region'})
    def test_unknown_native_geometry_group_rejected(self):
        model={'objects':[dict(category='cached',parent_id='p',net='GND',layer=1,groups=[dict(mode='unknown',paths=[[]],width=0)])]}
        scope={('GND',1):dict(parent='p',pour={'pourType':{'pourType':'SOLID','fineness':8},'keepIsland':False})}
        with self.assertRaises(ValueError):cache_geometry(model,scope,1)
    def test_cut_in_association_does_not_accept_arbitrary_bent_point(self):
        seg,r=square()
        self.assertTrue(ring_matches(r[1][0],seg,set()))
        p=list(r[1][0]);p.insert(1,(1.5,1.001))
        self.assertFalse(ring_matches(p,seg,{p[1]}))

class CanonicalPhysicalRootRows(unittest.TestCase):
    def test_root_key_is_unique_actual_net_and_sorted_anchor_names(self):
        from controlled_copper_repour import physical_root_identity
        k=frozenset({('J8.2','GND'),('J1.4','GND')})
        self.assertEqual(physical_root_identity(k),('GND',('J1.4','J8.2')))
        for bad in (frozenset(),frozenset({('J1.1','GND'),('J1.1','PWR')}),
                    frozenset({('','GND')}),frozenset({('J1.1','')}),
                    frozenset({('J1.1',1)}),frozenset({('J1.1',)})):
            with self.subTest(bad=bad),self.assertRaises(ValueError):physical_root_identity(bad)
    def test_only_canonical_order_not_numeric_or_root_changes(self):
        from controlled_copper_repour import canonical_per_root
        import copy
        rows=[dict(net='PWR',anchors=['J3.1','J1.2'],gain_upper_mm2=.00010321,loss_upper_mm2=.00002097),
              dict(net='GND',anchors=['J2.1','J1.1'],gain_upper_mm2=.0000053,loss_upper_mm2=.0000047),
              dict(net='OTHER',anchors=['J2.2'],gain_upper_mm2=0.,loss_upper_mm2=.0000001)]
        before=copy.deepcopy(rows);out=canonical_per_root(rows)
        self.assertEqual(rows,before)
        self.assertEqual(out,canonical_per_root(list(reversed(rows))))
        self.assertEqual([(v['net'],v['anchors']) for v in out],[('GND',['J1.1','J2.1']),('OTHER',['J2.2']),('PWR',['J1.2','J3.1'])])
        self.assertEqual({v['net']:(v['gain_upper_mm2'],v['loss_upper_mm2']) for v in rows},
                         {v['net']:(v['gain_upper_mm2'],v['loss_upper_mm2']) for v in out})
        for bad in (rows+[dict(rows[0],anchors=list(reversed(rows[0]['anchors'])))],
                    rows+[dict(net='GND',anchors=['J1.1'])],
                    [dict(net='',anchors=['A.1'])],[dict(net='GND',anchors=[])],
                    [dict(net='GND',anchors=['A.1','A.1'])],[dict(net='GND',anchors=[None])]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):canonical_per_root(bad)
    def test_hash_seed_and_arbitrary_root_traversal_are_deterministic(self):
        import subprocess,sys,os,json
        app=str(Path(__file__).resolve().parents[1]/'app')
        snippet="""import json
from controlled_copper_repour import physical_root_identity,canonical_per_root
rootset={frozenset({('H5.4','GND'),('H1.2','GND')}),frozenset({('J2.1','PWR3V3'),('J3.1','PWR3V3')}),frozenset({('K1.2','OTHER')})}
metrics={'GND':(0.0000123,0.000024),'PWR3V3':(0.000031,0.000042),'OTHER':(0.0,0.00000001)}
rows=[]
for root in rootset:
    n,anchors=physical_root_identity(root)
    rows.append(dict(net=n,anchors=list(reversed(anchors)),gain_upper_mm2=metrics[n][0],loss_upper_mm2=metrics[n][1]))
print(json.dumps(canonical_per_root(rows),ensure_ascii=False,sort_keys=True,separators=(',',':')))
"""
        results=[]
        for seed in ('0','7','37','2147483647'):
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONHASHSEED=seed,PYTHONPATH=app)
            results.append(subprocess.check_output([sys.executable,'-B','-c',snippet],env=env,text=True))
        self.assertTrue(all(v==results[0] for v in results))
        self.assertEqual([r['net'] for r in json.loads(results[0])],['GND','OTHER','PWR3V3'])

class Inventory(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def archive(self,name,*,section='Copper',x=1000000,layer='Gerber_TopLayer.GTL',extra=False,drill=b'T01C0.5\nX1Y1',probe=b'a'):
        p=self.root/name
        with zipfile.ZipFile(p,'w') as z:
            for n in LAYER_NAMES:
                data=('%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.2*%\nG75*\nG04 '+section+' Start*\nG54D10*\nG01X0Y1000000D02*\nG01X'+str(x if n==layer else 1000000)+'Y1000000D01*\nG04 '+section+' End*\nM02*\n').encode()
                z.writestr(n,data)
            z.writestr('Drill_PTH_Through.DRL',drill);z.writestr('FlyingProbeTesting.json',probe);z.writestr('Readme.txt',b'x')
            if extra:z.writestr('Extra.GTL',b'unsafe')
        return p
    def test_only_copper_coordinate_changes_in_artwork_structure(self):
        a=self.archive('a');b=self.archive('b',x=1000001)
        self.assertFalse(compare_inventory(a,b,6)['Gerber_TopLayer.GTL']['equal'])
        for kw in ({'x':1000001,'layer':'Gerber_TopSolderMaskLayer.GTS'}, {'extra':True},{'drill':b'T01C0.6'}, {'probe':b'b'}, {'section':'Track','x':1000001}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):compare_inventory(a,self.archive('bad',**kw),6)

if __name__=='__main__':unittest.main()

