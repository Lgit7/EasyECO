"""Synthetic pin geometry/ownership fixtures only. No reference board or private data."""
import copy,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
from power_pin_contract import contract,geometry,rank_prefix

def simulate(angled=False):
 def pad(r,n,i,x,y):return dict(ref=r,net=n,pin=i,xy=(x,y),box=(x-.4,y-.4,x+.4,y+.4),layers=(1,))
 ms=['CX','CY'];pins={'p':'RAIL','n':'RET'}
 part={r:{'pins':pins} for r in ms}
 def obs(r,i):return dict(pads=[pad(r,'RAIL','p',1,0),pad(r,'RET','n',-1,0)])
 m=dict(ground=['RET'],parts=part,o={r:{0:obs(r,0)} for r in ms},visual={'footprint_bindings':{r:'fp1' for r in ms}},power_topology={
  'blockers':[],'stages':[dict(kind='buck_graph',controller='CTRL',ground_net='RET',input_net='RAIL',input_caps=ms,output_net='OUT',output_caps=[])],'pairs':[]})
 policy=dict(power_copper_plan=[dict(net='RAIL',layer=1,anchors=[(r,'p') for r in ms])])
 def placed(horizontal):
  pts=[]
  for (x,y),r in zip([(0,0),(6,0) if horizontal else (0,6)],ms):pts.extend([pad(r,'RAIL','p',x+1,y),pad(r,'RET','n',x-1,y)])
  return pts
 return m,policy,placed

class TestPinContract(unittest.TestCase):
 def test_perpendicular_electrode_rows_not_coordinate_copy(self):
  m,p,placed=simulate();c=contract(m,p);self.assertEqual(1,len(c['groups']));self.assertNotIn('x_mil',repr(c));self.assertNotIn('pose',repr(c))
  self.assertEqual([1.,0.],c['groups'][0]['members'][0]['orientations'][0]['return_to_rail_unit'])
  pp={'CX':(0,0,0),'CY':(0,6,0)};self.assertEqual(0,geometry(c,pp,placed(False))['observed_crossed_chords'])
  cross=geometry(c,pp,placed(True));self.assertEqual(2,cross['observed_crossed_chords']);self.assertEqual(['CY.n'],cross['pairs'][0]['rail_chord_hits_return_pad'])
 def test_nonbuck_unchanged(self):
  m,p,_=simulate();m['power_topology']['stages'][0]['kind']='ldo_graph';self.assertIsNone(contract(m,p));self.assertEqual((0,0,0,0,0),rank_prefix({}))
 def test_unknown_layers(self):
  m,p,_=simulate();p['power_copper_plan'][0]['layer']=2;self.assertIsNone(contract(m,p))
 def test_multi_owner_not_assumed(self):
  m,p,_=simulate();m['power_topology']['stages'].append(dict(m['power_topology']['stages'][0],controller='OTHER',kind='ldo_graph'));self.assertIsNone(contract(m,p))
 def test_blocks_ambiguous_power_graph(self):
  m,p,_=simulate();m['power_topology']['blockers']=['source ambiguous'];self.assertIsNone(contract(m,p))
 def test_cannot_force_unmatched(self):
  m,p,_=simulate();m['visual']['footprint_bindings']['CY']='different';self.assertIsNone(contract(m,p))
 def test_unlisted_part_not_in_bank(self):
  m,p,_=simulate();p['power_copper_plan'][0]['anchors'].pop();self.assertIsNone(contract(m,p))
 def test_duplicate_physical_pad_not_collapsed(self):
  m,p,_=simulate();z=m['o']['CX'][0]['pads'];z.append(copy.deepcopy(z[0]));self.assertIsNone(contract(m,p))
 def test_duplicate_rails_require_more_evidence(self):
  m,p,_=simulate();p['power_copper_plan']*=2;self.assertIsNone(contract(m,p))
 def test_rank_masks_no_source_gates(self):
  m,p,f=simulate();q=contract(m,p);tele=geometry(q,{'CX':1,'CY':1},f(True));hold=lambda n:{'power_bank_preflight':{'unresolved_count':n,'conflicts_count':0},'power_pin_geometry':tele}
  self.assertLess(rank_prefix(hold(0)),rank_prefix(hold(1)));self.assertEqual((0,0,0,0,0),rank_prefix({'power_bank_preflight':{'unresolved_count':3}}))
 def test_missing_placed_data_not_success(self):
  m,p,f=simulate();c=contract(m,p);d=geometry(c,{'CX':1,'CY':1},f(False)[:-1]);self.assertEqual([],d['pairs']);self.assertEqual((1,1),rank_prefix({'power_pin_geometry':d})[:2]);self.assertFalse(d['complete_evidence']);self.assertEqual(len(d['missing']),1)
 def test_partial_observation_never_rewards_unknown(self):
  m,p,f=simulate();c=contract(m,p);g=c['groups'][0]
  g['members'].append(dict(g['members'][1],ref='CZ'));ps={'CX':1,'CY':1,'CZ':1}
  pts=f(True)+[dict(t,ref='CZ',xy=(t['xy'][0]+6,t['xy'][1]),box=tuple(v+6 if k in (0,2) else v for k,v in enumerate(t['box']))) for t in f(True) if t['ref']=='CY']
  all0=geometry(c,ps,pts);miss=geometry(c,ps,pts[:-1]);blind=geometry(c,ps,[])
  self.assertEqual((3,3,0),(all0['expected_pairs'],all0['observed_pairs'],all0['missing_pairs']))
  self.assertEqual((3,1,2),(miss['expected_pairs'],miss['observed_pairs'],miss['missing_pairs']))
  self.assertEqual((3,0,3),(blind['expected_pairs'],blind['observed_pairs'],blind['missing_pairs']))
  score=lambda z:rank_prefix({'power_pin_geometry':z,'power_bank_preflight':{'unresolved_count':0}})
  self.assertLess(score(all0),score(miss));self.assertLess(score(miss),score(blind))
  self.assertGreater(score({'pairs':[]}),score(all0))
 def test_no_historical_coords_or_thermal_verdict(self):
  m,p,_=simulate();c=contract(m,p);self.assertNotIn('approved',c);self.assertNotIn('source_xy',repr(c))
if __name__=='__main__':unittest.main()

