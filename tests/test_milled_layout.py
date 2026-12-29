"""Synthetic strict fixed native circular milling layout/route preservation."""
import sys,copy,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from milled_layout import *
from shapely.geometry import box

def fixture():
    p=dict(layerId=12,locked=True,netName='',fillStyle='SOLID',isBridgingCopper=False,networkList=[],refs=[],width=.1,path=[['CIRCLE',10/MM,10/MM,3/MM]])
    f=(0.,0.,20/MM,20/MM)
    rows=[('FILL','circle',p),('POLY','outline',dict(polyType='BOARD_OUTLINE',path=['R',0.,20/MM,20/MM,20/MM,0,0]))]
    declared=[dict(rect_mm=[6.5,6.5,13.5,13.5],layers=[1,2],kind='keepout',label='synthetic exact cavity plus clearance')]
    return rows,f,declared
class MilledLayout(unittest.TestCase):
    def setUp(self):
        self.rows,self.frame,self.declared=fixture()
        self.kept,self.cuts=locked_cutouts(self.rows,self.frame)
    def test_exact_locked_and_policy_enclosure(self):
        self.assertEqual(set(self.kept),{('FILL','circle')})
        r=protected_boxes(self.cuts,self.frame,self.declared,.5)
        self.assertEqual(len(r),1);self.assertEqual(r[0]['kind'],'milled_cutout')
        self.assertEqual(r[0]['box'],[v/MM for v in self.declared[0]['rect_mm']])
    def test_missing_wrong_layer_or_margin_rejected(self):
        for p in ([],[dict(self.declared[0],layers=[1])],[dict(self.declared[0],rect_mm=[7,7,13,13])],
                  [dict(self.declared[0],kind='allowed_zone')],[dict(self.declared[0],label='')],
                  [dict(self.declared[0],nets=['GND'])],[*self.declared,*self.declared]):
            with self.assertRaises(ValueError):protected_boxes(self.cuts,self.frame,p,.5)
    def test_missing_outer_frame_or_outside_rejected(self):
        with self.assertRaises(ValueError):locked_cutouts(self.rows,None)
        with self.assertRaises(ValueError):locked_cutouts(self.rows,(0,0,12/MM,12/MM))
        with self.assertRaises(ValueError):protected_boxes(self.cuts,self.frame,[dict(self.declared[0],rect_mm=[-1,6,14,14])],.5)
    def test_fixed_native_and_outline_exact_preserved(self):
        assert_preserved(self.rows,copy.deepcopy(self.rows))
        for action in ('move','unlock','delete','name','resize'):
            r=copy.deepcopy(self.rows)
            if action=='move':r[0][2]['path'][0][1]+=1
            elif action=='unlock':r[0][2]['locked']=False
            elif action=='delete':r.pop(0)
            elif action=='name':r[0]=('FILL','other',r[0][2])
            else:r[1][2]['path'][3]+=1
            with self.assertRaises(ValueError):assert_preserved(self.rows,r)
        with self.assertRaises(ValueError):assert_preserved(self.rows[1:],self.rows)
    def test_pad_actual_geometry_keepout(self):
        boxes=protected_boxes(self.cuts,self.frame,self.declared,.5)
        validate_route_pads([dict(des='R1',num='1',pad_shape=box(1,1,3,3))],boxes)
        for q in (box(6.4,6.5,6.6,7.),box(10,10,10.2,10.2),box(13.4,13.4,14,14),None):
            with self.assertRaises(ValueError):validate_route_pads([dict(des='R1',num='1',pad_shape=q)],boxes)
    def test_no_cutout_no_inferred_policy(self):
        self.assertEqual(locked_cutouts([],None),({},[]))
        self.assertEqual(protected_boxes([],None,None,None),[])
        assert_preserved([],[])
if __name__=='__main__':unittest.main(verbosity=2)
