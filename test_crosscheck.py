import shutil
import tempfile
import unittest
from pathlib import Path

from crosscheck import audit, impact, endpoint


class Crosscheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "pair"
        shutil.copytree(Path(__file__).parent / "examples/pair", root)
        self.project = root / "pair.eprj3"
        self.page = root / "sch/main/J1.esch2"

    def change(self, old, new):
        data = self.page.read_text()
        self.assertIn(old, data)
        self.page.write_text(data.replace(old, new))

    def test_two_sheets(self):
        result = impact(self.project, "J1")
        self.assertTrue(result["passed"])
        self.assertEqual(result["summary"]["matched_pins"], 4)
        self.assertEqual(result["pins"]["2"]["peers"],
                         [dict(ref="U1", pin="2", sheet="U1.esch2")])

    def test_wrong_label(self):
        self.change('"TX"', '"RX"')
        self.assertEqual(audit(self.project)["issues"], [
            dict(ref="J1", pin="2", issue="net mismatch", schematic="RX", pcb="TX")])

    def test_gap(self):
        self.change('"startX": 110', '"startX": 111')
        self.assertEqual(audit(self.project)["issues"][0]["issue"], "unresolved")

    def test_missing_label(self):
        self.change('"TX"', 'null')
        self.assertFalse(impact(self.project, "U1")["passed"])

    def test_package(self):
        self.change("pkg-J1", "other")
        self.assertEqual(audit(self.project)["issues"][0]["issue"], "footprint")

    def test_duplicate(self):
        self.change('"J1"', '"U1"')
        with self.assertRaises(ValueError):
            audit(self.project)

    def test_missing_page(self):
        self.page.unlink()
        self.assertEqual(audit(self.project)["issues"][0]["issue"], "missing schematic")

    def test_single_part(self):
        self.change('"partId": "A", "x": 100', '"partId": "B", "x": 100')
        self.assertEqual(audit(self.project)["summary"]["single_part_fallbacks"], 1)

    def test_rotation(self):
        self.assertEqual(endpoint(dict(x=5,y=4,rotation=90),dict(x=1,y=2)),(3,5))
        self.assertIsNone(endpoint(dict(x=5,y=4,isMirror=True),dict(x=1,y=2)))
