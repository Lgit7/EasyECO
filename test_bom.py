import csv
import json
import tempfile
import unittest
from pathlib import Path

import bom
from demo import fixture
from easyeco import plan, verify
from native import read


class Materials(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(__file__).parent / "examples/pair/pair.eprj3"
        self.project = fixture(Path(tmp.name)/"new")
        self.file = self.project.parent/"sch/main/J1.esch2"

    def attr(self, key, value):
        with self.file.open("a") as stream:
            stream.write('{"type":"ATTR","id":"extra"}||' +
                         json.dumps(dict(key=key, value=value, parentId="c")) + "|\n")

    def test_material_only_change(self):
        self.attr("Manufacturer Part", "X2")
        proposal = plan(read(self.base),"J1",{"1":"2","2":"1"})
        result = verify(self.base,self.project,proposal)
        self.assertTrue(result["pcb"]["passed"])
        self.assertEqual(result["errors"], ["unexpected BOM changes"])
        self.assertEqual(list(result["bom_changes"]), ["J1"])

    def test_device_fallback(self):
        self.attr("Device","dev")
        data = ('{"type":"DOCHEAD"}||{"docType":"DEVICE","uuid":"dev"}|\n'
                '{"type":"META"}||{"attributes":{"Name":"P","Supplier Part":"C1"}}|\n')
        self.file.write_text(data+self.file.read_text())
        self.attr("Name","custom")
        item = bom.inventory(self.project)["J1"]
        self.assertEqual(item["Name"],"custom")
        self.assertEqual(item["Supplier Part"],"C1")

    def test_csv(self):
        self.attr("Name","  =1+1")
        table = csv.DictReader(bom.csv_text(bom.inventory(self.project)).splitlines())
        self.assertEqual(next(table)["Name"],"'  =1+1")

    def test_missing(self):
        result = bom.summary(self.project)
        self.assertEqual(result["missing_mpn"],["J1","U1"])
        self.assertEqual(result["unmatched"],[])
        self.assertEqual(bom.delta({}, {"J1":1}), {"J1":{"before":None,"after":1}})
