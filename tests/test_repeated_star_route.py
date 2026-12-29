"""Synthetic regression -- no sample boards, native writes or external calls."""
import argparse, pathlib, sys, unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent
ap=argparse.ArgumentParser(add_help=False)
ap.add_argument('--app',default=str(ROOT.parent/'app'))
args,rest=ap.parse_known_args()
sys.argv=[sys.argv[0],*rest]
sys.path.insert(0,args.app)
# The public source deliberately omits third-party routing scripts. These
# synthetic tests mock grid/compile/metric operations and must not call them.
# If those optional imports are absent, install explicit raising test-only
# sentinels, never production substitutes or simulated native success.
from types import ModuleType
routing=pathlib.Path(args.app).resolve().parent/'skills'/'pcb'/'scripts'/'routing'
def sentinel(name):
    m=ModuleType(name)
    def unavailable(attr):
        if attr.startswith('__'):raise AttributeError(attr)
        raise AssertionError('synthetic test attempted optional routing tool: '+name+'.'+attr)
    m.__getattr__=unavailable
    return m
missing={n:sentinel(n) for n in ('dsn_rewrite','ses_import','route_accept') if not (routing/(n+'.py')).is_file()}
for name,stub in missing.items():
    sys.modules.setdefault(name,stub)
try:
    import local_planner as R
finally:
    for name,stub in missing.items():
        if sys.modules.get(name) is stub:sys.modules.pop(name)
import repeated_star_layout as S

def pad(ref,pin,x,y,layers=('TopLayer','BottomLayer')):
    return dict(des=ref,num=pin,net='RAIL',center=(x,y),layers=layers)

def bank(x=0,l=1):
    return {'rails':[dict(net='RAIL',layer=l,anchors=[
        dict(ref='A',pin='1',xy_mm=[x,0]),dict(ref='B',pin='1',xy_mm=[4,0])])]}

def track(x1,y1,x2,y2,layer='TopLayer'):
    return dict(net='RAIL',layer=layer,x1=x1,y1=y1,x2=x2,y2=y2,w=.25)

class AnchorTests(unittest.TestCase):
    def setUp(self):
        self.m=dict(refs=[pad('A','1',0,0),pad('B','1',4,0)],nets=['RAIL'],counts={'RAIL':2})
    def test_connected_main_path(self):
        g=R.bank_anchor_evidence(self.m,bank())
        self.assertEqual(R.bank_layer_preferences(self.m,{'net_layers':{}},g),{'RAIL':[1]})
        self.assertEqual(R.bank_anchor_screen(g,[track(0,0,2,0),track(2,0,4,0)])['failure_count'],0)
    def test_same_layer_required(self):
        g=R.bank_anchor_evidence(self.m,bank())
        for tracks in ([track(0,0,2,0),track(2,0,4,0,'BottomLayer')],[track(0,0,1,0),track(3,0,4,0)]):
            self.assertEqual(R.bank_anchor_screen(g,tracks)['failure_count'],1)
    def test_stale_bind(self):
        g=R.bank_anchor_evidence(self.m,bank(.1))
        self.assertEqual(R.bank_layer_preferences(self.m,{'net_layers':{}},g),{})
        self.assertEqual(R.bank_anchor_screen(g,[track(0,0,4,0)])['failure_count'],1)
    def test_explicit_policy_not_widened_or_reversed(self):
        g=R.bank_anchor_evidence(self.m,bank())
        self.assertEqual(R.bank_layer_preferences(self.m,{'net_layers':{'RAIL':[2]}},g),{})
    def test_duplicate_coordinate_ambiguity(self):
        self.m['refs'].append(pad('A','1',.2,0))
        g=R.bank_anchor_evidence(self.m,bank())
        self.assertEqual(len(g[0]['unbound']),1)
        self.assertEqual(R.bank_layer_preferences(self.m,{'net_layers':{}},g),{})
    def test_unbound_other_pad_blocks_strict_whole_net(self):
        self.m['refs'].append(pad('C','1',2,0,('BottomLayer',)))
        g=R.bank_anchor_evidence(self.m,bank())
        self.assertEqual(R.bank_layer_preferences(self.m,{'net_layers':{}},g),{})

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.m=dict(refs=[pad('A','1',0,0),pad('B','1',4,0)],nets=['RAIL'],counts={'RAIL':2})
    def run_mock(self,lengths,report=None):
        calls=[]
        def grid(m,q,edges,attempt):
            calls.append((attempt,q['net_layers']))
            n=lengths[attempt]
            return ([],edges[:1]) if n is None else ([{'tag':n,'xy':[(0,0),(4,0)]}],[])
        def compile(m,q):
            x=q['route_paths'][0]
            return ([dict(track(0,0,4,0),tag=x['tag'])],[])
        def metrics(m,q,t,v,nets):
            return dict(errors=[],right_angles=0,clearance_violations=[],short_segments=0,segments=1,vias=0,
                        total_length_mm=t[0]['tag'],critical_chains=[],layer_length_mm={'TopLayer':t[0]['tag']},
                        gap_violations=[],right_angle_records=[])
        def normalize(p,m):
            return dict(p,net_layers=dict(p.get('net_layers',{})),clearance_mil=8)
        with patch.object(R,'grid',side_effect=grid),patch.object(R,'compile_paths',side_effect=compile),patch.object(R,'metrics',side_effect=metrics),patch.object(R,'normalize_policy',side_effect=normalize),patch.object(R,'polish',side_effect=lambda m,q,p:p):
            out=R.solve(self.m,dict(critical_pairs=[]),attempts=len(lengths),bank_report=report)
        return out,calls
    def test_first_valid_not_final(self):
        out,calls=self.run_mock([20,10])
        self.assertEqual(out['attempts'][-1]['total_length_mm'],10)
        self.assertEqual(out['paths'][0]['tag'],10)
        self.assertEqual(len(calls),2)
    def test_keep_better_first_stats(self):
        out,_=self.run_mock([10,20])
        self.assertEqual(out['attempt_order'],[1,2])
        self.assertEqual(out['attempts'][-1]['round'],1)
        self.assertEqual(out['paths'][0]['tag'],10)
    def test_failed_restriction_preserves_valid(self):
        out,calls=self.run_mock([10,None],bank())
        self.assertEqual(calls[0][1],{})
        self.assertEqual(calls[1][1],{'RAIL':[1]})
        self.assertEqual(out['attempts'][-1]['round'],1)
        self.assertEqual(out['bank_anchor_screen']['failure_count'],0)
    def test_no_restriction_before_baseline(self):
        out,calls=self.run_mock([None,None,10],bank())
        self.assertTrue(all(not z for _,z in calls))
        self.assertEqual(out['attempts'][-1]['round'],3)

def fixture():
    parts={}
    for i,tag in enumerate(('A','B'),1):
        parts['U'+str(i)]=dict(layerId=1,pins={'1':tag+'1','2':tag+'2','3':'VCC','4':'GND'})
        parts['J'+str(i)]=dict(layerId=1,pins={'1':tag+'1','2':tag+'2','3':'GND'})
        parts['R'+str(i)]=dict(layerId=1,pins={'1':tag+'1','2':'GND'})
        parts['C'+str(i)]=dict(layerId=1,pins={'1':'VCC','2':'GND'})
    return dict(parts=parts,known={'A1','A2','B1','B2','VCC','GND'},supply={'VCC','GND'},ground=['GND'],
                fixed={},ports={r:{'kind':'vertical'} for r in parts if r[0]=='J'},
                visual={'footprint_bindings':{r:r[0] for r in parts}},
                o={r:{0:{}} for r in parts},
                repeat_material={r:{'Manufacturer':'Synthetic','Manufacturer Part':r[0]+'_exact','Value':'1' if r[0] in 'RC' else None} for r in parts})
class StarTests(unittest.TestCase):
    def test_exact_repeated_graph(self):
        m=fixture();g=S.infer(m,{})
        self.assertIsNotNone(g)
        self.assertEqual([set(x.values()) for x in g['lanes']],[{'U1','J1','R1','C1'},{'U2','J2','R2','C2'}])
        pos={'U1':(0,0,0),'J1':(10,0,0),'R1':(0,-10,0),'C1':(0,10,0),'U2':(100,0,0),'J2':(110,0,0),'R2':(100,-10,0),'C2':(100,10,0)}
        self.assertEqual(S.measure(m,pos,g)['penalty_mm'],0)
        pos['R2']=(105,-10,0)
        self.assertGreater(S.measure(m,pos,g)['penalty_mm'],0)
    def test_cross_subgraph_declines(self):
        m=fixture();m['parts']['J1']['pins']['1']='B1'
        self.assertIsNone(S.infer(m,{}))
    def test_same_footprint_different_mpn_declines(self):
        m=fixture();m['repeat_material']['U2']['Manufacturer Part']='different'
        self.assertIsNone(S.infer(m,{}))
    def test_shared_caps_different_value_not_interchangeable(self):
        m=fixture();m['repeat_material']['C2']['Value']='10'
        g=S.infer(m,{})
        self.assertIsNotNone(g)
        self.assertTrue(all(not r.startswith('C') for q in g['lanes'] for r in q.values()))
    def test_unknown_material_declines(self):
        m=fixture();m['repeat_material']['R2']['Manufacturer Part']=''
        self.assertIsNone(S.infer(m,{}))
    def test_side_port_declines(self):
        m=fixture();m['ports']['J1']['kind']='side'
        self.assertIsNone(S.infer(m,{}))
    def test_fixed_board_geometry_declines(self):
        m=fixture();m['fixed']['U1']=(0,0,0)
        self.assertIsNone(S.infer(m,{}))
class FingerprintDependencies(unittest.TestCase):
    def test_route_helpers_change_or_disable_repeat_key(self):
        import skill_pipeline as sp, importlib.util, hashlib
        from types import SimpleNamespace
        def spec(n): return SimpleNamespace(origin=n+'.py')
        def sha(p): return hashlib.sha256(p.name.encode()).hexdigest()
        for module in ('power_corridor','repeated_star_layout'):
            with self.subTest(module=module):
                with patch.object(importlib.util,'find_spec',side_effect=spec):
                    with patch.object(sp,'file_sha',side_effect=sha): a=sp.copper_repeat_engine_sha256()
                    with patch.object(sp,'file_sha',side_effect=lambda p:'9'*64 if p.name==module+'.py' else sha(p)): b=sp.copper_repeat_engine_sha256()
                self.assertIsNotNone(a); self.assertIsNotNone(b); self.assertNotEqual(a,b)
                with patch.object(importlib.util,'find_spec',side_effect=lambda n: None if n==module else spec(n)), patch.object(sp,'file_sha',side_effect=sha):
                    self.assertIsNone(sp.copper_repeat_engine_sha256())

if __name__=='__main__':
    unittest.main()
