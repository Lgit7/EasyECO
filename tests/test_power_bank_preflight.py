import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import unittest
from power_bank_preflight import evaluate_bank_geometry
MM=.0254

def mm(x):return x/MM
def pad(ref,net,x,y,layer=(1,),pin='1',half=.25):
    return dict(ref=ref,pin=pin,net=net,xy=(mm(x),mm(y)),box=tuple(mm(v) for v in (x-half,y-half,x+half,y+half)),layers=layer)
def rail(net='V',anchors=('A','B','C'),layer=1):
    return dict(net=net,anchors=[[k,'1'] for k in anchors],layer=layer,width_mm=1.2,min_neck_mm=.35,rationale='test geometry only')
FRAME=tuple(mm(v) for v in (0,0,20,20))
def call(pads,plan=None,**k):return evaluate_bank_geometry(pads,FRAME,[rail()] if plan is None else plan,8,**k)
class BankQuality(unittest.TestCase):
 def test_compact_bank_beats_far_placement(self):
    near=[pad('A','V',3,5),pad('B','V',5,5),pad('C','V',4,6)]
    far=[pad('A','V',3,5),pad('B','V',15,5),pad('C','V',4,16)]
    a,b=call(near),call(far);self.assertTrue(a['rails'][0]['bank_geometry_supported']);self.assertLess(a['cost_mm'],b['cost_mm'])
    self.assertFalse(a['release_authorized']);self.assertFalse(a['cam_verified'])
 def test_obstacle_blocks_single_bank(self):
    pads=[pad('A','V',5,4),pad('B','V',8,4),pad('C','V',11,4),pad('OTHER','X',8,4,half=1.)]
    r=call(pads);self.assertGreater(r['unresolved_count'],0)
 def test_layer_and_net_identity(self):
    r=call([pad('A','V',3,5),pad('B','X',5,5),pad('C','V',4,6,layer=(2,))]);self.assertEqual(r['unresolved_count'],1)
 def test_keepout_matters_both_layer_and_flag(self):
    pads=[pad('A','V',3,5),pad('B','V',5,5),pad('C','V',7,5)]
    region={'layer':1,'flags':['POUR'],'bounds_mm':[4.8,3,5.2,7]}
    self.assertGreater(call(pads,keepouts=[region])['unresolved_count'],0)
    region2={**region,'layer':2}
    self.assertEqual(call(pads,keepouts=[region2])['unresolved_count'],0)
 def test_same_geometry_net_protection(self):
    pads=[pad('A','$1N10',3,5),pad('B','$1N10',5,5),pad('C','$1N10',4,6)]
    r=call(pads,plan=[rail('$1N10')],topology={'stages':[{'switch_net':'$1N10'}]})
    self.assertEqual(r['unresolved_count'],1);self.assertEqual(r['rails'][0]['boundary_mm'],[])
 def test_prospective_ground_area_not_acceptance(self):
    pads=[pad('A','V',3,5),pad('B','V',5,5),pad('C','V',7,5),pad('X','X',4,5,layer=(2,),half=.5)]
    r=call(pads,critical_pairs=[{'net':'V','from':['A','1'],'to':['C','1']}])
    self.assertGreater(r['return_windows'][0]['prospective_return_void_mm2'],0)
    self.assertFalse(r['return_windows'][0]['actual_return_verified'])
 def test_quick_mode_is_not_bank_proof(self):
    r=call([pad('A','V',3,5),pad('B','V',5,5),pad('C','V',4,6)],quick=True)
    self.assertFalse(r['rails'][0]['bank_geometry_supported']);self.assertEqual(r['rails'][0]['status'],'span_only_not_bank_evaluated')
if __name__=='__main__':unittest.main(verbosity=2)

