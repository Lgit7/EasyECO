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
import skill_pipeline as _bound_pipeline
import math, unittest,copy
from shapely.geometry import box
from power_rail_escape_refinement import escape_variants,refine,refine_selected,SUPPORTED_REASON
from skill_route_stage import normalize_policy,LAYER
MM=.0254
def sample():
    # Original synthetic two-net fixture. The extra pad is a real same-layer obstacle,
    # not merely a scored keepaway disk. Nothing here derives from a private board.
    desc=[('PA','RAIL_A',4.,9.,.15),('PB','RAIL_A',2.,4.,.15),('PC','RAIL_A',7.,9.,.15),('KX','',3.43,7.61,.14),('JX','AUX_A',12.,4.,.15),('JY','AUX_A',40.,4.,.15)]
    pads=[]
    for ref,net,x,y,rad in desc:
        square=box(x-rad,y-rad,x+rad+(6. if ref=="KX" else 0.),y+rad);pads.append(dict(des=ref,num='1',net=net,layers=[LAYER[0]],center=(x,y),pad_shape=square,poly=list(square.exterior.coords)[:-1],bbox=tuple(z/MM for z in square.bounds)))
    m=dict(refs=pads,counts={'RAIL_A':3,'AUX_A':2},nets=['RAIL_A','AUX_A'],parts={},source_verified=True,blocked=[],fallback=[],bounds=(0.,0.,45./MM,15./MM),static_mechanical=[])
    paths=[dict(net='RAIL_A',**{'from':['PA','1'],'to':['PB','1']},layer=1,bends=[[3.96,9.,1],[2.,7.04,1]]),dict(net='RAIL_A',**{'from':['PA','1'],'to':['PC','1']},layer=1,bends=[]),dict(net='AUX_A',**{'from':['JX','1'],'to':['JY','1']},layer=1,bends=[])]
    raw=dict(route_engine='specified',route_paths=paths,critical_nets=m['nets'],critical_pairs=[],ground_nets=[],clearance_mil=8.,width_mil=6.,allow_unverified_source_preview=True)
    q=normalize_policy(raw,m);ak=[dict(ref=x['des'],pin='1',xy_mm=list(x['center'])) for x in pads if x['net']=='RAIL_A']
    rail=dict(net='RAIL_A',layer=1,width_mm=1.8,min_neck_mm=.35,rationale='test data only',anchors=[[a['ref'],a['pin']] for a in ak])
    b=dict(net='RAIL_A',layer=1,status='unresolved',bank_geometry_supported=False,issues=[SUPPORTED_REASON],scope='prospective_geometry_not_copper_or_electrical_proof',anchors=ak)
    layout=dict(power_bank_preflight=dict(rails=[b],unresolved_count=1,conflicts_count=0),power_quality=dict(rows=[]))
    return m,q,layout,paths,dict(power_copper_plan=[rail],copper_plan=dict(edge_clearance_mm=.35))
class EscapeTests(unittest.TestCase):
 def test_locked_or_designer_specified_returns_without_accessing_or_altering_pcb(self):
    # Deliberately unusable winner: evaluating the file/model would fail, so
    # this proves the boundary runs before any physical modifications.
    rows=[{'net':'VRAIL','from':['X','1'],'to':['Y','1'],'bends':[]}]
    for p,ctx,rr in [
       ({'route_engine':'specified'},{},rows),({'route_engine':'hybrid'},{},rows),
       ({'route_engine':'local','route_paths':rows},{},rows),({'route_engine':'local'},{'routing_policy':{'route_paths_pcb_sha256':'explicit'}},rows),
       ({'route_engine':'local','locked_segments':['x']},{},rows),({'route_engine':'local'},{'authorization':{'allow_route_changes':False}},rows),
       ({'route_engine':'local'},{'policy':{'route_paths':rows}},rows),({'route_engine':'local'},{'policy':{'allow_rail_polish':False}},rows),({'route_engine':'local','allow_rail_polish':False},{},rows),({'route_engine':'local'},{},[dict(rows[0],locked=True)]),
       ({},{},rows)]:
      with self.subTest(policy=p,ctx=ctx):
       result,update=refine_selected(None,rr,p,[],ctx);self.assertIs(result,rr);self.assertEqual(update,{})
 def test_domain_keepout_and_milled_entries_leave_original_winner(self):
    from unittest.mock import patch,Mock
    rows=[{'net':'VRAIL','bends':[]}];p={'route_engine':'local'}
    for ext in ({'ground_nets':['AGND','PGND']},{'domains':['known split']},{'external_module_envelope':{'installed':True}},{'milled_cutouts':['slot']},{'reserved_corridors':[{}]},{'zones':[{}]}):
     with patch('skill_route_stage.board_model',side_effect=AssertionError('must skip before opening a domain model')):
      winner,updates=refine_selected(None,rows,p,[],{'policy':ext});self.assertIs(winner,rows);self.assertFalse(updates)
    context={'policy':{'ground_nets':['GND']},'baseline_index':'synthetic-b','routing_policy':{}}
    seed={'candidate':'synthetic','pcb_sha256':'same','power_bank_preflight':{'unresolved_count':1,'conflicts_count':0,'rails':[{}]}}
    for flags in ({'milled_cutouts':[{'id':'cut'}]},{'static_mechanical':['washer']},{'refs':[{'physical_atom_receipt':{'id':'separate land'}}]}):
      with patch('skill_route_stage.board_model',return_value=dict(flags,pcb='board')) as model,patch('transaction.binding',return_value='snapshot'),patch('skill_route_stage.sha',return_value='same'),patch('native_authority.saved_identity',return_value=('id',None)):
       ret,updates=refine_selected(seed,rows,p,[],context);self.assertIs(ret,rows);self.assertFalse(updates);model.assert_called_once_with(Path('synthetic'),context['policy'])
    with patch('skill_route_stage.board_model',return_value={'milled_cutouts':['slot'],'pcb':'board'}),patch('transaction.binding',return_value='snapshot'),patch('skill_route_stage.sha',return_value='changed'):
      with self.assertRaisesRegex(ValueError,'identity changed'):refine_selected(seed,rows,p,[],context)
 def test_conditional_keepout_or_reservation_is_not_used_as_a_free_copper_domain(self):
    m,q,c,p,pol=sample()
    for r in ({'kind':'reserved','layers':[1],'rect_mm':[0,0,1,1]},{'kind':'keepout','layers':[1],'rect_mm':[0,0,1,1],'nets':['RAIL_A']}):
      out,ev=refine(m,dict(q,rectangles=[r]),c,p,pol);self.assertIs(out,p);self.assertFalse(ev['changed'])
 def test_octants(self):
    for x in (-5.,5.):
     for y in (-2.,2.,-7.,7.):
      for bends in escape_variants((0.,0.),(x,y),.25):
       pts=[(0.,0.)]+bends+[(x,y)]
       for a,b in zip(pts,pts[1:]):
        dx,dy=b[0]-a[0],b[1]-a[1];self.assertGreater(math.hypot(dx,dy),0);self.assertTrue(dx==0 or dy==0 or abs(abs(dx)-abs(dy))<1e-8)
 def test_empty_or_invalid_no_geometry(self):
    for a in (0.,3.,float('nan')):self.assertEqual(escape_variants((0.,0.),(2.,3.),a),[])
 def test_fail_closed_when_multiple_rails_or_copper_mask_unknown(self):
    m,q,c,p,pol=sample()
    for kw in [dict(keepout_plan=[{'ref':'unknown'}]),dict(copper_plan=dict(edge_clearance_mm=.35,excluded_regions_mm=[{}])),dict(power_copper_plan=pol['power_copper_plan']*2)]:
     n,e=refine(m,q,c,p,dict(pol,**kw));self.assertEqual(n,p);self.assertFalse(e['changed'])
 def test_missing_anchor_unchanged(self):
    m,q,c,p,pol=sample();pol['power_copper_plan'][0]['anchors'].pop();n,e=refine(m,q,c,p,pol);self.assertIs(n,p);self.assertFalse(e['changed'])
 def test_bad_budget_unchanged(self):
    m,q,c,p,pol=sample();n,e=refine(m,q,c,p,pol,max_attempts=100);self.assertIs(n,p);self.assertFalse(e['changed'])
 def test_standard_single_path_with_unchanged_rest(self):
    m,q,c,p,pol=sample();before=copy.deepcopy(p);n,e=refine(m,q,c,p,pol)
    self.assertTrue(e['changed'],e);self.assertEqual(before,p);self.assertEqual(sum(a!=b for a,b in zip(p,n)),1);self.assertEqual(n[-1],p[-1]);self.assertFalse(e['recompiled']['errors']);self.assertEqual(e['old_vias'],e['new_vias']);self.assertTrue(e['score_evidence']['accepted'])
 def test_existing_valid_plan_unchanged(self):
    m,q,c,p,pol=sample();p[0]['bends']=[[3.5,9.,1],[2.,7.5,1]];n,e=refine(m,q,c,p,pol);self.assertIs(n,p);self.assertFalse(e['changed'])
 def test_mandatory_target_not_in_pcb_never_assumed_passed(self):
    m,q,c,p,pol=sample();c['power_quality']['rows']=[dict(net='RAIL_A',**{'from':['XX','1'],'to':['PB','1']},mandatory=True,direct_mm=2.,budget_mm=3.)];n,e=refine(m,q,c,p,pol);self.assertIs(n,p);self.assertFalse(e['changed'])

class NewModuleRepeatFingerprint(unittest.TestCase):
 def test_route_refiner_changes_or_missing_disable_old_copper(self):
  from skill_pipeline import copper_repeat_engine_sha256
  from unittest.mock import patch
  from tempfile import TemporaryDirectory
  from types import SimpleNamespace
  with TemporaryDirectory() as td:
   root=Path(td);common=root/'rest.py';common.write_bytes(b'common');(root/'LocalGrid.exe').write_bytes(b'inert bytes')
   src=root/'power_rail_escape_refinement.py';src.write_bytes(b'first')
   def origin(name):return SimpleNamespace(origin=str(src if name=='power_rail_escape_refinement' else common))
   with patch('importlib.util.find_spec',side_effect=origin):
    old=copper_repeat_engine_sha256();self.assertRegex(old,'^[0-9a-f]{64}$');src.write_bytes(b'second')
    self.assertNotEqual(old,copper_repeat_engine_sha256());src.unlink();self.assertIsNone(copper_repeat_engine_sha256())

if __name__=='__main__':unittest.main()
