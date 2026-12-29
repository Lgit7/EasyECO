"""Generic two-support module envelope tests; entirely synthetic data."""
import unittest,copy,math,sys,argparse
from pathlib import Path
if __name__=='__main__':
 parser=argparse.ArgumentParser(add_help=False);parser.add_argument('--app',type=Path,default=Path(__file__).resolve().parent.parent/'app');local,rest=parser.parse_known_args()
 sys.path.insert(0,str(local.app.resolve(strict=True)));sys.argv[1:]=rest
from external_module_envelope import bind,body_clear,MM
class TestEnvelope(unittest.TestCase):
 def setUp(self):
  self.f=tuple(x/MM for x in (0,0,60,60));self.parts={'S1':dict(x=12/MM,y=15/MM,angle=90,layerId=1),'S2':dict(x=18/MM,y=15/MM,angle=270,layerId=1),'R1':dict(x=40/MM,y=40/MM,angle=0,layerId=1)};self.fp={'S1':'test_socket','S2':'test_socket','R1':'test_part'};self.locks={'S1','S2'};self.rule=dict(kind='two_locked_top_supports',coordinates='native_xy_up_mm',id='synthetic_module',bounds_mm=[10,10,20,25],supports=[dict(ref=r,footprint=self.fp[r],centre_mm=[12 if r=='S1' else 18,15],angle_deg=90 if r=='S1' else 270)for r in ('S1','S2')])
 def do(self):return bind(self.rule,self.parts,self.fp,self.locks,self.f)
 def bounds(self,q):return tuple(x/MM for x in q)
 def test_valid_and_diagonal(self):
  e=self.do()[0];self.assertEqual(e['supports'],('S1','S2'));self.assertFalse(body_clear(self.bounds((13,16,14,18)),'R1',e,0.4/MM));self.assertTrue(body_clear(self.bounds((20.4,15,21,16)),'R1',e,0.4/MM));self.assertTrue(body_clear(self.bounds((20.3,25.3,21,26)),'R1',e,0.4/MM));self.assertFalse(body_clear(self.bounds((20.1,25.1,21,26)),'R1',e,0.4/MM));self.assertTrue(body_clear(self.bounds((12,13,16,15)),'S1',e,0.4/MM))
 def test_missing_is_opt_in(self):self.assertEqual(bind(None,self.parts,self.fp,set(),None),[])
 def test_lock_required(self):
  self.locks.remove('S2')
  with self.assertRaisesRegex(ValueError,'unverified'):self.do()
 def test_footprint_required(self):
  self.fp['S2']='different'
  with self.assertRaisesRegex(ValueError,'unverified'):self.do()
 def test_distinct_support(self):
  self.rule['supports'][1]=copy.deepcopy(self.rule['supports'][0])
  with self.assertRaisesRegex(ValueError,'unverified'):self.do()
 def test_pose(self):
  self.parts['S2']['angle']+=1
  with self.assertRaisesRegex(ValueError,'pose'):self.do()
 def test_board_edge(self):
  self.rule['bounds_mm']=[-1,10,20,25]
  with self.assertRaisesRegex(ValueError,'outside'):self.do()
 def test_mixed_side(self):
  self.parts['R1']['layerId']=2
  with self.assertRaisesRegex(ValueError,'mixed-side'):self.do()
 def test_nonfinite_pose(self):
  self.parts['S2']['x']=float('nan')
  with self.assertRaisesRegex(ValueError,'nonfinite'):self.do()
 def test_invalid_shape_or_spacing(self):
  v=self.do()[0]
  for bb in ((1,1,float('nan'),3),(4,1,1,3)):
   with self.assertRaisesRegex(ValueError,'bounds'):body_clear(bb,'R1',v,1)
  with self.assertRaisesRegex(ValueError,'gap'):body_clear((1,1,3,3),'S1',v,-1)

# Standard entry regression via actual reread, synthetic parsed board fixture.
class TestStandardReread(unittest.TestCase):
 def setUp(self):
  TestEnvelope.setUp(self)
  from PyQt6.QtGui import QPainterPath,QTransform
  self.path=QPainterPath
  self.tr=QTransform
  self.rows=[('POLY','board',{'polyType':'BOARD_OUTLINE','path':['R',0,60/MM,60/MM,60/MM,0]})]
  self.vis={'footprint_bindings':self.fp,'missing_footprints':[],'omitted':[],'footprints':{'test_socket':[self.shape((12,12,13,16))],'test_part':[self.shape((30,30,31,31))]},'native_device_bounds':{},'native_device_bound_errors':{}}
  self.libs={k:{}for k in self.vis['footprints']}
 def shape(self,q):
  x1,y1,x2,y2=q;p=self.path();p.addRect(x1/MM,-y2/MM,(x2-x1)/MM,(y2-y1)/MM)
  return {'category':'body','path':p,'width':0}
 def readback(self):
  from unittest.mock import patch
  from contextlib import ExitStack
  from external_module_envelope import reread
  with ExitStack() as s:
   for target,return_ in [('pcb_review.inspect_project',(None,None,'synthetic',None)),('native.records',self.rows),('native.read',{'parts':self.parts}),('pcb_visual.collect_visual',(self.vis,self.libs)),('static_mechanical.locked_refs',self.locks),('pcb_visual_graphics.instance_transform',self.tr())]:
    s.enter_context(patch(target,return_value=return_))
   s.enter_context(patch('pcb_visual_graphics.geometry_path',side_effect=lambda z:z['path']))
   return reread('fake-input',self.rule,.4)
 def test_actual_entry_before_after_and_bad_new_device_span(self):
  a=self.readback();self.assertEqual(a['support_count'],2);self.assertEqual(a['actual_part_count'],3)
  self.vis['footprints']['test_part']=[self.shape((13,16,14,18))]
  with self.assertRaisesRegex(ValueError,'interference'):self.readback()
  self.vis['footprints']['test_part']=[self.shape((30,30,31,31))]
  self.vis['native_device_bounds']['test_part']=[self.shape((13,16,14,18))]
  with self.assertRaisesRegex(ValueError,'interference'):self.readback()
 def test_actual_entry_native_shape_error(self):
  self.vis['native_device_bound_errors']['test_part']=['bad shape']
  with self.assertRaisesRegex(ValueError,'unverified native component outline'):self.readback()
 def test_actual_entry_empty_unknown_omitted(self):
  self.vis['footprints']['test_part']=[]
  with self.assertRaisesRegex(ValueError,'missing module'):self.readback()
  self.vis['footprints']['test_part']=[dict(category='body',path=self.path(),width=0)]
  with self.assertRaisesRegex(ValueError,'empty or unverified'):self.readback()
  self.vis['omitted']=['unknown primitive']
  with self.assertRaisesRegex(ValueError,'unresolved'):self.readback()
 def test_actual_entry_frame_bad_dimensions(self):
  for w in (0,-1,float('nan'),float('inf')):
   self.rows[0][2]['path'][3]=w
   with self.assertRaisesRegex(ValueError,'exact orthogonal'):self.readback()
  self.rows[0][2]['path'][3]=60/MM
  self.rows[0][2]['path'][5]=1
  with self.assertRaisesRegex(ValueError,'exact orthogonal'):self.readback()

class CacheIdentity(unittest.TestCase):
 def test_binds_external_module_implementation(self):
  import hashlib
  from types import SimpleNamespace
  from unittest.mock import patch
  import skill_pipeline as flow
  state=dict(version=0,missing=False)
  def spec(name):
   return None if name=='external_module_envelope' and state['missing'] else SimpleNamespace(origin='/synthetic/'+name+'.py')
  def digest(path):
   return hashlib.sha256((path.name+(str(state['version']) if path.name=='external_module_envelope.py' else '')).encode()).hexdigest()
  with patch('importlib.util.find_spec',side_effect=spec),patch.object(flow,'file_sha',side_effect=digest):
   first=flow.copper_repeat_engine_sha256();self.assertIsInstance(first,str)
   state['version']=1;self.assertNotEqual(first,flow.copper_repeat_engine_sha256())
   state['missing']=True;self.assertIsNone(flow.copper_repeat_engine_sha256())

if __name__=='__main__':unittest.main(verbosity=2)
