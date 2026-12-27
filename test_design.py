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

    def test_paths_are_octilinear_and_bounded(self):
        from local_design import paths
        for end in ((120,0),(-120,25),(30,-150),(0,-90),(25,25)):
            options=list(paths((0,0),end,10))
            self.assertTrue(options)
            for line in options:
                self.assertEqual((line[0],line[-1]),((0,0),end))
                self.assertLessEqual(len(line),4)
                for (a,b),(c,d) in zip(line,line[1:]):
                    self.assertTrue(a==c or b==d or abs(abs(a-c)-abs(b-d))<1e-6)
        self.assertEqual(list(paths((1,1),(1,1),10)),[])

    def test_detour_around_middle(self):
        from local_design import paths
        options=list(paths((0,0),(100,0),10))
        self.assertIn([(0,0),(10,10),(90,10),(100,0)],options)
        self.assertIn([(0,0),(10,-10),(90,-10),(100,0)],options)

    def test_routing_must_resolve_the_requested_pads(self):
        from design_flow import verify_routed_pads
        rows=[("PAD_NET",json.dumps(["PAD_NET",r,"1","p"]),{"padNet":"A"}) for r in ("x","y")]
        report=test_pcb_review.DRC().report
        with patch("design_flow.records",return_value=rows):
            old=report(["xp","yp","zp"])
            self.assertEqual(verify_routed_pads(None,["A"],old,report(["zp"])),{"A":["xp","yp"]})
            for remaining in (["xp"],["zp","yp"],[]):
                with self.assertRaises(ValueError):
                    verify_routed_pads(None,["A"],old,report(remaining))

class RerouteTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.board=Path(temp.name)/"sample.epcb2"
        self.line=dict(startX=0,startY=0,endX=120,endY=0,netName="S",layerId=1,width=6)

    def write(self,*others):
        rows=[("DOCHEAD",{"docType":"PCB"}),("LINE",self.line),*others]
        self.board.write_text("".join(json.dumps(dict(type=t,id=str(i),ticket=i))+"||"+
            json.dumps(obj)+"|\n" for i,(t,obj) in enumerate(rows)))

    def reject(self,*others):
        from local_design import reroute
        self.write(*others)
        before=self.board.read_bytes()
        with self.assertRaises(ValueError):
            reroute(self.board,"S","1",12,6)
        self.assertEqual(before,self.board.read_bytes())

    def test_preserves_endpoints_and_width(self):
        from local_design import reroute
        from edit import Document, bounds
        self.write()
        result=reroute(self.board,"S","1",-12,6)
        rows=[o for _,t,_,o in Document(self.board,"PCB").rows if t=="LINE"]
        self.assertEqual([bounds(o) for o in rows],[[a,b] for a,b in zip(result["points"],result["points"][1:])])
        self.assertEqual(bounds(rows[0])[0],(0,0))
        self.assertEqual(bounds(rows[-1])[1],(120,0))
        self.assertTrue(all(o["width"]==6 and o["layerId"]==1 for o in rows))
        self.assertEqual(rows[2]["startY"],-12)

    def test_branch(self):
        self.reject(("LINE",dict(self.line,startX=60,endX=60,endY=-50)))

    def test_via(self):
        self.reject(("VIA",dict(centerX=60,centerY=25,viaDiameter=20,netName="G")))

    def test_trace_collision(self):
        self.reject(("LINE",dict(self.line,startY=20,endY=20,netName="G")))

    def test_protected(self):
        self.reject(("TEARDROP",dict(refs=["1"])))
        self.line["locked"]=True
        self.reject()

    def test_post_repour_detects_same_net_drift(self):
        from local_design import reroute, verify_detour
        self.write()
        source=self.board.with_name("source.epcb2")
        source.write_bytes(self.board.read_bytes())
        edits=reroute(self.board,"S","1",12,6)
        verify_detour(source,self.board,edits)
        self.board.write_bytes(self.board.read_bytes().replace(b'"width":6',b'"width":7',1))
        with self.assertRaises(ValueError):
            verify_detour(source,self.board,edits)

    def test_auto_side_and_read_only_screen(self):
        from local_design import screen_detours,reroute
        self.write(("LINE",dict(self.line,startY=20,endY=20,netName="G")))
        before=self.board.read_bytes()
        report=screen_detours(self.board,12,6,["S"])
        self.assertEqual(before,self.board.read_bytes())
        self.assertEqual(report["available"],1)
        self.assertFalse(report["native_checked"])
        plan=report["options"][0]
        self.assertEqual(plan["offset_mil"],-12)
        self.assertEqual(plan["feasible"],9)
        self.assertEqual(plan["points"],reroute(self.board,"S","1",12,6,True)["points"])

    def test_auto_blocked_both_sides(self):
        from local_design import reroute
        self.write(*[("LINE",dict(self.line,startY=y,endY=y,netName="G")) for y in (-20,20)])
        before=self.board.read_bytes()
        with self.assertRaisesRegex(ValueError,"no clear"):
            reroute(self.board,"S","1",12,6,True)
        self.assertEqual(before,self.board.read_bytes())

    def test_auto_move_bends_past_obstacles(self):
        from local_design import reroute
        self.write(*[("VIA",dict(centerX=24,centerY=y,viaDiameter=16,netName="G")) for y in (-20,20)])
        plan=reroute(self.board,"S","1",12,6,True)
        self.assertGreater(plan["points"][1][0],24)
        self.assertLess(plan["feasible"],plan["attempts"])

    def parallel_pair(self,wall):
        self.write(("LINE",dict(self.line,startX=120,endX=0,startY=30,endY=30,netName="B")),
                   ("LINE",dict(self.line,startY=-wall,endY=-wall,netName="G")),
                   ("LINE",dict(self.line,startY=30+wall,endY=30+wall,netName="G")))

    def test_joint_selects_alternative(self):
        from local_design import joint_reroute,screen_detours,verify_detour
        from edit import Document
        from shapely.geometry import LineString
        self.parallel_pair(30)
        source=self.board.with_name("before.epcb2")
        source.write_bytes(self.board.read_bytes())
        first=screen_detours(self.board,12,6,["S","B"])["options"]
        def gap(plans):
            a,b=[LineString(p["points"]) for p in plans]
            return a.distance(b)-6
        self.assertLess(gap(first),6)
        result=joint_reroute(self.board,["S","B"],["1","2"],12,6,True)
        self.assertGreaterEqual(gap(result["detours"]),6)
        self.assertGreater(result["trials"],2)
        verify_detour(source,self.board,result)
        rows=Document(self.board,"PCB").rows
        self.assertEqual(len({i for _,_,i,_ in rows}),12)

    def test_joint_impossible_preserves_input(self):
        from local_design import joint_reroute
        self.parallel_pair(20)
        before=self.board.read_bytes()
        with self.assertRaisesRegex(ValueError,"jointly"):
            joint_reroute(self.board,["S","B"],["1","2"],12,6,True)
        self.assertEqual(self.board.read_bytes(),before)

    def test_joint_scope(self):
        from local_design import joint_reroute
        self.parallel_pair(30)
        before=self.board.read_bytes()
        for nets,ids in [(["S"],["1","2"]),(["S"],["1","1"]),(["S","B","G"],["1","2"])]:
            with self.assertRaises(ValueError):
                joint_reroute(self.board,nets,ids,12,6,True)
            self.assertEqual(self.board.read_bytes(),before)

    def chain(self,*extra):
        self.write(("LINE",dict(self.line,startX=0,startY=0,endX=-20,endY=-20)),
                   ("LINE",dict(self.line,startX=140,startY=-20,endX=120,endY=0)),*extra)

    def test_slide_discovery_and_reverse_neighbors(self):
        from local_design import slide_chain,screen_slides,verify_detour
        self.chain()
        src=self.board.with_name("original.epcb2")
        src.write_bytes(self.board.read_bytes())
        scan=screen_slides(self.board,-6,6)
        self.assertEqual(src.read_bytes(),self.board.read_bytes())
        self.assertEqual(scan["available"],1)
        ids=scan["options"][0]["segments"]
        self.assertEqual(ids,["2","1","3"])
        plan=slide_chain(self.board,"S",ids,-6,6)
        self.assertLess(plan["new_mil"],plan["old_mil"])
        self.assertEqual(plan["detours"][1]["points"],[(-6,-6),(126,-6)])
        verify_detour(src,self.board,plan)
        self.board.write_bytes(self.board.read_bytes().replace(b'"id": "1"',b'"id": "9"'))
        with self.assertRaises(ValueError):
            verify_detour(src,self.board,plan)

    def test_slide_protection(self):
        from local_design import slide_chain
        for obstacle in [("TEARDROP",dict(refs=["2"])),
                         ("VIA",dict(netName="S",centerX=0,centerY=0,viaDiameter=16)),
                         ("LINE",dict(self.line,startX=60,endX=60,endY=50)),
                         ("LINE",dict(self.line,startY=16,endY=16,netName="G"))]:
            self.chain(obstacle)
            before=self.board.read_bytes()
            with self.assertRaises(ValueError):
                slide_chain(self.board,"S",["2","1","3"],8,6)
            self.assertEqual(before,self.board.read_bytes())

    def test_slide_collapse(self):
        from local_design import slide_chain
        self.chain()
        for offset in (-20,60,80):
            with self.assertRaises(ValueError):
                slide_chain(self.board,"S",["2","1","3"],offset,6)

    def via_board(self,*extra):
        self.write(("LAYER",dict(layerId=1,use=True)),("LAYER",dict(layerId=2,use=True)),
                   ("VIA",dict(netName="S",viaType="NORMAL",viaDiameter=26,holeDiameter=12,
                               centerX=-50,centerY=0)),*extra)

    def test_bridge_copper(self):
        import layer_bridge as lb
        self.via_board()
        src=self.board.with_name("orig.epcb2")
        src.write_bytes(self.board.read_bytes())
        edits=lb.bridge(self.board,"S","1",6)
        self.assertEqual([o["layerId"] for o in edits["lines"]],[1,2,1])
        self.assertEqual(len(edits["vias"]),2)
        lb.verify(src,self.board,edits)
        edits["vias"][0]["holeDiameter"]=11
        with self.assertRaises(ValueError):
            lb.verify(src,self.board,edits)

    def test_bridge_blocked(self):
        import layer_bridge as lb
        for item in [("LINE",dict(self.line,layerId=2,netName="X")),
                     ("LINE",dict(self.line,startX=60,endX=60,endY=90)),
                     ("TEARDROP",dict(refs=["1"]))]:
            self.via_board(item)
            before=self.board.read_bytes()
            with self.assertRaises(ValueError):
                lb.bridge(self.board,"S","1",6)
            self.assertEqual(before,self.board.read_bytes())

    def test_bridge_limits(self):
        from layer_bridge import budgets
        report=dict(added_vertical_mm=3,dc_delta_mohm=None)
        for limits in [(2,None),(None,5),(float("nan"),None)]:
            with self.assertRaises(ValueError):
                budgets(report,*limits)
        report["dc_delta_mohm"]=2
        budgets(report,3,2)
        self.assertEqual(len(report["limits_passed"]),2)

    def test_bridge_stack_model(self):
        import layer_bridge as lb
        self.via_board()
        edits=lb.bridge(self.board,"S","1",6)
        with self.assertRaises(ValueError):
            lb.electrical(self.board,edits,20)
        with self.board.open("a") as stream:
            for layer,z,h in [(1,1000,1),(361,1001,59),(2,9000,1)]:
                head=dict(type="LAYER_PHYS",id=json.dumps(["LAYER_PHYS",layer]))
                stream.write(json.dumps(head)+"||"+json.dumps(dict(zIndex=z,thickness=h))+"|\n")
        base=lb.electrical(self.board,edits)
        self.assertIsNone(base["dc_delta_mohm"])
        self.assertAlmostEqual(base["added_vertical_mm"],3.048)
        self.assertFalse(base["impedance_checked"])
        model=lb.electrical(self.board,edits,20)
        self.assertAlmostEqual(model["dc_delta_mohm"],2.575,places=2)
        self.assertGreater(model["dc_delta_mohm"],lb.electrical(self.board,edits,25)["dc_delta_mohm"])
        for invalid in [0,-1,float("nan"),500]:
            with self.assertRaises(ValueError):
                lb.electrical(self.board,edits,invalid)

    def test_bridge_pad_obstacle(self):
        from shapely.geometry import box
        import layer_bridge as lb
        self.via_board()
        with patch.object(lb,"pad_obstacles",return_value=[(box(10,5,110,12),0,1)]):
            with self.assertRaisesRegex(ValueError,"no clear"):
                lb.bridge(self.board,"S","1",6)
