"""Fail-closed control contours and exact equality at the declared board edge."""
import unittest
from shapely.geometry import box
from finish_gerber_bounds import shape,linear_contour
from finish_repour_proof import exact_edge_lower
from decimal import Decimal
def region(seq):return ('region',(tuple(seq),))
class C(unittest.TestCase):
 def test_nonempty_union(self):
    p=shape(('region',(tuple(box(0,0,2,2).exterior.coords),tuple(box(1,1,3,3).exterior.coords))))[0]
    self.assertGreater(p.area,6.9999)
 def test_bow_tie(self):
    with self.assertRaises(ValueError):shape(region([(0,0),(1,1),(1,0),(0,1),(0,0)]))
 def test_zero_segment(self):
    with self.assertRaises(ValueError):shape(region([(0,0),(1,0),(1,0),(1,1),(0,0)]))
 def test_cut(self):
    a=[(0,0),(4,0),(4,4),(0,4),(0,2),(1,2),(1,3),(3,3),(3,1),(1,1),(1,2),(0,2),(0,0)]
    self.assertAlmostEqual(linear_contour(a).area,12)
    a[5]=a[10]=(1,2.1)
    with self.assertRaises(ValueError):shape(region(a))
 def test_edge_equality(self):
    coords=[(0,0),(2,0),(2,2),(0,2),(0,0)];fr=[('L',a,b,.254) for a,b in zip(coords,coords[1:])]
    a=[('Track',('L',(.6,.6),(1,.6),.2))];self.assertEqual(exact_edge_lower(a,fr,box(0,0,2,2)),Decimal('.5'))
    a=[('Track',('L',(.59999,.6),(1,.6),.2))];self.assertLess(exact_edge_lower(a,fr,box(0,0,2,2)),Decimal('.5'))
 def test_half_lsb_width(self):
    coords=[(0,0),(2,0),(2,2),(0,2),(0,0)];fr=[('L',a,b,.254) for a,b in zip(coords,coords[1:])]
    a=[('Pad',('C',(.6,.6),.20001))];self.assertEqual(exact_edge_lower(a,fr,box(0,0,2,2)),Decimal('.499995'))
if __name__=='__main__':unittest.main()
