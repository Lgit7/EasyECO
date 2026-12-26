import tempfile
import unittest
from pathlib import Path

from demo import fixture
from easyeco import plan, verify
from native import read


class JointReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "candidate"
        self.base = Path(__file__).parent / "examples/pair/pair.eprj3"
        self.proposal = plan(read(self.base), "J1", {"1":"2","2":"1"})

    def run_case(self, pcb, sch):
        return verify(self.base, fixture(self.dest, pcb, sch), self.proposal)

    def test_both(self):
        self.assertTrue(self.run_case(True, True)["passed"])

    def test_pcb_only(self):
        result = self.run_case(True, False)
        self.assertTrue(result["pcb"]["passed"])
        self.assertFalse(result["passed"])

    def test_sheet_only(self):
        self.assertFalse(self.run_case(False, True)["passed"])

    def test_consistent_but_not_approved(self):
        result = self.run_case(False, False)
        self.assertEqual(result["candidate"]["issues"], [])
        self.assertFalse(result["passed"])

    def test_unauthorized_package(self):
        index = fixture(self.dest)
        for file in (self.dest/"pcb/board.epcb2", self.dest/"sch/main/J1.esch2"):
            file.write_text(file.read_text().replace("pkg-J1","pkg-other"))
        result = verify(self.base,index,self.proposal)
        self.assertEqual(result["errors"], ["unexpected BOM changes", "target footprint change needs separate approval"])
