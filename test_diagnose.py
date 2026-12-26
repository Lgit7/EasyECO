import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from demo import fixture
from diagnose import compare,diagnose


def result(*problems):
    return dict(ok=not problems,summary={"error":len(problems),"warning":0,"info":0},
                problems=[dict(severity="error", code="REQUIRED", field=field,
                               id="test", docUuid="a") for field in problems])


class NativeDiff(unittest.TestCase):
    def test_substitution(self):
        report = compare(result("x"),result("y"))
        self.assertEqual(report["introduced"][0]["field"],"y")
        self.assertEqual(report["resolved"][0]["field"],"x")
        self.assertFalse(report["passed"])

    def test_offsets(self):
        second = result("x")
        second["problems"][0].update(fileLine=123,offset=99)
        report = compare(result("x"),second)
        self.assertEqual(report["retained"],1)
        self.assertFalse(report["passed"])

    def test_repeated(self):
        self.assertEqual(len(compare(result("x"),result("x","x"))["introduced"]),1)
        self.assertTrue(compare(result("x"),result())["passed"])

    def test_truncation(self):
        item = result("x")
        item["problems"].clear()
        with self.assertRaises(ValueError):
            compare(item,result())

    def test_all_documents(self):
        with TemporaryDirectory() as root:
            old=fixture(Path(root)/"base",False,False)
            new=fixture(Path(root)/"proposed")
            with patch("diagnose.scan",return_value=result("issue")) as scan:
                report=diagnose(old,new)
            self.assertEqual(scan.call_count,6)
            self.assertFalse(report["passed"])
            self.assertEqual(report["errors"],3)
            self.assertEqual(report["introduced"],0)
            self.assertEqual(sum(v["changed"] for v in report["files"].values()),2)
            (new.parent/"sch/main/U1.esch2").unlink()
            with self.assertRaises(ValueError):
                diagnose(old,new)
