"""Anonymous CPU-only fixtures; this is not native fabrication evidence."""
import sys,json,io,unittest,copy
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from shapely.geometry import box,Polygon
if '--base-app' in sys.argv:
 ix=sys.argv.index('--base-app'); sys.path.insert(0,sys.argv[ix+1]);del sys.argv[ix:ix+2]
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import power_copper as P
import joint_native_banks as J
MM=.0254
class File:
 def __init__(self,content): self.content=content
 def read_bytes(self):return self.content.encode()
 def open(self,**kw):return io.StringIO(self.content)

def atom(t,i,b):
 return json.dumps({'type':t,'id':i})+'||'+json.dumps(b)+'|\n'

def dataset(offset=10.,intrusions=True,mirror=None):
 # Named nets, pads, line segments, SAFE profiles and drill-free rectangular test board only.
 pins=[]; rows=[];pol=[];fprefs={};parts={}
 ctx={'unit':'mil','isForAll':'ALL','safeSpacing':[{'layerId':1,'isOpen':True,'columnNames':[],'content':[[6.]*i for i in range(1,14)]}]}
 rows.append(('RULE','["RULE","SAFE","default"]',{'ruleState':'DEFAULT','ruleContext':ctx}))
 rows.extend(('LAYER',json.dumps(['LAYER',l]),dict(layerId=l,layerType=t,use=True)) for l,t in [(1,'TOP'),(2,'BOTTOM')])
 def line(n,a,b):
  rows.append(('LINE',str(len(rows)),dict(netName=n,layerId=1,startX=a[0]/MM,startY=a[1]/MM,endX=b[0]/MM,endY=b[1]/MM,width=.15/MM)))
 for net,dx in [('RA',0),('RB',offset)]:
  def tf(x,y):return ((mirror[0]-x,mirror[1]-y) if mirror and net=='RB' else (x+dx,y))
  pts=[tf(3,3),tf(7,3),tf(7,6)]
  refs=[]
  for i,(x,y) in enumerate(pts):
   ref=f'{net}{i}'; refs.append([ref,'1']);fprefs[ref]='FP'
   instance=dict(x=x/MM,y=y/MM,layer=1,angle=0)
   pins.append(dict(ref=ref,pin='1',net=net,layer=1,known=True,x=0,y=0,angle=0,shape=dict(type='RECT',width=.18/MM,height=.18/MM),instance=instance))
  for a,b in zip(pts,pts[1:]):line(net,a,b)
  # Incomes from the OUTSIDE of the convex pad hull and meets its sloping side,
  # without touching the width witness traced by the real L-shaped main rail.
  if intrusions:line('OTHER',tf(3.8,6.8),tf(4.95,4.55))
  pol.append(dict(net=net,layer=1,width_mm=1.,min_neck_mm=.35,anchors=refs,rationale='fixture copper'))
 native=File(atom('DOCHEAD','f',{'docType':'FOOTPRINT','uuid':'FP'})+atom('PAD','p',dict(layerId=1))+atom('DOCHEAD','b',{'docType':'PCB'}))
 vis=dict(omitted=[],missing_footprints=[],pads=pins,footprint_bindings=fprefs)
 return rows,dict(power_copper_plan=pol,ground_nets=['GND'],clearance_mil=6,copper_plan=dict(edge_clearance_mm=.5)),vis,native

def run(data):
 rows,pol,vis,native=data
 with ExitStack() as s:
  s.enter_context(patch.object(P,'inspect_project',return_value=(None,None,native,None)))
  s.enter_context(patch.object(P,'read',return_value={'parts':{}}))
  s.enter_context(patch.object(P,'records',side_effect=lambda *a:iter(rows)))
  s.enter_context(patch.object(P,'collect_visual',return_value=(vis,{})))
  return P.power_specs(None,pol,box(0,0,26,12),[])

def materialize(path,data):
 # Fully synthetic native interchange on disk, no original reference rows.
 path.mkdir(parents=True,exist_ok=False);(path/'pcb').mkdir();(path/'sch').mkdir()
 rows,pol,vis,_=data
 doc=atom('DOCHEAD','fp',dict(docType='FOOTPRINT',uuid='FP'))+atom('PAD','p',dict(layerId=1,num='1',centerX=0,centerY=0,defaultPad=dict(padType='RECT',width=.18/MM,height=.18/MM)))
 doc+=atom('DOCHEAD','board',dict(docType='PCB',uuid='CB'))
 for t,i,b in rows:doc+=atom(t,i,b)
 # Actual outline and regions are read by the same source parser.
 doc+=atom('POLY','outline',dict(layerId=11,polyType='BOARD_OUTLINE',width=.1,path=[0,0,'L',26/MM,0,26/MM,12/MM,0,12/MM,0,0]))
 pol=dict(pol,ground=['PGND'],ground_nets=['PGND'],copper_plan=dict(net='PGND',layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[],rationale='anonymous reference plane fixture'))
 physical=list(vis['pads'])+[{ 'ref':'GROUND'+str(j),'pin':'1','net':'PGND','instance':{'x':22/MM,'y':float(y)/MM}} for j,y in enumerate([2,5])]
 for p in physical:
  r=p['ref'];a=p['instance']
  doc+=atom('COMPONENT',r,dict(x=a['x'],y=a['y'],angle=0,layerId=1))
  for k,v in [('Designator',r),('Footprint','FP')]:
   doc+=atom('ATTR',r+'_'+k,dict(key=k,value=v,parentId=r,layerId=3,keyVisible=False,valueVisible=False))
  doc+=atom('PAD_NET',json.dumps(['PAD_NET',r,'1','p']),dict(padNet=p['net']))
 (path/'pcb/PCB.epcb2').write_text(doc,encoding='utf-8')
 (path/'sch/Fixture.esch2').write_text(atom('DOCHEAD','sheet',dict(docType='SCH',uuid='CS')),encoding='utf-8')
 (path/'Synthetic.eprj3').write_text(json.dumps(dict(name='anonymous test fixture')),encoding='utf-8')
 (path/'policy.json').write_text(json.dumps(pol),encoding='utf-8')
class Bench(unittest.TestCase):
 def fixture(self,name):
  import tempfile
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  root=Path(tmp.name)/name
  data=dataset() if name=='disjoint' else dataset(mirror=(8.8,9.5),intrusions=False)
  materialize(root,data)
  return root
 def test_unmocked_synthetic_native_positive_and_conflicting_input(self):
  from pcb_review import inspect_project
  from skill_copper_stage import region_model
  for name,expected in [('disjoint',2),('conflict',0)]:
   root=self.fixture(name)
   index=root/'Synthetic.eprj3';policy=json.loads((root/'policy.json').read_text(encoding='utf-8'))
   _,_,board,_=inspect_project(index);model,outline=region_model(board)
   self.assertAlmostEqual(outline.area,26*12)
   if expected:
    _,pr=P.power_specs(index,policy,outline,[])
    self.assertEqual(sum(p.get('peer_bank_trial',{}).get('selected') is True for p in pr),expected,pr)
   else:
    with self.assertRaises(J.JointBankHold) as cm:P.power_specs(index,policy,outline,[])
    self.assertEqual(cm.exception.findings[0]['metrics']['gap_mm'],0)
    self.assertTrue(cm.exception.findings[0]['metrics']['no_writable_regions'])

 def test_whole_entry_two_genuine_compact_options(self):
  specs,proof=run(dataset())
  self.assertEqual(len(specs),2)
  self.assertEqual([p['strategy'] for p in proof],['post_route_verified_anchor_bank']*2,str([(p['strategy'],p.get('peer_bank_trial'),p['bank_realization']) for p in proof]))
  self.assertTrue(all(p['peer_bank_trial']['selected'] and p['bank_realization']['compactness_gain']>=.015 for p in proof))
  self.assertEqual(J.compatible(J.geometries(proof),proof[0]['peer_bank_trial']['clearance_mm']),[])
 def test_stage_returns_structured_hold_before_copy_or_any_native_operation(self):
  from pcb_review import inspect_project
  import skill_copper_stage as S
  import subprocess
  root=self.fixture('conflict');index=root/'Synthetic.eprj3'
  _,bound,_,_=inspect_project(index); pol=json.loads((root/'policy.json').read_text())
  ctx=dict(stage_dir=str(Path(__file__).parent),policy=pol,source_binding=bound,authorization=dict(operate_copies=True,native_offline=True,external_ai=False,publish=False))
  with ExitStack() as ss:
   copy_guard=ss.enter_context(patch.object(S,'copy_project',side_effect=AssertionError('no candidate may be written')))
   native_guard=ss.enter_context(patch.object(S,'cli',side_effect=AssertionError('no native call permitted')))
   proc_guard=ss.enter_context(patch.object(subprocess,'Popen',side_effect=AssertionError('no subprocess permitted')))
   ss.enter_context(patch('task_feedback.progress'))
   result=S._run(index,ctx)
  self.assertEqual(result['status'],'blocked',result);self.assertFalse(result['diagnostic_safe'])
  self.assertEqual(result['feedback'],result['evidence']['peer_bank_write_blockers'])
  self.assertEqual(result['feedback'][0]['kind'],'retryable_geometry');self.assertEqual(result['feedback'][0]['nets'],['RA','RB'])
  self.assertNotIn('regions',result['evidence']);copy_guard.assert_not_called();native_guard.assert_not_called();proc_guard.assert_not_called()
 def test_missing_native_safe_profile_refuses(self):
  d=dataset();d[0][:]=[q for q in d[0] if q[0]!='RULE']
  with self.assertRaises(J.JointBankHold) as cm:run(d)
  self.assertEqual(cm.exception.findings[0]['kind'],'evidence_blocker')
 def test_unsupported_copper_refuses_even_embedded(self):
  d=dataset();d[-1].content=d[-1].content.replace(atom('PAD','p',dict(layerId=1)),atom('PAD','p',dict(layerId=1))+atom('FILL','custom',dict(layerId=1)))
  _,pr=run(d);self.assertTrue(all('embedded footprint obstacle' in p['peer_bank_trial']['reason'] for p in pr))
 def test_separation_touch_overlapping_or_insufficient_rejected(self):
  k,h=('A',1),('B',1)
  for x in (1.9,2.,2.249):
   a=box(0,0,2,2);b=box(x,0,x+1,2)
   self.assertEqual(J.best_combination({k:a,h:b},{k:a,h:b},.25)[0],())
  self.assertEqual(len(J.best_combination({k:a,h:box(2.25,0,3,2)},{k:a},.25)[0]),1)
 def test_best_safe_subset_and_unchanged_fallbacks_in_arbitration(self):
  a,b=('A',1),('B',1)
  base={a:box(0,0,1,1),b:box(4,0,5,1)}
  var={a:box(0,0,3,1),b:box(2,0,5,1)}
  self.assertEqual(J.best_combination(base,var,.25)[0],(a,))
 def test_opposite_layers_not_fictitious_conflict(self):
  shape=box(1,1,3,3);a,b=('A',1),('B',2)
  self.assertEqual(len(J.best_combination({a:shape,b:shape},{a:shape,b:shape},.25)[0]),2)
 def test_real_saved_touch_not_hidden_by_planned_distance(self):
  _,p=run(dataset()); saved=[dict(net=r['net'],name=r['region_names'][0],layer=r['layer'],groups=[{'paths':[r['boundaries_mm'][0]]}]) for r in p]
  J.verify_saved_peers(p,saved,Polygon)
  saved[1]['groups']=saved[0]['groups']
  self.assertRaisesRegex(ValueError,'saved peer bank clearance',J.verify_saved_peers,p,saved,Polygon)
 def test_complete_entry_rejects_banks_legal_in_isolation_but_close_to_each_other(self):
  with self.assertRaises(J.JointBankHold) as cm:run(dataset(mirror=(8.8,9.5),intrusions=False))
  f=cm.exception.findings[0];c=f['metrics'];self.assertEqual(f['kind'],'retryable_geometry')
  self.assertEqual(f['nets'],['RA','RB']);self.assertEqual(len(f['refs']),6)
  self.assertEqual(c['gap_mm'],0.0);self.assertTrue(c['no_writable_regions'])
  self.assertAlmostEqual(c['proposal_attempts'][0]['rejected_alternatives'][0]['gap_mm'],.12,places=4)
  self.assertGreater(c['required_mm'],.153)
 def test_reversal_does_not_change_selected_geometry(self):
  d=dataset();_,a=run(d); d[1]['power_copper_plan'].reverse();_,b=run(d)
  A=J.geometries(a);B=J.geometries(b)
  self.assertTrue(all(A[k].equals(B[k]) for k in A))
 def test_unknown_board_copper_tag_and_preexisting_pours_block(self):
  for kind in ['ARC','POUR','TEARDROP','UNKNOWN','POLY']:
   d=dataset();d[0].append((kind,'new',dict(layerId=1,netName='OTHER')))
   _,pr=run(d); self.assertTrue(all('unsupported existing native' in p['peer_bank_trial']['reason'] for p in pr),kind)
 def test_sensitive_unnamed_switch_from_topology_is_blocked(self):
  d=dataset();d[1]['power_topology']={'switch_nets':['RA']}; self.assertRaisesRegex(ValueError,'switch/bootstrap/feedback',run,d)
 def test_case_identical_sibling_different_layers(self):
  self.assertEqual(J.compatible({('RA',1):box(1,1,2,2),('RA',2):box(1,1,2,2)},.2),[])
 def test_no_release_or_hole_filling(self):
  ds=dataset();ds[0].append(('VIA','v',dict(netName='OTHER',centerX=5.9/MM,centerY=3.05/MM,viaDiameter=.6/MM,holeDiameter=.2/MM)))
  _,pr=run(ds);self.assertNotEqual(pr[0]['strategy'],'post_route_verified_anchor_bank'); self.assertFalse(pr[0].get('peer_bank_trial',{}).get('selected'))
 def test_actual_foreign_via_is_bound_to_retry_feedback(self):
  ds=dataset();ds[0].append(('VIA','v',dict(netName='OTHER',centerX=5.9/MM,centerY=3.05/MM,viaDiameter=.6/MM,holeDiameter=.2/MM)))
  _,pr=run(ds)
  row=next(p for p in pr if p['net']=='RA');report=row['bank_realization']['actual_witness_obstacles']
  self.assertTrue(any(x['kind']=='VIA' and x['identity']=='v' and x['deficit_mm']>0 for x in report['worst']))
  from joint_rail_feedback import copper_findings
  f=next(x for x in copper_findings(pr,ds[1]['power_copper_plan']) if x['nets']==['RA'])
  self.assertEqual(f['metrics']['actual_witness_obstacles'],report)
 def test_reference_ground_net_cannot_enter_search(self):
  d=dataset();d[1]['ground_nets']=['RA'];self.assertRaisesRegex(ValueError,'invalid power corridor',run,d)
 def test_two_return_domains_no_joint_search(self):
  d=dataset();d[1]['ground_nets']=['GND','AGND'];_,pr=run(d);self.assertTrue(all('multiple return domains' in p['peer_bank_trial']['reason'] for p in pr))
if __name__=='__main__':unittest.main(verbosity=2)
