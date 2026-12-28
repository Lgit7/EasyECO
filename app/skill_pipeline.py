"""Strict, local, staged PCB Skill execution. Independent candidates only; no publishing."""
import argparse, hashlib, importlib, json, math, os, sys, uuid, tempfile
from datetime import datetime, timezone
from pathlib import Path
from native import decode, read, records
from full_route_intent import validate as validate_full_route
from bom import inventory
from pcb_review import inspect_project
from output_paths import allowed_destination, copy_project, plain
from transaction import binding, validate
from dot_bridge import project_binding
from native_drc import run as native_run, summarize
from native_authority import require_current, require_pair, require_candidate_drc, saved_identity

STAGES = (
    ("layout", "功能簇布局", "skill_layout_stage"),
    ("route", "关键回路试走与完整布线", "skill_route_stage"),
    ("copper", "创建并原生重铺铜", "skill_copper_stage"),
    ("finish", "丝印与泪滴精修", "skill_finish_stage"),
    ("release", "独立图面与制造层验收", "skill_release_stage"),
)
NAMES = {k:title for k,title,_ in STAGES}
AUTH = dict(operate_copies=True, native=True, native_offline=True, external_ai=False, publish=False)

def now():
    return datetime.now(timezone.utc).isoformat()

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def dump(path, value):
    tmp = path.parent / (path.name+"."+uuid.uuid4().hex+".tmp")
    with tmp.open("x",encoding="utf8") as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)

def must(ok, message):
    if not ok:
        raise ValueError(message)

def progress(message):
    print("EASYECO_PROGRESS "+message,file=sys.stderr,flush=True)

def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def source_identity(index, original):
    return project_binding({"dot_source":str(original)},index)

def policy_load(path, index, *, route_api_config_sha256=None):
    raw=Path(path).read_bytes()
    must(0<len(raw)<=2*1024*1024,"设计约束文件为空或过大")
    policy=decode(raw.decode("utf-8-sig"))
    must(isinstance(policy,dict),"设计约束必须是 JSON 对象")
    # Accept a structured engineering dossier as well as flat UI parameters,
    # but do not silently overwrite competing requirements.
    for group in ("rules","policy"):
        if group in policy:
            section=policy.pop(group)
            must(isinstance(section,dict),"工程约束组不是对象 "+group)
            for k,v in section.items():
                must(k not in policy or policy[k]==v,"工程约束组与界面冲突 "+k)
                policy[k]=v
    if "source_pcb_sha256" in policy:
        must(policy["source_pcb_sha256"].lower()==file_sha(inspect_project(index)[2]).lower(),"工程约束来自其他PCB版本，重新核对")
    # Settings are engineering data, never code or acceptance / credentials.
    for k in ("passed","approve","approved","release_ready","publish","authorization","candidate","source","stage_dir","review_receipt","reviewer_receipt","external_ai","route_api_config_sha256","ask_ai","tool","command"):
        must(k not in policy,"设计约束不能替代阶段执行或审核授权: "+k)
    for k in ("width_mil","clearance_mil"):
        n=policy.get(k)
        must(type(n) in (int,float) and math.isfinite(n) and 0<n<=200,"需要有限的正数 "+k)
    known={n for p in read(index)["parts"].values() for n in p["pins"].values() if n}
    for k in ("ground_nets","critical_nets","priority"):
        if k in policy:
            v=policy[k]
            must(isinstance(v,list) and len(v)==len(set(v)) and all(isinstance(n,str) and n in known for n in v),"未找到所选实际网络 "+k)
    must(policy.get("ground_nets"),"指定真实地网，不能自动猜测")
    widths=policy.get("widths",{})
    must(isinstance(widths,dict) and set(widths)<=known and all(type(w) in (int,float) and math.isfinite(w) and policy["width_mil"]<=w<=200 for w in widths.values()),"网络线宽约束无效")
    if "route_layers" in policy:
        v=policy["route_layers"]
        must(isinstance(v,list) and v and all(type(x) is int and 1<=x<=32 for x in v) and len(v)==len(set(v)),"布线层选择无效")
    if 'teardrop_allowed_nets' in policy:
        nets=policy['teardrop_allowed_nets']
        must(type(nets)==list and nets and set(nets)<=known & {'+5V','VEE'},'泪滴仅支持工程中的 +5V 和 VEE')
        count=policy.get('teardrop_trial_count',2)
        must(type(count)==int and 1<=count<=3,'泪滴试验限制 1 至 3 处')
    return validate_full_route(policy,api_fingerprint=route_api_config_sha256),file_sha(Path(path))

def preserved(base,candidate,original_files,original_parts,original_bom):
    idx,files,board,_=inspect_project(candidate)
    must(set(files)==set(original_files),"阶段增删了原生设计文档")
    must(all(v==files[k] for k,v in original_files.items() if not k.endswith(".epcb2")),"阶段修改原理图或其他受保护设计文档")
    parts=read(idx)["parts"]
    must(set(parts)==set(original_parts),"阶段修改器件集合")
    for r,p in parts.items():
        old=original_parts[r]
        must(p["pins"]==old["pins"] and p["footprint"]==old["footprint"],"阶段变更引脚网络或封装 "+r)
    must(inventory(idx)==original_bom,"阶段修改 BOM")
    return files,board

def layout_route_updates(updates,evidence,board):
    """Translate actual native-mil connector corridors to strict router mm constraints."""
    if "mechanical_keepouts" not in updates:
        return updates
    raw=updates["mechanical_keepouts"]
    must(isinstance(raw,list),"布局机械走廊格式无效")
    selected=[c for c in evidence.get("candidates",[]) if c.get("candidate")==evidence.get("selected")]
    must(len(selected)==1,"缺少选中布局走廊证据")
    mechanical=selected[0].get("mechanical",{})
    must(isinstance(mechanical,dict) and canonical(raw)==canonical([v["corridor"] for v in mechanical.values()]),"布局走廊与选中几何不一致")
    outlines=[o for t,i,o in records(board,"PCB") if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
    must(len(outlines)==1,"机械走廊必须有明确实际板框")
    path=outlines[0]["path"]
    must(path[0]=="R" and len(path)>=5 and (len(path)<6 or abs(path[5]) in (0,180)),"机械走廊暂只支持实际矩形板框")
    x,y,w,h=path[1:5]
    must(all(type(v) in (int,float) and math.isfinite(v) for v in (x,y,w,h)) and w>0 and h>0,"板框尺寸无效")
    if len(path)>=6 and abs(path[5])==180:x-=w;y+=h
    bounds=(x,y-h,x+w,y)
    converted=[];details=[]
    for ref,v in mechanical.items():
        r=v["corridor"]
        must(len(r)==4 and all(type(z) in (int,float) and math.isfinite(z) for z in r) and r[0]<=r[2] and r[1]<=r[3],"无效原生连接器走廊 "+ref)
        a,b,c,d=max(bounds[0],r[0]),max(bounds[1],r[1]),min(bounds[2],r[2]),min(bounds[3],r[3])
        edge=v.get("edge")
        touches=(edge=="left" and abs(r[0]-bounds[0])<1e-5 and d-b>1e-6) or (edge=="right" and abs(r[2]-bounds[2])<1e-5 and d-b>1e-6) or (edge=="bottom" and abs(r[1]-bounds[1])<1e-5 and c-a>1e-6) or (edge=="top" and abs(r[3]-bounds[3])<1e-5 and c-a>1e-6)
        must(touches,"走廊方向/跨度不接声明的实际板边 "+ref)
        if c-a<=1e-6 or d-b<=1e-6:
            # Zero-area corridor on a board edge is an outward-only opening;
            # the router's copper boundary already excludes the exterior.
            edge=v.get("edge"); on_edge=(edge=="left" and abs(r[0]-bounds[0])<1e-5 and abs(r[2]-bounds[0])<1e-5) or (edge=="right" and abs(r[0]-bounds[2])<1e-5 and abs(r[2]-bounds[2])<1e-5) or (edge=="bottom" and abs(r[1]-bounds[1])<1e-5 and abs(r[3]-bounds[1])<1e-5) or (edge=="top" and abs(r[1]-bounds[3])<1e-5 and abs(r[3]-bounds[3])<1e-5)
            must(on_edge,"内部空机械走廊不可忽略 "+ref)
            details.append(dict(ref=ref,corridor_mil=r,inside_board_area_mm2=0,decision="outside_or_edge_only"))
            continue
        rect=dict(rect_mm=[a*.0254,b*.0254,c*.0254,d*.0254],layers=[1,2],kind="keepout",label="connector:"+ref)
        converted.append(rect);details.append(dict(ref=ref,corridor_mil=r,route_keepout=rect,decision="keepout_on_both_layers"))
    evidence["route_corridor_conversion"]=details
    updates=dict(updates,mechanical_keepouts=converted)
    if "critical_pairs" in updates:
        rows=[]
        for pair in updates["critical_pairs"]:
            must(isinstance(pair,dict) and not (set(pair)-{"net","from","to","branch_only"}) and {"net","from","to"}<=set(pair),"关键支路转换有未知字段")
            rows.append({k:pair[k] for k in ("net","from","to")})
        updates["critical_pairs"]=rows
    return updates

def evidence_gate(key,evidence,candidate,board,files,prior=None):
    """Bind each trusted stage's technical evidence to the actual chosen file."""
    if key=="layout":
        selected=evidence.get("selected")
        rows=[x for x in evidence.get("candidates",[]) if x.get("candidate")==selected]
        must(len(rows)==1 and Path(selected).resolve()==candidate and rows[0].get("pcb_sha256")==file_sha(board),"布局候选证据与实际工程不一致")
        r=rows[0]
        must(not r.get("issues") and bool(r.get("trial_paths")) and all(x.get("status")=="geometry_trial" for x in r["trial_paths"]),"布局关键网试走或几何未通过")
    elif key=="route":
        selected=evidence.get("selected")
        rows=[x for x in evidence.get("attempts",[]) if x.get("name")==selected]
        must(len(rows)==1 and Path(rows[0].get("project","")).resolve()==candidate and rows[0].get("pcb_sha256")==file_sha(board),"选中布线证据与工程不一致")
        r=rows[0]
        must(r.get("protected_critical") is True and r.get("protected_original_merged_exact") is True
             and not r.get("errors") and not r.get("unconnected") and not r.get("clearance_violations")
             and not r.get("edge_violations") and not r.get("region_violations") and not r.get("layer_violations")
             and r.get("right_angles")==0 and r.get("segments",0)>0 and r.get("gap_violations")==[] and isinstance(r.get("preflight"),dict) and r["preflight"].get("other_net_in_gap")==[],"实际关键网或路由几何证据不足")
    elif key=="copper":
        actual=evidence.get("actual_copper") or []; pours=evidence.get("saved_pours") or []
        must(evidence.get("candidate_binding")==files and actual and pours and all(x.get("path_count",0)>0 for x in actual),"实际原生铜证据与候选不一致")
        must({x["id"] for x in actual}=={x["id"] for x in pours},"未验证全部铺铜实铜")
        cam=evidence.get("cam",{}).get("after",{})
        must(cam and not cam.get("shorts") and not cam.get("splits") and cam.get("ground_root_count")==1,"独立CAM铜形/连通证据未通过")
        op=evidence.get("native_operation",{})
        must(op.get("saved") is True and op.get("rebuilt",0)>0,"未原生重铺保存")
    elif key=="finish":
        silk=evidence.get("silk_candidate")
        if silk:
            must(prior is not None and evidence.get("index_binding")==prior and silk.get("input_pcb_sha256")==evidence.get("pcb_sha256")
                 and Path(silk.get("candidate_index","")).resolve()==candidate and silk.get("candidate_pcb_sha256")==file_sha(board)
                 and silk.get("changed_designators",0)>0,"实际丝印候选版本或输入证据不一致")
        else:
            must(evidence.get("pcb_sha256")==file_sha(board) and evidence.get("index_binding")==files,"精修实际候选或复核版本不一致")
        must("teardrop_candidates" in evidence and "silk_review" in evidence,"缺少真实精修审核")
    elif key=="release":
        receipt=evidence.get("native_capture",{})
        must(receipt.get("design_files")==files and receipt.get("pcb_sha256")==file_sha(board),"制造独立证据版本错误")
        must(receipt.get("flylines")==0 and evidence.get("native_report",{}).get("summary",{}).get("clean") is True,"原生全板验证未通过")

def protected_scope(key,before_board,after_board,before_index,after_index):
    # Only the layout stage may change component geometry or board outline.
    if key!="layout":
        must(read(before_index)["parts"]==read(after_index)["parts"],"非布局阶段修改了器件摆位或属性")
    def shapes(board):
        kept=[]
        for t,i,o in records(board,"PCB"):
            if not o:continue
            if t in ("RULE_SELECTOR","RULE","LAYER","REGION") or (t=="POLY" and o.get("polyType")=="BOARD_OUTLINE"):
                kept.append(canonical([t,o]))
        return sorted(kept)
    if key!="layout":
        must(shapes(before_board)==shapes(after_board),"阶段修改板框、规则、层或禁止区域")
    if key=="release":
        must(binding(before_index)==binding(after_index),"独立验收必须只读同一最终候选")
    # Route must not modify original component graphics. Copper/finish stage
    # modules perform detailed primitive allowlists for their own scope.
    if key in ("copper","finish"):
        def paths(board):
            return sorted(canonical([t,o]) for t,i,o in records(board,"PCB") if o and t in ("LINE","ARC","VIA"))
        must(paths(before_board)==paths(after_board),"铺铜或精修阶段改变已验收线路几何")

def inside(path, root):
    path=Path(path)
    must(path.is_absolute(),"候选路径不是绝对路径")
    resolved=path.resolve(strict=True)
    must(resolved.is_relative_to(root) and resolved!=root,"候选路径越出当前阶段目录")
    for ancestor in [path,*path.parents]:
        if not ancestor.resolve().is_relative_to(root):break
        plain(ancestor, directory=ancestor!=path)
    return resolved

def artifact_manifest(stage_dir):
    result={}
    # Report and artifact names are bound to this stage, not external paths.
    for path in sorted(stage_dir.rglob("*")):
        plain(path,path.is_dir())
        if path.is_file() and path!=stage_dir/"stage-result.json":
            result[path.relative_to(stage_dir).as_posix()]=file_sha(path)
    return result

def execute(index, run_dir, policy_path, original_source=None, *, diagnostic=False, route_api_config_sha256=None):
    index, source_files, _, _=inspect_project(index)
    original=Path(original_source or index).resolve(strict=True)
    run_dir=Path(run_dir).resolve(strict=True)
    plain(run_dir)
    must(allowed_destination(index.parent,run_dir),"输出目录与源项目冲突")
    manifest_path=run_dir/"skill-flow.json"
    must(not manifest_path.exists() and not (run_dir/"stages").exists(),"任务目录已有流程，不能复用旧报告")
    policy,policy_sha=policy_load(policy_path,index,route_api_config_sha256=route_api_config_sha256)
    original_binding=source_identity(index,original)
    source_parts=read(index)["parts"]
    source_bom=inventory(index)
    policy_original=dict(policy)
    (run_dir/"stages").mkdir()
    data=dict(protocol="easyeco-skill-flow-v1",session_id=uuid.uuid4().hex,created_utc=now(),
              state="running",diagnostic=bool(diagnostic),published=False,release_ready=False,source=str(index),original_source=str(original),
              source_binding=original_binding,source_files=source_files,policy_sha256=policy_sha,
              policy=policy_original,stages=[],issues=[],candidate=None,
              manifest=str(manifest_path))
    dump(manifest_path,data)
    from skill_study_evidence import capture as study_capture, unchanged as study_unchanged, stage_reference
    study_snapshot=None
    def unchanged():
        if study_snapshot is not None:study_unchanged(study_snapshot)
        must(binding(index)==source_files and source_identity(index,original)==original_binding,"原工程已变化，停止；旧候选不可验收")
        must(file_sha(Path(policy_path))==policy_sha,"设计约束已变化，停止")
    stage_registry=[]
    def recheck_stages():
        for directory, expected in stage_registry:
            must(file_sha(directory/"stage-result.json")==expected["report_sha256"],"前序阶段报告已变化")
            must(artifact_manifest(directory)==expected["artifacts"],"前序阶段证据或候选已变化")
    def save_stage(key,title,status,issues,evidence,stage_dir,files=None,project=None,in_files=None):
        if study_snapshot is not None and not (status=='blocked' and not evidence):
            evidence=dict(evidence,study_reference_stage=stage_reference(study_snapshot,key,evidence,in_files,files))
        stage=dict(stage=key,title=title,status=status,issues=issues,evidence=evidence,
                   input_binding=in_files,output_binding=files,candidate=str(project) if project else None,
                   ended_utc=now(),artifacts=artifact_manifest(stage_dir))
        dump(stage_dir/"stage-result.json",stage)
        stage["report_sha256"]=file_sha(stage_dir/"stage-result.json")
        stage_registry.append((stage_dir,stage))
        data["stages"].append(stage)
        if project:
            data["candidate"]=str(project)
        dump(manifest_path,data)
    try:
        pre=run_dir/"stages"/"00-preflight"
        pre.mkdir()
        study_snapshot=study_capture()
        data['study_snapshot']=study_snapshot
        dump(manifest_path,data)
        progress("完整 Skill · 0/5 原生双网表与源工程预检")
        baseline=native_run(index,pcb_scope=True,netlist_authority=True,original_source=original)
        source_saved=saved_identity(index)[0]
        dump(pre/"native-baseline.json",baseline)
        authority=require_current(index,baseline.get("native_authority"),original_source=original)
        check=summarize(baseline)
        must(not check["schematic"].get("fatalError") and not check["schematic"].get("error"),"原生原理图存在错误")
        must(set(check["pcb"])<= {"No Connection"},"原生未布线基线存在非开路违规")
        unchanged()
        save_stage("preflight","源工程预检","passed",[],{"native":str(pre/"native-baseline.json"),"matched_pins":authority["matched_pins"],"baseline_errors":check},pre,source_files,None,source_files)
        current=index
        current_binding=source_files
        for count,(key,title,module) in enumerate(STAGES,1):
            unchanged()
            recheck_stages()
            must(binding(current)==current_binding,"上阶段候选被修改")
            stage_dir=run_dir/"stages"/f"{count:02d}-{key}"
            stage_dir.mkdir()
            clone=stage_dir/"input"
            copy_project(current.parent,clone)
            staged=clone/current.name
            must(binding(staged)==current_binding,"阶段复制不一致")
            progress(f"完整 Skill · {count}/{len(STAGES)} {title}")
            layout_policy=dict(policy,ground=policy.get("ground",policy["ground_nets"]))
            context=dict(stage_dir=stage_dir,policy=json.loads(canonical(layout_policy if key=="layout" else policy)),
                         rules={k:v for k,v in policy.items() if k in {"board_mm","allow_benchmark_board_mm","edge_mm","assembly_gap_mm","width_mil","clearance_mil","connectors","functional_links","functional_links_binding"}},
                         layout_benchmark=policy.get("layout_benchmark"),prefer_verified_benchmark=policy.get("prefer_verified_benchmark") is True,
                         study_snapshot=json.loads(canonical(study_snapshot)),
                         previous=json.loads(canonical(data["stages"])),previous_evidence=json.loads(canonical(data["stages"])),
                         source_binding=source_files,index_binding=current_binding,
                         original_source_binding=original_binding,authorization=dict(AUTH,external_ai=bool(key=="route" and route_api_config_sha256)),diagnostic=bool(diagnostic),
                         route_api_config_sha256=route_api_config_sha256 if key=="route" else None,
                         source_index=index,baseline_index=index,session_id=data["session_id"],
                         native_baseline=json.loads(canonical(baseline)),
                         routing_policy={k:v for k,v in policy.items() if k in {
                             "route_engine","route_paths","route_paths_pcb_sha256","critical_nets","critical_pairs","priority","widths","width_mil","clearance_mil","route_layers",
                             "ground","ground_nets","zones","reserved_corridors","mechanical_keepouts","net_layers","route_probe",
                             "edge_mil","max_short_segments","max_detour_ratio","max_critical_length_mm","max_critical_vias","defer_ground"}})
            try:
                # Callable comes only from bundled executable code, never user JSON.
                env_keys=("TEMP","TMP","TMPDIR")
                old_env={k:os.environ.get(k) for k in env_keys}
                old_temp=tempfile.tempdir
                scratch=stage_dir/"_scratch";scratch.mkdir()
                try:
                    for k in env_keys:os.environ[k]=str(scratch)
                    tempfile.tempdir=str(scratch)
                    result=importlib.import_module(module).run(staged,context)
                finally:
                    tempfile.tempdir=old_temp
                    for k,v in old_env.items():
                        if v is None:os.environ.pop(k,None)
                        else:os.environ[k]=v
                must(isinstance(result,dict),"阶段缺少结构化执行结果")
                status=result.get("status")
                issues=result.get("issues")
                evidence=result.get("evidence")
                must(status in ("passed","blocked","needs_review") and isinstance(issues,list) and isinstance(evidence,dict),"阶段返回无效")
                must(status!="passed" or (bool(evidence) and not issues),"缺少本阶段实证或仍有未解决问题")
                path=result.get("candidate_index") or result.get("candidate") or staged
                candidate=inside(path,stage_dir)
                prior_board=inspect_project(current)[2]
                files,board=preserved(index,candidate,source_files,source_parts,source_bom)
                must(saved_identity(candidate)[0]==source_saved,"阶段变更原生UID、实际封装或全部引脚网络")
                protected_scope(key,prior_board,board,current,candidate)
                unchanged()
                must(binding(current)==current_binding,"阶段改写前序候选")
                if status=="passed" or (diagnostic and status=="needs_review" and result.get("diagnostic_safe") is True and key!="release"):
                    evidence_gate(key,evidence,candidate,board,files,current_binding)
                if status=="passed":
                    if key=="route":
                        must(any(t=="LINE" and o and o.get("netName") for t,i,o in records(board,"PCB")),"全局布线没有实际LINE")
                    elif key=="copper":
                        all_records=list(records(board,"PCB"))
                        pours={i for t,i,o in all_records if t=="POUR" and o and o.get("netName")}
                        active=set()
                        for t,i,o in all_records:
                            if t=="POURED" and o and isinstance(o.get("pourFill"),list) and o["pourFill"]:
                                k=decode(i)
                                if isinstance(k,list) and len(k)==2 and k[0]=="POURED" and k[1] in pours:
                                    active.add(k[1])
                        must(pours and active==pours,"铺铜定义与渲染缓存需逐ID关联，孤立旧缓存不能通过")
                    elif key=="release":
                        # Independent final strict native gate; no cached authority receipt.
                        final=native_run(candidate,pcb_scope=True,netlist_authority=True)
                        proof=require_pair(index,candidate,baseline,final,original_source=original)
                        checks=require_candidate_drc(final)
                        must(validate(board)["passed"],"最终原生格式验证失败")
                        unchanged()
                        must(binding(candidate)==files,"最终候选在制造验收后改变")
                        dump(stage_dir/"native-final.json",final)
                        evidence=dict(evidence,native_final=str(stage_dir/"native-final.json"),native_checks=checks)
                    if key=="release":
                        # Digital manufacturing evidence is not first-article / user signoff.
                        must(not issues,"独立制造验收存在未解决问题")
                updates=result.get("policy_updates") or {}
                must(isinstance(updates,dict),"阶段规则更新格式无效")
                if key=="layout" and (status=="passed" or result.get("diagnostic_safe") is True):
                    updates=layout_route_updates(updates,evidence,board)
                for k,v in updates.items():
                    must(key=="layout" and k in {"critical_nets","critical_pairs","priority","ground","mechanical_keepouts","route_probe"},"未经授权的派生规则更新")
                    if k in policy_original and policy_original[k]!=v:
                        if k in ("critical_nets","priority","critical_pairs","mechanical_keepouts") and isinstance(v,list) and isinstance(policy_original[k],list):
                            v=list({canonical(x):x for x in [*policy_original[k],*v]}.values())
                        else:
                            raise ValueError("阶段覆盖用户设计约束: "+k)
                    must(k not in ("approved","authorization","publish","external_ai","stage_dir","review_receipt","candidate"),"阶段试图覆盖执行权限")
                    policy[k]=v
                recheck_stages()
                save_stage(key,title,status,issues,evidence,stage_dir,files,candidate,current_binding)
                if status!="passed":
                    data.update(state=status,issues=issues or ["阶段未获有效验收"],stopped_at=key)
                    if diagnostic and status=="needs_review" and result.get("diagnostic_safe") is True and key!="release":
                        # Unresolved findings remain in the ledger; downstream is
                        # evidence gathering in an independent candidate only.
                        data["diagnostic_continuations"]=data.get("diagnostic_continuations",[])+[key]
                        progress(f"诊断模式 · {title} 未通过，仅继续收集后续证据")
                        dump(manifest_path,data)
                    else:
                        break
                current,current_binding=candidate,files
            except Exception as error:
                save_stage(key,title,"blocked",[f"{type(error).__name__}: {error}"],{},stage_dir,in_files=current_binding)
                data.update(state="blocked",issues=[str(error)],stopped_at=key)
                break
        else:
            recheck_stages()
            must([s["stage"] for s in data["stages"]]==["preflight",*[k for k,_,_ in STAGES]],"阶段顺序不完整")
            must(diagnostic or all(s["status"]=="passed" for s in data["stages"]),"阶段未按完整顺序通过")
            if diagnostic:
                data.update(state="needs_review",release_ready=False,issues=["诊断模式不签发完整流程通过结论，须重新严格执行。"])
            else:
                data.update(state="ready_for_user_review",release_ready=False,issues=["已通过已实现的阶段门禁；不自动发布，不代表实体板或最终用户批准。"])
        unchanged()
        recheck_stages()
    except Exception as error:
        if not data["stages"] and (run_dir/"stages"/"00-preflight").is_dir():
            try:
                save_stage("preflight","源工程预检","blocked",[str(error)],{},run_dir/"stages"/"00-preflight",in_files=source_files)
            except Exception:
                pass
        data.update(state="blocked",issues=[f"{type(error).__name__}: {error}"],stopped_at="preflight" if not data["stages"] else data["stages"][-1]["stage"])
    data["finished_utc"]=now()
    data["stage_pass_count"]=sum(s["status"]=="passed" for s in data["stages"])
    data["stage_required_count"]=len(STAGES)+1
    dump(manifest_path,data)
    return data

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["run"])
    p.add_argument("index",type=Path)
    p.add_argument("run_dir",type=Path)
    p.add_argument("--policy",required=True,type=Path)
    p.add_argument("--original-source",type=Path)
    p.add_argument("--route-api-config-sha256",help="explicitly authorized API profile fingerprint; only route stage receives authorization")
    p.add_argument("--diagnostic",action="store_true",help="only collect downstream evidence when safe; never pass/release")
    args=p.parse_args()
    try:
        result=execute(args.index,args.run_dir,args.policy,args.original_source,diagnostic=args.diagnostic,route_api_config_sha256=args.route_api_config_sha256)
    except Exception as e:
        result=dict(state="blocked",issues=[str(e)],release_ready=False,published=False,error=str(e))
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    return 0 if result["state"]=="ready_for_user_review" else 1

if __name__=="__main__":
    raise SystemExit(main())
