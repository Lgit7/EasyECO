"""Independent geometry tests, no native operation or manufacturing signoff."""
from pathlib import Path
import argparse,copy,json,sys,unittest
class Power(unittest.TestCase):
    def test_neck_and_gain_must_both_be_present(self):
        from power_copper import assess_power
        from shapely.geometry import box
        from shapely.ops import unary_union
        proof=[{"net":"V","layer":1,"min_neck_mm":.35,"anchors":[{"xy":[.5,.5]},{"xy":[3.5,.5]}]}]
        base={("V",1):box(.3,.4,3.7,.6)}
        robust={("V",1):box(0,0,4,1)}
        good=assess_power(proof,base,robust)[0]
        self.assertEqual(good["status"],"geometry_supported");self.assertTrue(good["neck_supported"]);self.assertTrue(good["added_supported"])
        neck=unary_union([box(0,0,1,1),box(1,.42,3,.58),box(3,0,4,1)])
        bad=assess_power(proof,base,{("V",1):neck})[0]
        self.assertEqual(bad["status"],"retryable_geometry");self.assertFalse(bad["neck_supported"])
        no_gain=assess_power(proof,robust,robust)[0]
        self.assertFalse(no_gain["added_supported"]);self.assertEqual(no_gain["status"],"retryable_geometry")
        wrong_layer=assess_power(proof,base,{("V",2):box(0,0,4,1)})[0]
        self.assertFalse(wrong_layer["neck_supported"])
class Finish(unittest.TestCase):
    def test_primitive_taper_conservative(self):
        from skill_finish_exec import make_taper
        from shapely.geometry import Point
        target=Point(0,0).buffer(.55)
        value=make_taper((0,0),(3,0),target,.25,"SMD")
        self.assertIsNotNone(value)
        # Noncontact must not produce an accepted taper.
        try:
            bad=make_taper((3,3),(6,3),target,.25,"SMD")
        except (ValueError,RuntimeError):
            bad=None
        self.assertIsNone(bad)
def main():
    p=argparse.ArgumentParser();p.add_argument("--app",type=Path,required=True);p.add_argument("--overlay",type=Path);p.add_argument("--scope",choices=["power","finish","all"],default="all");args=p.parse_args()
    sys.path.insert(0,str(args.app.resolve()))
    if args.overlay:sys.path.insert(0,str(args.overlay.resolve()))
    suite=unittest.TestSuite()
    for cls in [Power,Finish]:
        if args.scope in ("all",cls.__name__.lower()):suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(cls))
    return not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
if __name__=="__main__":raise SystemExit(main())
