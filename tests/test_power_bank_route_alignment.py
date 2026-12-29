import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import unittest
from power_bank_route_alignment import route_bank_alignment
bank={'rails':[dict(net='VIN',layer=1,bank_geometry_supported=True,boundary_mm=[[0,0],[4,0],[4,3],[0,3],[0,0]])]}
def tr(a,b,net='VIN',layer='TopLayer',w=.3):
 return dict(net=net,layer=layer,w=w,x1=a[0],y1=a[1],x2=b[0],y2=b[1])
class T(unittest.TestCase):
 def test_aligned(self):
  r=route_bank_alignment(bank,[tr((1,1),(3,1))]);self.assertEqual(r['cost_mm'],0);self.assertFalse(r['cam_verified'])
 def test_detour(self):
  r=route_bank_alignment(bank,[tr((1,1),(6,1))]);self.assertGreater(r['outside_route_mm'],1)
 def test_wrong_layer_and_foreign(self):
  r=route_bank_alignment(bank,[tr((1,1),(3,1),layer='BottomLayer'),tr((1,2),(3,2),net='OUT')]);self.assertEqual(r['outside_route_mm'],2);self.assertGreater(r['foreign_clearance_overlap_mm2'],0)
 def test_no_route(self):self.assertEqual(route_bank_alignment(bank,[])['missing_route_count'],1)
if __name__=='__main__':unittest.main(verbosity=2)

