"""Scoped geometry-only continuation; never waives source warning or release."""
import argparse, copy, sys, unittest
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument("--app",required=True);o=p.parse_args()
sys.path.insert(0,str(Path(o.app)))
from skill_pipeline import warning_only_geometry_continuation as allowed

def fixture():
    bind={"pcb/board.epcb2":"p","sch/p1.esch2":"s"}
    rows=[dict(stage=n,status="needs_review",evidence={},output_binding=bind) for n in ("preflight","layout","route","copper","finish","release")]
    rows[0].update(status="passed",evidence={"baseline_errors":{"schematic":{"warn":1}}})
    rows[3]["evidence"]={"candidate_binding":bind,"post_gerber":{"sha256":"g"},"cam":{"after":{"reference_projection":{"N":{}}}}}
    rows[4]["evidence"]={"finish_candidate":{"native_capture":{"gerber_sha256":"f"},"candidate_binding":bind}}
    rows[5].update(status="blocked",evidence={"native_capture":{"gerber_sha256":"r","design_files":bind},"native_report":{"summary":{"schematic":{"warn":1},"unchanged_readback":True},"results":{"sch":[{"type":"warn","rule":"NETOBJECTONGRID"}]},"netlists":{"passed":True},"changed_on_open":[],"pad_map_errors":[]}})
    feedback=[dict(kind="engineering_blocker",source_stage="release",message="Native schematic findings remain; source engineering review required."),dict(kind="retryable_geometry",source_stage="copper",refs=["U1","C1"],nets=["N"],metrics={"away_from_pth_mm":1.5,"uncovered_mm":2.0,"length_mm":15.0})]
    return rows,feedback
class Continuation(unittest.TestCase):
    def test_qualified_gaps(self):
        a,b=fixture();self.assertTrue(allowed(a,b))
        b[1].update(source_stage="route",metrics={"route_length_mm":18,"pad_center_mst_mm":8});self.assertTrue(allowed(a,b))
    def test_missing_capture(self):
        a,b=fixture();a[3]["evidence"]["post_gerber"]={};self.assertFalse(allowed(a,b))
    def test_warning_changed(self):
        a,b=fixture();a[5]["evidence"]["native_report"]["summary"]["schematic"]["warn"]=2;self.assertFalse(allowed(a,b))
    def test_warning_not_grid(self):
        a,b=fixture();a[5]["evidence"]["native_report"]["results"]["sch"][0]["rule"]="PinNotConnected";self.assertFalse(allowed(a,b))
    def test_error(self):
        a,b=fixture();a[5]["evidence"]["native_report"]["summary"]["schematic"]["error"]=1;self.assertFalse(allowed(a,b))
    def test_unknown_electrical_prerequisite(self):
        a,b=fixture();b.append(dict(kind="engineering_blocker",source_stage="layout",message="missing load current"));self.assertFalse(allowed(a,b))
    def test_no_target(self):
        a,b=fixture();b[1]["refs"]=[];self.assertFalse(allowed(a,b))
    def test_terminal_only(self):
        a,b=fixture();b[1]["metrics"]["away_from_pth_mm"]=0;self.assertFalse(allowed(a,b))
    def test_nonphysical_gap(self):
        a,b=fixture();b[1]["metrics"]["away_from_pth_mm"]=3;self.assertFalse(allowed(a,b))
    def test_malformed_values(self):
        a,b=fixture();b[1]["metrics"]["length_mm"]=float("nan");self.assertFalse(allowed(a,b))
    def test_identity_changed(self):
        a,b=fixture();a[5]["evidence"]["native_report"]["changed_on_open"]=["sch"];self.assertFalse(allowed(a,b))
    def test_netlist_not_passed(self):
        a,b=fixture();a[5]["evidence"]["native_report"]["netlists"]["passed"]=False;self.assertFalse(allowed(a,b))
    def test_release_passed_not_override(self):
        a,b=fixture();a[5]["status"]="passed";self.assertFalse(allowed(a,b))
    def test_no_mutation(self):
        a,b=fixture();orig=copy.deepcopy((a,b));self.assertTrue(allowed(a,b));self.assertEqual(orig,(a,b))
if __name__=="__main__":unittest.main(argv=[sys.argv[0]],verbosity=2)
