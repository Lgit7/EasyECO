"""Independent (no actual-native editing) synthetic conformance and refusal tests."""
import unittest,math,itertools,pathlib
from shapely.geometry import Polygon,Point,box,LineString
from finish_gerber_bounds import read_ops,compare,shape,sector
from finish_repour_proof import hard_graph,rootmap,stable_holes,check_tear_ops
def blob(lines,ap='C,0.2',sec='Track'):
    return ('%FSLAX45Y45*%\n%MOMM*%\n%ADD10'+ap+'*%\nG75*\nG04 '+sec+' Start*\nG54D10*\n'+'\n'.join(lines)+'\nG04 '+sec+' End*\nM02*\n').encode()
def path(xy):
    return ['G36*']+['G01X%dY%dD0%d*'%(x,y,1 if i else 2) for i,(x,y) in enumerate(xy+[xy[0]])]+['G37*']
class T(unittest.TestCase):
 def test_circle(self):
    l,h=shape(('C',(1.,2.),.8))
    for n in range(23):
        t=(n+.31)*math.pi/12;q=Point(1+.4*math.cos(t),2+.4*math.sin(t))
        self.assertTrue(h.covers(q));self.assertFalse(l.contains(q))
 def test_rect(self):
    l,h=shape(('R',(.2,.3),.4,.6));self.assertTrue(h.covers(box(0,0,.4,.6)));self.assertTrue(box(0,0,.4,.6).covers(l))
 def test_arcs(self):
    for label,sign in [('CW',-1),('CCW',1)]:
        a=0.23;b=a+sign*1.2;r1=.5;r2=.500007
        xy=lambda ang,r:(math.cos(ang)*r,math.sin(ang)*r)
        lo,hi=shape((label,xy(a,r1),xy(b,r2),(0.,0.),.2))
        for u in (0,.2,.43,.8,1):
            for R in (r1,r2):
                t=a+u*(b-a)
                for sign2 in (-1,1):
                    self.assertTrue(hi.covers(Point(*xy(t,R+sign2*.1))))
                self.assertTrue(lo.covers(Point(*xy(t,R))))
        self.assertLess(lo.area,hi.area)
 def test_sweep_center_cross(self):
    lo,hi=shape(('CCW',(.025,0.),(0.,.025),(0.,0.),.2));self.assertTrue(lo.covers(Point(0,0)));self.assertTrue(hi.covers(lo))
 def test_read_strict(self):
    raw=blob(['G01X0Y0D02*','G01X50000Y0D01*'])
    for bad in [raw.replace(b'G75*',b''),raw.replace(b'G75*',b'G75*\n%LPC*%'),raw[:-6],raw.replace(b'G01X50000Y0D01*',b'G01X50000D01*'),raw.replace(b'%MOMM*%',b'%MOIN*%'),raw.replace(b'Track Start',b'Other Start')]:
        with self.assertRaises(ValueError):read_ops(bad)
 def test_remote_area(self):
    a=blob(path([(0,0),(100000,0),(100000,100000),(0,100000)]),sec='Copper');b=a.replace(b'100000Y',b'100100Y')
    d,_=compare(a,b,box(10,10,11,11));self.assertGreater(d['uncoupled_gain_upper'],.0005)
 def test_polar_reverse(self):
    a=blob(['G01X100000Y0D02*','G03X0Y100000I-100000J0D01*']);b=a.replace(b'G03X',b'G02X');d,_=compare(a,b,box(10,10,11,11));self.assertGreater(d['uncoupled_gain_upper'],.0005)
 def test_new_short(self):
    a=[('P1','A',Point(0,0)),('P2','B',Point(1,0))]
    with self.assertRaises(ValueError):rootmap(box(-1,-1,2,1),a)
 def test_split(self):
    anchors=[('P1','A',Point(0,0)),('P2','A',Point(1,0))]
    common=box(-.1,-.1,1.1,.1);split=common.difference(box(.499999,-.2,.500001,.2))
    with self.assertRaises(ValueError):hard_graph((common,common,split,split),anchors,.2,.1,box(-4,-4,4,4))
 def test_hole(self):
    g=box(0,0,1,1);hole=g.difference(box(.49,.49,.49001,.49001))
    with self.assertRaises(ValueError):stable_holes(g,hole)
 def test_missing_terminal(self):
    g=box(0,0,1,1)
    with self.assertRaises(ValueError):rootmap(g,[('J1','A',Point(.5,.5)),('J2','A',Point(1.1,.5))])
 def test_real_clearance(self):
    for delta,ok in [(-.0000001,False),(.00001,True)]:
        a=box(0,0,1,1);b=box(1+.254+delta,0,2,1);g=a.union(b);anchors=[('J1','A',Point(.5,.5)),('J2','B',Point(1.7,.5))]
        if ok:self.assertTrue(hard_graph((g,)*4,anchors,.254,.3,box(-1,-1,3,2)))
        else:
            with self.assertRaises(ValueError):hard_graph((g,)*4,anchors,.254,.3,box(-1,-1,3,2))
 def test_edge(self):
    g=box(0,0,1,1)
    with self.assertRaises(ValueError):hard_graph((g,)*4,[('P','A',Point(.5,.5))],.2,.3,box(-.1,-.1,1.1,1.1))
 def test_tear_match(self):
    q=box(0,0,.1,.15);k=('region',(tuple(q.exterior.coords),));check_tear_ops([k],[dict(id='a',geometry=q)])
    with self.assertRaises(ValueError):check_tear_ops([k],[dict(id='a',geometry=box(0,0,.10003,.15))])
    with self.assertRaises(ValueError):check_tear_ops([k,k],[dict(id='a',geometry=q),dict(id='b',geometry=q)])
 def test_invalid_arc(self):
    with self.assertRaises(ValueError):shape(('CCW',(1,0),(0,1.001),(0,0),.2))
if __name__=='__main__':unittest.main()
