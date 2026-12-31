import copy,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'app'))
from power_topology import infer
from power_device_roles import PROFILE,symbol_pin_names
from power_pin_contract import contract
from pathlib import Path
import tempfile,json

def model():
    parts={}
    def add(r,p):parts[r]={'pins':p}
    add('U8',{'1':'feedback','2':'enable','3':'PGND','4':'rail-in','5':'switch-edge','6':'drive-cap'})
    for r,p in [('L1',{'1':'rail-out','2':'switch-edge'}),('C1',{'1':'PGND','2':'rail-in'}),('C2',{'1':'PGND','2':'rail-in'}),('C3',{'1':'switch-edge','2':'drive-cap'}),('C4',{'1':'rail-out','2':'PGND'}),('C5',{'1':'rail-out','2':'PGND'}),('R1',{'1':'feedback','2':'rail-out'}),('R2',{'1':'PGND','2':'feedback'}),('R3',{'1':'rail-in','2':'enable'})]:add(r,p)
    add('U2',{'1':'PGND','2':'3v3','3':'rail-out','4':'3v3'});add('C7',{'1':'3v3','2':'PGND'});add('C8',{'1':'3v3','2':'PGND'})
    known=set(n for z in parts.values() for n in z['pins'].values())
    ref={'circuit':{'U8':[{'attributes':{'Manufacturer Part':'SY8156IADC'},'native_symbol_pin_names':dict(PROFILE['pins'])}], 'U2':[{'attributes':{'Manufacturer Part':'AMS1117-3.3'}}]}}
    o={r:{0:{'pads':[dict(pin=p,net=n,xy=(1 if i else -1,0),layers=(1,)) for i,(p,n) in enumerate(z['pins'].items())],'box':(-2,-2,2,2)}} for r,z in parts.items()}
    fp={r:'in' if r in ('C1','C2') else 'bout' if r in ('C4','C5') else 'lout' if r in ('C7','C8') else r for r in parts}
    return dict(parts=parts,known=known,ground=['PGND'],reference=ref,o=o,visual={'footprint_bindings':fp})

class Test(unittest.TestCase):
    def sync(self,m):return [s for s in infer(m)['stages'] if s.get('rectifier_mode')=='synchronous_internal']
    def test_roles_ground_shared_supply(self):
        m=model();t=infer(m);s=self.sync(m)[0];self.assertFalse(t['blockers']);self.assertEqual(s['ground_net'],'PGND');self.assertEqual(s['output_net'],'rail-out');self.assertIsNone(s['catch_diode']);self.assertEqual(s['controller_pin_roles']['LX'],'5')
        def q(role):return next(p for p in t['pairs'] if p['role']==role)
        self.assertEqual(q('input_hf_supply')['from'],['U8','4']);self.assertEqual(q('input_hf_return')['from'],['U8','3']);self.assertEqual(q('bootstrap')['from'],['U8','6']);self.assertEqual(q('bootstrap_switch')['from'],['U8','5']);self.assertEqual(q('switch_inductor')['from'],['U8','5']);self.assertEqual(q('output_hf_return')['from'],['U8','3']);self.assertEqual(q('feedback_upper')['from'],['U8','1'])
        self.assertFalse(any('catch' in x['role'] for x in t['pairs']));self.assertEqual(next(s0 for s0 in t['stages'] if s0['kind']=='ldo_graph')['input_net'],'rail-out')
        self.assertFalse(any('separate nets' in c['message'] for c in t['cautions']))
    def test_unknown_model_not_sync(self):
        m=model();m['reference']['circuit']['U8'][0]['attributes']['Manufacturer Part']='SY8156IADC-unknown';self.assertFalse(self.sync(m))
    def test_known_missing_pin_names_block(self):
        m=model();del m['reference']['circuit']['U8'][0]['native_symbol_pin_names'];self.assertFalse(self.sync(m));self.assertTrue(infer(m)['blockers'])
    def test_wrong_role_block(self):
        m=model();m['reference']['circuit']['U8'][0]['native_symbol_pin_names']['1']='LX';self.assertFalse(self.sync(m));self.assertTrue(infer(m)['blockers'])
    def test_wrong_ground(self):
        m=model();m['ground']=['rail-in'];self.assertFalse(self.sync(m));self.assertTrue(infer(m)['blockers'])
    def test_wrong_native_net_ownership(self):
        m=model();p=m['parts']['U8']['pins'];p['1'],p['5']=p['5'],p['1'];self.assertFalse(self.sync(m))
    def test_no_inductor(self):
        m=model();del m['parts']['L1'];self.assertFalse(self.sync(m));self.assertTrue(infer(m)['blockers'])
    def test_duplicate_inductor(self):
        m=model();m['parts']['L9']=copy.deepcopy(m['parts']['L1']);self.assertFalse(self.sync(m))
    def test_duplicate_bootstrap(self):
        m=model();m['parts']['C9']=copy.deepcopy(m['parts']['C3']);self.assertFalse(self.sync(m))
    def test_duplicate_feedback_upper(self):
        m=model();m['parts']['R9']=copy.deepcopy(m['parts']['R1']);self.assertFalse(self.sync(m))
    def test_external_catch_conflict_is_not_silently_ignored(self):
        m=model();m['parts']['D1']={'pins':{'1':'switch-edge','2':'PGND'}};self.assertFalse(self.sync(m));self.assertTrue(infer(m)['blockers'])
    def test_second_unqualified_inductor_still_ambiguous(self):
        m=model();m['parts']['L9']={'pins':{'1':'switch-edge','2':'enable'}};self.assertFalse(self.sync(m))
    def test_extra_bootstrap_load_is_not_hidden(self):
        m=model();m['parts']['R9']={'pins':{'1':'drive-cap','2':'PGND'}};self.assertFalse(self.sync(m))
    def test_extra_feedback_rc_branch_is_not_guessed(self):
        m=model();m['parts']['R9']={'pins':{'1':'feedback','2':'enable'}};self.assertFalse(self.sync(m))
    def test_explicit_feedforward_topology_not_dropped(self):
        m=model();m['parts']['C9']={'pins':{'1':'feedback','2':'rail-out'}};self.assertEqual(1,len(self.sync(m)))
    def test_vendor_alias(self):
        m=model();m['reference']['circuit']['U8'][0]['attributes']['Manufacturer Part']='SY21197ADC';self.assertEqual(1,len(self.sync(m)))
    def test_mixed_multi_instance_ambiguity(self):
        m=model();m['reference']['circuit']['U8'].append(copy.deepcopy(m['reference']['circuit']['U8'][0]));self.assertFalse(self.sync(m))
    def test_explicit_shared_bank_not_duplicate_or_assumed(self):
        m=model();m['power_topology']=infer(m)
        p=dict(power_copper_plan=[dict(net=n,layer=1,anchors=[(r,p) for r,z in m['parts'].items() for p,v in z['pins'].items() if v==n]) for n in ('rail-in','rail-out','3v3')])
        c=contract(m,p);self.assertIsNotNone(c);s=[x for x in c['groups'] if x['rail']=='rail-out'];self.assertEqual(len(s),1);self.assertEqual(s[0]['owner'],'U8');self.assertEqual(s[0]['shared_supply_consumers'],['U2'])
        self.assertEqual(set(a['ref'] for a in s[0]['members']),{'C4','C5'})
    def test_role_parser_duplicate_never_last_wins(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'sch';rs=[]
            def line(t,i,b):rs.append(json.dumps({'type':t,'id':i})+'||'+json.dumps(b)+'|')
            line('DOCHEAD','0',{'docType':'SYMBOL','uuid':'s'});line('PIN','p',{'partId':'a'});line('ATTR','n',{'key':'Pin Number','parentId':'p','value':'1','partId':'a'});line('ATTR','l',{'key':'Pin Name','parentId':'p','value':'FB','partId':'a'})
            p.write_text('\n'.join(rs),encoding='utf8');self.assertEqual({'1':'FB'},symbol_pin_names(p,'s','a'))
            line('ATTR','dup',{'key':'Pin Name','parentId':'p','value':'FB','partId':'a'});p.write_text('\n'.join(rs),encoding='utf8');self.assertIsNone(symbol_pin_names(p,'s','a'))
    def bound_pin_record_fixture(self,mutate):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'sch';rows=[]
            def line(t,i,b):return json.dumps({'type':t,'id':i})+'||'+(json.dumps(b) if b is not None else '')+'|'
            rows.append(line('DOCHEAD','0',{'docType':'SYMBOL','uuid':'s'}))
            for i,n in [('1','FB'),('2','EN')]:
                rows.extend([line('PIN','p'+i,{'partId':'a'}),
                    line('ATTR','n'+i,{'key':'Pin Number','parentId':'p'+i,'value':i,'partId':'a'}),
                    line('ATTR','l'+i,{'key':'Pin Name','parentId':'p'+i,'value':n,'partId':'a'})])
            p.write_text('\n'.join(rows),encoding='utf8')
            self.assertEqual({'1':'FB','2':'EN'},symbol_pin_names(p,'s','a'))
            p.write_text('\n'.join(mutate(rows,line)),encoding='utf8')
            return symbol_pin_names(p,'s','a')
    def test_live_pin_followed_by_tombstone(self):
        self.assertIsNone(self.bound_pin_record_fixture(lambda rows,line:rows+[line('PIN','p1',None)]))
    def test_live_attr_followed_by_tombstone(self):
        self.assertIsNone(self.bound_pin_record_fixture(lambda rows,line:rows+[line('ATTR','l1','')]))
    def test_duplicate_live_attr_id_across_different_pins(self):
        self.assertIsNone(self.bound_pin_record_fixture(lambda rows,line:rows[:-1]+[line('ATTR','l1',{'key':'Pin Name','parentId':'p2','value':'EN','partId':'a'})]))
    def test_tombstone_before_same_live_identity(self):
        self.assertIsNone(self.bound_pin_record_fixture(lambda rows,line:[rows[0],line('ATTR','n2',None),*rows[1:]]))
    def test_unrelated_stale_and_other_symbol_deletions(self):
        def mutate(rows,line):
            return [rows[0],line('PIN','old-unrelated',None),line('ATTR','old-unrelated-attribute',''),*rows[1:],
                    line('DOCHEAD','0',{'docType':'SYMBOL','uuid':'unrelated'}),line('ATTR','l1','')]
        self.assertEqual({'1':'FB','2':'EN'},self.bound_pin_record_fixture(mutate))
if __name__=='__main__':unittest.main()

