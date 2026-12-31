"""Physical terminal vs. bare bend: synthetic source geometries, not CAM evidence."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from shapely.geometry import Point, box
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from trace_finish import bind_pth_corner, chamfer, corners
from skill_route_stage import collapse_micro_stubs

LAYERS = ("TopLayer", "BottomLayer")


def track(a, b, *, layer=LAYERS[0], net="P", w=.20):
    return dict(net=net, layer=layer, w=w, x1=a[0], y1=a[1], x2=b[0], y2=b[1])


def fixture(*, net="P", num="1", xy=(0., 0.), modify=None):
    shape = Point(xy).buffer(1.)
    p = dict(net=net, des="H", num=num, center=xy, layers=LAYERS,
             pad_shape=shape, poly=list(shape.exterior.coords))
    native = dict(layerId=12, num=num, plated=True, padType="NORMAL",
                  defaultPad=dict(padType="ELLIPSE",width=2/.0254,height=2/.0254),
                  hole=dict(holeType="ROUND",width=.8/.0254,height=.8/.0254),
                  padOffsetX=0, padOffsetY=0, specialPad=[])
    if modify:
        native.update(modify)
    key = bind_pth_corner(p,"footprint", "land"+num, native)
    if key is not None:p["pth_corner"]=key
    return p


def turn(center=(0.,0.), x=2., y=2., **kw):
    a,b=center
    return [track(center, (a+x,b), **kw), track(center,(a,b+y), **kw)]


def angles(ts, pads):
    return list(corners(ts, [], pads))


class TerminalCorners(unittest.TestCase):
    def test_round_plated_stop_both_sides_order_independent(self):
        for layer in LAYERS:
            for a,b in [(0,1),(1,0)]:
                tt=turn(layer=layer)
                tt=[tt[a],tt[b]]
                self.assertFalse(angles(tt,[fixture()]))
                self.assertEqual(len(angles(tt,[])),1)

    def test_evidence_binds_to_both_annular_contacts(self):
        tt=turn(y=.25);tt.append(track((0,.25),(.9,1.15)))
        hits=[]
        self.assertFalse(list(corners(tt,[],[fixture()],hits)))
        self.assertEqual(len(hits),1)
        self.assertEqual(hits[0]["track_indices"],[[0],[1,2]])
        self.assertGreater(hits[0]["annulus_witness_radius_mm"],.4)
        self.assertLess(hits[0]["annulus_witness_radius_mm"],1)

    def test_angle_outside_pad_and_offcenter_are_not_excused(self):
        for xy in [(1.2,0.),(.2,0.),(.0001,0.),(.000002,0.)]:
            self.assertEqual(len(angles(turn(xy),[fixture()])),1)

    def test_wrong_net_layer_or_ambiguous_lands(self):
        p=fixture()
        stack=[p, fixture(num="2")]
        extra=fixture(num="2",net="X",xy=(.75,0.))
        for pads in [[fixture(net="X")], stack, [p,extra], [dict(p,layers=(LAYERS[1],))]]:
            self.assertEqual(len(angles(turn(),pads)),1)
        self.assertEqual(len(angles(turn(layer="InnerLayer1"),[p])),1)

    def test_outer_bbox_is_not_a_physical_witness(self):
        p=fixture()
        for key in ("pth_corner","pad_shape"):
            q=dict(p);q.pop(key)
            self.assertEqual(len(angles(turn(),[q])),1)
        q=dict(p,pad_shape=box(.5,.5,1.2,1.2))
        self.assertEqual(len(angles(turn(),[q])),1)

    def test_bad_native_drill_or_plating(self):
        for mod in [dict(plated=False),dict(plated=1),dict(layerId=1),
                    dict(padOffsetX=.01),dict(padOffsetY=False),dict(specialPad=[{}]),
                    dict(hole=dict(holeType="SLOT",width=3,height=2)),
                    dict(hole=dict(holeType="ROUND",width=4,height=5)),
                    dict(hole=dict(holeType="ROUND",width=90,height=90)),
                    dict(defaultPad=dict(padType="OVAL",width=84,height=84)),
                    dict(defaultPad=dict(padType="RECT",width=84,height=84,radius=10))]:
            with self.subTest(mod=mod):
                pad=fixture(modify=mod)
                self.assertNotIn("pth_corner",pad)
                self.assertEqual(len(angles(turn(),[pad])),1)

    def test_binds_to_original_net_pin_and_center(self):
        p=fixture()
        for patch in [dict(net="X"),dict(des="Other"),dict(num="9"),dict(center=(.2,.2))]:
            q=dict(p,**patch)
            self.assertEqual(len(angles(turn(q["center"],net=q["net"]),[q])),1)

    def test_hole_stub_requires_single_true_same_width_exit(self):
        for ext in [[], [track((0,.25),(.03,.28))], [track((0,.25),(1,1.25),net="X")],
                    [track((0,.25),(1,1.25),layer=LAYERS[1])],
                    [track((0,.25),(1,1.25),w=.21)], [track((0,.25),(1,-.75))],
                    [track((0,.25),(1,1.25)),track((0,.25),(-1,1.25))],
                    [track((0,.25),(1,1.25)),track((-.5,.25),(.5,.25))]]:
            tt=turn(y=.25)+ext
            self.assertTrue(any(site[:2]==("P",LAYERS[0]) and site[2:]==(0,0)
                                for site,*_ in angles(tt,[fixture()])),ext)

    def test_bare_bend_chamfer_remains_and_supported_terminal_stays_intact(self):
        tt=turn();before=deepcopy(tt)
        self.assertEqual(chamfer(tt,[],[fixture()],.2),0)
        self.assertEqual(tt,before)
        self.assertEqual(chamfer(tt,[],[],.2),1)
        self.assertFalse(angles(tt,[]))

    def test_micro_stub_with_terminal_at_other_end_not_collapsed(self):
        tt=[track((.0005,0),(0,0)),track((.0005,0),(.0005,2))]
        old=deepcopy(tt)
        self.assertFalse(collapse_micro_stubs(tt,[],pads=[fixture()]))
        self.assertEqual(tt,old)
        self.assertTrue(collapse_micro_stubs(tt,[]))

    def test_via_and_tee_old_behaviour_unchanged(self):
        t=turn()
        self.assertFalse(list(corners(t,[dict(net="P",x=0,y=0)])))
        self.assertFalse(angles(t+[track((0,0),(-1,0))],[]))


if __name__ == "__main__":
    unittest.main()
