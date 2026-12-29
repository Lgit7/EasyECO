import unittest,sys
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str((root/'app') if (root/'app').is_dir() else (root.parent/'app')))
import power_corridor as C
import skill_layout_stage as S
def pad(r,n,x,y,layers=(1,2),pin='1'):
    return {'ref':r,'pin':pin,'net':n,'xy':(x,y),'box':(x-2,y-2,x+2,y+2),'layers':layers}
def pair(a,b,n='N'):
    return {'net':n,'from':[a,'1'],'to':[b,'1'],'mandatory':True,'weight':5}
class Tests(unittest.TestCase):
    def setUp(self):
        self.pads=[pad('A','N',20,50),pad('B','N',80,50),pad('C','X',50,50,(1,))]
        self.frame=(0,0,100,100)
        self.pairs=[pair('A','B')]
        self.rules={'width_mil':3,'clearance_mil':3}
    def test_layer_policy(self):
        a=C.screen(self.pads,self.frame,self.pairs,self.rules)
        self.assertEqual(a['rows'][0]['layer'],2)
        b=C.screen(self.pads,self.frame,self.pairs,dict(self.rules,net_layers={'N':[1]}))
        self.assertEqual(b['missing_count'],1)
        self.assertFalse(b['native_verified'])
    def test_layer_keepout(self):
        self.assertEqual(C.screen(self.pads,self.frame,self.pairs,self.rules,{2:[(40,20,60,80)]})['missing_count'],1)
        self.assertEqual(C.screen(self.pads,self.frame,self.pairs,self.rules,{1:[(40,20,60,80)]})['missing_count'],0)
    def test_actual_probe_uses_allowed_layer(self):
        x=S.probe(self.pads,self.frame,self.pairs,3,3,[],net_layers={'N':[1]})
        self.assertTrue(x[0]['status']!='geometry_trial' or x[0]['layer']==1)
        x=S.probe(self.pads,self.frame,self.pairs,3,3,[],net_layers={'N':[2]},layer_keepouts={2:[(40,0,60,100)]})
        self.assertNotEqual(x[0]['status'],'geometry_trial')
    def test_duplicate_endpoint(self):
        self.assertEqual(C.screen(self.pads+[pad('A','N',25,45)],self.frame,self.pairs,self.rules)['rows'][0]['status'],'ambiguous_or_missing_endpoint')
        self.assertEqual(S.probe(self.pads+[pad('A','N',25,45)],self.frame,self.pairs,3,3,[])[0]['status'],'ambiguous_or_missing_endpoint')
        self.assertEqual(S.probe(self.pads,self.frame,[pair('C','B')],3,3,[])[0]['status'],'ambiguous_or_missing_endpoint')
    def test_invalid_global_layer_policy(self):
        with self.assertRaises(ValueError):C.screen(self.pads,self.frame,self.pairs,dict(self.rules,route_layers=[3]))

    def test_other_width(self):
        a=[pad('A','N',20,50),pad('B','N',80,50),pad('C','X',50,60,(1,2))]
        self.assertEqual(C.screen(a,self.frame,self.pairs,self.rules)['missing_count'],0)
        self.assertEqual(C.screen(a,self.frame,self.pairs,dict(self.rules,widths={'N':12}))['missing_count'],1)
    def test_foreign_reservation(self):
        a=[pad('A','N',20,50,(1,)),pad('B','N',80,50,(1,)),pad('C','X',50,20,(1,)),pad('D','X',50,80,(1,))]
        self.assertEqual(C.screen(a,self.frame,[pair('A','B'),pair('C','D','X')],self.rules)['missing_count'],1)
    def test_pour_only_not_track(self):
        def item(flags):return dict(ref='L',layers=[2],flags=flags,margin_mm=0.0,rationale='test',evidence='fixture')
        m={'o':{'L':{0:{'box':(-4,-3,4,3),'padbox':(-4,-3,4,3),'pads':[]}}}}
        self.assertEqual(C.layer_keepouts(m,{'L':(45,50,0)},{'keepout_plan':[item(['POUR'])]})[2],[])
        self.assertEqual(C.layer_keepouts(m,{'L':(45,50,0)},{'keepout_plan':[item(['TRACK'])]})[2],[(41,47,49,53)])
if __name__=='__main__':unittest.main(verbosity=2)
