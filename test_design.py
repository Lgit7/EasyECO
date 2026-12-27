from pathlib import Path
from unittest import TestCase
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from design_flow import gate
from local_design import edit_board
import test_pcb_review


class DesignTests(TestCase):
    def test_route_improvement_required(self):
        a=test_pcb_review.DRC().report(["pad1"])
        with self.assertRaises(ValueError):
            gate(a,a,"route")
        self.assertEqual(gate(a,test_pcb_review.DRC().report([]),"route")["removed"],1)

    def test_no_new_violations(self):
        with self.assertRaises(ValueError):
            gate(test_pcb_review.DRC().report(["pad1"]),test_pcb_review.DRC().report(["pad2"]),"place")

    def test_width_requires_clean_pcb(self):
        a=test_pcb_review.DRC().report(["pad1"])
        with self.assertRaises(ValueError):
            gate(a,a,"width")

    def test_mismatched_exports(self):
        a,b=test_pcb_review.DRC().report([]),test_pcb_review.DRC().report([])
        b["netlists"]["differences"]=[{"field":"uid"}]
        with self.assertRaises(ValueError):
            gate(a,b,"repair")

    def test_edit_limits(self):
        for v in [0,-1,float("inf"),float("nan")]:
            with self.assertRaises(ValueError):
                edit_board(None,"route",["A"],v)
        with self.assertRaises(ValueError):
            edit_board(None,"route",["A","A"])

    def test_local_width(self):
        with TemporaryDirectory() as tmp:
            board=Path(tmp)/"test.epcb2"
            def write(locked):
                rows=[("DOCHEAD",None,dict(docType="PCB")),
                      ("LINE","a",dict(netName="A",width=6,locked=locked)),
                      ("LINE","b",dict(netName="B",width=6))]
                board.write_text("".join(json.dumps(dict(type=t,id=i))+"||"+json.dumps(v)+"|\n"
                                         for t,i,v in rows))
            with patch("local_design.read",return_value=dict(parts={})):
                write(True)
                raw=board.read_bytes()
                with self.assertRaises(ValueError):
                    edit_board(board,"width",["A"],7)
                self.assertEqual(raw,board.read_bytes())
                write(False)
                self.assertEqual(edit_board(board,"width",["A"],7)["segments"],1)
                rows=board.read_text().splitlines()
                self.assertEqual([json.loads(row.split("||")[1][:-1])["width"] for row in rows[1:]],[7,6])


    def test_moved_pad_requires_exact_translation(self):
        from design_flow import reconcile_moves
        def row(pad,x):
            return ["pcb",dict(obj1=pad,errorType="No Connection",position=dict(x=x,y=2))]
        for name,x,expected in [("a",5,["a"]),("b",5,[]),("a",6,[])]:
            delta=dict(added=[row(name,x)],removed=[row("a",1)])
            self.assertEqual(reconcile_moves(delta,{"a":(4,0)}),expected)
            self.assertEqual(len(delta["added"]),0 if expected else 1)
