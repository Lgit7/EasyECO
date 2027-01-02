import unittest,tempfile,json,pathlib,hashlib
from shapely.geometry import box
from finish_reserved_silk import slot_shapes,admissible,unique_matches,glyph_ids,report_chain
class ReservationTests(unittest.TestCase):
 def test_slot_owner_and_round_margin(self):
    r={'reservations':{'A':dict(layer=3,angle_deg=90,rectangle_mm=[1,1,2.2,4.3])}}
    self.assertEqual(set(slot_shapes(r,{'A':{}},set(),box(0,0,10,10))),{'A'})
    for labels,mechanical,bound in [({},set(),box(0,0,10,10)),({'A':{}},{'A'},box(0,0,10,10)),({'A':{}},set(),box(1,1,10,10))]:
     with self.assertRaises(ValueError):slot_shapes(r,labels,mechanical,bound)
 def test_collision_slots(self):
    r={'reservations':{k:dict(layer=3,angle_deg=0,rectangle_mm=[2,2,4,4]) for k in ['A','B']}}
    with self.assertRaisesRegex(ValueError,'overlapping'):slot_shapes(r,{'A':{},'B':{}},set(),box(0,0,10,10))
 def test_owner_and_mask(self):
    q=dict(mask_mm=.2,fixed_mm=.2,peer_mm=.2,board_mm=.2,owner_edge_mm=.3,other_edge_mm=.5,owner_center_mm=.6,other_center_mm=.8)
    self.assertTrue(admissible(q))
    for k,v in [('mask_mm',.1),('fixed_mm',.1),('peer_mm',.1),('board_mm',.1),('owner_edge_mm',1.3),('other_edge_mm',.31),('other_center_mm',.65)]:
     self.assertFalse(admissible(dict(q,**{k:v})))
 def test_unambiguous_matches_and_forgery(self):
    a=[(0,0),(100,100)];b=[(50,0),(200,200)]
    self.assertEqual(unique_matches([a],[b,a]),[1])
    for t,p in [([a],[a,a]),([a],[b]),([a,a],[a])]:
     with self.assertRaises(ValueError):unique_matches(t,p)
    seen={'groups':{('A',):[0],('A','B'):[1]}}
    with self.assertRaisesRegex(ValueError,'ambiguous current'):glyph_ids(seen,'A')
 def test_report_bad_binding(self):
    previous=[{'stage':'layout','output_binding':{'a':'1'}},{'stage':'route','input_binding':{'a':'9'}},{'stage':'copper'}]
    with self.assertRaisesRegex(ValueError,'stage chain'):report_chain(previous,None,{})
    with tempfile.TemporaryDirectory() as td:
     p=pathlib.Path(td)/'r.json';p.write_text('{"stage":"layout"}',encoding='utf8')
     with self.assertRaisesRegex(ValueError,'stale stage report'):report_chain([],{'reports':[{'path':str(p),'sha256':'0'*64}]*3},{})
if __name__=='__main__':unittest.main()
