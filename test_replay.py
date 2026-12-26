import json
from pathlib import Path
import tempfile
import unittest

from replay import ROOT, exercise, replay


class AgentReplay(unittest.TestCase):
    def test_reference(self):
        result = replay(ROOT/"examples/agent/reference.json",ROOT/"easyeco.py")
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["results"]),5)

    def test_reject_lost_constraints(self):
        with tempfile.TemporaryDirectory() as temp:
            for key in ("swap","lock","unknown","stale","audit"):
                ok, _ = exercise(key,dict(target="J1",swap_pins=["1","2"]),
                                 ROOT/"easyeco.py",Path(temp))
                self.assertFalse(ok)

    def test_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp)/"empty.json"
            file.write_text(json.dumps({}))
            with self.assertRaises(ValueError):
                replay(file,ROOT/"easyeco.py")
