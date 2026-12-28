"""Synthetic cross-layer manufacturing graph tests. Real Gerber+drill parse,
mock native visual pad geometry only to isolate topology. Not real board evidence."""
from pathlib import Path
import argparse,copy,json,sys,tempfile,unittest,zipfile
from unittest.mock import patch
REPO=Path(__file__).resolve().parents[1]
ROOT=REPO/"tests"/".artifacts";ROOT.mkdir(exist_ok=True)
SKILL=REPO/"skills"/"pcb-schematic-layout"
MM=.0254
def gbr(side,missing=False):
    # 5,5 shared pad. Each layer has a separate route and terminal.
    prefix="%FSLAX45Y45*%\n%MOMM*%\n%LPD*%\n%ADD10C,1.40*%\n%ADD11C,0.30*%\n"
    terminal=2 if side==1 else 8
    term=f"X{terminal*100000}Y500000"
    center="X500000Y500000"
    body=f"D10*{term}D03*\n"
    if not missing:body+=f"{center}D03*D11*{term}D02*{center}D01*\n"
    return prefix+body+"M02*\n"
class ThroughHoleGraph(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="cam-graph-",dir=ROOT);self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.board=self.root/"board.epcb2"
        rows=[({"type":"DOCHEAD","id":"h"},{"docType":"PCB","uuid":"fixture"})]
        for i,l in ((1,"TOP"),(2,"BOTTOM")):
            rows.append(({"type":"LAYER","id":json.dumps(["LAYER",i])},{"use":True,"layerType":l}))
        self.board.write_text("\n".join(json.dumps(a)+"||"+json.dumps(b)+"|" for a,b in rows)+"\n",encoding="utf8")
        self.padmap=[];self.visual={"omitted":[],"missing_footprints":[],"pads":[]}
        for ref,x,l in (("J1",5,12),("R1",2,1),("R2",8,2)):
            self.padmap.append({"ref":ref,"pads":[{"pin":"1","net":"TEST","x":x/MM,"y":5/MM,"layer":l}]})
            entry={"ref":ref,"pin":"1","net":"TEST","instance":{"x":x/MM,"y":5/MM,"layer":1 if l==12 else l,"angle":0},"x":0,"y":0,"layer":l,"hole":None,"plated":False}
            if l==12:entry.update(plated=True,hole={"width":.6/MM,"height":.6/MM,"dx":0,"dy":0,"type":"ROUND"})
            self.visual["pads"].append(entry)
    def analyze(self,plated=True,drill="matching",missing=False,hole_vary=None):
        from skill_release_stage import cam_connectivity
        import skill_release_stage as module
        vis=copy.deepcopy(self.visual);vis["pads"][0]["plated"]=plated
        if hole_vary:vis["pads"][0]["hole"].update(hole_vary)
        cam=self.root/("fixture-"+str(drill)+"-"+str(missing)+".zip")
        name="PTH.drl" if drill!="npth" else "NPTH.drl"
        xy=(5.,5.) if drill!="offset" else (5.3,5.)
        diameter=.6 if drill!="diameter" else .8
        drill_data=f"M48\nMETRIC,LZ,0000.00000\nT01C{diameter:.5f}\n%\nG90\nT01\nX{xy[0]:.5f}Y{xy[1]:.5f}\nM30\n"
        with zipfile.ZipFile(cam,"w") as z:
            z.writestr("board.GTL",gbr(1));z.writestr("board.GBL",gbr(2,missing))
            z.writestr(name,drill_data)
        with patch.object(module,"read",return_value={"parts":{}}),patch.object(module,"collect_visual",return_value=(vis,{})):
            return cam_connectivity(self.board,cam,self.padmap,SKILL)
    def test_true_plated_round_hole_joins_both_layers(self):
        evidence=self.analyze()
        self.assertEqual(evidence["issues"],{})
        self.assertEqual(evidence["native_pth_expected"],1)
        self.assertEqual(evidence["actual_plated_drills"],1)
        self.assertEqual(evidence["component_pad_anchors"],3)
    def test_same_projection_nonplated_pad_never_joins(self):
        with self.assertRaises(ValueError):self.analyze(plated=False,drill="npth")
        evidence=self.analyze(drill="npth")
        self.assertIn("missing_or_ambiguous_pth",evidence["issues"])
        self.assertIn("split_nets",evidence["issues"])
    def test_misaligned_or_wrong_diameter_drill_blocks(self):
        for d in ("offset","diameter"):
            with self.subTest(drill=d):
                r=self.analyze(drill=d)
                self.assertIn("missing_or_ambiguous_pth",r["issues"])
                self.assertIn("split_nets",r["issues"])
    def test_missing_bottom_contact_blocks(self):
        r=self.analyze(missing=True)
        self.assertIn("pth_copper_missing_or_ambiguous",r["issues"])
        self.assertIn("split_nets",r["issues"])
    def test_offset_or_slot_native_hole_never_assumed_round(self):
        for f in (dict(dx=2),dict(type="SLOT",height=40)):
            with self.subTest(hole=f):
                with self.assertRaises(ValueError):self.analyze(hole_vary=f)
    def test_exact_slot_and_round_drill_inventory(self):
        from skill_release_stage import match_all_drills
        expected_round=[("A",1.,2.,.6)]
        expected_slots=[("B",((3.,4.),(4.,4.)),.5)]
        round_drills=[(1.,2.,.6)]
        slot_drills=[((4.,4.),(3.,4.),.5)]
        rm,sm=match_all_drills(expected_round,expected_slots,round_drills,slot_drills)
        self.assertEqual(set(rm),{"A"})
        self.assertEqual(set(sm),{"B"})
        for rr,ss in (([],slot_drills),(round_drills,[]),(round_drills*2,slot_drills),
                      (round_drills,slot_drills*2),(round_drills,[((4.,4.),(3.,4.),.55)]),
                      (round_drills,[((4.,4.),(3.,4.1),.5)])):
            with self.subTest(round=rr,slot=ss):
                with self.assertRaises(ValueError):match_all_drills(expected_round,expected_slots,rr,ss)
    def test_net_mismatch_rejected(self):
        self.visual["pads"][0]["net"]="OTHER"
        with self.assertRaisesRegex(ValueError,"physical pad net mismatch"):self.analyze()
    def test_same_revision_binding_and_stale_rejection(self):
        from skill_finish_exec import capture_binding
        import shutil,hashlib
        from pcb_review import inspect_project
        src=REPO/"app/examples/pair"
        copied=self.root/"source";shutil.copytree(src,copied)
        idx=copied/"pair.eprj3";_,files,board,_=inspect_project(idx)
        cam=self.root/"fixture.zip";cam.write_bytes(b"synthetic CAM byte fixture")
        sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        proof={"design_files":files,"pcb_sha256":sha(board),"gerber_sha256":sha(cam)}
        capture_binding(idx,cam,proof)
        for key in ("pcb_sha256","gerber_sha256"):
            with self.assertRaises(ValueError):capture_binding(idx,cam,dict(proof,**{key:"0"*64}))
        board.write_bytes(board.read_bytes()+b"\n")
        with self.assertRaises(ValueError):capture_binding(idx,cam,proof)

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--app",type=Path,required=True);a.add_argument("--overlay",type=Path);v=a.parse_args()
    sys.path.insert(0,str(v.app.resolve()))
    if v.overlay:sys.path.insert(0,str(v.overlay.resolve()))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ThroughHoleGraph)).wasSuccessful())
