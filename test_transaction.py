import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from easyeco import apply, plan, verify
from edit import Document
from native import read
from transaction import manifest, binding


class Transaction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "original"
        shutil.copytree(Path(__file__).parent/"examples/pair", self.src)
        self.index = self.src/"pair.eprj3"
        self.page = self.src/"sch/main/J1.esch2"
        self.out = self.root/"new"
        self.proposal = plan(read(self.index), "J1", {"1":"2","2":"1"})
        self.initial = manifest(self.src)

    def execute(self, verifier=verify):
        return apply(self.index, self.proposal, self.out, plan, verifier, preview=True)

    def clean(self):
        self.assertEqual(manifest(self.src), self.initial)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob(".easyeco-*")), [])

    def test_cli_and_reverse(self):
        file = self.root/"plan.json"
        file.write_text(json.dumps(dict(self.proposal, version=2, design_files=binding(self.index))))
        response = subprocess.run([sys.executable, Path(__file__).with_name("easyeco.py"),
                                   "apply", "--preview", self.index, file, self.out], capture_output=True)
        self.assertEqual(response.returncode, 0, response.stderr)
        result = json.loads(response.stdout)
        self.assertEqual(set(result["changes"]), {"pcb/board.epcb2","sch/main/J1.esch2"})
        self.assertEqual(manifest(self.src), self.initial)
        revised = Path(result["project"])
        self.assertTrue(verify(self.index, revised, self.proposal)["passed"])
        reverse = plan(read(revised), "J1", self.proposal["mapping"])
        second = apply(revised, reverse, self.root/"second", plan, verify, preview=True)
        self.assertEqual(read(second["project"]), read(self.index))
        self.assertTrue((self.root/"second/easyeco-report-2.json").exists())

    def test_second_write_failure(self):
        save = Document.save
        calls = []
        def fail(doc):
            calls.append(doc.path.suffix)
            if len(calls) == 2:
                raise OSError("simulated disk full")
            save(doc)
        with patch.object(Document, "save", fail), self.assertRaises(OSError):
            self.execute()
        self.assertEqual(calls, [".esch2",".epcb2"])
        self.clean()

    def test_rejected_candidate(self):
        result = self.execute(lambda *_: {"passed":False})
        self.assertFalse(result["published"])
        self.clean()

    def test_staging_corruption(self):
        def corrupt(old, new, proposal):
            result = verify(old,new,proposal)
            (new.parent/"unexpected").write_text("added")
            return result
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.execute(corrupt)
        self.clean()

    def test_existing_output(self):
        self.out.mkdir()
        sentinel = self.out/"keep"
        sentinel.write_text("untouched")
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(sentinel.read_text(),"untouched")
        self.assertEqual(manifest(self.src),self.initial)

    def test_concurrent_edit(self):
        def change(old, new, proposal):
            (self.src/"user-note").write_text("user change")
            return verify(old,new,proposal)
        with self.assertRaisesRegex(ValueError, "concurrent"):
            self.execute(change)
        self.assertEqual((self.src/"user-note").read_text(), "user change")
        self.assertFalse(self.out.exists())

    def test_publish_failure(self):
        with patch("transaction.publish", side_effect=OSError("rename failed")), self.assertRaises(OSError):
            self.execute()
        self.clean()

    def test_nested(self):
        self.out = self.src/"new"
        with self.assertRaises(ValueError):
            self.execute()
        self.clean()

    def test_stale(self):
        self.proposal["approved"]["1"] = "GND"
        with self.assertRaises(ValueError):
            self.execute()
        self.clean()

    def test_locked(self):
        self.page.write_text(self.page.read_text().replace('"rotation": 0', '"locked": true, "rotation": 0'))
        self.initial = manifest(self.src)
        with self.assertRaisesRegex(ValueError,"locked"):
            self.execute()
        self.clean()

    def test_crossing(self):
        with self.page.open("a") as stream:
            stream.write('{"type":"LINE","id":"extra"}||{"startX":100,"endX":115,"startY":60,"endY":60}|\n')
        self.initial = manifest(self.src)
        with self.assertRaisesRegex(ValueError,"intersecting"):
            self.execute()
        self.clean()

    def test_routed(self):
        with (self.src/"pcb/board.epcb2").open("a") as stream:
            stream.write('{"type":"VIA","id":"extra"}||{"netName":"GND"}|\n')
        self.initial = manifest(self.src)
        self.proposal = plan(read(self.index),"J1",self.proposal["mapping"])
        with self.assertRaisesRegex(ValueError,"unrouted"):
            self.execute()
        self.clean()

    def test_native_inner_failure(self):
        from types import SimpleNamespace
        response = SimpleNamespace(returncode=0,stdout=b'{"ok":true,"value":{"ok":false,"summary":{"error":5}}}')
        with patch("transaction.shutil.which",return_value="lceda-pro"), patch(
                "transaction.subprocess.run",return_value=response):
            result = apply(self.index,self.proposal,self.out,plan,verify)
        self.assertFalse(result["published"])
        self.assertEqual(len(result["native"]),2)
        self.clean()

    def test_missing_validator(self):
        with patch("transaction.shutil.which",return_value=None), self.assertRaises(OSError):
            apply(self.index,self.proposal,self.out,plan,verify)
        self.clean()

    def test_native_success_mock(self):
        with patch("transaction.validate",return_value=dict(passed=True)) as mock:
            result = apply(self.index,self.proposal,self.out,plan,verify)
        self.assertFalse(result["preview"])
        self.assertTrue(result["published"])
        self.assertEqual(mock.call_count,2)

    def test_file_binding(self):
        proposal = dict(self.proposal, version=2, design_files=binding(self.index))
        self.page.write_text(self.page.read_text() + "\n")
        self.initial = manifest(self.src)
        with self.assertRaisesRegex(ValueError, "file mismatch"):
            apply(self.index, proposal, self.out, plan, verify, preview=True)
        self.clean()

    def test_legacy_cli_rejected(self):
        file = self.root/"legacy.json"
        file.write_text(json.dumps(self.proposal))
        result = subprocess.run([sys.executable, Path(__file__).with_name("easyeco.py"),
                                 "apply", self.index, file, self.out, "--preview"],capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"regenerate", result.stderr)
        self.clean()
