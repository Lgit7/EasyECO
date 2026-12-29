import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from shapely.geometry import box
from pour_return_diagnostic import diagnose_pair

class CorridorTest(unittest.TestCase):
    def test_supported_geometry_not_electric_return(self):
        r=diagnose_pair((1,1),(4,1),box(0,0,5,2),box(0,0,5,2),.5)
        self.assertTrue(r['best']['same_net_width_supported'])
        self.assertTrue(r['best']['opposite_ground_area_supported'])
        self.assertFalse(r['electrical_return_verified'])
    def test_centerline_only_narrow_copper_refused(self):
        r=diagnose_pair((1,1),(4,1),box(0,.95,5,1.05),box(0,0,5,2),.5)
        self.assertGreater(r['best']['same_net_copper_gap_mm2'],0)
        self.assertFalse(r['best']['same_net_width_supported'])
    def test_centerline_ground_masks_edge_void(self):
        r=diagnose_pair((1,1),(4,1),box(0,0,5,2),box(0,.95,5,1.05),.5)
        self.assertTrue(r['best']['same_net_width_supported'])
        self.assertGreater(r['best']['opposite_ground_gap_mm2'],0)
        self.assertFalse(r['best']['opposite_ground_area_supported'])
    def test_connected_large_copper_not_actual_chosen_corridor(self):
        sig=box(0,0,2,4).union(box(1,3,5,4)).union(box(4,0,5,4))
        r=diagnose_pair((1,1),(4.5,1),sig,box(-1,-1,6,5),.5)
        self.assertFalse(r['best']['same_net_width_supported'])
        self.assertFalse(r['electrical_return_verified'])
    def test_invalid_width_and_coincidence(self):
        for a,b,w in [((0,0),(1,1),0),((0,0),(1,1),float('nan')),((0,0),(0,0),.5)]:
            with self.assertRaises(ValueError):
                diagnose_pair(a,b,box(-2,-2,2,2),box(-2,-2,2,2),w)
if __name__=='__main__':unittest.main(verbosity=2)

