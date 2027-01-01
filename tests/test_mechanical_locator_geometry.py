import copy,math,sys,unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box
from mechanical_locator_geometry import envelopes,boxes,expanded_box,route_obstacles
from layout_copper_constraints import bank_constraints
from skill_route_stage import normalize_policy,metrics
from skill_layout_stage import realised,assess,save_candidate

class MechanicalLocatorGeometry(unittest.TestCase):
    def fixture(self):
        part={'pins':{},'x':80,'y':80,'angle':0,'layerId':1}
        proof=dict(ref='M1',component_id='c1',atom_id='h1',uid='u1',footprint='fp1',
                   locked=True,local_center_mil=[0,0],center_mil=[80,80],diameter_mil=40)
        graphics=[dict(id='h1',source_type='FILL',layer=12,net='',category='hole',
                       mode='solid',width=0,paths=[[['CIRCLE',0,0,20]]]),
                  dict(id='s1',layer=3,category='silk',mode='stroke',width=4,
                       paths=[[['CIRCLE',0,0,50]],[['M',25,25],['L',-25,-25]]])]
        vis={'footprint_bindings':{'M1':'fp1'},'footprints':{'fp1':graphics}}
        return {'M1':part},{'M1':proof},vis,{'fp1':{}}
    def actual(self,fixture=None):
        part,p,v,l=fixture or self.fixture()
        with patch.dict(sys.modules,{'mechanical_locator':SimpleNamespace(locators=lambda _:p)}), \
             patch('copper_generation_margin._native_safe_bound',return_value=(.31,[],[])):
            return envelopes('unused-anonymous-test',part,v,l,[])
    def frame(self):
        return {'bounds_mil':[0,0,400,300],'radius_mil':100,'native_id':'test'}
    def protected(self):
        return boxes(self.actual(),[0,0,400,300],self.frame())
    def policy(self):
        return dict(critical_nets=['N'],priority=[],ground_nets=[],route_engine='freerouting',edge_mil=1,clearance_mil=6)
    def model(self):
        return dict(nets=['N'],source_verified=True,blocked=[],static_mechanical=self.protected(),
                    refs=[],bounds=(0,0,400,300),parts={},counts={'N':0},rounded_outline=self.frame())
    def test_distinct_body_and_hole_envelopes(self):
        a=self.actual()['M1'];self.assertEqual(a['diameter_mil'],40)
        self.assertEqual(a['body_radius_mil'],52)
        self.assertEqual(a['box'],[28,28,132,132])
    def test_corner_circle_fits_even_if_its_box_does_not(self):
        from rounded_outline import box_inside
        self.assertFalse(box_inside(self.frame(),self.actual()['M1']['box']))
        self.assertEqual(len(self.protected()),1)
    def test_actual_radial_envelope_outside_rejected(self):
        a=self.actual();a['M1']['body_radius_mil']=81
        with self.assertRaisesRegex(ValueError,'crosses real board'):boxes(a,[0,0,400,300],self.frame())
    def test_overlapping_fixed_locator_body_rejected(self):
        a=self.actual();a['M2']=dict(a['M1'],ref='M2',component_id='c2',center_mil=[83,80],box=[31,28,135,132])
        with self.assertRaisesRegex(ValueError,'overlapping fixed mechanical'):boxes(a,[0,0,400,300],self.frame())
    def test_unknown_zero_pin_rejected(self):
        f=self.fixture();f[1].clear()
        with self.assertRaisesRegex(ValueError,'unbound zero-pin'):self.actual(f)
    def test_unlocked_or_wrong_fp_rejected(self):
        for k,v in [('locked',False),('footprint','wrong')]:
            f=self.fixture();f[1]['M1'][k]=v
            with self.assertRaisesRegex(ValueError,'unverified or unlocked'):self.actual(f)
    def test_source_atom_mismatch(self):
        for k,v in [('atom_id','other'),('diameter_mil',42)]:
            f=self.fixture();f[1]['M1'][k]=v
            with self.assertRaisesRegex(ValueError,'visual/native identity'):self.actual(f)
    def test_any_electrical_pad_rejected(self):
        f=self.fixture();f[3]['fp1']['p']=dict(num='1')
        with self.assertRaisesRegex(ValueError,'ambiguous mechanical locator'):self.actual(f)
    def test_unknown_footprint_graphic_rejected(self):
        f=self.fixture();f[2]['footprints']['fp1'][1]['paths']=[[['ARC',0,0,1]]]
        with self.assertRaisesRegex(ValueError,'unsupported locator outline'):self.actual(f)
    def test_native_safe_floor_and_both_layers(self):
        p=self.protected()[0];a=expanded_box(p,6)
        self.assertAlmostEqual((p['box'][0]-a[0])*.0254,.335)
        q=route_obstacles([p],40)[0]
        self.assertEqual(q['layers'],[1,2])
        self.assertAlmostEqual(p['box'][0]*.0254-q['rect_mm'][0],40*.0254+.025)
        self.assertEqual(q['kind'],'keepout')
    def test_prospective_copper_has_no_electrical_endpoint(self):
        m=dict(static_mechanical=self.protected(),parts={},o={})
        rows=bank_constraints(m,{},dict(clearance_mil=6),None)
        self.assertEqual([q['layer'] for q in rows],[1,2])
        self.assertTrue(all('POUR' in q['flags'] and 'VIA' in q['flags'] for q in rows))
    def test_route_rejects_actual_pad_near_mechanical_body(self):
        m=self.model();m['refs']=[dict(bbox=(133,70,136,77),pad_shape=box(3.37,1.77,3.46,1.96),net='N')]
        with self.assertRaisesRegex(ValueError,'actual electrical pad enters fixed mechanical'):normalize_policy(self.policy(),m)
    def test_route_normalization_protects_both_faces(self):
        m=self.model();p=normalize_policy(self.policy(),m)
        masks=[x for x in p['rectangles'] if x.get('label')=='mechanical-locator:c1']
        self.assertEqual(len(masks),1);self.assertEqual(masks[0]['layers'],[1,2])
    def test_realised_keeps_no_padbox_or_pins(self):
        m={'o':{'M1':{0:dict(box=[-52,-52,52,52],padbox=None,pads=[])}}}
        x,pb,pads=realised(m,'M1',(80,80,0))
        self.assertEqual(x,(28,28,132,132));self.assertIsNone(pb);self.assertEqual(pads,[])
    def test_candidate_moves_locator_before_write_rejected(self):
        m=dict(mechanical_locators=self.actual(),fixed={'M1':(80,80,0)},frame=(0,0,400,300))
        for p in ({},{'M1':(81,80,0)}):
            with self.assertRaisesRegex(ValueError,'candidate pose changed'):save_candidate(m,p,m['frame'],Path('not-written'))
    def test_post_route_analytic_overlap_tracks_and_vias(self):
        m=self.model();p=normalize_policy(self.policy(),m);p['critical_pairs']=[]
        t=[dict(net='N',layer=layer,w=.2,x1=.70,y1=2.0,x2=3.6,y2=2.0) for layer in ('TopLayer','BottomLayer')]
        v=[dict(net='N',x=3.5,y=2.0,pad=.6)]
        stats=metrics(m,p,t,v,[])
        hits=[x for x in stats['region_violations'] if x['region'].get('label')=='mechanical-locator:c1']
        self.assertEqual([h['kind'] for h in hits],['track','track','via'])
        self.assertIn('actual copper crosses prohibited zone or leaves allowed zone',stats['errors'])
if __name__=='__main__':unittest.main()
