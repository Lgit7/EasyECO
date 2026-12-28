"""Native local grid binary: layer mask negative regression."""
from pathlib import Path
import argparse,subprocess,unittest,sys
class Grid(unittest.TestCase):
    def run_grid(self,mask,obstacle=True,endpoint_mask=1):
        # 61x61 grid at .16mm; unbroken foreign net wall covers top side.
        rows=["61 61 0.15 0.3 5"]
        if obstacle:rows.append("0 2 4 0 5 9.6 1 0.02")
        rows.append(f"1 1 1.6 4.8 8.0 4.8 {endpoint_mask} {endpoint_mask} 0.125 {mask}")
        p=subprocess.run([str(EXE)],input="\n".join(rows)+"\n",encoding="ascii",stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)
        self.assertEqual(p.returncode,0,p.stderr)
        return p.stdout.strip()
    def test_obstacle_requires_bottom_and_top_only_fails(self):
        self.assertEqual(self.run_grid(1),"fail")
        result=self.run_grid(3)
        self.assertNotEqual(result,"fail")
        points=[int(x) for x in result.split()]
        n=61*61
        self.assertTrue(any(x>=n for x in points))
        self.assertLess(points[0],n);self.assertLess(points[-1],n)
    def test_unobstructed_strict_top_does_not_insert_via(self):
        result=self.run_grid(1,obstacle=False)
        self.assertNotEqual(result,"fail")
        self.assertTrue(all(int(x)<61*61 for x in result.split()))
    def test_layer_mask_mismatch_fails(self):
        self.assertEqual(self.run_grid(2,obstacle=False,endpoint_mask=1),"fail")
        r=self.run_grid(2,obstacle=False,endpoint_mask=2);self.assertNotEqual(r,"fail")
        self.assertTrue(all(int(x)>=61*61 for x in r.split()))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--app",type=Path,required=True);v=a.parse_args();EXE=v.app/"LocalGrid.exe"
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Grid)).wasSuccessful())
