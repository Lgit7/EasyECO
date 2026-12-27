import unittest
from importlib.util import find_spec
from grid_route import search, simplify
from local_design import paths


class GridRouting(unittest.TestCase):
    def test_simplifies_only_collinear_runs(self):
        self.assertEqual(simplify([(0,0),(1,1),(2,2),(4,2)]),[(0,0),(2,2),(4,2)])
        self.assertIsNone(simplify([(0,0),(1,1),(0,2)]))
        self.assertIsNone(simplify([(0,0),(1,0),(0,0)]))


@unittest.skipUnless(find_spec("shapely"), "optional geometry dependency")
class Detours(unittest.TestCase):
    def candidates(self, obstacles=(), tracks=(), limit=45000):
        from shapely.geometry import box
        return search((0,0),(180,0),6,box(-60,-90,240,90),obstacles,tracks,4,8,paths,limit)

    def test_around_rectangle(self):
        from shapely.geometry import box, LineString
        obstacle=box(60,-25,120,25)
        path=next(self.candidates([obstacle]))
        self.assertEqual((path[0],path[-1]),((0,0),(180,0)))
        self.assertGreater(LineString(path).distance(obstacle),4)
        self.assertEqual(path,next(self.candidates([obstacle])))

    def test_prior_track_cannot_be_crossed(self):
        from shapely.geometry import LineString
        wall=LineString([(90,-100),(90,100)])
        self.assertIsNone(next(self.candidates(tracks=[wall]),None))

    def test_budget_exhaustion(self):
        self.assertIsNone(next(self.candidates(limit=1),None))

    def test_no_escape_from_blocked_pad(self):
        from shapely.geometry import box
        self.assertIsNone(next(self.candidates([box(-1,-1,1,1)]),None))
