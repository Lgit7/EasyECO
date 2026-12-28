import sys,pathlib,unittest
from unittest.mock import patch
from shapely.geometry import Point, box, LineString
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
import skill_finish_exec as m
from skill_release_stage import verified_pad_geometry

class FinishTests(unittest.TestCase):
 def test_via_positive(self):
  g=m.make_taper((0,0),(1.5,0),Point(0,0).buffer(.35),.15,'via')
  before=Point(0,0).buffer(.35).union(LineString([(0,0),(1.5,0)]).buffer(.075))
  self.assertGreater(g.difference(before).area,.001)
 def test_smd_positive(self):
  g=m.make_taper((0,0),(2,0),box(-.4,-.5,.4,.5),.20,'SMD')
  self.assertGreater(g.difference(box(-.4,-.5,.4,.5).union(LineString([(0,0),(2,0)]).buffer(.1))).area,.001)
 def test_pth_positive(self):
  self.assertTrue(m.make_taper((0,0),(2,0),Point(0,0).buffer(.55),.2,'PTH').is_valid)
 def test_width_positive(self):
  wide=LineString([(-1,0),(0,0)]).buffer(.30)
  narrow=LineString([(0,0),(1.5,0)]).buffer(.10)
  g=m.make_taper((0,0),(1.5,0),wide,.20,'width')
  self.assertGreater(g.difference(wide.union(narrow)).area,.001)
 def test_too_narrow(self):
  with self.assertRaises(ValueError):m.make_taper((0,0),(2,0),Point(0,0).buffer(.11),.20,'SMD')
 def test_short(self):
  with self.assertRaises(ValueError):m.make_taper((0,0),(.1,0),Point(0,0).buffer(.4),.2,'via')
 def test_bad_center(self):
  with self.assertRaises(ValueError):m.make_taper((1,1),(2,0),Point(0,0).buffer(.4),.2,'PTH')
 def test_bad_width(self):
  with self.assertRaises(ValueError):m.make_taper((0,0),(2,0),Point(0,0).buffer(.4),float('nan'),'width')
 def test_stale_capture(self):
  with patch.object(m,'inspect_project',return_value=('index',{'a':'abc'},'board',[])),patch.object(m,'sha',return_value='good'):
   with self.assertRaisesRegex(ValueError,'stale'):m.capture_binding('index','cam',{'design_files':{'a':'abc'},'pcb_sha256':'bad','gerber_sha256':'good'})
   self.assertEqual(m.capture_binding('index','cam',{'design_files':{'a':'abc'},'pcb_sha256':'good','gerber_sha256':'good'})[1],{'a':'abc'})
 def test_plating(self):
  pad=dict(ref='X1',pin='1',layer=12,x=1.,y=2.,plated=True,hole=dict(type='ROUND',width=10.,height=10.,dx=0.,dy=0.),instance=dict(x=10.,y=20.,angle=0.,layer=1))
  api=[dict(ref='X1',pads=[dict(pin='1',layer=12,x=11.,y=22.)])]
  def check():
   with patch('skill_release_stage.read',return_value={'parts':{}}),patch('skill_release_stage.collect_visual',return_value=({'pads':[pad],'omitted':[],'missing_footprints':[]},{})):
    return verified_pad_geometry('board',api)
  self.assertAlmostEqual(check()['X1','1']['hole_mm'],.254)
  pad['plated']=False
  with self.assertRaisesRegex(ValueError,'unplated'):check()
  pad['plated']=True;pad['hole']['dx']=1.
  with self.assertRaisesRegex(ValueError,'offset'):check()
  pad['hole']['dx']=0.;pad['hole']['type']='SLOT'
  with self.assertRaisesRegex(ValueError,'G85'):check()
  pad['hole']['type']='ROUND';api[0]['pads'][0]['x']=0.
  with self.assertRaisesRegex(ValueError,'centre'):check()

if __name__=='__main__':unittest.main()
