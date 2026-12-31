"""Portable synthetic negatives for exact empty-NET serialization guard. No native calls."""
import json,sys,unittest,copy,tempfile,time,os,zipfile,hashlib
from pathlib import Path
from unittest.mock import patch
base=Path(__file__).resolve().parent
if (base.parent/'app').is_dir():sys.path.insert(0,str(base.parent/'app'))
else:sys.path[:0]=[str(base),str(base.parents[1]/'Integrated/app')]
import empty_net_normalization as e
from collections import Counter
class EmptyNetStrict(unittest.TestCase):
 def setUp(self):
  self.now=time.time_ns()//1_000_000;root=base/'.artifacts';root.mkdir(exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.tmp.cleanup);self.dir=Path(self.tmp.name)
  self.s=self.dir/'source.eprj3';self.c=self.dir/'target.eprj3';self.board=self.dir/'board';self.page=self.dir/'page'
  self.parts={'U1':{'pins':{'1':'GND','2':''},'footprint':'fp'}}
  self.lib={'fp':{'p1':{'num':'1'},'p2':{'num':'2'}}};self.visual={'missing_footprints':[],'omitted':[],'footprint_bindings':{'U1':'fp'}}
  self.sch=[('ATTR','nc',{'key':'NO_CONNECT','value':'yes','parentId':'U1.2'})]
  self.sch_sheet=[('U1',{'pins':{'1':'GND','2':''},'no_connect':['2']})]
  self.rows=[('ATTR','r',{'key':'Designator','value':'U1','parentId':'c'}),('COMPONENT','c',{'pinSwapInfo':{'cp1':{},'cp2':{}}}),('PAD_NET',json.dumps(['PAD_NET','c','1','p1']),{'padNet':'GND'}),('PAD_NET',json.dumps(['PAD_NET','c','2','p2']),{'padNet':''})]
 def physical(self):
  with patch.object(e,'inspect_project',return_value=(self.s,{},self.board,[self.page])),patch.object(e,'read',return_value={'parts':self.parts}),patch.object(e,'sheet',return_value=self.sch_sheet),patch.object(e,'collect_visual',return_value=(self.visual,self.lib)),patch.object(e,'records',side_effect=lambda p,kind:list(self.sch if kind=='SCH_PAGE' else self.rows)):
   return e._blank_scope(self.s)
 def test_exact_physical_fixture(self):
  d=self.physical();self.assertEqual(d['physical_pad_count'],2);self.assertEqual(d['physical_nc_atoms'],[['U1','2','c','p2']])
 def test_missing_physical_pad_net(self):
  self.rows.pop()
  with self.assertRaises(ValueError):self.physical()
 def test_duplicate_physical_padnet(self):
  self.rows.append(self.rows[-1]);
  with self.assertRaises(ValueError):self.physical()
 def test_duplicate_logical_pin_physical_atom(self):
  self.lib['fp']['p3']={'num':'2'};self.rows[1][2]['pinSwapInfo']['cp3']={};self.rows.append(('PAD_NET',json.dumps(['PAD_NET','c','2','p3']),{'padNet':''}))
  with self.assertRaises(ValueError):self.physical()
 def test_unbound_ncpad_even_if_logical_matches(self):
  self.rows[-1][2]['padNet']='GND'
  with self.assertRaises(ValueError):self.physical()
 def test_pin_swap_missing(self):
  self.rows[1][2]['pinSwapInfo'].pop('cp2')
  with self.assertRaises(ValueError):self.physical()
 def test_standalone_pad_not_supported(self):
  self.rows.append(('PAD','p',{'num':'','layerId':12}))
  with self.assertRaises(ValueError):self.physical()
 def test_actual_schematic_nc_marker_missing_or_duplicate(self):
  old=list(self.sch); self.sch=[]
  with self.assertRaises(ValueError):self.physical()
  self.sch=old+old
  with self.assertRaises(ValueError):self.physical()
 def test_schematic_mapping_must_match_every_pin(self):
  self.sch_sheet[0][1]['pins']['1']='OTHER'
  with self.assertRaises(ValueError):self.physical()
 def test_unbound_track_not_supported_even_if_same_in_both_versions(self):
  self.rows.append(('LINE','x',{'layerId':1,'netName':''}))
  with self.assertRaises(ValueError):self.physical()
 def test_only_single_exact_default_atom(self):
  old=Counter({'protected':1});e.delta(old,old+Counter({e.ATOM:1}))
  for after in (old,old+Counter({e.ATOM:2}),Counter({e.ATOM:1}),old+Counter({e.ATOM:1,e.canon(['NET','["NET","NORMAL"]',e.BODY]):1}),old+Counter({e.canon(['NET',e.ID,dict(e.BODY,members=['pad'])]):1})):
   with self.subTest(after=after),self.assertRaises(ValueError):e.delta(old,after)
 def zip(self,name='native.zip'):
  p=self.dir/name;members={'Gerber_TopLayer.GTL':b'dummy top','Gerber_BottomLayer.GBL':b'dummy bottom','FlyingProbeTesting.json':b'{}'}
  with zipfile.ZipFile(p,'w') as z:
   for k,v in members.items():z.writestr(k,v)
  return p,dict(path=str(p),sha256=e.digest(p),files={k:dict(bytes=len(v),sha256=hashlib.sha256(v).hexdigest()) for k,v in members.items()})
 def test_zip_member_size_hash_and_inventory(self):
  p,r=self.zip();e._zip(r,p,self.now-1000,self.now+1000)
  for field,v in [('bytes',999),('sha256','0'*64)]:
   bad=copy.deepcopy(r);bad['files']['Gerber_TopLayer.GTL'][field]=v
   with self.assertRaises(ValueError):e._zip(bad,p)
  bad=copy.deepcopy(r);bad['files'].pop('Gerber_TopLayer.GTL')
  with self.assertRaises(ValueError):e._zip(bad,p)
 def test_old_cam_timestamp_rejected_even_correct_sha(self):
  p,r=self.zip();old=(self.now-10000)/1000;os.utime(p,(old,old))
  with self.assertRaises(ValueError):e._zip(r,p,self.now,self.now+2000)
 def test_native_check_strict_missing_or_boolean_counts(self):
  good=dict(state='passed',totalCount=0,failedItems=0,violations=[],checkedAt=self.now);e._native_drc(good,self.now,self.now)
  for k,v in [('failedItems',1),('failedItems',False),('totalCount',False),('checkedAt',self.now-10000)]:
   with self.assertRaises(ValueError):e._native_drc(dict(good,**{k:v}),self.now,self.now)
  with self.assertRaises(ValueError):e._native_drc({k:v for k,v in good.items() if k!='failedItems'},self.now,self.now)
 def test_ratline_report_strict(self):
  e._native_rats(dict(total=0,items=[],hasMore=False))
  for x in (None,dict(total=False,items=[],hasMore=False),dict(total=0,items=[],hasMore=True)):
   with self.assertRaises(ValueError):e._native_rats(x)
 def test_finish_cannot_accept_caller_cam_dict(self):
  with self.assertRaises(ValueError):e.finish({'status':'fake'},policy={})
  with self.assertRaises(TypeError):e.finish(None,cam={'before':{'probe_pins':2}},policy={})
 def test_finish_requires_own_recomputed_cam_and_does_not_reuse_report(self):
  # Synthetic witness shape only. Mock verifies actual parser is called; never manufactures positive evidence.
  a,ar=self.zip('before.zip');b,br=self.zip('after.zip')
  source_binding={'pcb/PCB1.epcb2':'a'*64};candidate_binding={'pcb/PCB1.epcb2':'b'*64}
  facts=dict(source_binding=source_binding,candidate_binding=candidate_binding,pre_gerber_sha256=ar['sha256'],post_gerber_sha256=br['sha256'],official_pin_count=2)
  pending=e._Pending(self.s,self.c,a,b,facts,ar,br,self.now-1000)
  import skill_copper_stage as copper
  with patch.object(e,'binding',side_effect=lambda i: source_binding if i==self.s else candidate_binding),patch.object(copper,'cam_compare',side_effect=ValueError('synthetic invalid CAM')) as parser:
   with self.assertRaisesRegex(ValueError,'invalid CAM'):e.finish(pending,policy={})
   parser.assert_called_once_with(self.s,self.c,a,b,{},(),(),projection_bindings=(
      {"design_files":source_binding,"gerber_sha256":ar['sha256']},
      {"design_files":candidate_binding,"gerber_sha256":br['sha256']}))
 def test_repeat_engine_depends_on_empty_net_helper(self):
  import skill_pipeline as sp,importlib.util
  from types import SimpleNamespace
  def spec(n):return SimpleNamespace(origin=str(self.dir/(n+'.py')))
  def sha(p):return hashlib.sha256(p.name.encode()).hexdigest()
  def changed(p):return 'a'*64 if p.name=='empty_net_normalization.py' else sha(p)
  with patch.object(importlib.util,'find_spec',side_effect=spec):
   with patch.object(sp,'file_sha',side_effect=sha):a=sp.copper_repeat_engine_sha256()
   with patch.object(sp,'file_sha',side_effect=changed):b=sp.copper_repeat_engine_sha256()
  self.assertIsNotNone(a);self.assertIsNotNone(b);self.assertNotEqual(a,b)
  with patch.object(importlib.util,'find_spec',side_effect=lambda n:None if n=='empty_net_normalization' else spec(n)),patch.object(sp,'file_sha',side_effect=sha):self.assertIsNone(sp.copper_repeat_engine_sha256())
if __name__=='__main__':unittest.main(verbosity=2)
