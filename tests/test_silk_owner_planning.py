"""Public synthetic ownership-risk placement: geometry only, never glyph approval."""
import sys,unittest,copy
from pathlib import Path
from shapely.geometry import box
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from silk_owner_planning import choose_owner_moves, transform_ink, ownership_metrics, stroke_windows, verify_stroke_motion

MIL=.0254
def label(ref, x, y, *, locked=False, angle=0):
    return dict(id='attr-'+ref,ref=ref,text=ref,x=x/MIL,y=y/MIL,angle=angle,origin='LEFT_BOTTOM',
                size=40,stroke_width=6,font_family='default',locked=locked)
class OwnerPlacementTests(unittest.TestCase):
    def setUp(self):
        self.labels={'J1':label('J1',4.6,7.18),'J2':label('J2',4.6,10.2)}
        self.bodies={'J1':box(1,3,9,5), 'J2':box(1,7.4,9,9.4)}
        # Local complete observed ink, represented in world/native coordinates.
        self.ink={'J1':box(4.6,7.18,5.4,7.88),'J2':box(4.6,10.2,5.4,10.9)}
        # Legacy planner places J1 between two sockets, slightly nearer J2.
        self.proposed={'attr-J1':(4.6/MIL,6.0/MIL,0),'attr-J2':(4.6/MIL,10.2/MIL,0)}
        self.blank=box(25,25,26,26);self.outline=box(0,0,12,13)
    def plan(self,**kw):
        return choose_owner_moves(self.labels,self.bodies,self.ink,self.proposed,
            kw.get('mask',self.blank),kw.get('fixed',self.blank),self.outline)
    def test_actual_nearer_neighbor_is_repositioned_only_target(self):
        p,r=self.plan()
        self.assertEqual(p['attr-J2'],self.proposed['attr-J2'])
        self.assertNotEqual(p['attr-J1'],self.proposed['attr-J1'])
        g=transform_ink(self.ink['J1'],self.labels['J1'],p['attr-J1'])
        self.assertGreater(ownership_metrics(g,'J1',self.bodies)['owner_advantage_mm'],.25)
        self.assertEqual(r['targets_adjusted'],['J1'])
        self.assertFalse(r['ownership_verified']);self.assertFalse(r['release_authorized'])
    def test_fixed_and_mask_and_board_obstacles_never_ignored(self):
        p,r=self.plan(mask=box(0,0,12,3),fixed=box(0,0,12,3))
        g=transform_ink(self.ink['J1'],self.labels['J1'],p['attr-J1'])
        self.assertGreaterEqual(g.distance(box(0,0,12,3)),.15)
        self.assertTrue(self.outline.buffer(-.15).covers(g))
    def test_missing_real_strokes_hold(self):
        self.ink.pop('J1')
        with self.assertRaises(ValueError):self.plan()
    def test_locked_not_moved(self):
        self.labels['J1']['locked']=True
        p,r=self.plan()
        self.assertEqual(p.get('attr-J1'),None)
        self.assertNotIn('J1',r['targets_adjusted'])
    def test_stroke_windows_reject_unknown_or_alias(self):
        labs={'J1':label('J1',1,1),'J2':label('J2',6,6)}
        good=(((100500,100500),(110500,130500)),((600500,600500),(610500,630500)))
        self.assertEqual(set(stroke_windows(labs,good,.1524)),set(labs))
        for bad in (good+(((1110000,1110000),(1120000,1120000)),),good[:1]):
            with self.assertRaises(ValueError):stroke_windows(labs,bad,.1524)
        labs['J2']=label('J2',1.1,1.1)
        with self.assertRaises(ValueError):stroke_windows(labs,good,.1524)
    def test_complete_ordered_motion_never_ignores_an_interior_stroke(self):
        a=(((100000,100000),(100000,110000),(110000,110000)),((120000,100000),(120000,110000)))
        lab=label('J1',1,1);pose=(2/MIL,3/MIL,90)
        b=tuple(tuple((200000-(y-100000),300000+(x-100000)) for x,y in line) for line in a)
        self.assertTrue(verify_stroke_motion(a,b,lab,pose))
        for invalid in (b[:1],(b[0][:-1],b[1]),(((200000,300000),(190000,300002),(190000,310000)),b[1]),b[::-1]):
            with self.assertRaises(ValueError):verify_stroke_motion(a,invalid,lab,pose)
    def test_no_false_ownership_from_same_location(self):
        g=box(4,6,6,7)
        x=ownership_metrics(g,'J1',self.bodies)
        self.assertFalse(x['clear_owner_separation'])
if __name__=='__main__': unittest.main(verbosity=2)
