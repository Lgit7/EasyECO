import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from easyeco import check, plan
from native import read

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"


class Native(unittest.TestCase):
    def setUp(self):
        self.before = read(EX / "before.epcb2")
        self.after = read(EX / "after.epcb2")
        self.plan = plan(self.before, "J1", {"1": "2", "2": "1"})

    def test_peers(self):
        self.assertEqual(self.plan["peers"], {"GND": ["U1.1"], "TX": ["U1.2"]})

    def test_bad_map(self):
        for mapping in ({"1": "2"}, {"1": "2", "2": "2"}, {"1":"1","2":"2"}):
            with self.assertRaises(ValueError):
                plan(self.before, "J1", mapping)

    def test_stale(self):
        self.before["parts"]["U1"]["x"] += 1
        with self.assertRaises(ValueError):
            check(self.before, self.after, self.plan)

    def test_geometry(self):
        self.after["geometry"] = "changed"
        self.assertFalse(check(self.before, self.after, self.plan)["passed"])

    def test_target_motion(self):
        self.after["parts"]["J1"]["x"] += 1
        self.assertFalse(check(self.before, self.after, self.plan)["passed"])

    def test_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            index = root / "test.eprj3"
            index.write_text("{}")
            pcb = root / "pcb"
            pcb.mkdir()
            data = (EX / "before.epcb2").read_bytes()
            file = pcb / "one.epcb2"
            file.write_bytes(data)
            self.assertEqual(read(index), self.before)
            file.write_bytes(data[:-3])
            with self.assertRaises(ValueError):
                read(index)
            file.write_bytes(data)
            (pcb / "two.epcb2").write_bytes(data)
            with self.assertRaises(ValueError):
                read(index)

    def test_cli(self):
        for name, status, errors in [("after",0,[]), ("miswire",1,["pin map: J1"]),
                                     ("moved",1,["locked: U1"])]:
            result = subprocess.run([sys.executable, ROOT/"easyeco.py", "check",
                                     EX/"before.epcb2", EX/(name+".epcb2"), EX/"plan.json"],
                                    capture_output=True)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual(json.loads(result.stdout)["errors"], errors)
