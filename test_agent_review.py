import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent_review import resolve, prepare_review
from demo import fixture
from easyeco import plan
from install_skill import install
from native import read
from transaction import manifest


class AgentReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.idx = fixture(self.root/"src", False, False)
        self.out = self.root/"review"
        self.intent = Path(__file__).parent/"examples/intent.json"
        self.req = json.loads(self.intent.read_text())
        self.board = read(self.idx)

    def test_resolve_two_modes(self):
        desired = ("J1", {"1":"2","2":"1"})
        self.assertEqual(resolve(self.board,self.req),desired)
        self.assertEqual(resolve(self.board,dict(target="J1",swap_pins=["1","2"])),desired)

    def test_constraints(self):
        for update in (dict(protect_refs=["J1"]),dict(protect_refs=["unknown"]),
                       dict(target="J9"),dict(expected={"1":"TX"}),dict(swap_nets=["TX","TX"]),
                       dict(swap_pins=["1","2"]),dict(protect_nets=["TX"]),
                       dict(protect_nets=["missing"]),dict(swap_nets=["GND","?"]),
                       dict(destination="outside"),dict(expected=None),dict(swap_nets=[1,2])):
            with self.subTest(update=update),self.assertRaises(ValueError):
                resolve(self.board,dict(self.req,**update))

    def test_ambiguous(self):
        self.board["parts"]["J1"]["pins"]["3"]="TX"
        with self.assertRaisesRegex(ValueError, "pin numbers"):
            resolve(self.board,self.req)

    def test_blocked(self):
        with patch("preflight.validate",return_value=dict(passed=False,summary={})):
            result = prepare_review(self.idx,self.intent,self.out,plan,True)
        self.assertFalse(result["passed"])
        self.assertTrue((self.out/"review.html").exists())
        self.assertFalse((self.out/"proposal.json").exists())

    def test_atomic_failure(self):
        with patch("agent_review.render",side_effect=ValueError("bad report")), self.assertRaises(ValueError):
            prepare_review(self.idx,self.intent,self.out,plan)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".review-*")))

    def test_no_overwrite_or_nested(self):
        self.out.mkdir()
        for folder in (self.out,self.idx.parent/"review"):
            with self.assertRaises(ValueError):
                prepare_review(self.idx,self.intent,folder,plan)

    def test_pcb_evidence_is_separate_from_edit_scope(self):
        from transaction import binding
        evidence = dict(design_files=binding(self.idx), status="blocked",
                        blockers=["SCH-05"], incomplete=[])
        with patch("pcb_review.review",return_value=evidence):
            result = prepare_review(self.idx,self.intent,self.out,plan,pcb=True)
        self.assertTrue(result["passed"])
        self.assertFalse(result["pcb_review"]["release_ready"])
        self.assertEqual(json.loads((self.out/"pcb-review.json").read_text()),evidence)
        self.assertEqual(json.loads((self.out/"summary.json").read_text()),result)

    def test_installed_end_to_end(self):
        initial = manifest(self.idx.parent)
        directory = install(self.root/"skills")
        with self.assertRaises(FileExistsError):
            install(self.root/"skills")
        script = directory/"scripts/easyeco.py"
        def run(*args):
            result = subprocess.run([sys.executable,"-B",script,*args],capture_output=True,cwd=self.root)
            self.assertEqual(result.returncode,0,result.stderr)
            return json.loads(result.stdout)
        review = run("request", self.idx, self.intent, self.out)
        self.assertFalse(review["project_modified"])
        self.assertEqual(review["changes"]["1"],["GND","TX"])
        proposal = self.out/"proposal.json"
        result = run("apply",self.idx,proposal,self.root/"candidate","--preview")
        self.assertTrue(result["preview"])
        self.assertTrue(run("verify",self.idx,result["project"],proposal)["passed"])
        self.assertEqual(run("bom-diff",self.idx,result["project"]),{})
        self.assertEqual(initial,manifest(self.idx.parent))
