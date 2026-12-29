import copy, json, pathlib, sys, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
from joint_quality import copper_score, copper_rank, route_quality_findings

class TestQuality(unittest.TestCase):
    def evidence(self): return {'cam':{'after':{'reference_projection':{'FB':dict(length_mm=10,opposite_ground_projection_mm=8,uncovered_mm=2)}}},'candidate_binding':{'pcb':'x'},'post_gerber':{'sha256':'xxx'}}
    def test_gap(self): self.assertGreater(copper_score(self.evidence()),0)
    def test_zero(self):
        e=self.evidence();e['cam']['after']['reference_projection']['FB'].update(length_mm=0,opposite_ground_projection_mm=0,uncovered_mm=0)
        self.assertGreater(copper_score(e), copper_score(self.evidence()))
    def test_bad(self):
        e=self.evidence();e['cam']['after']['reference_projection']['FB'].update(uncovered_mm=-1)
        self.assertGreater(copper_score(e), copper_score(self.evidence()))
    def test_stale(self):
        e=self.evidence();e.pop('post_gerber');self.assertIsNone(copper_score(e))
    def test_gap_not_waived(self):
        e=self.evidence();x=e['cam']['after']['reference_projection']['FB'];x['near_pth_mm']=2;x['away_from_pth_mm']=0
        self.assertEqual(copper_score(e),copper_score(self.evidence()))
    def test_unknown_worse_than_any_actual_gap(self):
        e=self.evidence(); x=e["cam"]["after"]["reference_projection"]["FB"];x.update(length_mm=1000,opposite_ground_projection_mm=0,uncovered_mm=1000)
        bad=self.evidence();bad["cam"]["after"]["reference_projection"]["FB"].update(length_mm=0,opposite_ground_projection_mm=0,uncovered_mm=0)
        self.assertLess(copper_rank(e),copper_rank(bad))
    def test_missing_expected_nets(self):
        e=self.evidence();e["joint_quality_expected"]={"critical_nets":["FB","SW"],"power_nets":["VIN"]}
        self.assertEqual(copper_rank(e)[0],2)
    def test_bad_terminal_gap(self):
        e=self.evidence();e["cam"]["after"]["reference_projection"]["FB"].update(near_pth_mm=3,away_from_pth_mm=-1)
        self.assertEqual(copper_rank(e)[0],1)
    def test_detour(self):
        e={'attempts':[{'name':'a','errors':[],'netstats':{'A':dict(length_mm=12,pad_center_mst_mm=5),'GND':dict(length_mm=42,pad_center_mst_mm=1)}}], 'selected':'a'}
        policy={'ground_nets':['GND'],'critical_nets':['A','GND']};parts={'D1':{'pins':{'1':'A'}},'C1':{'pins':{'1':'A'}}}
        r=route_quality_findings(e,policy,parts);self.assertEqual(len(r),1);self.assertEqual(r[0]['refs'],['C1','D1'])
        e["attempts"].append(dict(e["attempts"][0]));self.assertFalse(route_quality_findings(e,policy,parts));e["attempts"].pop()
        e['attempts'][0]['errors']=['blocked'];self.assertFalse(route_quality_findings(e,policy,parts))

if __name__=='__main__':unittest.main()
