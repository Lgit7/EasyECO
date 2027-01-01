import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import joint_rail_feedback as J

def rail(n,x=0,compact=True):
    return dict(net=n,layer=1,strategy='convex_anchor_bank' if compact else 'span_corridor',
        bank_geometry_supported=True,area_to_mst_corridor=1.2,anchors=[dict(ref=n+'A',pin='1'),dict(ref=n+'B',pin='1')],
        boundary_mm=[[x,1.],[x+1.,1.],[x+1.,2.],[x,2.],[x,1.]])
def plan(r):
    return dict(net=r['net'],layer=r['layer'],anchors=[[x['ref'],x['pin']] for x in r['anchors']])
def report(a=None,b=None,conflicts=None):
    rows=[a or rail('A'),b or rail('B',3,False)]; out=dict(rails=rows,conflicts=conflicts or [])
    out['joint_rail_objective']=J.layout_objective(out,[plan(r) for r in rows]);return out
def line(net,layer,x=0.5):
    return ('LINE','x',dict(netName=net,layerId=layer,startX=x/J.MM,endX=x/J.MM,startY=.9/J.MM,endY=2.1/J.MM,width=.1/J.MM))
def via(net,x=0.5):
    return ('VIA','v',dict(netName=net,centerX=x/J.MM,centerY=1.4/J.MM,viaDiameter=.3/J.MM))
def measured(native,rep=None):
    return J.measured_route(rep or report(),native,.15,'1'*64,'2'*64)

class JointRail(unittest.TestCase):
    def test_single_and_quick_not_authority(self):
        self.assertIsNone(J.layout_objective({},[plan(rail('A'))]));self.assertIsNone(J.route_constraints({}))
        self.assertIsNone(J.measured_route({},[],.15,'1'*64,'2'*64))
    def test_corridor_is_not_compact(self):
        q=report();self.assertEqual(J.rank(q),(1,0,0))
        rr=J.route_constraints(q)['rails'];self.assertTrue(rr[0]['proposed_boundary_mm']);self.assertEqual(rr[1]['proposed_boundary_mm'],[])
    def test_mismatched_coverage_rejected(self):
        a=rail('A');b=rail('B',3);self.assertRaises(ValueError,J.layout_objective,dict(rails=[a,a]),[plan(a),plan(b)])
    def test_option_prefers_feasible_compact_only_in_multirail(self):
        corridor=(1,'span_corridor',True,None,dict(area_to_mst_corridor=1))
        compact=(3,'rectangular_anchor_bank',True,None,dict(area_to_mst_corridor=1.2))
        huge=(3,'rectangular_anchor_bank',True,None,dict(area_to_mst_corridor=3.0))
        self.assertLess(J.option_order(compact,True),J.option_order(corridor,True))
        self.assertLess(J.option_order(corridor,False),J.option_order(compact,False))
        self.assertLess(J.option_order(corridor,True),J.option_order(huge,True))
    def test_conflict_area_only_after_counts(self):
        a=dict(nets=['A','B'],layer=1,clearance_overlap_mm2=.33)
        self.assertLess(J.rank(report(conflicts=[a])),J.rank(report(conflicts=[dict(a,clearance_overlap_mm2=.78)])))
    def test_same_net_and_other_layer_excluded_foreign_vias_included(self):
        q=measured([line('A',1),line('Z',2),via('A'),via('X')])
        self.assertEqual([x['net'] for x in q['rails'][0]['foreign_intrusions']],['X'])
        self.assertTrue(q['rails'][0]['union_intrusion_mm2']>0)
        self.assertEqual(q['saved_route_pcb_sha256'],'2'*64)
    def test_guard_reaches_beyond_trace_copper(self):
        q=measured([line('X',1,1.14)])
        self.assertGreater(q['rails'][0]['union_intrusion_mm2'],0)
        self.assertEqual(measured([line('X',1,1.4)])['rails'][0]['foreign_intrusions'],[])
    def test_duplicate_shapes_not_double_counted(self):
        base=measured([line('X',1)])['rails'][0]['union_intrusion_mm2']
        self.assertEqual(measured([line('X',1),line('X',1)])['rails'][0]['union_intrusion_mm2'],base)
    def test_unsupported_copper_marked_not_certified(self):
        q=measured([('ARC','id',dict(layerId=1,netName='C'))])
        self.assertEqual(q['rails'][0]['unsupported_foreign_primitives'],['ARC'])
        self.assertIn('no native',q['scope']);self.assertNotIn('accepted',q)
    def test_unsupported_foreign_poly_becomes_explicit_unknown_not_collision(self):
        rows=[('POLY','c',dict(layerId=1,netName='C',polyType='COPPER')),
              ('POLY','g',dict(layerId=1,netName='C',polyType='GRAPHICAL')),
              ('FILL','self',dict(layerId=1,netName='A')),('ARC','opposite',dict(layerId=2,netName='X'))]
        q=measured(rows); findings=J.route_findings(q,{'A','B','C','X'})
        self.assertEqual(q['rails'][0]['unsupported_foreign_primitives'],['POLY'])
        self.assertEqual(q['rails'][0]['foreign_intrusions'],[])
        self.assertEqual(findings[0]['kind'],'evidence_blocker')
        self.assertTrue('unknown' in findings[0]['message'])
    def test_overbroad_or_unbound_footprint_cannot_be_reported_as_compact(self):
        for ratio in (3.5,None,float('nan')):
            a=dict(rail('A'),area_to_mst_corridor=ratio)
            self.assertFalse(report(a)['joint_rail_objective']['rails'][0]['compact_proposed'])
        raw=dict(rails=[rail('A'),rail('B',3)])
        bad=dict(plan(rail('A')),anchors=[['X','1'],['Y','1']])
        rr=J.layout_objective(raw,[bad,plan(rail('B',3))])['rails'][0]
        self.assertFalse(rr['compact_proposed']);self.assertEqual(rr['pins'],bad['anchors'])
    def test_route_feedback_tied_to_exact_anchors(self):
        q=measured([line('X',1)])
        z=J.route_findings(q,{'X','A','B'});self.assertEqual(len(z),2)
        self.assertEqual(z[0]['refs'],['AA','AB']);self.assertEqual(z[0]['nets'],['A','X']);self.assertIn('bounds_mm',z[0]['metrics']['foreign_intrusions'][0])
        self.assertIn('No compact',z[1]['message'])
    def test_failed_actual_promotion_only_exact_rails(self):
        aa,bb=rail('A'),rail('B',3);plans=[plan(aa),plan(bb)]
        proof=[dict(r,strategy='routed_corridor',bank_realization=dict(accepted=False,reason='blocked by foreign route')) for r in (aa,bb)]
        self.assertEqual(len(J.copper_findings(proof,plans)),2)
        self.assertEqual(J.copper_findings(proof[:1],plans),[])
        self.assertEqual(J.copper_findings([proof[0],proof[0]],plans),[])
        pp=[dict(proof[0],bank_realization=dict(accepted=True)),proof[1]]
        self.assertEqual(len(J.copper_findings(pp,plans)),1)
    def test_pipeline_copper_feedback_cannot_replace_execution_error(self):
        from skill_pipeline import measured_stage_feedback
        aa,bb=rail('A'),rail('B',3);plans=[plan(aa),plan(bb)]
        evidence={'power_proof':[dict(r,bank_realization=dict(accepted=False,reason='shape'),strategy='corridor') for r in (aa,bb)]}
        r=dict(status='blocked',issues=['native action failed'])
        measured_stage_feedback('copper',r,evidence,dict(power_copper_plan=plans),{})
        self.assertEqual(r['status'],'blocked');self.assertIn('native action failed',r['issues'])
        self.assertEqual([a['kind'] for a in r['feedback']],['evidence_blocker','retryable_geometry','retryable_geometry'])
        self.assertEqual(evidence['joint_copper_bank_findings'],r['feedback'][1:])

if __name__=='__main__':unittest.main()
