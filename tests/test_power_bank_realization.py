import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import unittest
from shapely.geometry import box,LineString
from power_bank_realization import promote_bank,foreign_route_guard

class Promote(unittest.TestCase):
 def inputs(self):
    rows=dict(bank_geometry_supported=True,strategy='rectangular_anchor_bank',
              anchors=[dict(ref='C1',pin='1',xy_mm=[1.,1.]),dict(ref='C2',pin='1',xy_mm=[3.,1.]),dict(ref='C3',pin='1',xy_mm=[3.,2.])],
              boundary_mm=[[.5,.5],[3.5,.5],[3.5,2.5],[.5,2.5],[.5,.5]])
    anchors=[dict(ref='C1',pin='1',xy=[1.,1.]),dict(ref='C2',pin='1',xy=[3.,1.]),dict(ref='C3',pin='1',xy=[3.,2.])]
    route=LineString([(1,1),(3,1),(3,2)])
    return rows,anchors,route,box(0,0,5,5),box(8,8,9,9),1.,.35
 def test_real_route_block_shape(self):
    g,r=promote_bank(*self.inputs());self.assertTrue(r['accepted']);self.assertAlmostEqual(g.area,6)
 def test_route_detour_outside_bank(self):
    args=list(self.inputs());args[2]=LineString([(1,1),(4,1),(4,2),(3,2)])
    g,r=promote_bank(*args);self.assertIsNone(g);self.assertFalse(r['accepted'])
 def test_foreign_clearance_conflict(self):
    args=list(self.inputs());args[4]=box(2,1,4,1.2)
    g,r=promote_bank(*args);self.assertIsNone(g)
 def test_stale_anchor(self):
    args=list(self.inputs());args[1][0]['xy']=[1.5,1.]
    g,r=promote_bank(*args);self.assertIsNone(g)
 def test_keepout(self):
    args=list(self.inputs());args[3]=box(0,0,5,1.5)
    g,r=promote_bank(*args);self.assertIsNone(g)
 def test_unknown_foreign_arc(self):
    with self.assertRaises(ValueError):foreign_route_guard([('ARC','x',{'layerId':1,'netName':'X'})],'V',1,.2)
if __name__=='__main__':unittest.main(verbosity=2)

