"""Synthetic failure injection at the original standard copper entry; no EDA calls."""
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
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from shapely.geometry import box
from power_copper import power_specs,MM

class StandardGuardFailure(unittest.TestCase):
 def test_incomplete_new_guard_uses_only_original_corridor(self):
  rail=dict(net='VREG',layer=1,width_mm=1,min_neck_mm=.35,rationale='testing only',anchors=[['XA','1'],['XB','1'],['XC','1']])
  xy=[(1.,1.),(5.,1.),(5.,4.)];raw=[]
  for i,(a,b) in enumerate(zip(xy,xy[1:])):
   raw.append(('LINE',str(i),dict(netName='VREG',layerId=1,width=5,startX=a[0]/MM,startY=a[1]/MM,endX=b[0]/MM,endY=b[1]/MM)))
  pads=[dict(known=True,net='VREG',layer=1,ref=r,pin='1',x=x/MM,y=y/MM,instance=dict(layer=1,x=0.,y=0.,angle=0.)) for (r,_),(x,y) in zip(rail['anchors'],xy)]
  prior=dict(net='VREG',layer=1,status='unresolved')
  alternate=box(.04,.04,6.0,5.0);stock=box(.8,.8,5.2,4.2)
  class WkbFailure:
   @property
   def wkb_hex(self):raise ValueError('synthetic WKB failure after tentative shape')
  for kind in ('domain exception','bad serialization','domain excludes tentative'):
   def domain(*unused):
    if kind=='domain exception':raise ValueError('synthetic nonrecoverable mask')
    if kind=='bad serialization':return WkbFailure()
    return box(1.,1.,2.,2.)
   with self.subTest(kind=kind),ExitStack() as st:
    for tgt,val in [('power_copper.inspect_project',('i',{},'b',[])),('power_copper.records',raw),('power_copper.read',{'parts':{}}),('power_copper.collect_visual',({'missing_footprints':[],'omitted':[],'pads':pads},{})),('power_copper.collect_regions',{'copper_layers':[1,2]}),('power_bank_realization.prepared_bank_report',{'rails':[prior],'conflicts':[]}),('power_bank_realization.native_pad_rectangles',[]),('power_witness_bank.fit_native_pad_row_bank',(alternate,{'accepted':True})),('rail_bank.envelope',(stock,'routed_corridor'))]:
     st.enter_context(patch(tgt,return_value=val))
    st.enter_context(patch('power_witness_bank.physical_domain',side_effect=domain))
    specs,proof=power_specs('synthetic',{'power_copper_plan':[rail],'clearance_mil':6},box(0,0,7,6),[])
    self.assertEqual(len(specs),1);self.assertEqual(proof[0]['strategy'],'routed_corridor');self.assertFalse(proof[0]['bank_realization']['accepted']);self.assertAlmostEqual(proof[0]['requested_area_mm2'],stock.area);self.assertNotIn('physical_domain_wkb',proof[0]['bank_realization'])

class RepeatFingerprintTests(unittest.TestCase):
 def test_changed_missing_or_unresolvable_witness_module_never_reuses_old_copper(self):
  from skill_pipeline import copper_repeat_engine_sha256
  from tempfile import TemporaryDirectory
  from types import SimpleNamespace
  with TemporaryDirectory() as folder:
   root=Path(folder); dummy=root/'common.py'; dummy.write_bytes(b'common');
   kernel=root/'power_witness_bank.py';kernel.write_bytes(b'version one')
   (root/'LocalGrid.exe').write_bytes(b'inert synthetic bytes')
   def origin(name):
    return SimpleNamespace(origin=str(kernel if name=='power_witness_bank' else dummy))
   with patch('importlib.util.find_spec',side_effect=origin):
    first=copper_repeat_engine_sha256();self.assertRegex(first,'^[0-9a-f]{64}$')
    kernel.write_bytes(b'version two');second=copper_repeat_engine_sha256();self.assertRegex(second,'^[0-9a-f]{64}$');self.assertNotEqual(first,second)
    kernel.unlink();self.assertIsNone(copper_repeat_engine_sha256())
   with patch('importlib.util.find_spec',side_effect=lambda name:None if name=='power_witness_bank' else origin(name)):
    self.assertIsNone(copper_repeat_engine_sha256())

if __name__=='__main__':unittest.main()
