"""Synthetic fresh-output flash guards; real parser implementation separately replayed."""
import sys,unittest,tempfile,zipfile,warnings
from pathlib import Path as P
from unittest.mock import patch
from shapely.geometry import Point,box
import argparse
if __name__=='__main__':
    cli=argparse.ArgumentParser(add_help=False);cli.add_argument('--app')
    args,remaining=cli.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    if args.app:sys.path.insert(0,args.app)
if not any((P(str(x))/'via_neck_stage.py').is_file() for x in sys.path):sys.path.insert(0,str(P(__file__).resolve().parents[1]/'app'))
from via_neck_stage import exact_new_via_flashes
class NewFlash(unittest.TestCase):
 def raw(self,l,size=.6604):
  name='TopLayer' if l==1 else 'BottomLayer'
  return (f'G04 Layer: {name}*\nG04 Scale: 100 percent, Rotated: No, Reflected: No*\n%MOMM*%\n%FSLAX45Y45*%\n%ADD13C,{size}*%\nG04 Pad Start*\nG04 Pad End*\nG04 Via Start*\nG54D13*\nX100000Y100000D03*\nG04 Via End*\n').encode('ascii')
 def runone(self,*,g2=True,wrong_size=False,dup=False,parse_bad=False,duplicate_archive=False):
  geom=Point(1,1).buffer(.6604/2,quad_segs=48)
  target=dict(id='X',kind='via',center=(1,1),geometry=geom)
  g={1:box(0,0,2,2),2:box(0,0,2,2)if g2 else box(0,0,.9,2)}
  class Parser:
   def parse(self,blob):
    return [(True,Point(1,1).buffer(.6604/2,quad_segs=32))] * (2 if parse_bad else 1)
  with tempfile.TemporaryDirectory()as t:
   f=P(t)/'evidence.zip'
   with zipfile.ZipFile(f,'w')as z:
    z.writestr('test.gtl',self.raw(1))
    raw=self.raw(2,.6096 if wrong_size else .6604)
    if dup:raw=raw.replace(b'G04 Via End*',b'X100000Y100000D03*\nG04 Via End*')
    z.writestr('test.gbl',raw)
    if duplicate_archive:z.writestr('test.GBL',raw)
   with patch('skill_copper_stage.cam_parser',return_value=(Parser(),'unused')):
    return exact_new_via_flashes(f,[target],{'X':[24,26]},g)
 def test_positive(self):self.assertAlmostEqual(self.runone()['X']['2']['physical_diameter_mm'],.6604,places=6)
 def test_wrong_actual_od(self):self.assertRaises(ValueError,self.runone,wrong_size=True)
 def test_duplicate_flash(self):self.assertRaises(ValueError,self.runone,dup=True)
 def test_missing_net_root(self):self.assertRaises(ValueError,self.runone,g2=False)
 def test_ambiguous_parser_flash(self):self.assertRaises(ValueError,self.runone,parse_bad=True)
 def test_duplicate_member(self):self.assertRaises(ValueError,self.runone,duplicate_archive=True)
if __name__=='__main__':unittest.main()
