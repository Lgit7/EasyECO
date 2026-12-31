"""Real local manifest file + fake monotonic timeline; no live Dot/native or response creation."""
import datetime as dt,json,queue,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import dot_bridge as bridge
import dot_flow_runtime as runtime
from full_skill_dot import FullSkillDot
from local_stage_progress import owner_scope,checkpoint,active,file_sha
from precision_cam_scope import SCHEMA,digest

def synthetic_capture(stage,name):
    # Synthetic software test placeholders, never native/manufacturing evidence.
    root=stage/('native-evidence-'+name);root.mkdir()
    a=root/'native-gerber.zip';a.write_bytes(('synthetic '+name).encode())
    r=root/'capture-receipt.json';r.write_text(json.dumps({'gerber_sha256':file_sha(a)}),'utf8')
    raw=root/'official-fs46';raw.mkdir()
    z=raw/'native-gerber-FS46.zip';z.write_bytes(('raw '+name).encode())
    rr=raw/'capture-receipt.json';rr.write_text(json.dumps({'gerber_sha256':file_sha(z),'legacy_raw_archive_sha256':file_sha(a)}),'utf8')
    der=root/'derived-fs46';der.mkdir();d=der/'derived-gerber-FS46.zip';d.write_bytes(('derived '+name).encode())
    e=root/'precision-cam-evidence.json'
    e.write_text(json.dumps({'status':'complete','derived_archive_sha256':file_sha(d),'raw_receipt_sha256':file_sha(rr),
                             'physical':{'capture_pair_authority':'fresh same-session official dual export'}}),'utf8')
    return dict(a=a,r=r,rr=rr,d=d,e=e)
def anchors(*paths):return tuple((p,file_sha(p)) for p in paths)


class Timeline(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='owner-progress-test-');self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve();self.stage=self.root/'run'/'stages'/'03-copper'
        self.src=self.root/'source.eprj3';self.src.write_bytes(b'untouched source')
        self.idx=self.stage/'input'/'x.eprj3';self.idx.parent.mkdir(parents=True);self.idx.write_bytes(b'actual copied candidate')
        self.files={'x.eprj3':file_sha(self.idx)}
        self.tick=100.
        self.started=dt.datetime(2026,12,31,tzinfo=dt.timezone.utc)
        now=lambda:self.started+dt.timedelta(seconds=self.tick-100)
        self.selection=dict(schema=SCHEMA,status='selected',origin='explicit_full_skill_dot',session_id='c'*32,
                            source_design_files={'source.eprj3':file_sha(self.src)},effective_policy_sha256='a'*64,
                            capability={'anchor_count':41},initial_stability_scope='new_pours_only')
        self.selection['scope_sha256']=digest(self.selection)
        self.binding=dict(scope_sha256=self.selection['scope_sha256'],effective_policy_sha256='a'*64,
                          stage_policy_sha256='d'*64,candidate_binding_sha256=digest(self.files))
        self.req=self.root/'request.json';self.req.write_bytes(b'actual prior request bytes')
        self.res=self.root/'response.json';self.res.write_bytes(b'actual prior validated response bytes')
        self.receipts=(file_sha(self.req),file_sha(self.res))
        def guard():
            if (file_sha(self.req),file_sha(self.res))!=self.receipts:
                raise runtime.DotFlowStopped('accepted request or response changed')
        f=runtime.Flow.__new__(runtime.Flow);self.f=f
        f.config=dict(dot_dir=str(self.root/'run'/'dot-tasks'));f.project=str(self.src)
        f.scope=dict(skill_plan='full_skill',mode='route',until_minutes=-1,pipeline_session_id='c'*32,
                     precision_cam_scope_sha256=self.selection['scope_sha256'],effective_policy_sha256='a'*64)
        f.scope_sha=bridge._digest(f.scope);f.identity={'source':file_sha(self.src)};f.source_sha=bridge._digest(f.identity)
        f.session_id='b'*32;f.round=1;f.rounds=[];f.max_rounds=None;f.max_requests=None;f.max_revisions=0
        f.until_minutes=-1;f.no_progress_streak=0;f.rework=True;f.stages=['plan','review','audit'];f.verify_local=guard
        f.history=[];f.current=None
        self.accepted('plan');self.accepted('review',revise=False)
        f.started=self.started;f.expiry=self.started+dt.timedelta(seconds=1800);f.deadline=1900.
        f.commands=queue.SimpleQueue();f.cancelled=False;f.retry_requested=False;f.last_check=0;f.last_heartbeat=0
        f.directory=Path(f.config['dot_dir'])/'_workflows'/'fixture';f.directory.mkdir(parents=True)
        f.manifest=f.directory/'workflow.json';f.manifest_data=None;f.manifest_limit=800000
        self.dot=FullSkillDot.__new__(FullSkillDot);self.dot.flow=f
        patches=[
            patch.object(runtime.time,'monotonic',side_effect=lambda:self.tick),
            patch.object(runtime,'now',side_effect=now),
            patch.object(bridge,'project_binding',side_effect=lambda cfg,p:{'source':file_sha(self.src)}),
            patch('local_stage_progress.binding',side_effect=lambda p:{'x.eprj3':file_sha(p)}),
        ]
        for p in patches:p.start();self.addCleanup(p.stop)
        f.update('running','Local Skill stage: copper')
        self.A=synthetic_capture(self.stage,'a');self.B=synthetic_capture(self.stage,'b');self.a=self.A['a'];self.b=self.B['a']
        self.initial=self.stage/'after-copper-initial.zip';self.before=self.stage/'before-copper.zip'
        self.initial.write_bytes(b'synthetic initial');self.before.write_bytes(b'synthetic before')
        self.rebuilt=self.stage/'CopperStabilized'/'pcb'/'PCB1.epcb2';self.rebuilt.parent.mkdir(parents=True);self.rebuilt.write_bytes(b'synthetic rebuilt')
    def accepted(self,stage,**result):
        f=self.f
        row=dict(stage=stage,state='response_validated',job_id='job-'+stage,input_sha256='i'*64,request_sha256='r'*64,
                 request_path=str(self.req),response_path=str(self.res),round=1,workflow=dict(stage=stage,round=1))
        f.current={k:v for k,v in row.items() if k!='state'}
        row.update(result);f.history.append(row)
    def scope(self,phase='stage',stage='copper',**kwargs):
        args=dict(dot=self.dot,stage=stage,phase=phase,directory=self.stage,project=self.idx,files=self.files,
                  selection=self.selection,stage_binding=self.binding);args.update(kwargs)
        return owner_scope(**args)
    def m(self):return json.loads(self.f.manifest.read_bytes())
    def proof(self,kind='native-capture',p=None):
        p=p or self.a;side=self.A if p==self.a else self.B if p==self.b else None
        if kind=='initial-cam':paths=[self.initial,self.before]
        elif kind=='native-rebuild-saved':paths=[self.rebuilt]
        elif kind.startswith('controlled-layer-'):paths=[self.A['d'],self.B['d']]
        elif side is None:paths=[p]
        elif kind=='native-capture':paths=[side['a'],side['r']]
        elif kind=='native-precise':paths=[side['rr'],side['d'],side['e']]
        elif kind in ('reopened-side','saved-side-a','saved-side-b'):paths=[side['a'],side['rr']]
        else:paths=[p]
        checkpoint(kind,*anchors(*paths))
    def test_actual_369s_stage_works_only_by_real_progress_units(self):
        original=self.m();end=self.f.deadline
        with self.scope():
            for offset,kind,artifact in [(15,'initial-cam',self.a),(60,'native-capture',self.a),(111,'native-precise',self.a),
                                         (143,'native-rebuild-saved',self.b),(195,'reopened-side',self.b),
                                         (272,'controlled-layer-1',self.b),(369,'controlled-layer-2',self.b)]:
                self.tick=100+offset;self.proof(kind,artifact);self.assertEqual(self.f.last_heartbeat,self.tick)
        self.assertFalse(active());self.assertEqual(self.f.deadline,end)
        latest=self.m()
        for key in ('scope_sha256','source_binding_sha256','session_id','current','history','expires_utc','round'):
            self.assertEqual(latest[key],original[key])
        self.assertEqual(latest['state'],'running')
        self.assertEqual((file_sha(self.req),file_sha(self.res)),self.receipts)
    def test_stalled_gap_cannot_be_revived(self):
        before=self.m()
        with self.assertRaisesRegex(runtime.DotFlowStopped,'heartbeat older'):
            with self.scope():
                self.tick+=301;self.proof()
        self.assertEqual(self.m(),before);self.assertFalse(active())
        with self.assertRaises(runtime.DotFlowStopped):self.dot.check()
    def test_cancel_after_real_checkpoint_escapes_candidate_retry(self):
        swallowed=False
        with self.assertRaises(runtime.DotFlowStopped) as e:
            with self.scope():
                self.tick+=20;self.proof()
                self.f.commands.put('cancel')
                try:self.proof('native-precise',self.b)
                except Exception:swallowed=True
        self.assertFalse(swallowed);self.assertEqual(e.exception.terminal_state,'cancelled')
        self.assertFalse(active())
    def test_deadline_not_extended_even_with_fresh_progress(self):
        self.f.deadline=self.tick+65;self.f.update('running','current deadline')
        with self.assertRaises(runtime.DotFlowStopped) as e:
            with self.scope():
                self.tick+=64;self.proof()
                self.tick+=1;self.proof('native-precise',self.b)
        self.assertEqual(e.exception.terminal_state,'timeout')
    def test_duplicate_event_rejects_replay_with_alias_content(self):
        with self.assertRaisesRegex(runtime.DotFlowStopped,'duplicate'):
            with self.scope():
                self.proof();self.proof()
        with self.assertRaisesRegex(runtime.DotFlowStopped,'reopened'):self.scope().__enter__()
    def test_bad_digest_foreign_artifact_unknown_kind_reject(self):
        for mode in ('wrong-digest','foreign','unknown'):
            with self.subTest(mode):
                # New independently constructed phase key per test fixture.
                if hasattr(self.dot,'_local_progress_used'):self.dot._local_progress_used.clear()
                before=self.m()
                with self.assertRaises(runtime.DotFlowStopped):
                    with self.scope():
                        if mode=='wrong-digest':checkpoint('native-capture',(self.a,'0'*64),(self.A['r'],file_sha(self.A['r'])))
                        elif mode=='foreign':self.proof(p=self.src)
                        else:self.proof('release-native-final')
                self.assertEqual(self.m(),before)

    def test_valid_hash_wrong_role_or_receipt_does_not_refresh(self):
        before=self.m()
        unrelated=self.stage/'unrelated.txt';unrelated.write_bytes(b'not a native artifact')
        with self.assertRaisesRegex(runtime.DotFlowStopped,'raw CAM and receipt not paired'):
            with self.scope():checkpoint('native-capture',*anchors(unrelated))
        self.assertEqual(self.m(),before)
        self.dot._local_progress_used.clear()
        self.A['r'].write_text(json.dumps({'gerber_sha256':'0'*64}),'utf8')
        with self.assertRaisesRegex(runtime.DotFlowStopped,'raw CAM receipt hash mismatch'):
            with self.scope():self.proof()
        self.assertEqual(self.m(),before)

    def test_changed_source_request_manifest_or_stage_binding_cannot_refresh(self):
        for name in ('source','request','response','stage'):
            with self.subTest(name):
                if hasattr(self.dot,'_local_progress_used'):self.dot._local_progress_used.clear()
                p={'source':self.src,'request':self.req,'response':self.res,'stage':self.idx}[name];raw=p.read_bytes()
                before=self.m()
                try:
                    with self.assertRaises(runtime.DotFlowStopped):
                        with self.scope():
                            p.write_bytes(raw+b' changed');self.proof()
                    self.assertEqual(self.m(),before)
                finally:p.write_bytes(raw)
        self.dot._local_progress_used.clear()
        with self.assertRaises(runtime.DotFlowStopped):
            with self.scope():
                changed=self.m();changed['detail']='tampered';self.f.manifest.write_text(json.dumps(changed),encoding='utf8');self.proof()
        self.assertEqual(self.m()['detail'],'tampered')
    def test_waiting_or_wrong_workflow_identity_denied(self):
        top=self.m()
        for state in ('waiting','invalid_response','cancelled','complete'):
            self.f.state=state
            with self.assertRaises(runtime.DotFlowStopped):self.scope().__enter__()
        self.f.state='running'
        for bad in (dict(self.binding,candidate_binding_sha256='e'*64),dict(self.binding,scope_sha256='f'*64)):
            with self.assertRaises(runtime.DotFlowStopped):self.scope(stage_binding=bad).__enter__()
        self.assertEqual(self.m(),top)
    def test_round_and_actual_active_request_cannot_change(self):
        with self.assertRaises(runtime.DotFlowStopped):
            with self.scope():
                self.f.round=2;self.proof()
        self.f.round=1;self.dot._local_progress_used.clear()
        with self.assertRaises(runtime.DotFlowStopped):
            with self.scope():
                self.f.current=dict(self.f.current,job_id='new');self.proof()
    def test_audit_only_already_accepted_then_independent_recheck(self):
        with self.assertRaises(runtime.DotFlowStopped):self.scope('audit-evidence').__enter__()
        self.accepted('audit',accept=True);self.f.update('running','audit validated')
        with self.scope('audit-evidence'):
            self.tick+=120;self.proof('saved-side-a')
            self.tick+=130;self.proof('saved-side-b',self.b)
            self.tick+=150;self.proof('controlled-layer-1')
        self.assertEqual(self.f.round,1);self.assertEqual(len(self.f.history),3)
    def test_unselected_contextvars_no_background_or_model_callback(self):
        before=self.m();self.tick+=1000
        checkpoint('not-a-real-kind',(self.src,'not a hash'))
        self.assertEqual(self.m(),before);self.assertFalse(active())
    def test_nested_scope_rejected_and_external_request_disallowed(self):
        with self.scope():
            with self.assertRaises(runtime.DotFlowStopped):self.scope().__enter__()
            with self.assertRaises(ValueError):self.dot.request('audit',{}, {},'not authorized here')
        self.assertFalse(active())

class ActualHandoff(unittest.TestCase):
    def test_real_validated_plan_review_owner_keeps_exact_pending_metadata(self):
        import shutil
        import test_full_skill_dot_controller as fixture
        from transaction import binding
        t=tempfile.TemporaryDirectory(prefix='owner-real-handoff-');self.addCleanup(t.cleanup)
        root=Path(t.name).resolve()
        source=root/'source';shutil.copytree(Path(fixture.options.app)/'examples'/'pair',source)
        index=source/'pair.eprj3';original=binding(index);run=root/'run';run.mkdir()
        skill=Path(fixture.options.app).resolve().parent/'skills'/'pcb-schematic-layout'
        snapshot=dict(root=str(skill),files={q.relative_to(skill).as_posix():file_sha(q) for q in skill.rglob('*')
                                            if q.is_file() and q.suffix in ('.md','.py','.json')})
        sel=dict(schema=SCHEMA,status='selected',origin='explicit_full_skill_dot',session_id='c'*32,
                 source_design_files=original,effective_policy_sha256='a'*64,capability={'anchor_count':41},
                 initial_stability_scope='new_pours_only')
        sel['scope_sha256']=digest(sel)
        with patch.object(runtime.Flow,'_read_commands',lambda self:None),patch.object(runtime,'POLL',.01),patch.object(runtime,'STABLE_TICKS',2):
            self.dot=FullSkillDot(index,index,run,'d'*64,snapshot,-1,'c'*32,
                                  effective_policy_sha256='a'*64,precision_cam_scope_sha256=sel['scope_sha256'])
            self.addCleanup(self.dot.finish,'failed','fixture ended')
            fixture.Handoff.answer(self,'plan',{'source':original},fixture.obj({'choice':fixture.BOOL}),{'choice':True})
            fixture.Handoff.answer(self,'review',{'source':original},fixture.obj({'revise':fixture.BOOL}),{'revise':False})
            f=self.dot.flow
            self.assertEqual(f.state,'running');self.assertEqual(f.current['stage'],'review')
            self.assertEqual(f.history[-1]['state'],'response_validated')
            stage=run/'stages'/'03-copper';shutil.copytree(source,stage/'input');idx=stage/'input'/index.name
            files=binding(idx);decl=dict(scope_sha256=sel['scope_sha256'],effective_policy_sha256='a'*64,
                                          stage_policy_sha256='e'*64,candidate_binding_sha256=digest(files))
            a=synthetic_capture(stage,'a');b=synthetic_capture(stage,'b')
            start=f.last_heartbeat;ticks=[start];prior=bridge._read(f.manifest,f.manifest_limit)
            with patch.object(runtime.time,'monotonic',side_effect=lambda:ticks[0]):
                with owner_scope(self.dot,'copper','stage',stage,idx,files,sel,decl):
                    ticks[0]+=180;checkpoint('native-capture',*anchors(a['a'],a['r']))
                    ticks[0]+=189;checkpoint('native-precise',*anchors(b['rr'],b['d'],b['e']))
                after=bridge._read(f.manifest,f.manifest_limit)
                self.assertEqual(f.last_heartbeat,start+369)
                self.assertEqual(after['current'],prior['current']);self.assertEqual(after['history'],prior['history'])
                self.assertEqual(after['expires_utc'],prior['expires_utc'])
                # A second independent proof scope may re-read the actual
                # sources, but a changed accepted request must stop.
                with self.assertRaises(ValueError):
                    with owner_scope(self.dot,'copper','evidence',stage,idx,files,sel,decl):
                        Path(f.current['request_path']).write_bytes(b'changed synthetic accepted request')
                        checkpoint('saved-side-a',*anchors(a['a'],a['rr']))
            self.assertEqual(binding(index),original)

if __name__=='__main__':unittest.main()

