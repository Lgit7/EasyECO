"""Synthetic footprint document vectors. No private reference geometry."""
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
import json,unittest,tempfile
from pathlib import Path
from pcb_visual import collect_visual,vector
from pcb_visual_graphics import geometry_path,instance_transform

def file_content(rows):
 def enc(t,i,raw):
    head=dict(type=t)
    if i:head['id']=i
    return json.dumps(head)+'||'+(json.dumps(raw) if raw is not None else '')+'|\n'
 return ''.join(enc(*v) for v in [('DOCHEAD',None,{'docType':'FOOTPRINT','uuid':'synthetic-fp'})]+rows)
def read(rows):
 with tempfile.TemporaryDirectory() as td:
    f=Path(td)/'board.epcb2';f.write_text(file_content(rows),'utf8');info,_=collect_visual(f,{})
 return info
def circle(layer=13):
 return dict(layerId=layer,polyType='NORMAL',path=['CIRCLE',12.,-3.,4.],width=2.)
def get_native_box(pr,position):
 tr=instance_transform(position);b=tr.map(geometry_path(pr)).boundingRect();half=pr['width']/2
 return tuple(round(v,7) for v in (b.left()-half,-b.bottom()-half,b.right()+half,-b.top()+half))
class NativeDeviceSpan(unittest.TestCase):
 def test_doc_circle_is_not_rendered_as_copper_or_silk(self):
    info=read([('POLY','collision-dot',circle()),('POLY','visible-silk',circle(3))]);self.assertEqual([v['id'] for v in info['native_device_bounds']['synthetic-fp']],['collision-dot']);self.assertEqual([v['id'] for v in info['footprints']['synthetic-fp']],['visible-silk']);self.assertFalse(info['native_device_bound_errors'])
 def test_stroke_rotation_both_sides(self):
    v=vector('POLY','k',circle(),local=True)
    for a,wanted in [(0,(7.,-8.,17.,2.)),(90,(-2.,7.,8.,17.)),(180,(-17.,-2.,-7.,8.)),(270,(-8.,-17.,2.,-7.))]:
      self.assertEqual(get_native_box(v,dict(x=0.,y=0.,angle=a,layer=1)),wanted)
    self.assertEqual(get_native_box(v,dict(x=10.,y=10.,angle=90,layer=2)),(2.,17.,12.,27.))
 def test_circle_and_generic_segments_have_distinct_evidence(self):
    info=read([('POLY','dot',circle()),('LINE','outline',dict(layerId=13,startX=0.,startY=0.,endX=2.,endY=3.,width=.2))])
    rows={v['id']:v for v in info['native_device_bounds']['synthetic-fp']}
    self.assertEqual(rows['dot']['clearance_basis'],'stroked_circle_reference_example')
    self.assertEqual(rows['outline']['clearance_basis'],'conservative_vector_estimate_unverified')
 def test_visible_attr_unmeasured_and_hidden_not_evidence(self):
    a=read([('ATTR','tx',dict(layerId=13,valueVisible=True,value='demo'))])
    b=read([('ATTR','tx',dict(layerId=13,valueVisible=False,keyVisible=False,value='demo'))])
    self.assertTrue(a['native_device_bound_errors']);self.assertFalse(b['native_device_bound_errors'])
 def test_nonlocal_layer_13_not_assumed_component_or_copper(self):
    with self.assertRaises(ValueError):vector('POLY','doc',circle(),local=False)
 def test_deleted_primitive_removes_old_bound(self):
    info=read([('POLY','dot',circle()),('POLY','dot',None)]);self.assertFalse(info['native_device_bounds']['synthetic-fp']);self.assertFalse(info['native_device_bound_errors'])
 def test_conflicting_record_or_unreadable_is_not_accepted(self):
    info=read([('POLY','dot',circle()),('POLY','dot',dict(circle(),width=4.))]);self.assertFalse(info['native_device_bounds']['synthetic-fp']);self.assertEqual(info['native_device_bound_errors']['synthetic-fp'][0]['id'],'dot')
    info=read([('POLY','unknown',dict(circle(),path=['NOT_SUPPORTED']))]);self.assertIn('synthetic-fp',info['native_device_bound_errors'])
 def test_text_extent_unknown_not_made_up(self):
    info=read([('STRING','txt',dict(layerId=13,text='synthetic'))]);self.assertIn('synthetic-fp',info['native_device_bound_errors'])
 def test_distinct_domains_are_not_mixed(self):
    info=read([('POLY','dot',circle()),('DOCHEAD',None,dict(docType='FOOTPRINT',uuid='unused')),('STRING','bad',dict(layerId=13,text='unused'))]);self.assertNotIn('synthetic-fp',info['native_device_bound_errors']);self.assertIn('unused',info['native_device_bound_errors'])

class UnknownLocalShape(unittest.TestCase):
 def test_live_unknown_prevents_clean_partial_envelope(self):
    for typ,ident in [('FUTURE_CURVE','x'),('TEARDROP','other'),('FUTURE_CURVE',None),('POLY',None)]:
     with self.subTest(typ=typ,ident=ident):
      info=read([('POLY','circle',circle()),(typ,ident,dict(layerId=13,path=['CIRCLE',0,0,5],width=1))])
      self.assertTrue(info['native_device_bounds']['synthetic-fp']);self.assertTrue(info['native_device_bound_errors']['synthetic-fp'])
 def test_unbound_delete_cannot_discharge_unknown_live_primitive(self):
    info=read([('FUTURE_CURVE',None,dict(layerId=13)),('FUTURE_CURVE',None,None)])
    self.assertTrue(info['native_device_bound_errors']['synthetic-fp'])
 def test_document_metadata_and_removed_unhandled_primitives_do_not_block(self):
    info=read([('LAYER','decl',dict(layerId=13)),('META','attr',dict(layerId=13)),('FUTURE_CURVE','x',dict(layerId=13)),('FUTURE_CURVE','x',None),('FUTURE_CURVE','known',dict(layerId=13)),('FUTURE_CURVE','known',dict(layerId=3))])
    self.assertFalse(info['native_device_bound_errors'].get('synthetic-fp'))
class DeviceDependencies(unittest.TestCase):
 def test_either_device_geometry_module_changed_missing_or_unresolvable_invalidates_cache(self):
  from skill_pipeline import copper_repeat_engine_sha256
  from unittest.mock import patch
  from types import SimpleNamespace
  for target in ('pcb_visual','pcb_visual_graphics'):
   with self.subTest(target=target),tempfile.TemporaryDirectory() as td:
    root=Path(td);common=root/'other.py';common.write_bytes(b'other');src=root/(target+'.py');src.write_bytes(b'one')
    (root/'LocalGrid.exe').write_bytes(b'inert placeholder')
    def origin(name):return SimpleNamespace(origin=str(src if name==target else common))
    with patch('importlib.util.find_spec',side_effect=origin):
     first=copper_repeat_engine_sha256();self.assertRegex(first,'^[0-9a-f]{64}$')
     src.write_bytes(b'two');second=copper_repeat_engine_sha256();self.assertRegex(second,'^[0-9a-f]{64}$');self.assertNotEqual(first,second)
     src.unlink();self.assertIsNone(copper_repeat_engine_sha256())
    with patch('importlib.util.find_spec',side_effect=lambda name:None if name==target else origin(name)):
     self.assertIsNone(copper_repeat_engine_sha256())

if __name__=='__main__':unittest.main()
