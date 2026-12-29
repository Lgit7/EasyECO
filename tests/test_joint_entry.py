import unittest,sys,argparse
p=argparse.ArgumentParser();p.add_argument('--app',required=True);o=p.parse_args();sys.path.insert(0,o.app)
from skill_pipeline import iteration_rank,material_improvement
from joint_quality import route_quality_findings
def capture(rows,expected):
    return dict(cam={'after':dict(reference_projection=rows,power_regions=[])},post_gerber={'sha256':'hash'},candidate_binding={'p':'h'},joint_quality_expected=dict(critical_nets=expected,power_nets=[]))
def proj(L,g,near,away):
    return dict(length_mm=L,uncovered_mm=g,opposite_ground_projection_mm=L-g,near_pth_mm=near,away_from_pth_mm=away)
def rank(e,feedback=()):
    return iteration_rank([dict(stage='copper',status='needs_review',candidate='p',evidence=e,feedback=feedback)])
class Joint(unittest.TestCase):
    def test_empty_stage_entry_point(self):
        self.assertEqual(iteration_rank([dict(stage='route',status='passed')])[-2],0)
    def test_known_bad_before_unknown(self):
        known=capture({'VIN':proj(100,90,0,90)},['VIN'])
        for unknown in [capture({'VIN':proj(0,0,0,0)},['VIN']),capture({'VIN':proj(10,0,0,0)},['VIN','OUT']),capture({'VIN':proj(10,1,2,-1)},['VIN'])]:
            self.assertLess(rank(known,[dict(kind='retryable_geometry')]),rank(unknown));self.assertFalse(material_improvement(rank(unknown),rank(known)))
    def test_real_smaller_gap_improves(self):
        a=capture({'VIN':proj(100,90,0,90)},['VIN']);b=capture({'VIN':proj(100,40,0,40)},['VIN'])
        self.assertTrue(material_improvement(rank(b),rank(a)))
    def test_duplicate_attempt_no_feedback(self):
        row=dict(name='selected',errors=[],netstats={'VIN':dict(length_mm=30.,pad_center_mst_mm=10.)})
        parts={'J1':dict(pins={'1':'VIN'}),'C1':dict(pins={'1':'VIN'})};policy=dict(critical_nets=['VIN'])
        self.assertEqual(route_quality_findings(dict(attempts=[row,row],selected='selected'),policy,parts),[])
        self.assertEqual(len(route_quality_findings(dict(attempts=[row],selected='selected'),policy,parts)),1)
if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
