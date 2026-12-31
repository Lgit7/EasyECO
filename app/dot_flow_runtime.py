"""Single-process Dot preview: local file waiting only, never sends to Dot.

A workflow manifest is an output for the user's explicitly sent instruction;
it is never an authorization token, model result, or control channel.
"""
import datetime as dt
import hashlib
import json
import os
import queue
import stat
import sys
import threading
import time
import uuid
from pathlib import Path
import dot_bridge as bridge

PROTOCOL="easyeco-dot-workflow-v1"
REWORK_PROTOCOL="easyeco-dot-workflow-v2"
CONTINUOUS_PROTOCOL="easyeco-dot-workflow-v3"
UNTIL_MINUTES=(-1,30,60,120)
MAX_NO_PROGRESS=3
_CONTINUOUS_START=None
MAX_REVISIONS=2
POLL=.35
STABLE_TICKS=3
RECHECK=2.0
HEARTBEAT=10.0
MAX_SECONDS=1800
_ACTIVE=None

def now():
    return dt.datetime.now(dt.timezone.utc)

def iso(t):
    return t.isoformat()

def emit(kind,data):
    print("EASYECO_DOT_"+kind+" "+json.dumps(data,ensure_ascii=False,separators=(",",":")),file=sys.stderr,flush=True)

class DotFlowStopped(bridge.DotBridgeError):
    def __init__(self,message,terminal_state=None):
        self.terminal_state=terminal_state
        super().__init__(message)

def begin_continuous(minutes):
    """Start the explicit total preview deadline before any local work."""
    global _CONTINUOUS_START
    if type(minutes) is not int or minutes not in UNTIL_MINUTES:
        raise DotFlowStopped("Invalid continuous preview time authorization")
    if _CONTINUOUS_START is not None:
        raise DotFlowStopped("Continuous preview deadline cannot be restarted")
    _CONTINUOUS_START=(minutes,now(),time.monotonic())


class Flow:
    def __init__(self,config,project,scope,seconds,*,verify_local=None):
        self.config=config
        if verify_local is not None and not callable(verify_local):
            raise DotFlowStopped("Invalid trusted local verification hook")
        self.verify_local=verify_local
        self.project=str(Path(project).resolve())
        self.scope=dict(scope)
        self.stages=["plan","review","audit"] if scope.get("mode")=="route" else ["plan","review"]
        self.max_revisions=self.scope.get("max_revisions",0)
        if type(self.max_revisions) is not int or not 0<=self.max_revisions<=MAX_REVISIONS:
            raise DotFlowStopped("Invalid explicitly authorized revision limit")
        self.until_minutes=self.scope.get("until_minutes",0)
        if type(self.until_minutes) is not int or self.until_minutes not in (0,*UNTIL_MINUTES):
            raise DotFlowStopped("Invalid continuous preview time authorization")
        if self.until_minutes and self.max_revisions:
            raise DotFlowStopped("V2 and V3 authorizations are mutually exclusive")
        self.rework=bool(self.max_revisions or self.until_minutes)
        self.max_rounds=None if self.until_minutes else self.max_revisions+1
        self.round=1
        self.rounds=[]
        self.no_progress_streak=0
        self.max_requests=None if self.until_minutes else len(self.stages)*self.max_rounds
        self.manifest_limit=8*1024*1024 if self.until_minutes else 256_000
        self.identity=bridge.project_binding(config,project)
        self.scope_sha=hashlib.sha256(bridge._json_bytes(self.scope)).hexdigest()
        self.source_sha=hashlib.sha256(bridge._json_bytes(self.identity)).hexdigest()
        if config.get("dot_expected_binding") and config["dot_expected_binding"]!=self.source_sha:
            raise DotFlowStopped("工程在用户确认与本地预览启动之间发生变化；请重新确认。")
        if self.until_minutes:
            if type(seconds) is not int or seconds!=(MAX_SECONDS if self.until_minutes==-1 else self.until_minutes*60):
                raise DotFlowStopped("V3 wait time must match explicitly authorized total minutes")
            if _CONTINUOUS_START is not None:
                minutes,self.started,start_mono=_CONTINUOUS_START
                if minutes!=self.until_minutes:
                    raise DotFlowStopped("V3 total scope changed")
            else:
                self.started,start_mono=now(),time.monotonic()
            self.deadline=start_mono+seconds
            if time.monotonic()>=self.deadline:
                raise DotFlowStopped("Continuous preview total deadline expired",terminal_state="timeout")
        else:
            self.started=now()
            seconds=max(1,min(MAX_SECONDS,int(seconds)))
            self.deadline=time.monotonic()+seconds
        self.expiry=self.started+dt.timedelta(seconds=seconds)
        self.session_id=uuid.uuid4().hex
        root=bridge._root(config,Path(project).resolve())
        self.root=root
        self.directory=bridge._mkdir_no_links(root/"_workflows"/self.session_id)
        self.manifest=self.directory/"workflow.json"
        self.manifest_data=None
        self.history=[]
        self.current=None
        self.state="running"
        self.detail="正在准备只读 PCB 预览"
        self.commands=queue.SimpleQueue()
        self.cancelled=False
        self.retry_requested=False
        self.last_check=0
        self.last_heartbeat=0
        self.update("running",self.detail)
        # QProcess stdin is a private IPC stream from the desktop parent.
        # Low-level os.read avoids Python buffered stdin shutdown deadlocks.
        threading.Thread(target=self._read_commands,daemon=True).start()

    def _read_commands(self):
        try:
            fd=sys.stdin.fileno()
            buf=b""
            if os.name=="nt":
                # Never block on the Windows CRT stdin fd. NumPy/Shapely
                # native initialization may query stdio and deadlock against
                # a concurrent blocking CRT read. Read only available bytes
                # directly from the private QProcess anonymous pipe.
                import ctypes,msvcrt
                from ctypes import wintypes
                k=ctypes.WinDLL("kernel32",use_last_error=True)
                k.PeekNamedPipe.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,
                    ctypes.POINTER(wintypes.DWORD),ctypes.POINTER(wintypes.DWORD),ctypes.POINTER(wintypes.DWORD)]
                k.PeekNamedPipe.restype=wintypes.BOOL
                k.ReadFile.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,
                    ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
                k.ReadFile.restype=wintypes.BOOL
                handle=msvcrt.get_osfhandle(fd)
                def read_now():
                    available=wintypes.DWORD()
                    if not k.PeekNamedPipe(handle,None,0,None,ctypes.byref(available),None):
                        return b""
                    if not available.value:return None
                    raw=ctypes.create_string_buffer(min(1024,available.value))
                    n=wintypes.DWORD()
                    if not k.ReadFile(handle,raw,len(raw),ctypes.byref(n),None):
                        return b""
                    return raw.raw[:n.value]
            else:
                import select
                def read_now():
                    readable,_,_=select.select([fd],[],[],.1)
                    return os.read(fd,1024) if readable else None
            while True:
                raw=read_now()
                if raw is None:
                    time.sleep(.05)
                    continue
                if not raw:
                    self.commands.put("cancel")
                    return
                buf+=raw
                if len(buf)>4096:
                    self.commands.put("cancel")
                    return
                while b"\n" in buf:
                    line,buf=buf.split(b"\n",1)
                    command=line.strip().decode("ascii","ignore")
                    if command in ("cancel","retry"):self.commands.put(command)
        except (OSError,ValueError,OverflowError):
            self.commands.put("cancel")

    def control(self,consume_retry=True):
        while True:
            try:c=self.commands.get_nowait()
            except queue.Empty:break
            if c=="cancel":self.cancelled=True
            elif c=="retry":self.retry_requested=True
        if self.cancelled:raise DotFlowStopped("已取消本地 Dot 预览；保留请求和回执，不生成副本。",terminal_state="cancelled" if self.until_minutes else None)
        if self.until_minutes and self.state in ("complete","cancelled","failed","timeout","invalid_response"):
            raise DotFlowStopped("V3 workflow already stopped")
        if self.rework and self.manifest_data is not None and time.monotonic()-self.last_heartbeat>300:
            raise DotFlowStopped("Workflow heartbeat older than five minutes; stopped")
        if time.monotonic()>=self.deadline:raise DotFlowStopped("本地 Dot 预览等待已超时，请重新确认预览。",terminal_state="timeout" if self.until_minutes else None)
        retry=self.retry_requested
        if consume_retry:self.retry_requested=False
        return retry

    def verify(self):
        self.control(consume_retry=False)
        if bridge._json_bytes(bridge.project_binding(self.config,self.project))!=bridge._json_bytes(self.identity):
            raise DotFlowStopped("原工程或原生转换副本已变化；请重新打开工程并确认预览。")
        if self.config.get("dot_expected_binding"):
            # Only compare the saved account-mode metadata, not credentials.
            import ai_service
            saved=ai_service._raw()
            if any(saved.get(k,"")!=self.config.get(k,"") for k in ("enabled","mode","provider","model","dot_dir")):
                raise DotFlowStopped("AI 工作方式或 Dot 目录已变化；请重新确认预览。")
        if self.rework and bridge._json_bytes(bridge._read(self.manifest,self.manifest_limit))!=bridge._json_bytes(self.manifest_data):
            raise DotFlowStopped("Workflow manifest changed; stopped")
        if self.verify_local is not None:
            self.verify_local()
        self.last_check=time.monotonic()

    def record(self,state,detail):
        data=dict(protocol=CONTINUOUS_PROTOCOL if self.until_minutes else REWORK_PROTOCOL if self.max_revisions else PROTOCOL,
                    session_id=self.session_id,source=self.identity,
                    source_binding_sha256=self.source_sha,scope=self.scope,scope_sha256=self.scope_sha,
                    stages=self.stages,max_requests=self.max_requests,created_utc=iso(self.started),
                    expires_utc=iso(self.expiry),updated_utc=iso(now()),state=state,detail=detail,
                    current=self.current,history=list(self.history))
        if self.rework:
            data.update(round=self.round,max_rounds=self.max_rounds,max_revisions=self.max_revisions,
                        rounds=list(self.rounds))
        if self.until_minutes:
            data.update(until_minutes=self.until_minutes,no_progress_streak=self.no_progress_streak,
                        max_no_progress=None if self.until_minutes==-1 else MAX_NO_PROGRESS)
        return data

    def round_history(self):
        return [row for row in self.history if row.get("round")==self.round]

    def workflow_binding(self,stage):
        data=dict(session_id=self.session_id,source_binding_sha256=self.source_sha,
                    scope_sha256=self.scope_sha,round=self.round,max_rounds=self.max_rounds,
                    stage=stage,position=len(self.history)+1,
                    previous_feedback_sha256=self.rounds[-1]["feedback_sha256"] if self.rounds else None)
        if self.until_minutes:
            data.update(until_minutes=self.until_minutes,deadline_utc=iso(self.expiry))
        return data

    def round_event(self):
        extras=dict(round=self.round,max_rounds=self.max_rounds,
                    feedback=self.rounds[-1]["feedback"] if self.rounds else None)
        if self.until_minutes:
            extras.update(until_minutes=self.until_minutes,no_progress_streak=self.no_progress_streak,
                          max_no_progress=None if self.until_minutes==-1 else MAX_NO_PROGRESS)
        return extras

    def record_round(self,*,accepted,feedback,best_candidate=None,continue_rework=False):
        self.verify()
        if not self.rework or type(accepted) is not bool or type(continue_rework) is not bool:
            raise DotFlowStopped("No revision authorization")
        if len(self.rounds)!=self.round-1 or not isinstance(feedback,dict):
            raise DotFlowStopped("Repeated or malformed round completion")
        completed=[row["stage"] for row in self.round_history()]
        if completed!=self.stages[:len(completed)] or (not completed and (accepted or continue_rework)):
            raise DotFlowStopped("Invalid completed stage sequence")
        evidence={row["stage"]:row for row in self.round_history()}
        if accepted and (completed!=self.stages or continue_rework
                or evidence.get("review",{}).get("revise") is not False
                or ("audit" in self.stages and evidence.get("audit",{}).get("accept") is not True)):
            raise DotFlowStopped("Incomplete, rejected or inconsistent accepted round")
        if self.until_minutes:
            material=feedback.get("material_progress")
            if type(material) is not bool or (accepted and not material):
                raise DotFlowStopped("V3 requires actual objective progress evidence")
            streak=0 if material else self.no_progress_streak+1
            if type(feedback.get("no_progress_streak")) is not int or feedback["no_progress_streak"]!=streak:
                raise DotFlowStopped("V3 no-progress evidence mismatch")
            if continue_rework and (accepted or (self.until_minutes!=-1 and streak>=MAX_NO_PROGRESS)):
                raise DotFlowStopped("V3 continuous preview reached its no-progress stop")
            self.no_progress_streak=streak
        elif continue_rework and (accepted or self.round>=self.max_rounds or len(self.history)>=self.max_requests):
            raise DotFlowStopped("Revision limit reached")
        # Bound manifest evidence. Full previous decisions, if provided, live
        # only in the next immutable plan request, not in a control channel.
        if len(bridge._json_bytes(feedback))>24000 or len(bridge._json_bytes(best_candidate))>12000:
            raise DotFlowStopped("Round evidence exceeds limits")
        feedback=bridge._normal(feedback)
        best_candidate=bridge._normal(best_candidate)
        row=dict(round=self.round,status="accepted" if accepted else "rejected",
                 stages_completed=completed,stages_skipped=self.stages[len(completed):],
                 feedback=feedback,feedback_sha256=bridge._digest(feedback),
                 best_candidate=best_candidate)
        self.rounds.append(row)
        self.update("running","Accepted local review round" if accepted else "Rejected round recorded")
        if continue_rework:
            previous=self.round
            self.round+=1
            self.current=None
            self.update("running","Preparing continuous revision from rejected round" if self.until_minutes else "Preparing bounded revision from rejected round")
            emit("REWORK",dict(session_id=self.session_id,previous_round=previous,
                               detail=self.detail,position=len(self.history)+1,count=self.max_requests,
                               **self.round_event()))
        return row

    def update(self,state,detail):
        self.state=state;self.detail=detail
        bridge._plain(self.directory)
        # Compare actual canonical JSON, not Python tuple/list representation.
        # Keep tamper checking exact on the normalized value written to disk.
        value=bridge._normal(self.record(state,detail))
        if self.manifest_data is None:
            bridge._write_new(self.manifest,value,self.manifest_limit)
        else:
            # We own this file. Neither Dot nor any other writer can alter
            # flow control. Detect tampering before updating, never read it
            # as task authority.
            if bridge._json_bytes(bridge._read(self.manifest,self.manifest_limit))!=bridge._json_bytes(self.manifest_data):
                raise DotFlowStopped("Dot 流程记录被改动；为避免串任务，停止本次预览。")
            tmp=self.directory/("workflow-"+uuid.uuid4().hex+".tmp")
            bridge._write_new(tmp,value,self.manifest_limit)
            try:os.replace(tmp,self.manifest)
            finally:
                if tmp.exists() and tmp.is_file():tmp.unlink()
        self.manifest_data=value
        self.last_heartbeat=time.monotonic()

    def workflow_command(self):
        if self.until_minutes:
            automatic=self.until_minutes==-1
            limits=("no overall time or round cap. Each fresh job has a 30-minute response window. "
                    "Match its deadline_utc to manifest expires_utc; never extend an existing job. "
                    if automatic else f"absolute deadline {iso(self.expiry)}; stop after "
                    f"{MAX_NO_PROGRESS} consecutive locally recorded rounds without material progress. ")
            retry=("and the local controller explicitly issued a new job" if automatic else
                   f"and no_progress_streak is below {MAX_NO_PROGRESS}")
            expiry="current job expiry" if automatic else "either deadline (earlier)"
            return (
                f"Please use the current Dot and independent subagents for this EasyECO V3 read-only continuous preview. "
                f"Monitor ONLY this manifest on the connected computer: {self.manifest}; session_id={self.session_id}, "
                f"source_binding_sha256={self.source_sha}, scope_sha256={self.scope_sha}. "
                f"Explicit user authorization: until_minutes={self.until_minutes}; max_rounds=null; max_requests=null; "
                f"each round {' -> '.join(self.stages)}; {limits}"
                "This is a new V3 session, not permission to extend an old session. "
                "Read only this manifest and its current request; do not scan unrelated tasks or change manifest/project. "
                "Process only state=waiting and unchanged session/source/scope/time authorization. "
                "Match current.stage, round, job_id, input_sha256, request_sha256 and workflow against request and response_template. "
                "Recompute canonical JSON SHA256 (sorted keys, UTF-8, ensure_ascii=false, no spaces) for scope, source, "
                "request body (excluding request_sha256/response_template), and input identity "
                "(stage/source/skill_instructions/payload/result_schema/workflow). Match workflow.position to the next "
                "accepted response ordinal, previous_feedback_sha256 to the previous rejected round, and "
                "workflow.until_minutes/deadline_utc to this explicit authorization. "
                "Each stage requires a suitable independent subagent using only actual request data and result_schema. "
                "Keep response_template metadata unchanged; atomically write only result in UTF-8 to current.response_path "
                "without overwrite. If response exists, wait; never repeat completed tasks. "
                "No signing, fake evidence, manufacturing approval, source writes, unrelated services or other workflows. "
                "Wait for the next stage in order. Start round+1 plan only if manifest records prior round as rejected, "
                f"with actual feedback and completed/skipped stages, {retry}. "
                "The new stage/job/ordinal must be fresh; no round regression/jump, repeated or changed job, inconsistent history. "
                "Audit requires actual trial routing; never invent an audit for a skipped stage. "
                f"Stop on stale heartbeat over five minutes, {expiry}, stop/timeout/cancel, source/scope/binding "
                "changes, invalid response, inconsistent history, or state complete/cancelled/failed/timeout/invalid_response. "
                "Do not waive a negative independent review or audit; final rejected best preview is read-only, never release. "
                "Return status when finished. Do not extend any deadline or start another session."
            )
        if self.max_revisions:
            # V2 explicitly authorizes only this bounded round controller.
            # Dot receives the instruction from the user, not a background send.
            return (
                f"Please use the current Dot and independent subagents for this EasyECO V2 read-only preview. "
                f"Monitor ONLY this manifest on the connected computer: {self.manifest}; session_id={self.session_id}, "
                f"source_binding_sha256={self.source_sha}, scope_sha256={self.scope_sha}. "
                f"Authorized revisions={self.max_revisions}; max_rounds={self.max_rounds}; max_requests={self.max_requests}; "
                f"each round { ' -> '.join(self.stages) }; absolute deadline {iso(self.expiry)}. "
                "Only read this manifest and its current request; do not scan other tasks or edit manifest/project. "
                "Process only state=waiting and unchanged session/source/scope/authorization. Match current.stage, "
                "round, job_id, input_sha256, request_sha256 and workflow binding against the request and "
                "response_template; recompute canonical JSON SHA256 (sorted keys, UTF-8, ensure_ascii=false, no spaces) "
                "for scope, source, request body (excluding request_sha256 and response_template), and input identity "
                "(stage/source/skill_instructions/payload/result_schema/workflow). Match workflow.position to the "
                "next accepted response ordinal, and previous_feedback_sha256 to the prior rejected round. "
                "If an existing response exists, never overwrite it; wait for the next manifest update. "
                "For each stage use a separate suitable subagent evaluating only actual request data and result_schema. "
                "Keep response_template metadata exactly; write only its result atomically in UTF-8 to "
                "current.response_path, without overwrite. Do not sign, approve manufacturing, invent evidence, "
                "change project, call unrelated services, or dispatch other workflows. "
                "Within a round wait for the next stage in order. A later round is authorized only when the local "
                "manifest records the previous round as rejected, with actual feedback and completed/skipped stages. "
                "Then accept a fresh plan job in round+1, not a duplicate stage/job in the same round. "
                "If there was no real routing trial, no audit may be fabricated; a skipped stage needs recorded failure. "
                "Stop on stale heartbeat over five minutes, either deadline (take earlier), source/scope changed, "
                "round regression/jump, repeated or changed job, inconsistent history, exceeding budget, or "
                "complete/cancelled/failed/timeout/invalid_response. Do not rerun completed responses. "
                "Use real review and audit rejection; final rejected best candidate is only for viewing, never release. "
                "Return status when finished. No additional rounds without a new explicit authorization."
            )
        return (
            f"请当前 Dot 处理 EasyECO 单次只读预览流程，只监测已连接电脑上这一份 workflow.json：{self.manifest}。"
            f"session_id={self.session_id}，source_binding_sha256={self.source_sha}，scope_sha256={self.scope_sha}。"
            f"最多 {len(self.stages)} 项任务，顺序 {'→'.join(self.stages)}；从当前等待阶段开始，之前已校验阶段不重复；截止 {iso(self.expiry)}。"
            "只读该 manifest；不扫描其它任务或目录，不修改 manifest。只有状态 waiting 且 current 的阶段、job_id、"
            "请求摘要与该次 request.json/response_template 全匹配、源和scope不变才处理（遵守流程与current请求两个截止，取更早）。若回执文件已存在，不覆盖，等待下一阶段。"
            "每阶段使用当前 Dot 调用合适子智能体，仅按请求的 result_schema 和 PCB Skill 评估，"
            "保留 response_template 元数据，用真实 result 替换空对象，将 UTF-8 JSON 原子保存至 current.response_path。"
            "不要修改工程，不生成批准、签名或虚假验收。处理后只监测此 manifest 的下一阶段；"
            "状态 complete、cancelled、failed、timeout、invalid_response，源/参数改变，阶段重复换job、回退、"
            "记录超过5分钟无更新，或到期即停止，不处理其它工作流。若需要额外修订，等我另行授权。"
            "完成后告诉我。"
        )

    def show_pending(self,pending,stage,request):
        item=dict(stage=stage,job_id=request["job_id"],input_sha256=request["input_sha256"],
                  request_sha256=request["request_sha256"],request_path=pending.request_path,
                  response_path=pending.response_path,expires_utc=request["expires_utc"])
        if self.rework:
            expected=self.workflow_binding(stage)
            if (bridge._json_bytes(request.get("workflow"))!=bridge._json_bytes(expected)
                    or bridge._json_bytes(request["response_template"].get("workflow"))!=bridge._json_bytes(expected)):
                raise DotFlowStopped("Round/request/template binding mismatch")
            item.update(round=self.round,workflow=expected)
        self.current=item
        self.update("waiting","等待用户送交当前 Dot，回执出现并验证后本地自动继续")
        data=pending.to_dict()
        data.update(workflow_path=str(self.manifest),workflow_command=self.workflow_command(),
                    session_id=self.session_id,count=self.max_requests,
                    position=len(self.history)+1 if self.rework else self.stages.index(stage)+1,
                    expires_utc=iso(self.expiry),history=list(self.history))
        if self.rework:data.update(self.round_event())
        emit("PENDING",data)

    def wait_stage(self,system,payload,stage,schema):
        self.verify()
        if self.until_minutes==-1:
            # Only a new validated stage gets a new response window. Polling cannot extend it.
            self.deadline=time.monotonic()+MAX_SECONDS
            self.expiry=now()+dt.timedelta(seconds=MAX_SECONDS)
        if self.rework:
            used=len(self.round_history())
            capped=(not self.until_minutes and (self.round>self.max_rounds or len(self.history)>=self.max_requests))
            if (len(self.rounds)!=self.round-1 or capped
                    or (self.until_minutes>0 and self.no_progress_streak>=MAX_NO_PROGRESS)
                    or used>=len(self.stages) or stage!=self.stages[used]):
                raise DotFlowStopped("Unauthorized or repeated revision workflow stage" if self.until_minutes else "Unauthorized or repeated V2 workflow stage")
            kwargs={"workflow":self.workflow_binding(stage)}
        else:
            used=len(self.history)
            kwargs={}
        if not self.rework and (used>=len(self.stages) or stage!=self.stages[used]):
            raise DotFlowStopped("本次授权只允许按顺序完成固定阶段；前序方案未满足本地约束或独立复核要求。请检查回执，必要时调整参数后重新确认，不能自动新建修订任务。")
        try:
            bridge.structured(self.config,system,payload,stage=stage,project=self.project,schema=schema,prepare_only=True,**kwargs)
        except bridge.DotPending as pending:
            pending_alias=pending
        else:
            raise DotFlowStopped("Dot 任务准备没有返回确定的请求路径。")
        return self._await_pending(pending_alias,system,payload,stage,schema,kwargs)

    def _await_pending(self,pending,system,payload,stage,schema,kwargs=None):
        kwargs=kwargs or {}
        request_path=Path(pending.request_path)
        response_path=Path(pending.response_path)
        if (request_path.name!="request.json" or response_path!=request_path.with_name("response.json")
                or not request_path.is_relative_to(self.root)):
            raise DotFlowStopped("Dot 请求路径不属于当前任务目录。")
        request=bridge._read(request_path,bridge.MAX_REQUEST)
        expiry=dt.datetime.fromisoformat(request["expires_utc"])
        self.show_pending(pending,stage,request)
        last=None;ticks=0;blocked=False
        while True:
            retry=self.control()
            if now()>=expiry:
                raise DotFlowStopped("本阶段请求已过期，请重新确认预览，不自动创建替代请求。")
            if time.monotonic()-self.last_check>=RECHECK:self.verify()
            if time.monotonic()-self.last_heartbeat>=HEARTBEAT:self.update(self.state,self.detail)
            if blocked:
                if retry:
                    blocked=False;last=None;ticks=0
                    self.show_pending(pending,stage,request)
                else:
                    time.sleep(POLL);continue
            if retry:last=None;ticks=0
            try:
                info=response_path.lstat()
            except FileNotFoundError:
                last=None;ticks=0;time.sleep(POLL);continue
            sig=(info.st_size,info.st_mtime_ns,info.st_ino,info.st_mode,info.st_nlink)
            if sig!=last:
                last=sig;ticks=1;time.sleep(POLL);continue
            ticks+=1
            if ticks<STABLE_TICKS:
                time.sleep(POLL);continue
            # Only the unchanged request whose file just settled may advance.
            self.verify()
            if bridge._json_bytes(bridge._read(request_path,bridge.MAX_REQUEST))!=bridge._json_bytes(request):
                raise DotFlowStopped("Dot 请求已变化，请重新确认预览。")
            try:
                bridge._plain(response_path,False)
                result=bridge.structured(self.config,system,payload,stage=stage,project=self.project,
                                         schema=schema,expected_request=request_path,**kwargs)
            except (bridge.DotBridgeError,OSError) as exc:
                if any(k in str(exc) for k in ("当前等待的 Dot 请求已被更新","本次等待的 Dot 请求已过期","当前等待的请求与工程","Dot 请求内容已改变")):
                    raise DotFlowStopped(str(exc)) from exc
                # A correctly identified but malformed/invalid response must
                # not cause repeated polls/requests. Explicit local Retry only.
                blocked=True;last=None;ticks=0
                self.update("invalid_response","回执未通过本地校验；自动等待已暂停")
                error=dict(stage=stage,error=str(exc)[:1200],request_path=str(request_path),
                           response_path=str(response_path),session_id=self.session_id,
                           workflow_path=str(self.manifest))
                if self.rework:error.update(self.round_event())
                emit("ERROR",error)
                if self.rework:raise DotFlowStopped("Invalid V3 response; stopped" if self.until_minutes else "Invalid V2 response; stopped") from exc
                continue
            self.verify()
            row=dict(self.current,state="response_validated")
            if self.rework:
                if stage=="review":row["revise"]=result["revise"]
                if stage=="audit":row["accept"]=result["accept"]
            self.history.append(row)
            self.update("running","已读取并校验当前回执；继续本地几何计算或独立复核（不等于电气通过）")
            event=dict(stage=stage,session_id=self.session_id,
                       position=len(self.history) if self.rework else self.stages.index(stage)+1,
                       count=self.max_requests,detail=self.detail)
            if self.rework:event.update(self.round_event())
            emit("ACCEPTED",event)
            return result

    def finish(self,state,detail):
        if self.rework and self.state in ("complete","failed","cancelled","timeout","invalid_response"):
            return
        try:self.update(state,detail)
        except Exception:
            # Never overwrite a manipulated manifest. Its fixed expiry and
            # stale heartbeat still terminate the user's monitoring instruction.
            pass

def structured(config,system,payload,*,stage,project,schema):
    global _ACTIVE
    scope=config["dot_flow_scope"]
    if _ACTIVE is None:
        _ACTIVE=Flow(config,project,scope,config.get("dot_wait_seconds",MAX_SECONDS))
    elif _ACTIVE.project!=str(Path(project).resolve()) or bridge._json_bytes(_ACTIVE.scope)!=bridge._json_bytes(scope):
        raise DotFlowStopped("本次 Dot 预览参数或工程已发生变化。")
    if _ACTIVE.until_minutes and config.get("dot_wait_seconds")!=(MAX_SECONDS if _ACTIVE.until_minutes==-1 else _ACTIVE.until_minutes*60):
        raise DotFlowStopped("V3 explicit total time changed")
    return _ACTIVE.wait_stage(system,payload,stage,schema)

def check_active():
    if _ACTIVE is None:raise DotFlowStopped("本次 Dot 预览未执行有效的固定阶段。")
    _ACTIVE.verify()
    if _ACTIVE.rework:
        if (len(_ACTIVE.rounds)!=_ACTIVE.round or _ACTIVE.rounds[-1]["status"]!="accepted"
                or [row["stage"] for row in _ACTIVE.round_history()]!=_ACTIVE.stages):
            raise DotFlowStopped("V3 preview is not an independently reviewed complete round" if _ACTIVE.until_minutes else "V2 preview is not an independently reviewed complete round")
        return
    if [row["stage"] for row in _ACTIVE.history]!=_ACTIVE.stages:
        raise DotFlowStopped("Dot 预览还有未核对阶段，不能展示完成结果。")

def record_round(**kwargs):
    if _ACTIVE is None:raise DotFlowStopped("No active V2 workflow")
    return _ACTIVE.record_round(**kwargs)

def finish(state,detail):
    if _ACTIVE is not None:_ACTIVE.finish(state,detail)

def finish_if_running():
    if _ACTIVE is not None and _ACTIVE.state not in ("complete","cancelled","timeout","failed"):
        _ACTIVE.finish("failed","本地预览进程异常结束；请重新确认预览。")
