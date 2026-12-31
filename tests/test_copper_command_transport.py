"""Synthetic-only transport tests. No EDA client, project or manufacturing evidence."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
import subprocess
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import native_drc as nd
import skill_copper_stage as c

class TypedCopperTransport(unittest.TestCase):
    exe = r"C:\EDA Test\cli.exe"
    session = "synthetic-session"
    def payload(self, n=1):
        return {"board":"synthetic", "action":"create", "regions":[
            {"name":'text " \\ \n\u96ea\U0001f331 \'); throw Error("not code");//', "net":"OUT\\A", "layer":1,
             "path":["L",1.0,2.5]*n, "priority":15, "lineWidth":0.75}],
            "keepouts":[{"name":"\u2028\u2029", "apiFlags":["POUR","ROUTE"]}]}

    def run_mock(self, p, transport=None, platform="win32", exc=None):
        with patch.object(nd.shutil,"which",return_value=self.exe), \
             patch.object(nd.sys,"platform",platform), \
             patch.object(nd.subprocess,"run",return_value=NS(stdout=b'{"ok":true,"value":17}',returncode=0),side_effect=exc) as runner:
            if exc:
                with self.assertRaises(OSError): c._invoke_copper(self.session,p)
            else:
                self.assertEqual(c._invoke_copper(self.session,p),17)
            runner.assert_called_once()
            return runner.call_args
    def test_below_limit_exact_old_command(self):
        p=self.payload()
        aa,kw=self.run_mock(p)
        self.assertEqual(aa[0],[self.exe,"invoke","--session",self.session,"--timeout","120000",
                                "--args",json.dumps(p),"--code",c.JS])
        self.assertEqual(kw,dict(capture_output=True,timeout=150))
    def test_overflow_uses_one_stdin_call_no_files_or_geometry_loss(self):
        p=self.payload(7000)
        aa,kw=self.run_mock(p)
        self.assertEqual(aa[0],[self.exe,"invoke","--session",self.session,"--timeout","120000","--code-file","-"])
        self.assertEqual(set(kw),{"input","timeout","capture_output"})
        first,js=kw["input"].decode("utf-8").split("\n",1)
        self.assertTrue(first.startswith("const __easyeco_copper_args = JSON.parse("))
        self.assertTrue(first.endswith(");"))
        value=json.loads(json.loads(first.partition("JSON.parse(")[2][:-2]))
        self.assertEqual(value,p)
        self.assertEqual(js,c.JS.replace("__CLI__.args","__easyeco_copper_args"))
        self.assertNotIn('__CLI__.args', js)
    def test_limit_is_units_after_windows_quoting_not_characters(self):
        cmd=['a file.exe','a🌱b','x\\"q', '']
        self.assertEqual(nd._win_command_units(cmd),len(subprocess.list2cmdline(cmd))+2)
    def test_32767_boundary_and_one_over(self):
        p={"p":"x"}
        n=nd._win_command_units([self.exe,"invoke","--session",self.session,"--timeout","120000",
                                  "--args",json.dumps(p),"--code",c.JS])
        p["p"]+="x"*(32767-n)
        self.assertNotIn("input", self.run_mock(p).kwargs)
        p["p"]+="x"
        self.assertIn("input", self.run_mock(p).kwargs)
    def test_nonwindows_preserves_original(self):
        self.assertNotIn("input", self.run_mock(self.payload(7000),platform="linux").kwargs)
    def test_timeout_not_retried(self):
        self.run_mock(self.payload(7000),exc=subprocess.TimeoutExpired("test",150))
    def test_oversize_session_or_unrelated_verb_never_dispatched(self):
        with patch.object(nd.sys,"platform","win32"), patch.object(nd.shutil,"which",return_value=self.exe), \
             patch.object(nd.subprocess,"run") as runner:
            with self.assertRaises(ValueError): c._invoke_copper("s"*34000,self.payload())
            with self.assertRaises(ValueError): nd.cli("open","x"*34000,overflow_source=lambda:"")
            runner.assert_not_called()
    def test_nonfinite_rejected_before_invoking(self):
        with patch.object(c,"cli") as runner,self.assertRaises(ValueError):
            c._invoke_copper(self.session,{"x":float("nan")})
        runner.assert_not_called()

if __name__ == "__main__":
    unittest.main()
