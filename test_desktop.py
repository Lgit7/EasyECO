"""Desktop adapters use the real CLI grammar without opening Qt or EDA."""
import argparse
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import desktop_tasks as dt
import easyeco


class DesktopTasks(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"项目 A"
        self.root.mkdir()
        self.idx=self.root/"sample.eprj3"
        self.idx.touch()
        self.values=dict(dt.DEFAULTS,net="ADC_IN",nets="X Y",refs="R1 R2 R3",ref="SW4",pair="1 2",
                         mapping='{"1":"2","2":"1"}',donor="R2",old="C1",new="C2",ids="abc")
        self.values.update({k:str(self.idx) for k in dt.FILES})

    def test_all_commands(self):
        real=argparse.ArgumentParser.parse_args
        class Parsed(Exception):
            pass
        def parse(parser):
            real(parser)
            raise Parsed
        for key in dt.TASKS:
            with self.subTest(key=key):
                args,_=dt.build(key,self.idx,self.values,self.root)
                self.assertTrue(Path(args[0]).is_file())
                if key not in dt.SCRIPTS:
                    with patch.object(sys,"argv",args),patch.object(argparse.ArgumentParser,"parse_args",parse):
                        with self.assertRaises(Parsed):
                            easyeco.main()

    def test_approval_and_output(self):
        args,_=dt.build("request",self.idx,self.values,self.root)
        intent=json.loads((self.root/"intent.json").read_text())
        self.assertEqual(intent["swap_pins"],["1","2"])
        self.assertEqual(args[-1],str(self.root/"review"))
        args,_=dt.build("apply",self.idx,self.values,self.root)
        self.assertNotIn("--preview",args)
        self.assertEqual(args[-1],str(self.root/"project"))

    def test_budget_needs_plating(self):
        with self.assertRaises(ValueError):
            dt.build("bridges",self.idx,dict(self.values,resistance="3"),self.root)

    def test_reject_nonfinite(self):
        with self.assertRaises(ValueError):
            dt.build("route",self.idx,dict(self.values,clearance="nan"),self.root)

    def test_fixture(self):
        data=dt.snapshot(dt.ROOT/"examples/pair/pair.eprj3")
        self.assertTrue(data["parts"])

    def test_shortcuts(self):
        self.assertEqual(dt.shortcut("交换 SW4 的 1 脚和 2 脚")[1]["pair"],"1 2")
        self.assertEqual(dt.shortcut("将 ADC_IN 线宽改为 7mil"),("width",dict(net="ADC_IN",width="7")))
        with self.assertRaises(ValueError):
            dt.shortcut("分析 R3 并删除")
