import argparse,pathlib,sys
_cli=argparse.ArgumentParser(add_help=False);_cli.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parents[1]/'app'))
_args,_rest=_cli.parse_known_args();sys.argv=[sys.argv[0],*_rest];sys.path.insert(0,_args.app)
import unittest,json,math
from shapely.geometry import box,Polygon
from via_neck_trial import candidate,only_enlarge,sha
class T(unittest.TestCase):
 def setUp(self):
  self.row=dict(partitionId='',groupId=0,netName='RETURN',locked=False,zIndex=0,centerX=100,centerY=100,viaDiameter=24,holeDiameter=12,viaType='NORMAL',ruleName='',unusedInnerLayers=[],topSolderExpansion=None,bottomSolderExpansion=None)
  self.foreign={1:box(5,0,6,6),2:Polygon()};self.blocked={1:Polygon(),2:Polygon()};self.board=box(0,0,8,8)
  self.kw=dict(allowed_od_mil=[24,26,28],width_mm=.3048,proof_margin_mm=.0152,clearance_mm=.2032,clearance_margin_mm=.004,edge_mm=.2,ground_net='RETURN')
 def runone(self,**kw):return candidate(self.row,(2.54,2.54,.3048),self.foreign,self.blocked,self.board,**dict(self.kw,**kw))
 def test_margin(self):self.assertEqual(self.runone(),26)
 def test_front_clearance(self):self.foreign[1]=box(2.95,1,3.2,5);self.assertIsNone(self.runone())
 def test_back_clearance(self):self.foreign[2]=box(2.95,1,3.2,5);self.assertIsNone(self.runone())
 def test_keepout(self):self.blocked[2]=box(2.8,2.4,2.9,2.6);self.assertIsNone(self.runone())
 def test_outline(self):self.board=box(2.1,0,8,8);self.assertIsNone(self.runone())
 def test_hole_inside_outline(self):self.board=self.board.difference(box(2.4,2.3,2.45,2.4));self.assertIsNone(self.runone())
 def test_locked_and_net(self):self.row['locked']=True;self.assertIsNone(self.runone());self.row['locked']=False;self.assertIsNone(self.runone(ground_net='OTHER'))
 def test_extra_rules(self):self.row['ruleName']='CUSTOM';self.assertIsNone(self.runone())
 def test_no_enlarge_if_adequate(self):self.row['viaDiameter']=28;self.assertIsNone(self.runone())
 def test_invalid_margin(self):
  for m in (0,float('nan'),False):
   with self.assertRaises(ValueError):self.runone(proof_margin_mm=m)
 def test_both_layers(self):
  del self.foreign[2]
  with self.assertRaises(ValueError):self.runone()
 def test_drill_mismatch(self):
  self.row['holeDiameter']=10
  with self.assertRaises(ValueError):self.runone()
 def test_not_implicit_grid(self):self.assertIsNone(self.runone(allowed_od_mil=[24]))
 def test_raw(self):
  raw=b'{"type":"VIA","id":"test"}||'+json.dumps(self.row).encode()+b'|\r\n'
  d={'test':(self.row,26)};got=only_enlarge(raw,sha(raw),d,ground_net='RETURN')
  self.assertEqual(got,raw.replace(b'"viaDiameter": 24',b'"viaDiameter": 26'))
  for bad,hashval,changes in ((raw,sha(raw),{'other':(self.row,26)}),(raw,sha(got),d),(raw*2,sha(raw*2),d),(raw,sha(raw),{'test':(self.row,22)}),(raw,sha(raw),{'test':(dict(self.row,centerY=77),26)})):
   with self.assertRaises(ValueError):only_enlarge(bad,hashval,changes,ground_net='RETURN')
if __name__=='__main__':unittest.main()
