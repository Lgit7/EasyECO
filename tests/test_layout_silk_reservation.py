import unittest
from shapely.geometry import box
from layout_silk_reservation import inventory,slots,text_size,ranking,CLEAR,ADVANTAGE,prior_focus,focus_refs
class TestPlanning(unittest.TestCase):
    def text(self,txt):
        return dict(ref=txt,text=txt,key='Designator',id='id_'+txt,layer=3,size=45,stroke_width=6,font_family='default',origin='LEFT_BOTTOM',mirror=False)
    def test_inventory_and_font(self):
        inv=inventory(dict(parts={'A12':{'layerId':1},'H1':{'layerId':1}},
          mechanical_locators={'H1':{}},visual={'texts':[self.text('A12')]}))
        self.assertEqual(inv['mechanical_invisible'],['H1'])
        self.assertEqual(inv['requirements']['A12']['reservation_mm'],[2.5,1.2])
        self.assertEqual(text_size(self.text('A1')),(1.8,1.2))
        self.assertIsNone(text_size(dict(self.text('A12'),font_family='unknown')))
    def test_crowding_distinction_and_nonoverlap(self):
        req={r:dict(ref=r,layer=3,reservation_mm=[2.5,1.2]) for r in ['A','B']}
        outline=box(0,0,10,10)
        bodies={'A':box(2,2,3,3),'B':box(7,7,8,8)}
        sparse=slots(bodies,{3:[],4:[]},outline,req)
        self.assertEqual(sparse['reserved_count'],2)
        self.assertGreaterEqual(box(*sparse['reservations']['A']['rectangle_mm']).distance(box(*sparse['reservations']['B']['rectangle_mm'])),CLEAR-1e-8)
        dense=slots({'A':box(2,2,3,3),'B':box(3.1,2,4.1,3)}, {3:[box(0,0,10,1.9),box(0,3.1,10,10),box(0,1.9,1.9,3.1),box(4.2,1.9,10,3.1)],4:[]},outline,req)
        self.assertEqual(dense['reserved_count'],0);self.assertLess(ranking({'silk_reservations':dict(sparse,unsupported=[])}),ranking({'silk_reservations':dict(dense,unsupported=[])}))
        self.assertTrue(dense['provisional_only']);self.assertFalse(dense['manufacturing_approval'])
    def test_only_known_targets_priority(self):
        q={'prior_actual_route_and_rejection':{'actual_copper_and_held_finish':{'independent_standalone_finish':{'label_diagnostic':{'preview_window_suspects':[{'ref':'A12','overlap_mm2':.2},{'ref':'B1','overlap_mm2':0}]}}}}}
        self.assertEqual(prior_focus(q),{'A12'})
        self.assertEqual(focus_refs([{'source_stage':'finish','message':'silk collision','refs':['C12']},{'source_stage':'route','message':'silk mentioned','refs':['Q1']}]),{'C12'})
        a={'silk_reservations':{'blocked':[{}]*5,'prior_target_misses':[]}}
        b={'silk_reservations':{'blocked':[{}]*2,'prior_target_misses':['A12']}}
        self.assertLess(ranking(a),ranking(b))
    def test_missing_and_unsupported_not_rewarded(self):
        real={'silk_reservations':{'blocked':[{}]*2,'prior_target_misses':['A12'],'prior_known_targets':['A12'],'requested_count':2}}
        for row in ({},{'silk_reservations':{'blocked':[],'unsupported':['missing']}},{'silk_reservations':{'blocked':[],'planning_error':True}}):
            self.assertGreater(ranking(row),ranking(real))
        unknown={'silk_reservations':{'blocked':[], 'unsupported':['unknown text A12'],'requested_count':1,'prior_target_unknown':['A12'],'prior_known_targets':[]}}
        self.assertEqual(ranking(unknown),(1,1))
        unbound={'silk_reservations':{'blocked':[], 'unsupported':['unknown mask geometry'],'requested_count':2,'prior_target_misses':[],'prior_known_targets':['A12']}}
        self.assertEqual(ranking(unbound),(1,1))
    def test_owner_distance_and_board(self):
        own=box(.3,.3,1.3,1.3);other=box(2,2,3,3);outline=box(0,0,7,7)
        report=slots({'A':own,'B':other},{3:[],4:[]},outline,{'A':dict(ref='A',layer=3,reservation_mm=[1.8,1.2])})
        self.assertEqual(report['reserved_count'],1)
        shape=box(*report['reservations']['A']['rectangle_mm'])
        self.assertTrue(outline.buffer(-CLEAR).covers(shape));self.assertGreaterEqual(shape.distance(other)-shape.distance(own),ADVANTAGE-1e-8)
if __name__=='__main__':unittest.main()
