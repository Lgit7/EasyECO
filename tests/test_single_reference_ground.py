"""Public synthetic single-reference checks. No native launch, actual CAM, or approval."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from reference_ground import single_reference, actual_reference_anchors, declared_references, projection_reference
from layout_copper_constraints import explicit_plan
import skill_pipeline,skill_copper_stage as copper, copper_generation_margin as margin
from pth_projection import regions_for_net
import test_copper_generation_margin as fixture
from test_copper_generation_margin import policy,row,safe_rule
from transaction import binding

PARTS={'U1':{'pins':{'1':'PGND','2':'SW'}},'C1':{'pins':{'2':'PGND','1':'VIN'}},'R1':{'pins':{'1':'SW','2':'GND'}}}
def plan(name='PGND'):
    return dict(net=name,layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[],rationale='synthetic')
def p(name='PGND'):
    return dict(ground=[name],ground_nets=[name],copper_plan=plan(name),width_mil=8,clearance_mil=8)

class SingleReference(unittest.TestCase):
    def test_exact_policy_native_anchors_and_copy(self):
        pol=p();old=copy.deepcopy(pol)
        self.assertEqual(single_reference(pol,PARTS,require_actual=True),'PGND')
        self.assertEqual(actual_reference_anchors(PARTS,'PGND'),[('U1','1'),('C1','2')])
        self.assertEqual(projection_reference(pol,PARTS),'PGND')
        self.assertEqual(explicit_plan(pol),pol['copper_plan'])
        self.assertEqual(skill_pipeline.layout_rules(pol),{'ground':['PGND'],'ground_nets':['PGND'],'copper_plan':plan(),'width_mil':8,'clearance_mil':8})
        self.assertEqual(pol,old)
        self.assertIn('PGND',declared_references(pol)); self.assertIn('GND',declared_references(pol))
        self.assertNotIn('SW',declared_references(pol))
    def test_default_gnd_compatibility_and_legacy_domains_not_merged(self):
        d={'ground_nets':['GND'],'copper_plan':plan('GND')}
        self.assertEqual(single_reference(d),'GND');self.assertEqual(skill_pipeline.layout_rules(d),{'copper_plan':plan('GND')})
        d['ground_nets'].append('AGND')
        self.assertEqual(explicit_plan(d)['net'],'GND');self.assertEqual(projection_reference(d),'GND')
        with self.assertRaises(ValueError):single_reference(d)
    def test_declaration_guards(self):
        variants=[]
        for k in ('ground','ground_nets'):
            q=p();q.pop(k);variants.append(q)
        for k,v in [('ground',['GND']),('ground_nets',['GND','PGND']),('ground',['PGND','PGND']),('ground',['pgnd']),('ground',{'PGND':True}),('ground_nets',[]),('ground',[' PGND'])]:
            q=p();q[k]=v;variants.append(q)
        q=p();q['copper_plan']['net']='GND';variants.append(q)
        q=p();q['copper_plan']['net']='VIN';variants.append(q)
        q=p();q['copper_plan']['layers']=[True,2];variants.append(q)
        variants.extend([p('SW'),p('VIN'),p('SIG_GND_TEST')])
        for q in variants:
            with self.subTest(q=q),self.assertRaises(ValueError):explicit_plan(q)
    def test_exact_actual_multi_pad_binding(self):
        for parts in ({},{'U1':{'pins':{'1':'PGND'}}}, {'A':{'pins':{'1':'pgnd'}},'B':{'pins':{'1':'pgnd'}}}, {'A':{'pins':{'1':'PGND'}},'B':{'pins':{'1':'GND'}}}):
            with self.subTest(parts=parts),self.assertRaises(ValueError):single_reference(p(),parts,require_actual=True)
    def test_reference_not_projected_as_signal(self):
        self.assertEqual(regions_for_net('PGND',{}, {}, {}, {}, {}, {},reference_net='PGND'),{'1':[],'2':[]})

class Pours(fixture.BoundGuard):
    # Inherit existing public GND regression suite, plus explicit PGND cases.
    def test_new_pgnd_plane_real_anchor_and_layer_shape(self):
        import power_copper
        q=p();before=copy.deepcopy(q)
        with patch.object(margin,'inspect_project',side_effect=self.inspected),patch('native.read',return_value={'parts':PARTS}),patch.object(copper,'inspect_project',side_effect=self.inspected),patch.object(copper,'read',return_value={'parts':PARTS}),patch.object(power_copper,'inspect_project',side_effect=self.inspected):
            action,regions,model=copper.plan_regions(self.idx,q)
        self.assertEqual(action,'create');self.assertEqual(q,before);self.assertEqual(len(regions),2)
        self.assertEqual({r['net'] for r in regions},{'PGND'});self.assertEqual({r['layer'] for r in regions},{1,2})
        self.assertNotIn('ground_generation_grid',model)
        for r in regions:self.assertTrue(r['name'].startswith('EasyECO_PGND_'))
    def test_legacy_layer_key_does_not_guess_mismatched_body(self):
        from native import decode, records
        # Exact older LAYER identity is authoritative only when body lacks duplicate id.
        template=self.board.read_text(encoding='utf-8').splitlines()
        import json
        def rewrite(value):
            data=[]
            for line in template:
                h,b=line.split('||',1); ob=json.loads(b[:-1]); tag=json.loads(h)
                if tag['type']=='LAYER':
                    ob.pop('layerId',None)
                    if value is not None:ob['layerId']=value
                data.append(h+'||'+json.dumps(ob)+'|')
            self.board.write_text('\n'.join(data)+'\n',encoding='utf-8')
        rewrite(None);self.assertIsNotNone(self.derive(policy())[1])
        for val in (False,True,0,9,'1'):
            rewrite(val)
            with self.subTest(val=val),self.assertRaises(ValueError):self.derive(policy())
    def test_exact_non_safe_legacy_selector_only(self):
        import json
        def rr(typ,name,ctx):return row('RULE',json.dumps(['RULE',typ,name]),dict(ruleState='DEFAULT',ruleContext=ctx))
        def group(fields):return dict(isOpen=True,content=[dict(layerId=1,connType='DIRECT',**fields)])
        pads=group(dict(spoWidth=0,spoSpac=0,spoAng=90))
        base=[row('NET',json.dumps(['NET','X']),dict(netType='SIGNAL')),
              rr('COPPER','c',dict(unit='mm',sglPad=pads,mulPad=pads,track=group({}))),
              rr('PLANE','p',dict(unit='mm',mulPad=pads))]
        selector=dict(ruleOrder=4,ruleKeyValue={'COPPER':'c'},copperValue={'COPPER':'Copper_c'},innerPlaneValue={'PLANE':'Plane_p'})
        def check(net='X',sel=selector,records=base,repeat=False):
            one=row('RULE_SELECTOR',json.dumps(['RULE_SELECTOR',['NET',net]]),sel)
            self.create_board(extra=records+[one]+([one] if repeat else []));return self.derive(policy())[1]
        result=check();self.assertEqual(len(result['native_non_safe_connection_selectors']),1)
        self.assertEqual(result['native_non_safe_connection_selectors'][0]['net'],'X')
        self.assertAlmostEqual(result['conservative_native_safe_matrix_upper_bound_mm'],.2999994)
        # Named generated companion's whole matrix is also counted; no missing
        # columns are guessed, the maximum of every existing entry is used.
        matrix=[[25]*n for n in list(range(1,12))+[11,12]]
        companion=safe_rule(name='Copper_c',state=0,safeSpacing=[dict(layerId=1,isOpen=True,content=matrix)])
        proof=check(records=base+[companion]);self.assertAlmostEqual(proof['conservative_native_safe_matrix_upper_bound_mm'],.635)
        for state,name in ((0,'other'),(False,'Copper_c'),('0','Copper_c')):
            wrong=safe_rule(name=name,state=state,safeSpacing=[dict(layerId=1,isOpen=True,content=matrix)])
            with self.assertRaises(ValueError):check(records=base+[wrong])
        for q in ({'net':'OTHER'},{'repeat':True},{'records':base[:-1]},{'records':base+[base[0]]},{'sel':dict(selector,ruleOrder=True)},
                  {'sel':dict(selector,ruleKeyValue={'SAFE':'anything'})},{'sel':dict(selector,copperValue={'COPPER':'wrong'})},
                  {'sel':dict(selector,unknown=True)},{'sel':dict(selector,innerPlaneValue={'PLANE':'Other_p'})}):
            with self.subTest(q=q),self.assertRaises(ValueError):check(**q)
    def test_missing_pgnd_actual_anchors_refuse_generation(self):
        with patch.object(margin,'inspect_project',side_effect=self.inspected),patch('native.read',return_value={'parts':{'A':{'pins':{'1':'PGND'}}}}):
            with self.assertRaises(ValueError):margin.derive(self.idx,p(),binding(self.idx))

if __name__=='__main__':unittest.main()
