"""Synthetic exact topology and route-order tests, no source projects."""
import argparse, pathlib, sys, unittest
from unittest.mock import patch
ap=argparse.ArgumentParser(add_help=False)
ap.add_argument('--app',default=str(pathlib.Path(__file__).resolve().parent.parent/'app'))
ap.add_argument('--deps',default=None)
args,rest=ap.parse_known_args();sys.argv=[sys.argv[0],*rest]
if args.deps:sys.path.insert(0,args.deps)
sys.path.insert(0,args.app)
import differential_cluster_layout as D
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
    import local_planner as P
finally:
    for name,stub in missing.items():
        if sys.modules.get(name) is stub:sys.modules.pop(name)


def fixture():
    parts={'U1':dict(layerId=1,pins={'v':'VDD','g':'GND','a':'A+','b':'A-','c':'B+','d':'B-'}),
           'C3':dict(layerId=1,pins={'1':'VDD','2':'GND'})}
    pairs=[]
    def connect(n,a,b):pairs.append({'net':n,'from':list(a),'to':list(b)})
    for i,(prefix,pins) in enumerate((('A',('a','b')),('B',('c','d'))),1):
        cap='C'+str(i);port='J'+str(i)
        parts[cap]=dict(layerId=1,pins={'1':prefix+'+','2':prefix+'-'})
        parts[port]=dict(layerId=1,pins={'1':'GND','2':prefix+'P','3':prefix+'N'})
        for j,(suffix,rpin,cp,jp,raw) in enumerate((('+',pins[0],'1','2',prefix+'P'),('-',pins[1],'2','3',prefix+'N')),1):
            r='R'+str((i-1)*2+j);n=prefix+suffix
            parts[r]=dict(layerId=1,pins={'1':raw,'2':n})
            connect(n,('U1',rpin),(cap,cp));connect(n,(cap,cp),(r,'2'));connect(raw,(port,jp),(r,'1'))
    connect('VDD',('U1','v'),('C3','1'));connect('GND',('U1','g'),('C3','2'))
    known={n for p in parts.values() for n in p['pins'].values()}
    peers={n:[r for r,p in parts.items() if n in p['pins'].values()] for n in known}
    m=dict(parts=parts,known=known,ground=['GND'],supply={'VDD','GND'},ports={'J1':{'kind':'vertical'},'J2':{'kind':'vertical'}},fixed={},peers=peers)
    return m,{'critical_pairs':pairs}

class Topology(unittest.TestCase):
    def test_exact_two_channels(self):
        m,p=fixture();g=D.infer(m,{},p)
        self.assertEqual(len(g['groups']),2)
        self.assertEqual(g['root'],'U1')
    def test_critical_pair_missing_declines_incomplete_group(self):
        m,p=fixture();p['critical_pairs'].pop(0)
        self.assertIsNone(D.infer(m,{},p))
    def test_foreign_peer_declines(self):
        m,p=fixture();m['peers']['A+'].append('R2')
        self.assertIsNone(D.infer(m,{},p))
    def test_side_port_declines(self):
        m,p=fixture();m['ports']['J1']['kind']='side'
        self.assertIsNone(D.infer(m,{},p))
    def test_exact_bypass_both_pins(self):
        m,p=fixture();g=D.bound_bypass(m,p)
        self.assertEqual(g,{'C3':[('1','U1','v','VDD'),('2','U1','g','GND')]})
    def test_bypass_missing_pair_not_owner(self):
        m,p=fixture();p['critical_pairs'].pop()
        self.assertEqual(D.bound_bypass(m,p),{})
    def test_bypass_wrong_actual_pin_not_owner(self):
        m,p=fixture();p['critical_pairs'][-1]['from']=['U1','a']
        self.assertEqual(D.bound_bypass(m,p),{})
    def test_same_rail_multiple_peers_not_owner(self):
        m,p=fixture();m['parts']['U1']['pins']['v2']='VDD'
        p['critical_pairs'].append({'net':'VDD','from':['U1','v2'],'to':['C3','1']})
        self.assertEqual(D.bound_bypass(m,p),{})

class SearchOrder(unittest.TestCase):
    def test_strict_first_preserves_pairs_and_source_policy(self):
        m={'refs':[],'nets':['B','A','C'],'counts':{'B':2,'A':2,'C':2}}
        def pair(n):return dict(net=n,**{'from':[n+'1','1'],'to':[n+'2','1']})
        original=[pair('C'),pair('B'),pair('A')]
        policy={'critical_pairs':original.copy(),'net_layers':{'A':[1],'B':[2],'C':[1,2]}}
        seen=[]
        def normalize(q,m):
            seen.extend(q['critical_pairs']);return q
        with patch.object(P,'normalize_policy',side_effect=normalize),patch.object(P,'branches',return_value=[]),patch.object(P,'grid',return_value=([],[({'net':'A','des':'A1','num':'1'},{'net':'A','des':'A2','num':'1'},1)])):
            out=P.solve(m,policy,attempts=1,order_strategy='restricted_first')
        self.assertEqual([p['net'] for p in seen],['A','B','C'])
        self.assertEqual(policy['critical_pairs'],original)
        self.assertEqual(out['attempts'][0]['routing_order'],'restricted_first')
    def test_unknown_order_fail_closed(self):
        with self.assertRaises(ValueError):P.solve({'refs':[],'nets':[]},{},1,order_strategy='unknown')

if __name__=='__main__':unittest.main()
