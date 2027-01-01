"""Anonymous checks for the native finish compatibility overlay. No native writes."""
import unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from finish_native_compat import pad_kind,mechanical,designator_scope,opening
from rounded_outline import parse,polygon
from shapely.geometry import Point
import json
class NativeFinishCompat(unittest.TestCase):
 def test_zero_drill_smd_is_single_physical_layer(self):
    p=dict(layerId=1,plated=True,hole=dict(holeType='ROUND',width=0,height=0))
    self.assertEqual(pad_kind(p,1,{1,2}),('SMD',{1}))
    self.assertEqual(pad_kind(p,2,{1,2}),('SMD',{2}))
    self.assertEqual(pad_kind(dict(p,layerId=2),2,{1,2}),('SMD',{1}))
 def test_real_pth_and_slot(self):
    for h,w in [('ROUND',3),('SLOT',5)]:
     self.assertEqual(pad_kind(dict(layerId=12,plated=True,hole=dict(holeType=h,width=w,height=3)),1,{1,2}),('PTH',{1,2}))
 def test_bad_drill_and_layers_block(self):
    for z,pl,w,h,t in [(12,False,4,4,'ROUND'),(12,True,0,0,'ROUND'),(12,True,4,0,'ROUND'),(1,True,4,4,'ROUND'),(1,True,-1,-1,'ROUND'),(True,True,0,0,'ROUND'),(12,True,3,3,'FAKE'),(12,True,2,4,'ROUND')]:
     with self.subTest(z=z,w=w),self.assertRaises(ValueError):
      pad_kind(dict(layerId=z,plated=pl,hole=dict(holeType=t,width=w,height=h)),1,{1,2})
 def test_only_bound_locked_zero_electrical_locator_excluded(self):
    parts={'H':{'pins':{}},'U':{'pins':{'1':'N'}}}
    for proof in ({},{'H':dict(ref='H',locked=False)},{'Z':dict(ref='Z',locked=True)}):
     with patch('mechanical_locator.locators',return_value=proof),self.assertRaises(ValueError):mechanical(None,parts)
    with patch('mechanical_locator.locators',return_value={'H':dict(ref='H',locked=True)}):self.assertEqual(set(mechanical(None,parts)),{'H'})
 def test_designator_preexisting_visibility(self):
    m={'H':{'component_id':'q'}};at=dict(parentId='q',key='Designator',value='H',valueVisible=False,keyVisible=False)
    self.assertEqual(designator_scope([('ATTR','a',at)],m),({'H'},set()))
    self.assertEqual(designator_scope([('ATTR','a',dict(at,valueVisible=True))],m),(set(),{'a'}))
    with self.assertRaises(ValueError):designator_scope([('ATTR','a',dict(at,value='U'))],m)
 def test_invalid_outline_and_exterior_rounded_corner(self):
    spec=parse(['R',0,100,160,100,0,20]);self.assertFalse(polygon(spec).covers(Point(1,1)))
    for outline in (['R',0,100,160,100,5,20],['R',0,100,160,100,0,51],['ARC',0,0,5,5,0,0]):
     with self.assertRaises(ValueError):parse(outline)
 def test_opening_encodings_conflict_visibility_and_duplicates(self):
    def line(k,i,o):return json.dumps(dict(type=k,id=i))+'||'+json.dumps(o)+'|\n'
    head=line('DOCHEAD','doc',{'docType':'PCB'})
    base=''.join(line('LAYER',json.dumps(['LAYER',n]),{'show':True,**({'layerId':n} if n==12 else {})}) for n in [1,3,11,12])
    act=line('ACTIVE_LAYER','A',{'layerId':1})
    with tempfile.TemporaryDirectory() as d:
     path=Path(d)/'sample.epcb2'
     def check(txt):path.write_text(txt,encoding='utf8');return opening(path)
     self.assertFalse(check(head+base+act)['review'])
     self.assertTrue(check(head+base.replace('true','false',1)+act)['review'])
     for extra in (line('LAYER','["LAYER",4]',dict(layerId=3,show=True)),line('LAYER','["LAYER",1]',dict(show=True)),line('LAYER','["LAYER",true]',dict(show=True)),act):
      with self.assertRaises(ValueError):check(head+base+extra+act)
if __name__=='__main__':unittest.main()
