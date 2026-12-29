"""Offline, synthetic-only layout ingress geometry tests; no native tool or private source."""
import argparse,pathlib,sys
_cli=argparse.ArgumentParser(add_help=False);_cli.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parents[1]/'app'))
_args,_rest=_cli.parse_known_args();sys.argv=[sys.argv[0],*_rest];sys.path.insert(0,_args.app)
import copy, unittest
from shapely.geometry import box
from skill_pipeline import layout_rules
from layout_copper_constraints import explicit_plan, stitching_geometry, return_opportunities, bank_constraints

def plan():
    return dict(net='GND',layers=[1,2],edge_clearance_mm=.35,excluded_regions_mm=[],rationale='Geometry test')
def setup():
    g=dict(ref='C1',pin='2',net='GND',box=[45,45,55,55],xy=[50,50],layers=[1])
    m=dict(ground=['GND'],o={'C1':{0:dict(stitch_drill_boxes=[],stitch_holes_supported=True)}},stitch_layer_geometry=True)
    return m,{'C1':(0,0,0)},[g],[0,0,100,100],[],dict(copper_plan=plan(),clearance_mil=4),'GND'
def opportunities(s):
    return return_opportunities(stitching_geometry(*s),[s[2][0]])
class CopperLayoutIngress(unittest.TestCase):
    def test_explicit_only_and_defensive_copy(self):
        self.assertNotIn('copper_plan',layout_rules({'foo':True}))
        p=plan(); e=dict(layer=2,bounds_mm=[.4,.5,.6,.9],reason='Exclusion');p['excluded_regions_mm'].append(e)
        result=layout_rules({'copper_plan':p,'ground_nets':['GND'],'approval':True})
        self.assertEqual(result,{'copper_plan':p})
        p['layers'].clear();e['bounds_mm'].clear();self.assertEqual(result['copper_plan']['layers'],[1,2]);self.assertEqual(len(result['copper_plan']['excluded_regions_mm'][0]['bounds_mm']),4)
    def test_reject_bad_shape_name_layer_edge(self):
        for k,v in [('net','VCC'),('layers',[True,2]),('layers',[1,1]),('rationale','  '),('edge_clearance_mm',float('nan')),('edge_clearance_mm',.29),('edge_clearance_mm',3.1),('approve',True)]:
            with self.subTest(k=k,v=v),self.assertRaises(ValueError):layout_rules({'copper_plan':dict(plan(),**{k:v})})
        with self.assertRaises(ValueError):layout_rules({'copper_plan':plan(),'ground_nets':['OTHER']})
    def test_ground_names_are_exact_unique_strings_not_substrings_or_keys(self):
        for bad in ['AGND',{'GND':False},[],['GND',1],['GND',' '],['GND','GND'],['AGND']]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):layout_rules({'copper_plan':plan(),'ground_nets':bad})
        self.assertEqual(layout_rules({'copper_plan':plan(),'ground_nets':['GND','AGND']})['copper_plan']['net'],'GND')
    def test_cache_fingerprint_binds_both_helpers_and_refuses_missing_dependency(self):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import patch
        import skill_pipeline
        overrides={}; missing=set()
        def spec(name): return None if name in missing else SimpleNamespace(origin='/synthetic/'+name+'.py')
        def read_hash(path): return hashlib.sha256(overrides.get(path.name,path.name).encode()).hexdigest()
        with patch('importlib.util.find_spec',side_effect=spec),patch.object(skill_pipeline,'file_sha',side_effect=read_hash):
            baseline=skill_pipeline.copper_repeat_engine_sha256();self.assertIsInstance(baseline,str)
            for name in ('layout_copper_constraints','native_region_quantization'):
                with self.subTest(name=name):
                    overrides[name+'.py']='changed '+name;self.assertNotEqual(skill_pipeline.copper_repeat_engine_sha256(),baseline);overrides.clear()
                    missing.add(name);self.assertIsNone(skill_pipeline.copper_repeat_engine_sha256());missing.clear()
    def test_bad_exclusions(self):
        for e in [dict(layer=1,bounds_mm=[0,1,2,0],reason='bad'),dict(layer=True,bounds_mm=[0,0,1,1],reason='bad'),dict(layer=2,bounds_mm=[0,0,float('inf'),1],reason='test')]:
            with self.subTest(e=e),self.assertRaises(ValueError):explicit_plan({'copper_plan':dict(plan(),excluded_regions_mm=[e])})
    def test_scope_and_layers(self):
        s=setup();hits=opportunities(s);self.assertEqual(len(hits),4)
        for h in hits:self.assertEqual(h['state'],'candidate_only_needs_actual_copper_and_via_rule');self.assertGreater(h['free_geometry_radius_mm'],0)
        for key,val in [('stitch_layer_geometry',False),('domain_layout',{'enabled':True}),('static_mechanical',[{}]),('ground',['GND','AGND'])]:
            t=copy.deepcopy(s);t[0][key]=val;self.assertEqual(opportunities(t),[])
        for layers in [[1],[2]]:
            t=setup();t[5]['copper_plan']['layers']=layers;self.assertEqual(opportunities(t),[])
        t=setup();t[5].pop('copper_plan');self.assertEqual(opportunities(t),[])
        t=setup();t[2][0]['layers']=[1,2];self.assertEqual(opportunities(t),[])
    def test_bottom_foreign_pad_hole_corridor_and_edge(self):
        s=setup();x,y=41,50
        for kind in ('foreign','hole','corridor','exclusion'):
            t=setup()
            if kind=='foreign':t[2].append(dict(ref='R1',pin='1',net='OTHER',box=[40,49,42,51],xy=[41,50],layers=[2]))
            elif kind=='hole':t[0]['o']['C1'][0]['stitch_drill_boxes']=[[40,49,42,51]]
            elif kind=='corridor':t[4].append(box(40,49,42,51))
            else:t[5]['copper_plan']['excluded_regions_mm']=[dict(layer=2,bounds_mm=[v*.0254 for v in [40,49,42,51]],reason='Bottom')]
            pts=[h['xy_mm'] for h in opportunities(t)];self.assertNotIn([x*.0254,y*.0254],pts);self.assertEqual(len(pts),3)
        t=setup();t[5]['copper_plan']['edge_clearance_mm']=1.15;self.assertEqual(opportunities(t),[])
    def test_reject_unknown_or_unverified_geometry(self):
        t=setup();t[0]['o']['C1'][0]['stitch_holes_supported']=False;self.assertEqual(opportunities(t),[])
        t=setup();t[2][0]['layers']=[33];self.assertEqual(opportunities(t),[])
        t=setup();t[2][0]['box']=[50,50,50,50];self.assertEqual(opportunities(t),[])
    def test_plane_only_exclusion_is_not_routing_prohibition(self):
        p=plan();p['excluded_regions_mm']=[dict(layer=2,bounds_mm=[0,0,1,1],reason='example')]
        self.assertEqual(bank_constraints({}, {}, {}, p),[dict(layer=2,bounds_mm=[0,0,1,1],flags=['POUR'])])
if __name__=='__main__':unittest.main()
