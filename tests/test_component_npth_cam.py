"""Synthetic-only mechanical NPTH negatives; no actual EDA or manufacturing proof."""
import copy,io,sys,unittest,zipfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from shapely.geometry import Point,box,LineString,Polygon
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import component_npth_cam as n

FS=b"%FSLAX45Y45*%"
def drill(label,points,slot=None):
    out=[";TYPE="+label,"M48","METRIC,LZ,0000.00000","T01C2.00000","%","G05","G90","T01"]
    for x,y in points:out.append("X%.5fY%.5f"%(x,y))
    if slot is not None:
        a,b=slot;out.append("X%.5fY%.5fG85X%.5fY%.5f"%(*a,*b))
    out.append("M30")
    return ("\n".join(out)+"\n").encode()

class NPTH(unittest.TestCase):
    def setUp(self):
        self.index=Path("synthetic.eprj3")
        self.loc={"M1":{"ref":"M1","center_mil":[5/n.MM,5/n.MM],"diameter_mil":2/n.MM,
                  "locked":True,"component_id":"mc","uid":"u","footprint":"fp","atom_id":"hole"}}
        self.outline=box(0,0,20,20);self.rows=[]
        self.raw_top=FS+b"\n;synthetic top";self.raw_bot=FS+b"\n;synthetic bottom"
        self.data={n.PTH:drill("PLATED",[(12,12)]),n.NPTH:drill("NON_PLATED",[(5,5)]),
                   n.LAYERS[1]:self.raw_top,n.LAYERS[2]:self.raw_bot}
        self.copper={1:box(7,4,10,7),2:box(4,8,6,10)}
        self.objects={r:[(True,self.copper[l])] for l,r in [(1,self.raw_top),(2,self.raw_bot)]}
        self.policy={"clearance_mil":6}
    def _archive(self):
        f=io.BytesIO()
        with zipfile.ZipFile(f,"w") as z:
            for member,raw in self.data.items():z.writestr(member,raw)
        return zipfile.ZipFile(f)
    def _run(self):
        with self._archive() as z,patch.object(n,"locator_inventory",return_value=self.loc),\
             patch.object(n,"_native_safe_bound",return_value=(Decimal("0.3"),[],[])):
            return n.verify(self.index,self.rows,self.outline,z,self.copper,SimpleNamespace(parse=lambda u:self.objects[u]),self.policy)
    def _reject(self,msg):
        with self.assertRaisesRegex(ValueError,msg):self._run()
    def test_actual_round_identity_and_both_side_clearance(self):
        p=self._run()
        self.assertEqual(p["conductive_graph_edges_from_npth"],0)
        self.assertEqual(len(p["holes"]),1)
        h=p["holes"][0];self.assertEqual(h["ref"],"M1")
        for l in ("1","2"):
            self.assertGreater(h["layers"][l]["conservative_lower_mm"],.3)
        self.assertEqual(h["layers"]["1"]["hole_edge_clearance_mm"],1.)
    def test_missing_npth_member(self):
        del self.data[n.NPTH]
        self._reject("separate actual NON_PLATED")
    def test_swapped_plating_rejected(self):
        self.data[n.NPTH]=drill("PLATED",[(5,5)])
        self._reject("NON_PLATED drill grammar")
    def test_extra_or_alias_drill_member_rejected(self):
        self.data["Drill_NPTH_Extra.xln"]=self.data[n.NPTH]
        self._reject("aliased drill member")
    def test_extra_actual_hole(self):
        self.data[n.NPTH]=drill("NON_PLATED",[(5,5),(8,8)])
        self._reject("drill count")
    def test_wrong_center(self):
        self.data[n.NPTH]=drill("NON_PLATED",[(5.1,5)])
        self._reject("wrong-size")
    def test_wrong_diameter(self):
        self.data[n.NPTH]=self.data[n.NPTH].replace(b"T01C2.00000",b"T01C2.01000")
        self._reject("wrong-size")
    def test_duplicate_drill(self):
        self.data[n.NPTH]=drill("NON_PLATED",[(5,5),(5,5)])
        self._reject("duplicate")
    def test_round_pth_overlap(self):
        self.data[n.PTH]=drill("PLATED",[(5,5)])
        self._reject("overlaps a plated round")
    def test_plated_slot_overlap(self):
        self.data[n.PTH]=drill("PLATED",[(12,12)],slot=((4,5),(6,5)))
        self._reject("overlaps a plated slot")
    def test_center_unflashed_but_copper_reaches_hole_edge(self):
        for g in (box(5.5,4.9,6.5,5.1),box(6.1,4.9,6.4,5.1),box(6.30,4.9,6.4,5.1)):
            self.copper[1]=g;self.objects[self.raw_top]=[(True,g)]
            self._reject("hole-edge copper clearance")
    def test_other_layer_failure_not_masked(self):
        g=box(5.99,5,6.5,5.1);self.copper[2]=g;self.objects[self.raw_bot]=[(True,g)]
        self._reject("layer 2")
    def test_native_outline_boundary(self):
        self.outline=box(4.5,4.5,20,20)
        self._reject("physical contour")
    def test_movable_locator_rejected(self):
        self.loc["M1"]["locked"]=False
        self._reject("working locator identity")
    def test_incomplete_copper_layer(self):
        self.copper.pop(2)
        self._reject("copper layer inventory")
    def test_composition_mismatch(self):
        self.copper[1]=box(10,10,11,11)
        self._reject("composed copper differs")
    def test_explicit_clear_contour_composes_with_positive_reserve(self):
        full=box(3,3,9,9);hole=Point(5,5).buffer(2,quad_segs=32)
        nominal=full.difference(hole)
        self.copper[1]=nominal;self.objects[self.raw_top]=[(True,full),(False,hole)]
        p=self._run();self.assertGreater(p["holes"][0]["layers"]["1"]["conservative_lower_mm"],.3)
    def test_native_padmap_requires_mechanical_identity_and_no_pad(self):
        with patch.object(n,"locator_inventory",return_value=self.loc):
            self.assertEqual(n.padmap_locators(self.index,[{"ref":"M1","id":"mc","pads":[]}]),self.loc)
            for v in ([],[{"ref":"M1","id":"other","pads":[]}],[{"ref":"M1","id":"mc","pads":[{"pin":"1"}]}]):
                with self.assertRaises(ValueError):n.padmap_locators(self.index,v)


    def test_guard_pair_uses_native_spacing_and_outward_quantization(self):
        with patch.object(n,"locator_inventory",return_value=self.loc),patch.object(n,"_native_safe_bound",return_value=(Decimal("0.3"),[],[])):
            g=n.planned_keepouts(self.index,self.rows,self.outline,self.policy,[])
        self.assertEqual({r["layer"] for r in g},{1,2})
        self.assertEqual(len(g),2)
        self.assertEqual(g[0]["bounds_mm"],g[1]["bounds_mm"])
        self.assertEqual(g[0]["geometry"],"component_npth_guard")
        self.assertTrue(all(set(r["flags"])=={"TRACK","VIA","POUR","FILL"} for r in g))
        self.assertGreaterEqual(5-g[0]["bounds_mm"][0],1.325-1e-10)
        self.assertGreaterEqual(g[0]["bounds_mm"][2]-5,1.325-1e-10)
    def test_guard_other_component_or_too_close_locators_no_overlap(self):
        with patch.object(n,"locator_inventory",return_value=self.loc),patch.object(n,"_native_safe_bound",return_value=(Decimal("0.3"),[],[])):
            with self.assertRaisesRegex(ValueError,"overlaps"):
                n.planned_keepouts(self.index,self.rows,self.outline,self.policy,[{"ref":"L1","layer":1,"bounds_mm":[4,4,6,6]}])
            bad=copy.deepcopy(self.loc["M1"]);bad["ref"]="M2";self.loc["M2"]=bad
            with self.assertRaisesRegex(ValueError,"overlaps"):
                n.planned_keepouts(self.index,self.rows,self.outline,self.policy,[])
    def test_guard_outside_physical_outline_rejected(self):
        with patch.object(n,"locator_inventory",return_value=self.loc),patch.object(n,"_native_safe_bound",return_value=(Decimal("0.3"),[],[])):
            with self.assertRaisesRegex(ValueError,"cannot fit"):
                n.planned_keepouts(self.index,self.rows,box(4,4,12,12),self.policy,[])
    def test_no_locator_leaves_existing_keepout_unchanged(self):
        old=[{"ref":"L1","layer":2,"bounds_mm":[4,4,6,6]}];copy0=copy.deepcopy(old)
        with patch.object(n,"locator_inventory",return_value={}):
            self.assertEqual(n.planned_keepouts(self.index,self.rows,self.outline,self.policy,old),[])
        self.assertEqual(old,copy0)
    def test_normal_nonempty_electrical_pins_do_not_require_locator_parser(self):
        self.assertEqual(n.locator_inventory(self.index,parts={"U1":{"pins":{"1":"PGND"}}}),{})


    def test_each_drill_container_exact_single_plating_type(self):
        # Test the main plated, non-plated and supplemental via member, not
        # merely the one file carrying the mechanical opening.
        self.data[n.VIAS]=self.data[n.PTH]
        self._run()
        original=dict(self.data)
        for key in (n.PTH,n.NPTH,n.VIAS):
            label=b";TYPE=NON_PLATED" if key==n.NPTH else b";TYPE=PLATED"
            other=b";TYPE=PLATED" if key==n.NPTH else b";TYPE=NON_PLATED"
            for m in (label,other,b"; type = PLATED",b";TYPE=UNKNOWN"):
                with self.subTest(member=key,duplicate=m):
                    self.data=dict(original)
                    self.data[key]=original[key].replace(label,label+b"\n"+m,1)
                    self._reject("TYPE identity ambiguous")
        self.data=original
    def test_each_drill_container_tool_table_unique_positive_finite(self):
        self.data[n.VIAS]=self.data[n.PTH]
        self._run()
        original=dict(self.data)
        for key in (n.PTH,n.NPTH,n.VIAS):
            for v in (b"T01C2.00000\nT01C2.00000",
                      b"T01C2.00000\nT01C1.00000",
                      b"T01C2.00000\nT1C1.00000",
                      b"T01C0.00000",b"T00C2.00000",b"T01CNaN",
                      b"T01C"+b"9"*400+b".0"):
                with self.subTest(member=key,tool=v[:40]):
                    self.data=dict(original)
                    self.data[key]=original[key].replace(b"T01C2.00000",v,1)
                    self._reject("drill tool definition")
        self.data=original
    def test_supplemental_tool_definition_after_header_rejected(self):
        self.data[n.VIAS]=self.data[n.PTH].replace(b"G90\n",b"G90\nT01C2.00000\n")
        self._reject("definition outside header")
    def test_missing_or_inexact_type_rejected(self):
        for wrong in (b";type=PLATED",b";TYPE= PLATED",b";TYPE=UNKNOWN",b""):
            with self.subTest(marker=wrong):
                old=self.data[n.PTH]
                self.data[n.PTH]=old.replace(b";TYPE=PLATED",wrong,1)
                self._reject("TYPE identity ambiguous")
                self.data[n.PTH]=old
    def test_old_plated_only_member_validates_without_locator_profile(self):
        del self.data[n.NPTH]
        with self._archive() as z:
            self.assertEqual(n.archive_members(z),{n.PTH})


    def test_each_member_complete_order_and_unique_final_m30(self):
        self.data[n.VIAS]=self.data[n.PTH]
        self._run()
        original=dict(self.data)
        edits=[
            (b"M48\n",b"M48\nM30\n"), # terminate before any holes
            (b"M48\n",b""),(b"M48\n",b"M48\nM48\n"),
            (b"G05\n",b""),(b"G05\n",b"G05\nG05\n"),
            (b"%\nG05\nG90\n",b"G90\n%\nG05\n"),
            (b"G05\nG90\n",b"G90\nG05\n"),
            (b"G05\nG90\n",b"G05\nG90\nG90\n"),
            (b"METRIC,LZ,0000.00000\n",b"METRIC,LZ,0000.00000\nMETRIC,LZ,0000.00000\n"),
            (b"M30\n",b"M30\nT01\nX15.00000Y15.00000\n"),
            (b"M30\n",b""),
            (b"T01C2.00000\n",b"T01C2.00000\n%\n")]
        for key in (n.PTH,n.NPTH,n.VIAS):
            for a,b in edits:
                with self.subTest(member=key,edit=b):
                    self.data=dict(original)
                    self.data[key]=original[key].replace(a,b,1)
                    with self.assertRaises(ValueError):self._run()
        self.data=original

    def test_documented_modes_slots_and_harmless_comments(self):
        main=drill("PLATED",[(12,12)],slot=((14,14),(15,14)))
        self.data[n.PTH]=main.replace(b"M48\n",b";general note\nM48\n\n",1)
        self.data[n.VIAS]=drill("PLATED",[(12,12)])
        proof=self._run()
        self.assertEqual(proof["main_plated_round_count"],1);self.assertEqual(proof["main_plated_slot_count"],1)

    def test_supported_plated_fs46_round_header(self):
        self.data[n.PTH]=self.data[n.PTH].replace(b"0000.00000",b"0000.000000")
        proof=self._run()
        self.assertEqual(proof["main_plated_round_count"],1)
        self.assertEqual(proof["main_plated_slot_count"],0)

if __name__=="__main__":unittest.main(verbosity=2)
