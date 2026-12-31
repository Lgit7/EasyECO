"""Software-only capability, no native or production execution."""
import unittest,copy,hashlib,tempfile,json
from pathlib import Path
from unittest.mock import patch
import precision_cam_scope as s
import full_skill_precision_cam as m
files={'project.eprj3':'a'*64,'pcb/PCB.epcb2':'b'*64}
policy={'ground_nets':['GND'],'copper_plan':{'edge_clearance_mm':.5},'widths':{'PWR':20}}
auth={'native':True,'native_offline':True,'operate_copies':True,'publish':False}
shape={'anchor_count':41,'anchor_identity_sha256':'a'*64,'native_rules_sha256':'b'*64,'copper_layers':[1,2],'via_count':0,'source_outline_present':False,'effective_clearance_mm':.254,'edge_requirement_mm':.5}
def choose(dot=True,error=None,count=41,authz=auth):
    with patch('transaction.binding',return_value=files),patch.object(s,'source_shape',side_effect=error,return_value=shape) as fixture:
        out=s.choose('unused',files,policy,count,explicit_dot=dot,session_id='session',auth=authz)
        if not dot:fixture.assert_not_called()
        return out
def context(proof,**updates):
    c=dict(precision_cam_scope=proof,previous=[{'stage':'preflight','input_binding':files,'evidence':{'matched_pins':41,'precision_cam_scope':proof}}],session_id='session',source_binding=files,index_binding=files,policy=policy,authorization=auth)
    if proof['status']=='selected':c['native_cam_evidence_mode']=s.MODE
    c.update(updates);c['precision_cam_stage_binding']=dict(scope_sha256=proof['scope_sha256'],effective_policy_sha256=proof['effective_policy_sha256'],stage_policy_sha256=s.digest(c['policy']),candidate_binding_sha256=s.digest(c['index_binding']))
    return c
class Scope(unittest.TestCase):
 def test_legacy_defaults(self):
    self.assertFalse(s.enabled({}))
    p=choose(False);self.assertEqual(p['status'],'not_selected');self.assertEqual(p['origin'],'legacy_workflow');self.assertIn('no new FS46',p['reason']);self.assertFalse(s.enabled(context(p)))
 def test_eligible(self):
    p=choose();self.assertEqual(p['status'],'selected')
    with patch.object(s,'source_shape',return_value=shape) as actual:
        self.assertTrue(s.enabled(context(p),'candidate'));actual.assert_called_once()
 def test_unsupported_before_selection(self):
    for why in ('via','SMD','unknown native rules','multiple layers','unsupported region'):
        r=choose(error=ValueError(why));self.assertEqual(r['status'],'not_selected');self.assertIn(why,r['reason']);self.assertIn('no FS46 claim',r['reason']);self.assertFalse(s.enabled(context(r)))
 def test_existing_native_pour_or_cache_nonselected_at_real_source_gate(self):
    for tag,ident,body in [('POUR','old',{'layerId':1}),('POURED','["POURED","old"]',{'pourFill':[]}),
                           ('POURED','unresolved',{'pourFill':[{}]})]:
        with self.subTest(tag=tag,ident=ident),patch('transaction.binding',return_value=files),patch('pcb_review.inspect_project',return_value=(Path('x'),files,Path('y'),[])),patch('native.records',return_value=[(tag,ident,body)]):
            p=s.choose('fixture',files,policy,41,explicit_dot=True,session_id='s',auth=auth)
            self.assertEqual(p['status'],'not_selected')
            self.assertIn('new-pours-only',p['reason']);self.assertFalse(s.enabled(context(p,session_id='s')))
 def test_old_selected_receipt_without_new_creation_scope_cannot_dispatch(self):
    p=choose();self.assertEqual(p['initial_stability_scope'],'new_pours_only')
    old=dict(p);old.pop('initial_stability_scope');old.pop('scope_sha256');old['scope_sha256']=s.digest(old)
    with self.assertRaises(ValueError):s.validate(old)
 def test_authority_mismatch_is_hold(self):
    with self.assertRaises(ValueError):choose(count=40)
    with self.assertRaises(ValueError):choose(authz=dict(auth,publish=True))
    with patch('transaction.binding',return_value={'wrong':'binding'}):
        with self.assertRaises(ValueError):s.choose('unused',files,policy,41,explicit_dot=True,session_id='s',auth=auth)
 def test_no_selected_fallback(self):
    p=choose();ctx=context(p)
    for missing in ('native_cam_evidence_mode','precision_cam_scope','precision_cam_stage_binding','previous','index_binding'):
        q=dict(ctx);q.pop(missing)
        with self.assertRaises(ValueError):s.enabled(q,'candidate')
    with patch.object(s,'source_shape',side_effect=ValueError('new via')):
        with self.assertRaises(ValueError):s.enabled(ctx,'candidate')
 def test_changed_candidate_hold(self):
    p=choose();ctx=context(p)
    for field,val in [('anchor_count',40),('anchor_identity_sha256','changed'),('native_rules_sha256','changed'),('via_count',1),('copper_layers',[1,2,3]),('effective_clearance_mm',.2),('edge_requirement_mm',.49)]:
        with patch.object(s,'source_shape',return_value=dict(shape,**{field:val})):
            with self.assertRaises(ValueError):s.enabled(ctx,'candidate')
 def test_scope_hash_session_policy_candidate_lock(self):
    p=choose();ctx=context(p)
    for field,val in [('session_id','different'),('source_binding',{}),('policy',{'unbound':True}),('index_binding',{'changed':'yes'})]:
        with self.assertRaises(ValueError):s.enabled(dict(ctx,**{field:val}),'candidate')
    p2=dict(p,status='not_selected')
    with self.assertRaises(ValueError):s.validate(p2)
    with self.assertRaises(ValueError):s.enabled(dict(ctx,authorization=dict(auth,publish=True)),'candidate')
 def test_legitimate_current_policy_update(self):
    p=choose();ctx=context(p,policy=dict(policy,route_probe=[{'real_route_test':'fixture'}]))
    self.assertNotEqual(p['effective_policy_sha256'],ctx['precision_cam_stage_binding']['stage_policy_sha256'])
    with patch.object(s,'source_shape',return_value=shape):self.assertTrue(s.enabled(ctx,'candidate'))
 def test_no_unbound_activation_marker(self):
    with self.assertRaises(ValueError):s.enabled({'native_cam_evidence_mode':s.MODE})
    with self.assertRaises(ValueError):s.enabled(dict(context(choose(False)),native_cam_evidence_mode=s.MODE))
 def test_standard_pair_refuses_historical_or_incomplete(self):
    historical={'mode':s.MODE,'status':'complete','physical':{'capture_pair_authority':'historical separate exports of the same saved revision; diagnostic only'}}
    with self.assertRaises(ValueError):m.bound47(historical)
    with self.assertRaises(ValueError):m.pair_inputs(historical,historical)
 def test_capture_substitution_rejected_before_geometry(self):
    # Only verify the identity gate. No mock manufacturing PASS or source signing.
    with tempfile.TemporaryDirectory() as t:
        base=Path(t);old=base/'native-gerber.zip';old.write_bytes(b'legacy');rare=base/'official-fs46';rare.mkdir();raw=rare/'native-gerber-FS46.zip';raw.write_bytes(b'new')
        p={'gerber_sha256':m.fsha(old)};legacy=base/'capture-receipt.json';legacy.write_text(json.dumps(p))
        rec={'gerber_sha256':m.fsha(raw),'legacy_raw_archive_sha256':'wrong','legacy_raw_receipt_sha256':m.fsha(legacy),'opened_copy_index':str(base/'copy'/'x.eprj3'),'opened_copy_binding':files,'official_precision_doc_sha256':'a'*64}
        rr=rare/'capture-receipt.json';rr.write_text(json.dumps(rec));idx=base/'x.eprj3';idx.write_bytes(b'x')
        with patch('skill_finish_exec.capture_binding',return_value=(idx,files,idx)),patch.object(m,'verify') as geometry:
            with self.assertRaises(ValueError):m.owned_cam(idx,old,p,raw,rec,rr,base/'derived','x',policy,require_same_session=True)
            geometry.assert_not_called()
if __name__=='__main__':unittest.main()
