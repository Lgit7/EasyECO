"""Synthetic planar corridor geometry, not physical return-current approval."""
import argparse,pathlib,sys
_cli=argparse.ArgumentParser(add_help=False);_cli.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parents[1]/'app'))
_args,_rest=_cli.parse_known_args();sys.argv=[sys.argv[0],*_rest];sys.path.insert(0,_args.app)
import sys,unittest
from pathlib import Path

from shapely.geometry import box,Point
from shapely.ops import unary_union
from ground_corridor import corridor

def pad(name,x,y,layers=(1,),kind='SMD'):
    shape=Point(x,y).buffer(.65,quad_segs=64)
    return dict(name=name,center=(x,y),kind=kind,layers=set(layers),net='GND',supported=True,target_geometry=shape)
class Corridor(unittest.TestCase):
    def test_actual_planar_connection(self):
        g={1:box(0,0,10,2),2:box(0,0,10,2)}
        p=[pad('a',1,1),pad('b',9,1)]
        q=corridor(g,p,[],[('a','b')],.30)
        self.assertEqual(q['pairs'][0]['status'],'planar_width_witness')
        self.assertEqual(q['pairs'][0]['plated_transitions'],[])
    def test_cross_layer_requires_actual_plated_barrel(self):
        g={1:box(0,0,6,2),2:box(4,0,10,2)}
        p=[pad('a',1,1),pad('b',9,1,(2,))]
        self.assertEqual(corridor(g,p,[],[('a','b')],.2)['pairs'][0]['status'],'no_planar_width_witness')
        p.append(pad('via',5,1,(1,2),'via'))
        q=corridor(g,p,[(5.,1.,.3)],[('a','b')],.2)['pairs'][0]
        self.assertEqual(q['status'],'planar_width_witness')
        self.assertEqual(q['plated_transitions'],['via'])
        with self.assertRaises(ValueError):corridor(g,p,[],[('a','b')],.2)
    def test_narrow_bottleneck_not_false_pass(self):
        neck=unary_union([box(0,0,4,2),box(4,.9,6,1.1),box(6,0,10,2)])
        g={1:neck,2:box(0,0,10,2)};p=[pad('a',1,1),pad('b',9,1)]
        self.assertEqual(corridor(g,p,[],[('a','b')],.30)['pairs'][0]['status'],'no_planar_width_witness')
        self.assertEqual(corridor(g,p,[],[('a','b')],.15)['pairs'][0]['status'],'planar_width_witness')
    def test_drill_void_not_planar_copper(self):
        g={1:box(0,.5,10,1.5),2:box(0,0,10,2)};p=[pad('a',1,1),pad('b',9,1)]
        self.assertEqual(corridor(g,p,[(5,1,1.2)],[('a','b')],.2)['pairs'][0]['status'],'no_planar_width_witness')
    def test_invalid_ground_targets(self):
        g={1:box(0,0,10,2),2:box(0,0,10,2)};a=pad('a',1,1);b=pad('b',9,1)
        for q in (dict(b,net='VCC'),dict(b,supported=False),dict(b,name='a')):
            with self.assertRaises(ValueError):corridor(g,[a,q],[],[('a','b')],.2)
        with self.assertRaises(ValueError):corridor(g,[a,b],[],[('a','unknown')],.2)
if __name__=='__main__':unittest.main(verbosity=2)
