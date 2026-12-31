"""Synthetic exact saved-grid identity tests, not a native pass."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from shapely.geometry import box
import skill_copper_stage as copper
from copper_initial_stability import verify_grid
from copper_generation_margin import outer_generation_region
from ground_generation_grid import generate
from region_preview import path_commands
from test_copper_generation_margin import policy

class SavedGrid(unittest.TestCase):
    def setUp(self):
        outline=path_commands(["R",0,0,555.123456,333.987654,0,0])
        outer=copper.geom_commands(outline);g=outer_generation_region(outer,policy())
        path,proof=generate(outline,outer,g,policy())
        self.proofs=[dict(proof,name=f"EasyECO_GND_{l}_1",layer=l,net="GND") for l in (1,2)]
        self.defs=[dict(category="pour",id=f"g{l}",name=f"EASYECO_GND_{l}_1",net="GND",layer=l,
                        ignored_paths=0,groups=[dict(paths=[path_commands(path)])]) for l in (1,2)]
        self.model={"objects":self.defs,"outlines":[dict(commands=outline)]}
        self.outer=outer
    def call(self,defs=None,proofs=None,**kw):
        model=dict(self.model,objects=self.defs if defs is None else defs)
        with patch.object(copper,'region_model',return_value=(model,self.outer)):
            return verify_grid('fixture',self.proofs if proofs is None else proofs,**kw)
    def test_actual_saved_native_uppercase_matches_generated_names(self):
        wanted={'1':'g1','2':'g2'}
        got=self.call(created_ids=['p0','g1','g2'])
        self.assertEqual(got,wanted)
        self.assertEqual(self.call(created_ids=['g2','p0','g1'],expected_ids=got),wanted)
        self.assertEqual(self.proofs[0]['name'],'EasyECO_GND_1_1')
    def test_collision_net_layer_id_or_contour_stays_hold(self):
        for mutation in ('collision','wrong_net','wrong_layer','duplicate_id','outside_created','wrong_expected_id','ambiguous_contour'):
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                p=copy.deepcopy(self.defs);kw=dict(created_ids=['g1','g2'])
                if mutation=='collision':p.append(dict(p[0],id='p',net='OTHER',name=p[0]['name'].lower()))
                if mutation=='wrong_net':p[0]['net']='gnd'
                if mutation=='wrong_layer':p[0]['layer']=True
                if mutation=='duplicate_id':p[1]['id']='g1'
                if mutation=='outside_created':kw['created_ids']=['unknown','g2']
                if mutation=='wrong_expected_id':kw['expected_ids']={'1':'stale','2':'g2'}
                if mutation=='ambiguous_contour':p[0]['ignored_paths']=1
                self.call(defs=p,**kw)
    def test_wrong_proof_shape_missing_layer_bounds_or_grid_not_bypassed(self):
        for mutation in ('missing_layer','duplicate_layer','duplicate_name','wrong_method','wrong_bounds','falsified_approval','incorrect_grid','fake_id'):
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                v=copy.deepcopy(self.proofs)
                if mutation=='missing_layer':v=v[:1]
                if mutation=='duplicate_layer':v[1]['layer']=1
                if mutation=='duplicate_name':v[1]['name']=v[0]['name'].lower()
                if mutation=='wrong_method':v[0]['method']='fake'
                if mutation=='wrong_bounds':v[0]['path_bounds_mil'][0]+=.0001
                if mutation=='falsified_approval':v[0]['manufactured_clearance_verified']=True
                if mutation=='incorrect_grid':v[0]['native_grid_mil']=.001
                if mutation=='fake_id':v[0]['native_id']='old'
                self.call(proofs=v,created_ids=['g1','g2'])
if __name__=='__main__':unittest.main(verbosity=2)
