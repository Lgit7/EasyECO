from pathlib import Path
import json
import native_drc
import tempfile
import unittest
from unittest.mock import patch

from crosscheck import endpoint
from native import records
from pcb_review import layers, lint, review, invoke, protected_features


class PCBReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.esch2"

    def test_attr_eof(self):
        head = '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}|\n'
        record = '{"type":"ATTR","id":"1"}||'
        self.path.write_text(head + record)
        self.assertEqual(list(records(self.path,"SCH_PAGE")), [])
        for data in [record+'{', record+'\n'+record, record+'{}|\n'+record,
                     '{"type":"LINE","id":"1"}||']:
            self.path.write_text(head + data)
            with self.assertRaises(ValueError):
                list(records(self.path,"SCH_PAGE"))

    def test_orientations(self):
        for r, expected in [(0,(9,22)),(90,(12,21)),(180,(11,18)),(270,(8,19))]:
            part = dict(rotation=r,x=10,y=20,isMirror=True)
            pin = dict(x=1,y=2)
            self.assertEqual(endpoint(part,pin,read_mirror=True),expected)
            self.assertIsNone(endpoint(part,pin))

    def test_lint(self):
        parts = {"U1":dict(x=-1000001,y=1,pins={"1":"NET123","2":"BOOT_N"})}
        result = lint(parts,{"U1":{"Name":"sensor (C12345)"},"MH1":{},
                             "R1":{"Supplier Part":"C1"},"D1":{"Add into BOM":False}})
        self.assertEqual(result["SCH-04"],["NET123"])
        self.assertEqual(result["SCH-05"],["U1"])
        self.assertEqual(result["name_only_candidates"],{"U1":"C12345"})
        self.assertEqual(result["PCB-13-components"],["U1"])

    def test_layer_history(self):
        rows = [("LAYER",None,dict(layerId=15,layerType="SIGNAL",use=False)),
                ("POUR",None,dict(netName="GND",layerId=15))]
        with patch("pcb_review.records",return_value=rows):
            self.assertEqual(layers(self.path),({1,2,15},[15]))
            rows.append(("LAYER",None,dict(layerId=15,layerType="SIGNAL",use=True)))
            self.assertEqual(layers(self.path),({1,2,15},[]))

    def test_protected_pour_and_position(self):
        part = dict(x=1,y=2,layerId=1,angle=0,footprint="P",pins={"1":"GND"})
        records = [("POUR","a",dict(netName="GND")),
                   ("POURED",'["POURED","a"]',dict(pourFill=[1]))]
        def snapshot():
            return protected_features(self.path,{"R1":part},["GND"])
        with patch("pcb_review.records",return_value=records):
            a = snapshot()
            part["x"] = 3
            self.assertNotEqual(a,snapshot())
            part["x"] = 1
            records[1][2]["pourFill"] = [2]
            self.assertNotEqual(a,snapshot())

    def test_invalid_protect(self):
        with self.assertRaisesRegex(ValueError,"before"):
            review(self.path,protect=["X"])

    def test_diagnostic_exit(self):
        script = self.path.with_name("board_preflight.py")
        self.path.write_text("sample")
        from pcb_review import sha
        def fake_script(data):
            script.write_text("print("+repr(json.dumps(data))+")\nraise SystemExit(2)")
        fake_script(dict(review=["gap"],sha256=sha(self.path)))
        self.assertEqual(invoke(script,self.path,[])["review"],["gap"])
        for data in [dict(review=[]),dict(review=["gap"],sha256="stale"),{}]:
            fake_script(data)
            with self.assertRaises(ValueError):
                invoke(script,self.path,[])


class DRC(unittest.TestCase):
    def report(self, objects):
        rows = [dict(errorType="No Connection", obj1=ref, globalIndex=i)
                for i,ref in enumerate(objects)]
        return dict(results=dict(sch=[],pcb=dict(violations=rows,failedItems=0,
                     state="failed" if rows else "passed",totalCount=len(rows),groups=[{"name":"connection"}])),
                    documents=dict(board="A",pages=["1","2"]), netlists=dict(differences=[]),
                    readback=dict(pcb_equal=True,bom_equal=True,schematic_equal=True))

    def test_same_count_different_object(self):
        a,b = self.report(["A","A","C"]), self.report(["C","B","A"])
        d = native_drc.compare(a,b)
        self.assertEqual(d["retained"],2)
        self.assertEqual(d["added"][0][1]["obj1"],"B")
        self.assertEqual(d["removed"][0][1]["obj1"],"A")
        self.assertFalse(native_drc.summarize(a)["clean"])
        b["documents"]["board"]="X"
        with self.assertRaises(ValueError):
            native_drc.compare(a,b)

    def test_incomplete_drc(self):
        for update in [dict(failedItems=1),dict(groups=[]),dict(totalCount=1),dict(state="failed")]:
            data = self.report([])
            data["results"]["pcb"].update(update)
            with self.assertRaises(ValueError):
                native_drc.summarize(data)
        data = self.report([])
        self.assertTrue(native_drc.summarize(data)["clean"])
        data["readback"]["pcb_equal"]=False
        self.assertFalse(native_drc.summarize(data)["clean"])

    def test_warning_not_clean(self):
        data = self.report([])
        data["results"]["sch"].append(dict(type="warn", rule="NETOBJECTONGRID"))
        self.assertFalse(native_drc.summarize(data)["clean"])

    def test_stale_results(self):
        with patch("native_drc.run",return_value=dict(design_files={"a":"other"})):
            with self.assertRaisesRegex(ValueError,"baseline mismatch"):
                native_drc.attach(dict(design_files={"a":"base"}),"index")

class Exports(unittest.TestCase):
    saved = {"J1":dict(footprint="X",pins={"1":"S","2":""})}

    def export(self, uid="u", second="", project="P"):
        props={"Designator":"J1","Footprint":"X","Unique ID":uid}
        pins={"1":dict(number="1",net="S"),"2":dict(number="2",net=second)}
        return json.dumps(dict(projectId=project,version="2.0.0",
                               components={uid:dict(props=props,pinInfoMap=pins)}))

    def test_uid_and_nc_are_not_silently_merged(self):
        result=native_drc.compare_exports(self.export("x","NC"),self.export(),self.saved)
        self.assertEqual(result["matched_pins"],1)
        self.assertEqual(result["by_field"],{"uid":1,"net":1})
        self.assertEqual(result["differences"][-1]["pin"],"2")

    def test_mixed_or_incomplete_export(self):
        for board in [self.export(project="B"),self.export(second="NC"),"", "{}"]:
            with self.assertRaises((ValueError,KeyError)):
                native_drc.compare_exports(self.export(),board,self.saved)

    def test_equal_export_does_not_override_native_drc(self):
        result=native_drc.compare_exports(self.export(),self.export(),self.saved)
        self.assertEqual(result["differences"],[])
        report=DRC().report(["A"])
        report["netlists"]=result
        self.assertFalse(native_drc.summarize(report)["clean"])
