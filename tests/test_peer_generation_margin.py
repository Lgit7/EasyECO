"""Anonymous geometric tests for the optional native peer-bank margin."""
import sys,json,unittest,copy
from pathlib import Path
from unittest.mock import patch
if '--base-app' in sys.argv:
 ix=sys.argv.index('--base-app');sys.path.insert(0,sys.argv[ix+1]);del sys.argv[ix:ix+2]
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'app' if (root/'app').is_dir() else root.parent/'app'))
from shapely.geometry import Polygon,box,Point,LineString
from shapely.ops import unary_union
import peer_generation_margin as M
from peer_generation_margin import target_mm,verify_saved,trial_trim
from joint_native_banks import DRAFT,geometries,compatible,clearance_for_draft,select
from power_copper import _power_specs,power_specs
from skill_copper_stage import region_model,geom_commands
from pcb_review import inspect_project
from region_preview import path_commands
from native import records
MM=.0254

def atom(t,i,b):
 return json.dumps(dict(type=t,id=i))+'||'+json.dumps(b)+'|\n'

def materialize(root,y2):
 root.mkdir(parents=True,exist_ok=False);(root/'pcb').mkdir();(root/'sch').mkdir()
 s=atom('DOCHEAD','fp',dict(docType='FOOTPRINT',uuid='FP'))+atom('PAD','p',dict(layerId=1,num='1',centerX=0,centerY=0,defaultPad=dict(padType='RECT',width=.18/MM,height=.18/MM)))
 s+=atom('DOCHEAD','board',dict(docType='PCB',uuid='CB'))
 ctx={'unit':'mil','isForAll':'ALL','safeSpacing':[{'layerId':1,'isOpen':True,'columnNames':[],'content':[[6.]*i for i in range(1,14)]}]}
 s+=atom('RULE','["RULE","SAFE","default"]',dict(ruleState='DEFAULT',ruleContext=ctx))
 for l,t in [(1,'TOP'),(2,'BOTTOM')]:s+=atom('LAYER',json.dumps(['LAYER',l]),dict(layerId=l,layerType=t,use=True))
 s+=atom('POLY','outline',dict(layerId=11,polyType='BOARD_OUTLINE',width=.1,path=[0,0,'L',16/MM,0,16/MM,12/MM,0,12/MM,0,0]))
 rails=[]
 def pad(ref,net,x,y):
  return atom('COMPONENT',ref,dict(x=x/MM,y=y/MM,angle=0,layerId=1))+atom('ATTR',ref+'_D',dict(key='Designator',value=ref,parentId=ref,layerId=3,keyVisible=False,valueVisible=False))+atom('ATTR',ref+'_F',dict(key='Footprint',value='FP',parentId=ref,layerId=3,keyVisible=False,valueVisible=False))+atom('PAD_NET',json.dumps(['PAD_NET',ref,'1','p']),dict(padNet=net))
 for net,y in [('RA',3),('RB',y2)]:
  for i,x in enumerate([3,7]):s+=pad(net+str(i),net,x,y)
  s+=atom('LINE',net+'_line',dict(netName=net,layerId=1,startX=3/MM,startY=y/MM,endX=7/MM,endY=y/MM,width=.15/MM))
  rails.append(dict(net=net,layer=1,width_mm=1.,min_neck_mm=.35,anchors=[[net+'0','1'],[net+'1','1']],rationale='anonymous'))
 for i,y in enumerate([3,6]):s+=pad('G'+str(i),'PGND',12,y)
 (root/'pcb/PCB.epcb2').write_text(s,encoding='utf8');(root/'sch/Fixture.esch2').write_text(atom('DOCHEAD','sheet',dict(docType='SCH',uuid='SCH')),encoding='utf8');(root/'Synthetic.eprj3').write_text('{}',encoding='utf8')
 p=dict(power_copper_plan=rails,ground=['PGND'],ground_nets=['PGND'],clearance_mil=6,copper_plan=dict(net='PGND',layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[],rationale='fixture'))
 (root/'policy.json').write_text(json.dumps(p),encoding='utf8')

def evaluate(case,*,reverse=False):
 d=root/'fixtures'/'peer-margin'/case;i=d/'Synthetic.eprj3';_,_,board,_=inspect_project(i);_,out=region_model(board);P=json.loads((d/'policy.json').read_text())
 if reverse:P['power_copper_plan'].reverse()
 spacing=clearance_for_draft(list(records(board,'PCB')),P['clearance_mil']*MM)
 B=select(_power_specs(i,P,out,[]),_power_specs(i,dict(P,clearance_mil=spacing/MM),out,[],joint=DRAFT),spacing)
 return B,power_specs(i,P,out,[]),P,spacing

def saved(specs):
 return [dict(net=s['net'],name=s['name'],layer=s['layer'],groups=[{'paths':[path_commands(s['path'])]}]) for s in specs]

class PeerMargin(unittest.TestCase):
 def test_real_parser_feasible_preserves_original_geometry_and_labels(self):
  old,new,pol,c=evaluate('feasible')
  b,a=geometries(old[1]),geometries(new[1]);self.assertFalse(compatible(b,c));self.assertTrue(compatible(b,target_mm(c)));self.assertFalse(compatible(a,target_mm(c)))
  self.assertEqual(sum(p['peer_generation_margin']['trim'] is not None for p in new[1]),1)
  for o,n in zip(old[1],new[1]):
   for k in ('strategy','anchors','route_polylines','width_mm','min_neck_mm'):self.assertEqual(o[k],n[k])
   self.assertGreaterEqual(a[n['net'],n['layer']].area,.95*b[n['net'],n['layer']].area)
  self.assertEqual(verify_saved(new[1],saved(new[0]),geom_commands)['status'],'saved_margin_met')
 def test_true_hard_safe_but_preference_impossible_keeps_baseline_for_review(self):
  old,new,pol,c=evaluate('unattainable');a,b=geometries(old[1]),geometries(new[1])
  self.assertFalse(compatible(a,c));self.assertTrue(compatible(a,target_mm(c)))
  self.assertTrue(all(g.equals(b[k]) for k,g in a.items()))
  self.assertTrue(all(p['peer_generation_margin']['status']=='needs_review_margin' for p in new[1]))
  self.assertEqual(verify_saved(new[1],saved(new[0]),geom_commands)['status'],'needs_review_margin')
  from joint_rail_feedback import copper_findings
  f=[x for x in copper_findings(new[1],pol['power_copper_plan']) if 'optional robust' in x['message']];self.assertEqual(len(f),1);self.assertEqual(f[0]['nets'],['RA','RB']);self.assertEqual(len(f[0]['refs']),4)
 def test_actual_saved_changed_peer_below_goal_is_rejected(self):
  old,new,_,_=evaluate('feasible')
  with self.assertRaises(ValueError):verify_saved(new[1],saved(old[0]),geom_commands)
 def test_hard_native_rule_is_not_weakened(self):
  old,new,_,_=evaluate('feasible');q=saved(new[0]);q[1]['groups']=q[0]['groups']
  with self.assertRaises(ValueError):verify_saved(new[1],q,geom_commands)
 def test_order_deterministic(self):
  _,a,_,_=evaluate('feasible');_,b,_,_=evaluate('feasible',reverse=True);x,y=geometries(a[1]),geometries(b[1]);self.assertTrue(all(g.equals(y[k]) for k,g in x.items()))
 def row(self):
  return dict(net='A',layer=1,width_mm=1.,min_neck_mm=.35,strategy='routed_corridor',anchors=[dict(ref='A1',pin='1',xy=(2,2)),dict(ref='A2',pin='1',xy=(8,2))],route_polylines=[[(2,2),(8,2)]])
 def test_interior_hole_or_split_is_not_relabelled(self):
  a=box(1,1,9,3);q=self.row()
  for b in (box(4,1.8,5,2.2),box(4,0,5,4)):
   with self.assertRaises(ValueError):trial_trim(a,b,.4,q,a,box(0,0,10,4))
 def test_anchor_neck_and_required_route_witness_unchanged(self):
  a=box(1.5,1.5,8.5,2.5);b=box(1.5,2.7,8.5,3.7);q=self.row()
  q['anchors'][0]['xy']=(2,2.48)
  with self.assertRaises(ValueError):trial_trim(a,b,.4,q,a,box(0,0,10,4))
  q=self.row();forbidden=box(4,1.9,5,2.1)
  with self.assertRaises(ValueError):trial_trim(a,b,.25,q,a,box(0,0,10,4).difference(forbidden))
 def test_rules_only_define_hard_separation_not_new_policy_override(self):
  self.assertEqual(target_mm(.3),.4);self.assertGreater(target_mm(.7),.7)
  with self.assertRaises(ValueError):target_mm(float('nan'))
if __name__=='__main__':unittest.main(verbosity=2)
