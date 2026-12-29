"""Deterministic regression of rail edit and provenance. No native EDA/writes to project.
Synthetic CAM fixtures are NOT manufacturing evidence.
"""
import argparse,copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import LineString, box, Point
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import rail_bank as r
import skill_copper_stage as sc
ROOT=Path(__file__).resolve().parent
MM=r.MM

def line(net='VIN',layer=1,x1=2.,x2=8.,y=0.,width=.25,**kw):
    return dict(netName=net,layerId=layer,startX=x1/MM,startY=y/MM,endX=x2/MM,endY=y/MM,width=width/MM,**kw)

def proof(net='VIN',layer=1,through=False):
    return dict(net=net,layer=layer,boundaries_mm=[list(box(0,-1,10,1).exterior.coords)],route_polylines=[[(0,0),(10,0)]],anchors=[{'xy':[0,0],'through':through},{'xy':[10,0],'through':through}])

class Proposals(unittest.TestCase):
    def test_only_exact_main_rail_lane_within_bank(self):
        good=line(); rows=[('LINE','good',good),('LINE','wrong-net',line('OTHER')),('LINE','wrong-layer',line(layer=2)),('LINE','outside',line(x2=11)),('LINE','offpath',line(y=.2)),('LINE','wide',line(width=3)),('LINE','locked',line(locked=True)),('LINE','grouped',line(groupId='g')),('LINE','partitioned',line(partitionId='p')),('ARC','arc',good),('VIA','via',good),('LINE','teardrop-owner',good),('TEARDROP','td',{'refs':['teardrop-owner']})]
        self.assertEqual(r.proposals(rows,[proof()],set()),{'good':good})
    def test_through_pad_entry_remains_explicit(self):
        near=line(x1=.1,x2=2.0);far=line(x1=2,x2=8)
        self.assertEqual(set(r.proposals([('LINE','near',near),('LINE','far',far)],[proof(through=True)],set())),{'far'})
    def test_sensitive_network_case_and_anonymous(self):
        policy=dict(power_topology={'switch_nets':['$1n10'],'stages':[{'feedback_net':'Sense','bootstrap_net':'$1N2'}]},ground_nets=['AGND'])
        for net in ['sw','fb','sense','$1N10','$1N2','agnd','GND']:
            self.assertEqual(r.proposals([('LINE','x',line(net))],[proof(net)],r.protect(policy)),{},net)
    def test_surviving_is_full_width_on_same_net_same_layer(self):
        edits={'x':line()};self.assertEqual(r.surviving(edits,{('VIN',1):box(1,-.5,9,.5)}),{'x'})
        for m in [{('VIN',1):box(1,-.04,9,.04)},{('OTHER',1):box(1,-1,9,1)},{('VIN',2):box(1,-1,9,1)},{('VIN',1):box(1,-1,4,1).union(box(6,-1,9,1))}]:
            self.assertEqual(r.surviving(edits,m),set())
    def test_failed_atomic_apply_leaves_bytes_unchanged(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            a=Path(d)/'fixture.epcb2';original=b'x\ny\n';a.write_bytes(original);good=line()
            with patch.object(r,'numbered_records',return_value=[(0,'LINE','good',good),(1,'LINE','bad',line(width=.2))]):
                with self.assertRaises(ValueError):r.apply(a,{'good':good,'bad':good})
            self.assertEqual(a.read_bytes(),original)
    def test_projection_classification_keeps_original_denominator(self):
        row=dict(length_mm=0.,opposite_ground_projection_mm=0.,uncovered_mm=0.,pth_neighborhoods_mm=[[2.25,0,.5]],near_pth_mm=0.,away_from_pth_mm=0.)
        out={'VIN':row};r.project_removed_paths(out,{'x':line()},{('VIN',1):box(1,-.5,9,.5)},{2:box(3,-1,6,1)})
        self.assertAlmostEqual(row['length_mm'],6);self.assertAlmostEqual(row['uncovered_mm'],3);self.assertAlmostEqual(row['near_pth_mm']+row['away_from_pth_mm'],3);self.assertAlmostEqual(row['away_from_pth_mm'],3);self.assertAlmostEqual(row['near_pth_mm'],0);self.assertTrue(row['includes_replaced_paths'])
    def test_projection_wrong_net_raises_before_adding_length(self):
        row=dict(length_mm=0.,opposite_ground_projection_mm=0.,uncovered_mm=0.,pth_neighborhoods_mm=[],near_pth_mm=0.,away_from_pth_mm=0.)
        with self.assertRaises(ValueError):r.project_removed_paths({'VIN':row},{'x':line()},{('OTHER',1):box(1,-1,9,1)},{2:box(0,-1,10,1)})
        self.assertEqual(row['length_mm'],0)
    def test_anchor_bank_safe_and_obstacle_not_crossed(self):
        routes=LineString([(1,0),(5,0),(9,0)]);centres=[{'xy':[x,0]} for x in (1,5,9)];g,s=r.envelope(routes,centres,1.,box(0,-2,10,2));self.assertEqual(s,'anchor_bank')
        allowed=box(0,-2,10,2).difference(box(4.5,-2,5.5,2));g,s=r.envelope(routes,centres,1.,allowed);self.assertEqual(s,'routed_corridor');self.assertTrue(g.intersection(box(4.51,-2,5.49,2)).is_empty)

class BankShape(unittest.TestCase):
    def test_compact_triangular_three_anchor_bank(self):
        anchors=[(1,0),(6,1.5),(11,0)];route=LineString(anchors);allowed=box(-10,-10,20,20)
        g,s=r.envelope(route,[{'xy':z}for z in anchors],1,allowed);corridor=route.buffer(.5,cap_style=3,join_style=2)
        self.assertEqual(s,'anchor_bank_union');self.assertTrue(allowed.covers(g));self.assertLess(corridor.difference(g).area,1e-10);self.assertTrue(g.is_valid and not g.interiors);self.assertGreater(g.area,1.35*corridor.area);self.assertLessEqual(g.area,2*corridor.area)
    def test_dispersed_triangle_falls_back_to_proven_route(self):
        a=[(1,0),(6,4),(11,0)];route=LineString(a);g,s=r.envelope(route,[{'xy':z} for z in a],1,box(-10,-10,20,20))
        self.assertEqual(s,'routed_corridor');self.assertAlmostEqual(g.symmetric_difference(route.buffer(.5,cap_style=3,join_style=2)).area,0)
    def test_keepout_avoids_filled_triangle_even_if_route_valid(self):
        a=[(1,0),(6,1.5),(11,0)];route=LineString(a);hole=Point(6,0).buffer(.15);allowed=box(-10,-10,20,20).difference(hole)
        g,s=r.envelope(route,[{'xy':z}for z in a],1,allowed);self.assertEqual(s,'routed_corridor');self.assertLess(g.intersection(hole).area,1e-8)
    def test_route_excursion_outside_bank_does_not_fill(self):
        a=[(1,0),(6,1.5),(11,0)];route=LineString([(1,0),(5,4),(6,1.5),(11,0)])
        g,s=r.envelope(route,[{'xy':z} for z in a],1,box(-10,-10,20,20));self.assertEqual(s,'routed_corridor')

class PhysicalPTH(unittest.TestCase):
    def fixture(self,radius=.5,clearance=.2):
        c=Point(2.25,0);pad=c.buffer(radius,quad_segs=64);plane=box(-5,-5,15,5).difference(c.buffer(radius+clearance,quad_segs=64));seen={'J1.1':{'NET_NAME':'VIN','PIN_TYPE':'DIP','PAD_SHAPE':'C','PAD_SIZEX':radius*2/MM,'PAD_SIZEY':radius*2/MM,'HOLE_SIZE':.35/MM,'HOLE_LEN':.35/MM,'PIN_X':2.25/MM,'PIN_Y':0}}
        return seen,{'J1.1':'VIN'},{'J1.1':[(1,0),(2,0)]},{1:[pad],2:[pad]},{'J1.1':[1,2]},{1:plane,2:plane}
    def test_real_shape_both_sides_and_strict_raw_gap(self):
        import pth_projection as m
        args=self.fixture();reg=m.regions_for_net('VIN',*args);self.assertEqual([len(reg[str(k)]) for k in (1,2)],[1,1]);self.assertAlmostEqual(reg['2'][0]['measured_pad_ground_clearance_mm'],.2,places=2)
        # Extra middle gap is separate, not forgiven by terminal classification.
        plane=args[-1][2].difference(box(4,-1,5,1));path=LineString([(1,0),(6,0)]);raw=path.difference(plane).length
        row=dict(uncovered_mm=raw,pth_regions_by_layer=reg,near_pth_mm=0.,away_from_pth_mm=0.);m.detail(row,path,plane,1)
        self.assertAlmostEqual(row['uncovered_mm'],raw);self.assertAlmostEqual(row['near_pth_mm']+row['away_from_pth_mm'],raw);self.assertGreater(row['near_pth_mm'],1.3);self.assertGreater(row['away_from_pth_mm'],.99)
    def test_non_round_or_unproven_contacts_do_not_get_credit(self):
        import pth_projection as m
        for failure in ('slot','weak top pad','no second contact','wrong net','short-labelled island','oversize annulus gap'):
            a=list(self.fixture(clearance=.6 if failure=='oversize annulus gap' else .2))
            if failure=='slot':a[0]['J1.1']['HOLE_LEN']=.8/MM
            if failure=='weak top pad':a[3][1]=[Point(2.25,0).buffer(.3)]
            if failure=='no second contact':a[2]['J1.1']=[(1,0)];a[4]['J1.1']=[1]
            if failure=='wrong net':a[0]['J1.1']['NET_NAME']='OTHER'
            if failure=='short-labelled island':a[1]['J2.1']='OTHER';a[2]['J2.1']=[(1,0)]
            self.assertEqual(m.regions_for_net('VIN',*a),{'1':[],'2':[]},failure)
    def test_wrong_layer_and_invalid_wkb_never_erases_gap(self):
        import pth_projection as m
        a=self.fixture();reg=m.regions_for_net('VIN',*a);path=LineString([(1,0),(6,0)]);plane=a[-1][2];raw=path.difference(plane).length
        for bad in ({'1':reg['1'],'2':[]},{'2':[dict(reg['2'][0],geometry_wkb_hex='not hex')]}):
            row={'uncovered_mm':raw,'pth_regions_by_layer':bad};m.detail(row,path,plane,1);self.assertEqual(row['near_pth_mm'],0);self.assertAlmostEqual(row['away_from_pth_mm'],raw);self.assertEqual(row['uncovered_mm'],raw)
    def test_terminal_only_and_unexplained_feedback_different(self):
        from skill_pipeline import measured_stage_feedback
        policy={'critical_nets':['VIN','GND'],'ground_nets':['GND'],'power_copper_plan':[{'net':'VIN','anchors':[['J1','1'],['J2','1']]}]};parts={'J1':{'pins':{'1':'VIN'}},'J2':{'pins':{'1':'VIN'}}}
        result={'status':'needs_review','feedback':[],'issues':['strict ground gap remains']}
        def run(n,a):
            trial=copy.deepcopy(result);measured_stage_feedback('copper',trial,{'cam':{'after':{'reference_projection':{'VIN':{'uncovered_mm':1.,'near_pth_mm':n,'away_from_pth_mm':a}}}}},policy,parts);return trial.get('feedback',[])
        self.assertFalse(any(x.get('kind')=='retryable_geometry' for x in run(1.,0.)))
        for n,a in ((.2,.8),(2.,-1.),(0.,0.)):
            self.assertTrue(any(x.get('kind')=='retryable_geometry' and x.get('nets')==['VIN'] for x in run(n,a)),(n,a))


if __name__=="__main__":unittest.main(verbosity=2)
