"""Private synchronous progress for a selected, locally executing FullSkillDot stage.

No timer, external request/response write, deadline extension, persisted token,
or model-provided callback. Only the application controller opens a scope.
Each checkpoint is a newly completed local evidence unit with real immutable
stage-local file(s). The existing Flow.verify/control/update remains authority.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib,json
import dot_bridge as bridge
from dot_flow_runtime import DotFlowStopped
from transaction import binding
from precision_cam_scope import validate,digest

_ACTIVE=ContextVar('easyeco_local_stage_progress',default=None)
_STAGES={'copper':'03-copper','finish':'04-finish','release':'05-release'}
_ALLOWED={
 'copper':frozenset({'initial-cam','native-capture','native-precise','reopened-side','native-rebuild-saved',
                     'routed-legacy','routed-precise','controlled-side','controlled-layer-1','controlled-layer-2',
                     'stable-candidate','saved-side-a','saved-side-b','stable-recheck'}),
 'finish':frozenset({'finish-script-teardrop_review','finish-script-silk_review','finish-script-board_preflight',
                     'finish-script-composition','finish-script-opening_view','native-capture','native-precise',
                     'native-silk-candidate','finish-layer-1','finish-layer-2','finish-physical-legend','finish-common-dual','finish-common-ownership-1','finish-common-ownership-2'}),
 'release':frozenset({'native-capture','native-precise','release-fs46-faces','release-script-teardrop_review',
                      'release-script-board_preflight','release-script-silk_review','release-legacy-faces',
                      'release-physical-graph','release-native-final'}),
}
_PHASES={'copper':{'stage','evidence','audit-evidence'},'finish':{'stage'},'release':{'stage','final-native'}}

def need(v,message):
    if not v:raise DotFlowStopped('Local stage progress stopped: '+message)

def file_sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def _artifact_role(kind,stage,files):
    # The event name is private bundled code, but still reject a correct
    # hash of an unrelated file. Bind the true artifact type/location and
    # actual raw/derived receipt relationship, not just arbitrary progress.
    paths=list(files)
    names={q.name for q in paths}
    def read(p):
        bridge._plain(p,False)
        need(p.resolve(strict=True).is_relative_to(stage),'receipt outside owned stage')
        v=json.loads(p.read_bytes());need(isinstance(v,dict),'invalid local receipt')
        return v
    def capture_dir(p):
        root=p if p.name.startswith('native-evidence-') else p.parent
        need(root.name.startswith('native-evidence-') and root.parent==stage,'not a fresh stage-local native capture')
        return root
    def raw_pair(paths):
        r=[p for p in paths if p.name=='capture-receipt.json']
        z=[p for p in paths if p.name in ('native-gerber.zip','native-gerber-FS46.zip')]
        need(len(paths)==2 and len(r)==len(z)==1 and r[0].parent==z[0].parent,'raw CAM and receipt not paired')
        capture_dir(z[0].parent if z[0].name=='native-gerber.zip' else z[0].parent.parent)
        need(read(r[0]).get('gerber_sha256')==files[z[0]],'raw CAM receipt hash mismatch')
    def precise(z):
        need(z.name=='derived-gerber-FS46.zip' and z.parent.name=='derived-fs46','not actual derived CAM')
        root=capture_dir(z.parent.parent)
        e=root/'precision-cam-evidence.json';m=read(e)
        raw=root/'official-fs46'/'capture-receipt.json'
        need(m.get('status')=='complete' and m.get('derived_archive_sha256')==files[z] and
             m.get('raw_receipt_sha256')==file_sha(raw) and
             m.get('physical',{}).get('capture_pair_authority')=='fresh same-session official dual export',
             'derived CAM detached from actual verified native capture')
        return root,raw,e
    if kind in {'native-capture','routed-legacy','routed-precise','finish-layer-1','finish-layer-2','finish-physical-legend','finish-common-ownership-1','finish-common-ownership-2'}:
        raw_pair(paths)
    elif kind in {'native-precise','controlled-side','finish-common-dual'}:
        z=[p for p in paths if p.name=='derived-gerber-FS46.zip']
        need(len(z)==1,'missing derived CAM checkpoint')
        root,raw,e=precise(z[0])
        need(set(paths)==({z[0],raw,e} if kind in ('native-precise','finish-common-dual') else {z[0],raw}),'wrong derived receipt/artifact set')
    elif kind.startswith('controlled-layer-'):
        need(len(paths)==2,'missing both controlled manufactured layers')
        need(precise(paths[0])[0]!=precise(paths[1])[0],'reused actual controlled capture')
    elif kind in {'reopened-side','saved-side-a','saved-side-b','stable-candidate','stable-recheck'}:
        z=[p for p in paths if p.name in ('native-gerber.zip','after-copper.zip')]
        r=[p for p in paths if p.name=='capture-receipt.json']
        need(len(paths)==2 and len(z)==len(r)==1 and r[0].parent.name=='official-fs46','missing exact raw dual capture')
        root=capture_dir(r[0].parent.parent)
        need((z[0].parent==root and z[0].name=='native-gerber.zip') or
             (kind in {'stable-candidate','stable-recheck'} and z[0]==stage/'after-copper.zip'),'wrong actual legacy/precise side')
        need(read(r[0]).get('legacy_raw_archive_sha256')==files[z[0]],'actual legacy/precise binding changed')
    elif kind=='initial-cam':
        need(set(paths)=={stage/'before-copper.zip',stage/'after-copper-initial.zip'},'wrong initial CAM artifacts')
    elif kind=='native-rebuild-saved':
        need(len(paths)==1 and paths[0].suffix.lower()=='.epcb2' and paths[0].is_relative_to(stage/'CopperStabilized'),'not the isolated rebuilt PCB')
    elif kind.startswith('finish-script-'):
        need(len(paths)==1 and paths[0].suffix.lower()=='.epcb2' and paths[0].is_relative_to(stage/'input'),'wrong local finish script PCB')
    elif kind=='native-silk-candidate':
        need(len(paths)==1 and paths[0].suffix.lower()=='.epcb2' and paths[0].relative_to(stage).parts[0].startswith('silk-candidate-'),'wrong actual saved designator candidate')
    elif kind in {'release-fs46-faces','release-legacy-faces'}:
        need(len(paths)==2 and names=={'gerber-top-physical.svg','gerber-bottom-physical.svg'} and paths[0].parent==paths[1].parent,
             'missing both actual manufacturing faces')
        capture_dir(paths[0].parent.parent if kind=='release-fs46-faces' else paths[0].parent)
    elif kind.startswith('release-script-') or kind=='release-physical-graph':
        z=[p for p in paths if p.name=='native-gerber.zip']
        need(len(paths)==2 and len(z)==1,'missing fresh manufactured artifact')
        root=capture_dir(z[0].parent);r=read(root/'capture-receipt.json')
        other=next(p for p in paths if p!=z[0])
        need(r.get('gerber_sha256')==files[z[0]],'fresh actual archive receipt changed')
        if kind=='release-physical-graph':
            need(other==root/'native-component-pad-map.json' and r.get('pad_map_sha256')==files[other],'wrong actual pad-map proof')
        else:
            need(other.suffix.lower()=='.epcb2' and r.get('pcb_sha256')==files[other],'wrong actual script PCB')
    elif kind=='release-native-final':
        need(paths==[stage/'native-final.json'] and bool(read(paths[0])),'wrong actual final native evidence')
    else:need(False,'unknown evidence role')


class _OwnerStop(BaseException):
    # Existing stage wrappers deliberately catch ordinary failed engineering
    # candidates. A workflow cancellation/stale/tamper must not be converted
    # into one of those candidates or cause a retry. The owner scope catches
    # this private carrier and restores the ordinary official terminal error.
    def __init__(self,error):self.error=error

class _Owner:
    def __init__(self,dot,stage,phase,directory,project,files,selection,stage_binding):
        self.dot=dot;self.flow=dot.flow;self.stage=stage;self.phase=phase
        self.directory=Path(directory).resolve(strict=True)
        self.project=Path(project).resolve(strict=True)
        self.files=bridge._normal(files);self.selection=bridge._normal(validate(selection));self.stage_binding=bridge._normal(stage_binding)
        f=self.flow
        need(stage in _STAGES and phase in _PHASES[stage] and self.directory.name==_STAGES[stage],
             'wrong local stage/phase directory')
        root=Path(f.config['dot_dir']).resolve().parent
        need(self.directory.is_relative_to(root) and self.project.parent==self.directory/'input',
             'unbound local stage source directory')
        need(self.selection['status']=='selected' and f.rework and f.until_minutes in (-1,30,60,120) and f.scope.get('skill_plan')=='full_skill'
             and f.scope.get('precision_cam_scope_sha256')==self.selection['scope_sha256']
             and f.scope.get('pipeline_session_id')==self.selection['session_id']
             and f.scope.get('effective_policy_sha256')==self.selection['effective_policy_sha256'],
             'not the actually selected FullSkillDot precision workflow')
        need(self.stage_binding.get('scope_sha256')==self.selection['scope_sha256'] and
             self.stage_binding.get('effective_policy_sha256')==self.selection['effective_policy_sha256'] and
             self.stage_binding.get('candidate_binding_sha256')==digest(files) and
             isinstance(self.stage_binding.get('stage_policy_sha256'),str) and len(self.stage_binding['stage_policy_sha256'])==64,
             'actual stage policy/input scope is not bound')
        self.scope=f.scope_sha;self.source=f.source_sha;self.session=f.session_id;self.round=f.round
        self.history=bridge._digest(f.history);self.current=bridge._digest(f.current)
        self.deadline=f.deadline;self.expiry=f.expiry
        self.closed=False;self.seen=set();self.count=0
        self.guard()
    def guard(self):
        f=self.flow
        need(not self.closed and f.state=='running' and f.session_id==self.session and
             f.round==self.round and f.scope_sha==self.scope==bridge._digest(f.scope) and
             f.source_sha==self.source==bridge._digest(f.identity) and
             f.deadline==self.deadline and f.expiry==self.expiry and
             self.history==bridge._digest(f.history) and self.current==bridge._digest(f.current),
             'stopped/waiting or source/scope/session/history/deadline changed')
        rows=f.round_history()
        expected=['plan','review','audit'] if self.phase=='audit-evidence' else ['plan','review']
        need([r.get('stage') for r in rows]==expected and all(r.get('state')=='response_validated' for r in rows)
             and rows[1].get('revise') is False and (self.phase!='audit-evidence' or rows[-1].get('accept') is True),
             'no fully validated current round response for this local phase')
        cur=f.current;last=rows[-1]
        need(isinstance(cur,dict) and all(cur.get(k)==last.get(k) and cur.get(k) is not None for k in
             ('stage','job_id','input_sha256','request_sha256','request_path','response_path','round','workflow')),
             'active/wrong request is not an already validated local response')
        need(self.stage_binding['candidate_binding_sha256']==digest(self.files) and binding(self.project)==self.files,
             'actual local input changed')
    def mark(self,kind,anchors):
        try:
            # Existing stale/cancel/deadline check BEFORE any hashing and
            # again in official check(detail), so progress cannot revive a
            # run whose gap (including this evidence check) exceeded 5min.
            self.dot.check()
            self.guard()
            need(kind in _ALLOWED[self.stage] and isinstance(anchors,(list,tuple)) and 1<=len(anchors)<=4,
                 'unrecognized or empty local evidence checkpoint')
            if self.phase=='final-native':need(kind=='release-native-final','wrong final native checkpoint')
            if self.phase in ('evidence','audit-evidence'):
                need(kind in {'saved-side-a','saved-side-b','controlled-side','controlled-layer-1','controlled-layer-2',
                              'routed-legacy','routed-precise','stable-recheck'},'wrong independent verification checkpoint')
            if self.phase=='stage':need(kind not in {'saved-side-a','saved-side-b','stable-recheck','release-native-final'},
                                        'wrong execution checkpoint')
            actual=[];files={}
            for pair in anchors:
                need(isinstance(pair,(list,tuple)) and len(pair)==2,'ambiguous evidence file binding')
                p,h=pair;raw=Path(p);p=raw.resolve(strict=True)
                need(p.is_relative_to(self.directory) and p not in files and p.is_file() and not raw.is_symlink() and
                     isinstance(h,str) and len(h)==64 and all(c in '0123456789abcdef' for c in h) and file_sha(p)==h,
                     'stale or foreign local evidence artifact')
                bridge._plain(raw,False)
                need(raw.absolute()==p,'noncanonical or redirected evidence path')
                for parent in p.parents:
                    bridge._plain(parent)
                    if parent==self.directory:break
                files[p]=h;actual.append(h)
            _artifact_role(kind,self.directory,files)
            key=(kind,tuple(sorted(actual)))
            need(key not in self.seen,'duplicate evidence checkpoint')
            self.guard()
            self.dot.check('Local Skill stage: '+self.stage+' / '+self.phase+'; verified '+kind+
                           ' ('+str(self.count+1)+')')
            self.seen.add(key);self.count+=1
        except Exception as e:
            error=e if isinstance(e,DotFlowStopped) else DotFlowStopped('Local stage progress failed: '+str(e))
            raise _OwnerStop(error) from e

@contextmanager
def owner_scope(dot,stage,phase,directory,project,files,selection,stage_binding):
    """Controller-only context. Do not serialize or put in requests/results."""
    need(_ACTIVE.get() is None,'nested progress ownership')
    dot.check()
    owner=_Owner(dot,stage,phase,directory,project,files,selection,stage_binding)
    used=getattr(dot,'_local_progress_used',None)
    if used is None:used=set();dot._local_progress_used=used
    k=(owner.session,owner.round,stage,phase)
    need(k not in used,'reopened local stage/phase')
    used.add(k)
    token=_ACTIVE.set(owner)
    try:
        yield
    except _OwnerStop as stop:
        raise stop.error from None
    finally:
        owner.closed=True
        _ACTIVE.reset(token)

def active():
    return _ACTIVE.get() is not None

def checkpoint(kind,*anchors):
    """No effect in legacy/standalone/API paths. Only bundled code calls it
    after actually completing the named unit and verifying its file binding."""
    owner=_ACTIVE.get()
    if owner is not None:owner.mark(kind,anchors)

