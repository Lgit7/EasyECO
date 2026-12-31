"""Synthetic native-grid GND generation, not actual CAM or manufacturing proof."""
import copy,sys,unittest
from fractions import Fraction
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from shapely.geometry import box,Polygon
from region_preview import path_commands
from skill_copper_stage import geom_commands
from copper_generation_margin import outer_generation_region
from ground_generation_grid import generate,verify_saved,native_bounds,GRID,MM
from test_copper_generation_margin import policy

def rectangle(x,y,w,h):
    return path_commands(["R",x,y,w,h,0,0])

class Grid(unittest.TestCase):
    def check(self,cmds,p=None):
        p=policy() if p is None else p
        outer=geom_commands(cmds)
        region=outer_generation_region(outer,p)
        path,proof=generate(cmds,outer,region,p)
        physical=geom_commands(path_commands(path))
        self.assertTrue(region.covers(physical))
        self.assertLess(region.area-physical.area,0.001)
        self.assertGreaterEqual(proof["minimum_exact_outer_edge_mm"],p.get("copper_generation_edge_mm",.51))
        self.assertFalse(proof["manufactured_clearance_verified"])
        coords=native_bounds(path_commands(path))
        self.assertTrue(all(x/GRID==int(x/GRID) for x in coords))
        self.assertEqual(coords,tuple(Fraction(str(v)) for v in proof["path_bounds_mil"]))
        # Exact saved definition at the original native four-place grid is
        # identical after the official serializer's coordinate rounding.
        saved=[v if isinstance(v,str) else round(v,4) for v in path]
        self.assertEqual(path,saved);verify_saved(path_commands(saved),proof)
        return path,proof
    def test_shifted_fractional_rect_and_native_negative_axes(self):
        for cmds in (rectangle(102.112345,27.345678,1234.56789,789.01234),
                     rectangle(-331.123456,-123.456789,888.123456,555.987654),
                     rectangle(0,0,1234.123456,999.654321)):
            with self.subTest(cmds=cmds):
                before=copy.deepcopy(cmds);self.check(cmds);self.assertEqual(cmds,before)
    def test_source_native_line_rect_supported(self):
        path=[-20.1234,200.1234,"L",500.1234,200.1234,500.1234,-300.1234,-20.1234,-300.1234,-20.1234,200.1234]
        self.check(path_commands(path))
    def test_exact_native_grid_edge_not_reduced(self):
        # .508mm=20mil; .508mm chosen by explicit .498 rule + .010 margin.
        p=policy(copper_generation_edge_mm=.508)
        p["copper_plan"]["edge_clearance_mm"]=.498
        path,proof=self.check(rectangle(0,0,400,300),p)
        self.assertEqual(native_bounds(path_commands(path)),(Fraction(20),Fraction(-280),Fraction(380),Fraction(-20)))
    def test_wrong_source_or_unsupported_contour_holds(self):
        p=policy();native=rectangle(0,0,300,250);outer=geom_commands(native)
        reg=outer_generation_region(outer,p)
        for wrong in (rectangle(0,0,299,250),path_commands(["CIRCLE",100,-100,50]),
                      path_commands([0,0,"L",300,0,299,-250,0,-250,0,0])):
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):generate(wrong,outer,reg,p)
        with self.assertRaises(ValueError):generate(native,outer,reg.difference(box(1,-3,2,-2)),p)
        with self.assertRaises(ValueError):generate(native,outer.difference(box(1,-3,2,-2)),reg,p)
    def test_saved_wrong_bound_grid_or_curve_not_accepted(self):
        path,proof=self.check(rectangle(0,0,400.123456,300.654321))
        for value in (0.0001,0.00001):
            wrong=list(path)
            # Shift all west vertices, preserving a rectangle; both a
            # different legal grid and an off-grid definition are blocked.
            xmin=proof["path_bounds_mil"][0]
            for i in range(len(wrong)):
                if i!=2 and i in (0,3,5,7,9) and wrong[i]==xmin:wrong[i]+=value
            assert wrong!=path
            with self.assertRaises(ValueError):verify_saved(path_commands(wrong),proof)
        with self.assertRaises(ValueError):verify_saved(path_commands(["CIRCLE",100,-100,50]),proof)
    def test_after_grid_collapse_holds(self):
        # A valid unquantized four-mm2 minimum can become too small on
        # the native inward grid; do not expand it to make it pass.
        p=policy();side=3.020000001/.0254
        tiny=rectangle(0,0,side,side);outer=geom_commands(tiny)
        reg=outer_generation_region(outer,p)
        self.assertGreater(reg.area,4)
        with self.assertRaises(ValueError):generate(tiny,outer,reg,p)
if __name__=="__main__":unittest.main(verbosity=2)
