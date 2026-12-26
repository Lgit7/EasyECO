import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from demo import fixture
from easyeco import plan
from native import read
from preflight import preflight
from transaction import binding, manifest


class Preview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.index = fixture(Path(tmp.name)/"copy", False, False)

    def inspect(self, native=False):
        snapshot = manifest(self.index.parent)
        proposal = dict(plan(read(self.index), "J1", {"1":"2","2":"1"}),
                        version=2, design_files=binding(self.index))
        result = preflight(self.index,proposal,plan,native)
        self.assertEqual(snapshot,manifest(self.index.parent))
        return result

    def test_lines(self):
        result = self.inspect()
        self.assertTrue(result["passed"])
        self.assertEqual(result["planned_lines"]["pcb/board.epcb2"],[2,3])

    def test_copper_scope(self):
        with (self.index.parent/"pcb/board.epcb2").open("a") as file:
            file.write('{"type":"LINE","id":"a"}||{"netName":"TX","locked":true}|\n')
            file.write('{"type":"VIA","id":"b"}||{"netName":"USB"}|\n')
            file.write('{"type":"POUR","id":"c"}||{}|\n')
        result = self.inspect()
        self.assertFalse(result["passed"])
        routes = result["routes"]
        self.assertEqual(routes["counts"]["other"],{"VIA":1})
        self.assertEqual(routes["counts"]["unassigned"],{"POUR":1})
        self.assertEqual(routes["affected_by_net"],{"TX":{"LINE":1}})
        self.assertEqual(routes["locked"],1)

    def test_native_blockers(self):
        with patch("preflight.validate",return_value={"passed":False}) as check:
            result = self.inspect(True)
        self.assertEqual(check.call_count,3)
        self.assertEqual(len(result["blockers"]),3)
        self.assertFalse(result["passed"])

    def test_locked(self):
        file = self.index.parent/"sch/main/J1.esch2"
        file.write_text(file.read_text().replace('"rotation": 0','"rotation": 0,"locked":true'))
        result = self.inspect()
        self.assertIn("locked",result["blockers"][0])

    def test_html_escape(self):
        from report import render
        result = self.inspect()
        result["target"] = "<script>alert(1)</script>"
        html = render(result, {"peers":{"TX":["U1.2"]}})
        self.assertIn("U1.2",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>",html)

    def test_html_failure(self):
        from report import render
        with patch("preflight.validate",return_value=dict(passed=False, summary=dict(error=3))):
            result = self.inspect(True)
        html = render(result,{"peers":{}})
        self.assertIn("暂停改版",html)
        self.assertIn("未通过",html)
