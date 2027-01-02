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

def layout_rules(policy):
    """Pass only validated engineering layout options, never execution/approval data."""
    if "rotate_components" in policy:
        must(type(policy["rotate_components"]) is bool,"rotate_components must be an explicit boolean")
    result={k:v for k,v in policy.items() if k in {"board_mm","allow_benchmark_board_mm","edge_mm","assembly_gap_mm","width_mil","widths","clearance_mil","connectors","functional_links","functional_links_binding","power_copper_plan","keepout_plan","power_topology","mechanical_axis","external_module_envelope","rotate_components","copper_generation_margin_mm","copper_generation_edge_mm","copper_generation_rule_sha256"}}
    from layout_copper_constraints import explicit_plan
    if (plan:=explicit_plan(policy)) is not None:
        result["copper_plan"]=plan
        # Keep exact non-default reference declarations through the filtered
        # layout policy; legacy GND payloads and separately verified domains unchanged.
        if plan["net"]!="GND":
            result.update(ground=list(policy["ground"]),ground_nets=list(policy["ground_nets"]))
    return result


def policy_load(path, index, *, route_api_config_sha256=None,dot_authorized=False):
    raw=Path(path).read_bytes()
    raw_policy_sha=hashlib.sha256(raw).hexdigest()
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
    layout_rules(policy)  # validate types before any native or geometry stages
    if policy.get('external_module_envelope') is not None:
        must(isinstance(policy.get('source_pcb_sha256'),str) and len(policy['source_pcb_sha256'])==64,'external module envelope requires exact source PCB identity')
    if "source_pcb_sha256" in policy:
        must(policy["source_pcb_sha256"].lower()==file_sha(inspect_project(index)[2]).lower(),"工程约束来自其他PCB版本，重新核对")
    # Settings are engineering data, never code or acceptance / credentials.
    for k in ("passed","approve","approved","release_ready","publish","authorization","candidate","source","stage_dir","review_receipt","reviewer_receipt","external_ai","route_api_config_sha256","ask_ai","ask_dot","dot_authorized","dot_route_plan","dot_layout_request","dot_full_minutes","tool","command"):
        must(k not in policy,"设计约束不能替代阶段执行或审核授权: "+k)
    must(not set(policy)&{"effective_power_width_policy","effective_policy_sha256","effective_power_widths",
                         "effective_copper_generation_guard","copper_generation_guard","copper_generation_edge_mm","copper_generation_rule_sha256"},
         "policy cannot supply internally derived power-width receipts")
    must(not any(str(k).startswith("dot_") for k in policy),"设计约束不能设置 Dot 执行授权或回执")
    for k in ("width_mil","clearance_mil"):
        n=policy.get(k)
        must(type(n) in (int,float) and math.isfinite(n) and 0<n<=200,"需要有限的正数 "+k)
    parts=read(index)["parts"]
    known={n for p in parts.values() for n in p["pins"].values() if n}
    for k in ("ground_nets","critical_nets","priority"):
        if k in policy:
            v=policy[k]
            must(isinstance(v,list) and len(v)==len(set(v)) and all(isinstance(n,str) and n in known for n in v),"未找到所选实际网络 "+k)
    must(policy.get("ground_nets"),"指定真实地网，不能自动猜测")
    if len(policy["ground_nets"])==1:
        from reference_ground import single_reference
        single_reference(policy,parts)

    widths=policy.get("widths",{})
    must(isinstance(widths,dict) and set(widths)<=known and all(type(w) in (int,float) and math.isfinite(w) and policy["width_mil"]<=w<=200 for w in widths.values()),"网络线宽约束无效")
    if "copper_generation_margin_mm" in policy:
        from copper_generation_margin import margin_mm
        margin_mm(policy)
    if "route_layers" in policy:
        v=policy["route_layers"]
        must(isinstance(v,list) and v and all(type(x) is int and 1<=x<=32 for x in v) and len(v)==len(set(v)),"布线层选择无效")
    if "local_reference_visual_receipt" in policy or "local_reference_visual_receipt_sha256" in policy:
        raw=policy.get("local_reference_visual_receipt")
        expected=policy.get("local_reference_visual_receipt_sha256")
        must(isinstance(raw,str) and isinstance(expected,str) and len(expected)==64,"私有视觉证据必须同时给本机路径与摘要")
        local=Path(raw).resolve(strict=True)
        plain(local,False)
        must(local.stat().st_size<=2*1024*1024 and file_sha(local)==expected.lower(),"视觉样板回执已经变化或不支持")
    if 'teardrop_allowed_nets' in policy:
        nets=policy['teardrop_allowed_nets']
        must(type(nets)==list and nets and set(nets)<=known & {'+5V','VEE'},'泪滴仅支持工程中的 +5V 和 VEE')
        count=policy.get('teardrop_trial_count',2)
        must(type(count)==int and 1<=count<=3,'泪滴试验限制 1 至 3 处')
    if 'actual_cam_silk_only' in policy:
        must(type(policy['actual_cam_silk_only']) is bool,'actual_cam_silk_only must be boolean')
    if 'ground_via_rework' in policy:
        from via_neck_stage import validate
        validate(policy,index)
    effective=validate_full_route(policy,api_fingerprint=route_api_config_sha256,dot_authorized=dot_authorized)
    must(file_sha(Path(path))==raw_policy_sha,"policy file changed during validation")
    return effective,raw_policy_sha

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

def evidence_gate(key,evidence,candidate,board,files,prior=None,*,precision_scope=None,precision_stage_binding=None):
    """Bind each trusted stage's technical evidence to the actual chosen file."""
    if key=="layout":
        selected=evidence.get("selected")
        rows=[x for x in evidence.get("candidates",[]) if x.get("candidate")==selected]
        must(len(rows)==1 and Path(selected).resolve()==candidate and rows[0].get("pcb_sha256")==file_sha(board),"布局候选证据与实际工程不一致")
        r=rows[0]
        probe=bool(r.get("trial_paths")) and all(x.get("status")=="geometry_trial" for x in r["trial_paths"])
        local=r.get("local_plan") or {}
        screen=r.get("route_screen") or {}
        attempts=screen.get("attempts") or []
        cost=screen.get("score")
        complete=bool(local.get("route_paths")) and local.get("route_paths_pcb_sha256")==file_sha(board) and bool(attempts) and type(cost) in (int,float) and math.isfinite(cost) and attempts[-1].get("errors")==[]
        must(not r.get("issues") and (probe or complete),"布局关键网试走或真实全板规划证据未通过")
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
        if evidence.get("domain_plan"):
            roots=cam.get("domain_reference_roots",{})
            must(set(roots)==set(evidence["domain_plan"].get("ground_nets",[])) and all(v==1 for v in roots.values())
                 and cam.get("domain_outside")=={} and cam.get("domain_barrier_overlap_mm2")=={},"separate physical domain graph not verified")
        op=evidence.get("native_operation",{})
        must(op.get("saved") is True and op.get("rebuilt",0)>0,"未原生重铺保存")
        from precision_cam_scope import validate as validate_precision,MODE,digest as scope_digest
        selected=precision_scope is not None and validate_precision(precision_scope)["status"]=="selected"
        if selected:
            must(evidence.get("precision_cam_scope")==precision_scope and evidence.get("precision_cam_required")==MODE
                 and isinstance(precision_stage_binding,dict) and evidence.get("precision_cam_stage_binding")==precision_stage_binding
                 and precision_stage_binding.get("scope_sha256")==precision_scope["scope_sha256"]
                 and precision_stage_binding.get("effective_policy_sha256")==precision_scope["effective_policy_sha256"]
                 and precision_stage_binding.get("candidate_binding_sha256")==scope_digest(prior),
                 "selected precision copper stage missing exact trusted input/scope binding")
            from copper_initial_stability import verify_evidence
            verify_evidence(evidence,candidate,files)
        else:
            must(not evidence.get("precision_cam_required") and not evidence.get("initial_copper_stability")
                 and evidence.get("precision_cam_scope",{}).get("status")!="selected",
                 "unbound selected copper stability evidence")
    elif key=="finish":
        silk=evidence.get("silk_candidate")
        combined=evidence.get("finish_candidate")
        if combined:
            must(prior is not None and evidence.get("index_binding")==prior and combined.get("input_pcb_sha256")==evidence.get("pcb_sha256")
                 and Path(combined.get("candidate_index","")).resolve()==candidate and combined.get("candidate_pcb_sha256")==file_sha(board)
                 and combined.get("candidate_binding")==files,"精修联合候选或制造证据版本不一致")
            must(isinstance(combined.get("native_capture"),dict) and combined["native_capture"],"联合精修缺少原生实证")
        elif silk:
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

def protected_scope(key,before_board,after_board,before_index,after_index,evidence=None,rail_policy=None,rail_context=None):
    evidence=evidence if evidence is not None else {}
    from rounded_outline import assert_preserved as preserve_rounded
    if (outer:=preserve_rounded(before_board,after_board)) is not None:
        evidence["physical_rounded_outline_readback"]=outer
    from static_mechanical import assert_preserved,validate_axis_board
    assert_preserved(list(records(before_board,'PCB')),list(records(after_board,'PCB')),stage=key)
    from milled_layout import assert_preserved as preserve_milled
    preserve_milled(list(records(before_board,'PCB')),list(records(after_board,'PCB')))
    if rail_policy and rail_policy.get('external_module_envelope') is not None:
        from external_module_envelope import reread as reread_external_assembly
        reread_external_assembly(after_index,rail_policy['external_module_envelope'],rail_policy.get('assembly_gap_mm',1.0))
    if rail_policy and rail_policy.get('mechanical_axis') is not None:validate_axis_board(after_index,rail_policy['mechanical_axis'])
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
        added=evidence.get("keepout_created",[]) if key=="copper" else []
        if added:
            must(isinstance(added,list) and all(isinstance(x,dict) and isinstance(x.get("id"),str) for x in added),"新增禁止区域缺同版证据")
            def regions(board):
                return {i:o for t,i,o in records(board,"PCB") if t=="REGION" and o}
            prior_regions=regions(before_board);current_regions=regions(after_board)
            ids={x["id"] for x in added}
            must(len(ids)==len(added) and not (ids&set(prior_regions)) and set(current_regions)==set(prior_regions)|ids,"禁止区域新增ID与证据不一致")
            must(all(current_regions[i]==o for i,o in prior_regions.items()),"擅改原有禁止区域")
            must(all(digest(current_regions[x["id"]])==x.get("native_sha256") for x in added),"新增禁止区域原生记录哈希不符")
            # All other protected native geometry stays identical.
            def no_added(board):
                return sorted(canonical([t,o]) for t,i,o in records(board,"PCB") if o and (t in ("RULE_SELECTOR","RULE","LAYER","REGION") or (t=="POLY" and o.get("polyType")=="BOARD_OUTLINE")) and not (t=="REGION" and i in ids))
            must(no_added(before_board)==no_added(after_board),"新增禁区之外的工程规则变化")
        else:
            must(shapes(before_board)==shapes(after_board),"阶段修改板框、规则、层或禁止区域")
    if key=="finish":
        if rail_policy and rail_policy.get('actual_cam_silk_only') is True:
            must(binding(before_index)==binding(after_index),'actual CAM silk planning is read-only; verified native writer not enabled')
        old={i:o for t,i,o in records(before_board,"PCB") if t=="TEARDROP" and o}
        new={i:o for t,i,o in records(after_board,"PCB") if t=="TEARDROP" and o}
        created=evidence.get("teardrop_created",[])
        must(all(new.get(i)==o for i,o in old.items()),"精修改写既有泪滴")
        must(set(new)-set(old)=={x["id"] for x in created},"新增泪滴缺真实同版本证据")
        must(all(new[x["id"]]==x.get("body") and type(x.get("actual_added_mm2")) in (float,int) and x["actual_added_mm2"]>0 for x in created),"新增泪滴真实铜形证据不匹配")
        def copper_fixed(board):
            return {i:canonical([t,o]) for t,i,o in records(board,"PCB") if t in ("POUR","FILL","REGION") and o}
        must(copper_fixed(before_board)==copper_fixed(after_board),"精修改写已有实体电源/地铜或禁止区域")
        caches=lambda board:{i:o for t,i,o in records(board,"PCB") if t=="POURED" and o}
        prior_cache=caches(before_board);current_cache=caches(after_board)
        must(set(prior_cache)==set(current_cache),"精修增删铺铜缓存")
        delta={i for i in prior_cache if prior_cache[i]!=current_cache[i]}
        repour=evidence.get("teardrop_repour",[])
        must(isinstance(repour,list),"泪滴重铺同版证据格式无效")
        must(delta=={row["id"] for row in repour},"精修重铺缓存差异未逐个绑定")
        must(all(digest(prior_cache[row["id"]])==row["before_sha256"] and digest(current_cache[row["id"]])==row["after_sha256"] for row in repour),"泪滴重铺缓存实际哈希不符")
        if repour:must(bool(created),"仅有经过真实增铜验证的泪滴候选才允许重铺")
    if key=="release":
        must(binding(before_index)==binding(after_index),"独立验收必须只读同一最终候选")
    # Route must not modify original component graphics. Copper/finish stage
    # modules perform detailed primitive allowlists for their own scope.
    if key in ("copper","finish"):
        def paths(board):
            return sorted(canonical([t,o]) for t,i,o in records(board,"PCB") if o and t in ("LINE","ARC","VIA"))
        if key=='copper' and evidence.get('ground_via_rework',{}).get('state')=='verified_rework_candidate':
            from via_neck_stage import verify_change
            verify_change(before_index,after_index,evidence,rail_policy,rail_context)
        elif key=='copper' and evidence.get('rail_trial'):
            from rail_bank import verify_change
            verify_change(before_index,after_index,evidence,rail_policy,rail_context)
        else:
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


FEEDBACK_KINDS={"retryable_geometry","engineering_blocker","evidence_blocker"}
def derive_power_draft(topology,policy,parts):
    """Geometry-only local candidate policy; never an electrical sizing claim."""
    if policy.get("route_engine")!="local" or "power_copper_plan" in policy or topology.get("status")!="graph_candidates":
        return {}
    known={n for part in parts.values() for n in part.get("pins",{}).values() if n}
    stages=topology.get("stages",[])
    excluded={v for row in stages for v in (row.get("switch_net"),row.get("bootstrap_net"),row.get("feedback_net"),row.get("ground_net")) if v}
    rails={}
    for row in stages:
        for key in ("input_net","output_net"):
            n=row.get(key)
            if n not in known or n in excluded:continue
            owners=[x for x in parts.values() if n in x.get("pins",{}).values()]
            if not owners or any(x.get("layerId")!=1 for x in owners):continue
            if n in policy.get("net_layers",{}) and policy["net_layers"][n]!=[1]:continue
            if key=="input_net":
                refs=[row.get("controller"),*row.get("input_caps",[]),*row.get("input_protection",[])]
            elif row.get("kind")=="buck_graph":
                refs=[row.get("inductor"),*row.get("output_caps",[])]
            else:
                refs=[row.get("controller"),*row.get("output_caps",[])]
            anchors=rails.setdefault(n,set())
            anchors.update((r,str(pin)) for r in refs if r in parts for pin,net in parts[r].get("pins",{}).items() if net==n)
    rails={n:a for n,a in rails.items() if len(a)>=2}
    if not rails:return {}
    widths=dict(policy.get("widths",{}));net_layers=dict(policy.get("net_layers",{}))
    plans=[]
    for n,anchors in sorted(rails.items()):
        # Minimum routable wide corridor as a diagnostic prior only. Real load,
        # copper thickness, thermals, exact device documentation remain blockers.
        base=float(widths.get(n,policy["width_mil"]))
        w=max(.8,base*.0254*2)
        neck=min(w,max(.30,base*.0254))
        widths.setdefault(n,max(float(policy["width_mil"]),16.0))
        net_layers[n]=[1]
        plans.append(dict(net=n,layer=1,width_mm=w,min_neck_mm=neck,anchors=[list(x) for x in sorted(anchors)],
            rationale="实际已确认输入/输出拓扑的同层功率铜区诊断草案；非载流或温升设计值"))
    result=dict(power_copper_plan=plans,widths=widths,net_layers=net_layers)
    if "copper_plan" not in policy and len(policy.get("ground_nets",[]))==1:
        from reference_ground import single_reference
        reference=single_reference(policy,parts)
        result["copper_plan"]=dict(net=reference,layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[],
                                   rationale="本地联合几何诊断草案；敏感区、工艺与回流须另验")
    return result

def measured_stage_feedback(key,result,evidence,policy,parts):
    """Turn actual candidate geometry measurements into actionable findings.
    Never replace an engineering decision or cite visual image review here.
    """
    raw=result.get("feedback")
    out=list(raw or [])
    if raw is None and result.get("issues"):
        out.extend(dict(kind="evidence_blocker",source_stage=key,message=str(msg),refs=[],nets=[],metrics={}) for msg in result["issues"])
    if key=="layout":
        selected=next((c for c in evidence.get("candidates",[]) if c.get("candidate")==evidence.get("selected")),None)
        if selected and evidence.get("visual_reference",{}).get("visual_reference_examined") is True:
            constraints=evidence.get("visual_alignment_constraints",{}).get("alignment_groups",[])
            known={tuple(sorted(c["refs"])):c for c in constraints}
            for c in selected.get("visual_alignment",{}).get("groups",[]):
                refs=tuple(sorted(c.get("refs",[])))
                if refs not in known or c.get("status")!="measured_pad_alignment":continue
                spread=c.get("alignment_spread_mm")
                mismatch=c.get("direction_mismatch")
                if type(spread) not in (int,float) or not math.isfinite(spread) or type(mismatch) not in (int,float) or not math.isfinite(mismatch):continue
                # Practical same-footprint parallel passive placement preference;
                # not an electrical limit, and proof still requires the actual image.
                if spread<=1.0 and mismatch<1e-6:continue
                out.append(dict(kind="retryable_geometry",source_stage=key,refs=list(refs),nets=[known[refs]["net"]],
                    message="样板同封装同网并联电容实际排版不齐；优先成组移动并让供/回端朝向一致，在实际关键回路/间距门禁内重试",
                    metrics=dict(alignment_spread_mm=spread,direction_mismatch=mismatch,axis=c.get("axis"),visual_spacing_preference_mm=1.0)))
            visual_rows=[x for x in out if x.get("source_stage")==key and x.get("metrics",{}).get("visual_spacing_preference_mm")==1.0]
            if visual_rows:
                result["status"]="needs_review" if result.get("status")=="passed" else result.get("status")
                message="实际同类电容成组对齐/供回朝向未满足本次样板几何偏好"
                if message not in result["issues"]:result["issues"].append(message)
    elif key=="route":
        from joint_quality import route_quality_findings
        out.extend(route_quality_findings(evidence,policy,parts))
        from joint_rail_feedback import route_findings
        known_nets={n for p in parts.values() for n in p.get('pins',{}).values() if n}
        out.extend(route_findings(evidence.get('joint_route_bank_readback'),known_nets))
    elif key=="copper":
        evidence["joint_quality_expected"]={"critical_nets":sorted(policy.get("critical_nets",[])),"power_nets":sorted({p["net"] for p in policy.get("power_copper_plan",[])})}
        from joint_rail_feedback import copper_findings
        joint=copper_findings(evidence.get('power_proof',[]),policy.get('power_copper_plan',[]))
        if joint:
            evidence["joint_copper_bank_findings"]=joint
            out.extend(joint)
        cam=evidence.get("cam",{}).get("after",{})
        proj=cam.get("reference_projection",{})
        feedback_nets={v.get("feedback_net") for v in policy.get("power_topology",{}).get("stages",[]) if v.get("feedback_net")}
        feedback_nets.update(policy.get("critical_nets",[]))
        feedback_nets.difference_update(policy.get("ground_nets",[]))
        for n in sorted(feedback_nets&set(proj)):
            x=proj[n];missing=x.get("uncovered_mm")
            if x.get("reference_ground") is not None and "away_from_pth_mm" not in x:
                # Raw same-domain projection does not independently attribute
                # terminal relief, so don't label it a verified nonterminal defect.
                continue
            if type(missing) not in (int,float) or not math.isfinite(missing) or missing<=.005:continue
            near=x.get("near_pth_mm",0);away=x.get("away_from_pth_mm",missing)
            if type(near) not in (int,float) or not math.isfinite(near) or type(away) not in (int,float) or not math.isfinite(away) or near<0 or away<0 or abs(near+away-missing)>.008:
                near,away=0,missing
            # Terminal antipad clearance remains a strict engineering blocker,
            # but cannot be solved by arbitrary whole-board rerouting.
            if away<=.005:continue
            anchors={q[0] for bank in policy.get("power_copper_plan",[]) if bank.get("net")==n for q in bank.get("anchors",[]) if isinstance(q,list) and len(q)==2}
            refs=sorted(r for r,p in parts.items() if n in p.get("pins",{}).values() and (not anchors or r in anchors))
            out.append(dict(kind="retryable_geometry",source_stage=key,refs=refs,nets=[n],
                message="Actual opposite ground gap away from verified terminal pad relief; shorten or rearrange this exact local power/signal group without violating keepouts",
                metrics=dict(length_mm=x.get("length_mm"),uncovered_mm=missing,near_pth_mm=near,away_from_pth_mm=away,
                             opposite_ground_projection_mm=x.get("opposite_ground_projection_mm"),scope="projection diagnostic, not return-current proof; retain full raw gap")))
    if out:result["feedback"]=out

def normalize_feedback(key,result,evidence,known_refs,known_nets):
    """Feedback is advisory input to another isolated candidate, never a pass."""
    raw=result.get("feedback")
    issues=result.get("issues",[])
    if raw is None:
        raw=[]
        for message in issues:
            s=str(message)
            # Only known, concrete geometry findings may trigger another search.
            # Missing engineering inputs, unsupported evidence, and errors stop.
            retry=(key=="layout" and any(x in s for x in ("critical path trial incomplete","assembly gap ","edge/body ","connector clearance ","未找到通过全板几何复核"))) or (key=="route" and ("本地规划未布通" in s)) or ("关键网络未完全覆盖对侧地铜" in s) or ("actual Gerber silk/mask intersections" in s)
            engineering=any(x in s for x in ("温升","载流","电流","机壳","器件手册","原理图存在错误","schematic warning"))
            raw.append(dict(kind="retryable_geometry" if retry else "engineering_blocker" if engineering else "evidence_blocker",
                            source_stage=key,message=s,refs=[],nets=[],metrics={}))
    must(isinstance(raw,list) and len(raw)<=4096,"阶段反馈格式无效")
    out=[]
    for row in raw:
        must(isinstance(row,dict) and row.get("kind") in FEEDBACK_KINDS and row.get("source_stage",key)==key,"阶段反馈来源或分类无效")
        refs=row.get("refs",[]); nets=row.get("nets",[]); message=row.get("message",""); metrics=row.get("metrics",{})
        must(isinstance(refs,list) and all(isinstance(r,str) and r in known_refs for r in refs),"阶段反馈包含未知器件")
        must(isinstance(nets,list) and all(isinstance(n,str) and n in known_nets for n in nets),"阶段反馈包含未知网络")
        must(isinstance(message,str) and 0<len(message)<=10000 and isinstance(metrics,dict),"阶段反馈无具体原因或度量")
        value=dict(kind=row["kind"],source_stage=key,message=message,refs=sorted(set(refs)),nets=sorted(set(nets)),metrics=metrics)
        canonical(value)
        out.append(value)
    if result.get("status")!="passed" and not out:
        out.append(dict(kind="evidence_blocker",source_stage=key,message="阶段未获验收且没有可执行返工证据",refs=[],nets=[],metrics={}))
    return list({canonical(x):x for x in out}.values())

def geometry_signature(index):
    """Ignore regenerated record IDs and sub-micron numerical jitter, not geometry."""
    if not index:return None
    _,_,board,_=inspect_project(Path(index))
    def clean(v):
        if type(v) is float:return round(v,4)
        if isinstance(v,list):return [clean(x) for x in v]
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items() if k not in ("zIndex","partitionId","groupID","groupId","specialColor","locked")}
        return v
    rows=[]
    for t,i,o in records(board,"PCB"):
        if not o:continue
        if t in ("LINE","VIA","ARC","POUR","FILL","REGION","POLY","TEARDROP","STRING") or (t=="ATTR" and o.get("key")=="Designator"):
            if t=="TEARDROP":
                # Target/track native IDs are regenerated by identical path
                # compilation; physical polygon/layer/net still distinguish it.
                o={k:v for k,v in o.items() if k!="refs"}
            rows.append(canonical([t,clean(o)]))
    parts=read(Path(index))["parts"]
    pose={r:{k:clean(v.get(k)) for k in ("x","y","angle","layerId")} for r,v in parts.items()}
    return digest([pose,sorted(rows)])

def layout_plan_signature(evidence,candidate):
    """Physical layout + actual bound trial route; random native IDs irrelevant."""
    if not candidate:return None
    row=next((r for r in evidence.get("candidates",[]) if r.get("candidate")==evidence.get("selected")),None)
    if not row or Path(row["candidate"]).resolve()!=Path(candidate).resolve():return None
    _,_,board,_=inspect_project(Path(candidate))
    plan=row.get("local_plan") or {};screen=row.get("route_screen") or {};attempts=screen.get("attempts") or []
    paths=plan.get("route_paths")
    if not isinstance(paths,list) or not paths or not attempts or attempts[-1].get("errors")!=[] or plan.get("route_paths_pcb_sha256")!=file_sha(board):return None
    def rounded(x):
        if type(x) is float:return round(x,4)
        if isinstance(x,list):return [rounded(v) for v in x]
        if isinstance(x,dict):return {k:rounded(v) for k,v in x.items()}
        return x
    return digest([geometry_signature(candidate),sorted(canonical(rounded(x)) for x in paths)])

def copper_repeat_engine_sha256():
    from importlib.util import find_spec
    modules=('mechanical_locator', 'mechanical_locator_geometry', 'component_npth_cam', 'crosscheck', 'skill_teardrop_stage', 'pcb_visual', 'pcb_visual_graphics', 'external_module_envelope', 'rounded_outline', 'skill_layout_stage', 'skill_route_stage', 'local_planner', 'directed_paths', 'grid_route', 'route_screen', 'full_route_intent', 'skill_router', 'route_review', 'native', 'native_authority', 'legacy_pad_atoms', 'inherited_import_gate', 'power_device_roles', 'schematic_plan', 'power_pin_contract', 'power_trial_guides', 'joint_rail_feedback', 'full_skill_dot', 'power_topology', 'power_route_minimum', 'copper_generation_margin', 'multichannel_layout', 'power_bank_route_alignment', 'skill_copper_stage', 'power_copper', 'rail_bank', 'offset_round_drill', 'power_bank_preflight', 'power_bank_realization', 'power_witness_bank', 'joint_native_banks', 'peer_generation_margin', 'power_rail_escape_refinement', 'single_driver_fanout', 'pth_projection', 'pour_return_diagnostic', 'native_drc', 'static_mechanical', 'empty_net_normalization', 'power_corridor', 'repeated_star_layout', 'mechanical_copper', 'milled_cutout', 'milled_layout', 'differential_cluster_layout', 'domain_layout', 'domain_copper', 'layout_copper_constraints', 'reference_ground', 'native_region_quantization', 'physical_pad_binding', 'via_neck_bound', 'cam_probe_identity', 'via_neck_stage', 'via_neck_trial', 'via_neck_flash', 'ground_corridor', 'ground_generation_grid', 'copper_initial_stability', 'controlled_copper_repour', 'power_repour_binding', 'local_stage_progress', 'precision_cam_scope', 'full_skill_precision_cam', 'skill_release_stage', 'derived_gerber_fs46', 'finish_gerber_bounds', 'finish_repour_proof', 'finish_common_material', 'skill_finish_stage', 'skill_finish_exec', 'silk_owner_planning', 'layout_silk_reservation', 'finish_reserved_silk', 'fixed_silk_identity')
    try:
        files={m:file_sha(Path(find_spec(m).origin)) for m in modules}
        files["LocalGrid.exe"]=file_sha(Path(find_spec("local_planner").origin).parent/"LocalGrid.exe")
        return digest(files)
    except (AttributeError,OSError,TypeError,ValueError):return None # missing compiler: no skip authorization

def copper_repeat_input(evidence,candidate,policy):
    plan=layout_plan_signature(evidence,candidate)
    if not plan:return None
    # All actual layout/route geometry, native electrical identity and every
    # validated policy field (including derived copper/keepout/connector rules)
    # are included. Different geometry strategy or code must be tried normally.
    engine=copper_repeat_engine_sha256()
    if engine is None:return None
    fields=dict(layout_plan_sha256=plan,policy_sha256=digest(policy),engine_sha256=engine,pad_identity_sha256=digest(saved_identity(candidate)[0]))
    return dict(fields,key=digest(fields))

def complete_native_round(stages):
    """Previously recorded native diagnostics, not necessarily an accepted round."""
    rows={r["stage"]:r for r in stages}
    if set(rows)!={"preflight",*[k for k,_,_ in STAGES]}:return False
    ce=rows["copper"].get("evidence",{});fe=rows["finish"].get("evidence",{});re=rows["release"].get("evidence",{})
    # Do not treat transport failures/partial writes as completion. Actual
    # manufacturing capture and candidate bindings required independently.
    if not ce.get("post_gerber",{}).get("sha256") or not ce.get("cam",{}).get("after") or ce.get("candidate_binding")!=rows["copper"].get("output_binding"):return False
    fc=fe.get("finish_candidate",{});rc=re.get("native_capture",{})
    if not fc.get("native_capture") or fc.get("candidate_binding")!=rows["finish"].get("output_binding"):return False
    if not rc.get("gerber_sha256") or rc.get("design_files")!=rows["release"].get("output_binding"):return False
    return True

def warning_only_geometry_continuation(stages, feedback):
    """Permit a scoped diagnostic reroute despite a verified immutable source warning.

    This is selection/iteration logic, not a gate. Preflight, candidate native,
    manufacturing, evidence and user approval gates remain unchanged.
    """
    blockers=[r for r in feedback if r.get("kind")=="engineering_blocker"]
    if not blockers or any(r.get("source_stage")!="release" or
        r.get("message")!="Native schematic findings remain; source engineering review required."
        for r in blockers):
        return False
    if not complete_native_round(stages):
        return False
    rows={r["stage"]:r for r in stages}
    pre=rows["preflight"].get("evidence",{}).get("baseline_errors",{})
    report=rows["release"].get("evidence",{}).get("native_report",{})
    summary=report.get("summary",{})
    source=summary.get("schematic",{})
    warnings=report.get("results",{}).get("sch")
    if (rows["preflight"].get("status")!="passed" or
        rows["release"].get("status")=="passed" or
        not source or set(source)!={"warn"} or
        type(source["warn"]) is not int or source["warn"]<=0 or
        source!=pre.get("schematic") or
        not isinstance(warnings,list) or len(warnings)!=source["warn"] or
        any(not isinstance(w,dict) or w.get("type")!="warn" or w.get("rule")!="NETOBJECTONGRID" for w in warnings) or
        summary.get("unchanged_readback") is not True or
        report.get("netlists",{}).get("passed") is not True or
        report.get("changed_on_open")!=[] or
        report.get("pad_map_errors")!=[]):
        return False
    def positive(v):
        return type(v) in (int,float) and math.isfinite(v) and v>.005
    for r in feedback:
        if r.get("kind")!="retryable_geometry" or not r.get("refs") or not r.get("nets"):
            continue
        m=r.get("metrics",{})
        if r.get("source_stage")=="route" and positive(m.get("route_length_mm")) and positive(m.get("pad_center_mst_mm")) and m["route_length_mm"]>=1.8*m["pad_center_mst_mm"] and m["route_length_mm"]-m["pad_center_mst_mm"]>=2:
            return True
        if r.get("source_stage")=="copper" and positive(m.get("away_from_pth_mm")) and positive(m.get("uncovered_mm")) and positive(m.get("length_mm")) and m["away_from_pth_mm"]<=m["uncovered_mm"]<=m["length_mm"]:
            return True
    return False


def iteration_rank(stages):
    """Rank only real candidate evidence; a strict accepted round always wins."""
    passed=sum(s["status"]=="passed" for s in stages)
    depth=sum(bool(s.get("candidate")) for s in stages)
    retry=sum(x.get("kind")=="retryable_geometry" for s in stages for x in s.get("feedback",[]))
    measures=[]; unknown_physical=0
    for s in stages:
        e=s.get("evidence",{})
        if s["stage"]=="layout":
            for c in e.get("candidates",[]):
                if c.get("candidate")==e.get("selected"):
                    score=c.get("route_screen",{}).get("score")
                    if type(score) in (int,float) and math.isfinite(score):measures.append(score)
                    else:
                        h=c.get("hpwl_mm")
                        if type(h) in (int,float) and math.isfinite(h):measures.append(h)
                    alignment=c.get("visual_alignment",{}).get("score")
                    if type(alignment) in (int,float) and math.isfinite(alignment):measures.append(10*alignment)
        if s["stage"]=="route":
            for c in e.get("attempts",[]):
                if c.get("name")==e.get("selected"):
                    score=c.get("total_length_mm")
                    if type(score) in (int,float) and math.isfinite(score):measures.append(score)
        if s["stage"]=="copper":
            from joint_quality import copper_rank
            unknown,score=copper_rank(e)
            unknown_physical+=unknown;measures.append(score)
    return (-passed,-depth,unknown_physical,retry,round(sum(measures),3) if measures else 1e12)


def material_improvement(rank, previous):
    # Categorical gates first; numerical differences must be material, not jitter.
    if rank[:-1]!=previous[:-1]:
        return rank[:-1]<previous[:-1]
    return previous[-1]-rank[-1]>=max(.1,abs(previous[-1])*.005)

def execute(index, run_dir, policy_path, original_source=None, *, diagnostic=False, route_api_config_sha256=None,dot_full_minutes=None,
            diagnostic_inherited_import_changes=None,prior_agent_candidate=None,prior_agent_manifest_sha256=None,prior_agent_round=None,
            prior_agent_rejected_cam_path=None,prior_agent_rejected_cam_sha256=None,prior_agent_finish_history_stage=None,
            prior_agent_finish_history_stage_sha256=None,prior_agent_finish_history_qa=None,prior_agent_finish_history_qa_sha256=None):
    index, source_files, _, _=inspect_project(index)
    original=Path(original_source or index).resolve(strict=True)
    run_dir=Path(run_dir).resolve(strict=True)
    plain(run_dir)
    diagnostic_reference=None
    diagnostic_reference_files=None
    inherited_diagnostic=None
    diagnostic_evidence_hashes={}
    if diagnostic_inherited_import_changes is not None:
        must(diagnostic is True and original==index,
             "Inherited Import Changes requires explicit diagnostic and an ordinary saved native working source")
        diagnostic_reference,diagnostic_reference_files,_,_=inspect_project(diagnostic_inherited_import_changes)
        must(diagnostic_reference!=index and diagnostic_reference.parent!=index.parent
             and diagnostic_reference.parent not in index.parents and index.parent not in diagnostic_reference.parents
             and allowed_destination(diagnostic_reference.parent,run_dir),
             "Inherited Import Changes requires independent original source and output outside both sources")
    must(allowed_destination(index.parent,run_dir),"输出目录与源项目冲突")
    manifest_path=run_dir/"skill-flow.json"
    must(not manifest_path.exists() and not (run_dir/"stages").exists(),"任务目录已有流程，不能复用旧报告")
    dot_requested=dot_full_minutes is not None
    warm=any(x is not None for x in (prior_agent_candidate,prior_agent_manifest_sha256,prior_agent_round,prior_agent_rejected_cam_path,prior_agent_rejected_cam_sha256,prior_agent_finish_history_stage,prior_agent_finish_history_stage_sha256,prior_agent_finish_history_qa,prior_agent_finish_history_qa_sha256))
    if warm:
        from full_route_intent import hex_sha
        must(dot_requested and prior_agent_candidate is not None and hex_sha(prior_agent_manifest_sha256),
             "Verified prior Agent placement requires explicit full Dot, terminal manifest, and independent terminal SHA256")
        from prior_agent_candidate import check_pin
        check_pin(prior_agent_candidate,prior_agent_manifest_sha256)
        if prior_agent_rejected_cam_path is not None or prior_agent_rejected_cam_sha256 is not None:
            must(prior_agent_round is not None and prior_agent_rejected_cam_path is not None and hex_sha(prior_agent_rejected_cam_sha256),"Rejected CAM requires a round, exact receipt path and pin")
            check_pin(prior_agent_rejected_cam_path,prior_agent_rejected_cam_sha256)
        if any(x is not None for x in (prior_agent_finish_history_stage,prior_agent_finish_history_stage_sha256,prior_agent_finish_history_qa,prior_agent_finish_history_qa_sha256)):
            must(prior_agent_round==1 and prior_agent_finish_history_stage is not None and prior_agent_finish_history_qa is not None and hex_sha(prior_agent_finish_history_stage_sha256) and hex_sha(prior_agent_finish_history_qa_sha256),"Standalone finish requires explicit audited round 1 and both independent receipt pins")
            check_pin(prior_agent_finish_history_stage,prior_agent_finish_history_stage_sha256)
            check_pin(prior_agent_finish_history_qa,prior_agent_finish_history_qa_sha256)
    if dot_requested:
        from dot_flow_runtime import UNTIL_MINUTES
        must(type(dot_full_minutes) is int and dot_full_minutes in UNTIL_MINUTES,"Full-Skill Dot requires explicit authorized duration")
    policy,policy_sha=policy_load(policy_path,index,route_api_config_sha256=route_api_config_sha256,dot_authorized=dot_requested)
    original_binding=source_identity(index,original)
    source_parts=read(index)["parts"]
    known_refs=set(source_parts)
    known_nets={n for o in source_parts.values() for n in o["pins"].values() if n}
    source_bom=inventory(index)
    if warm:
        must(not any(policy.get(k) for k in ("layout_benchmark","prefer_verified_benchmark","preserve_layout")),
             "Verified prior Agent placement cannot be combined with layout replacement")
    policy_original=dict(policy)
    (run_dir/"stages").mkdir()
    data=dict(protocol="easyeco-skill-flow-v1",session_id=uuid.uuid4().hex,created_utc=now(),
              state="running",diagnostic=bool(diagnostic),published=False,release_ready=False,source=str(index),original_source=str(original),
              source_binding=original_binding,source_files=source_files,policy_sha256=policy_sha,
              policy={k:v for k,v in policy_original.items() if k!="local_reference_visual_receipt"},stages=[],rounds=[],issues=[],candidate=None,
              policy_redacted_fields=["local_reference_visual_receipt"] if "local_reference_visual_receipt" in policy_original else [],
              manifest=str(manifest_path))
    dump(manifest_path,data)
    from skill_study_evidence import capture as study_capture, unchanged as study_unchanged, stage_reference
    import layout_skill
    skill_version=None
    study_snapshot=None
    dot=None
    width_effective_base=policy_original
    effective_policy_base=policy_original
    power_width_receipt=None
    copper_generation_receipt=None
    from power_route_minimum import derive as derive_power_minimum,check_current as check_power_minimum
    from copper_generation_margin import derive as derive_copper_generation_margin
    def local_unchanged():
        if skill_version is not None:must(layout_skill.snapshot()==skill_version,"布局技能在执行中变化，需按新版本重新核验")
        if study_snapshot is not None:study_unchanged(study_snapshot)
        must(binding(index)==source_files and source_identity(index,original)==original_binding,"原工程已变化，停止；旧候选不可验收")
        if diagnostic_reference is not None:
            must(binding(diagnostic_reference)==diagnostic_reference_files,
                 "Independent original diagnostic source changed; stop")
            if inherited_diagnostic is not None:
                must(data["inherited_import_changes_diagnostic"]["scope_sha256"]==digest(inherited_diagnostic)
                     and all(file_sha(path)==sha for path,sha in diagnostic_evidence_hashes.items()),
                     "Inherited diagnostic report/raw evidence changed; stop")
        if power_width_receipt is not None:
            must(digest(policy_original)==power_width_receipt["requested_normalized_policy_sha256"] and
                 digest(width_effective_base)==power_width_receipt["effective_policy_sha256"],
                 "effective source-bound power-width policy changed")
            check_power_minimum(width_effective_base,power_width_receipt)
        if copper_generation_receipt is not None:
            must(digest(width_effective_base)==copper_generation_receipt["input_normalized_policy_sha256"] and
                 digest(effective_policy_base)==copper_generation_receipt["effective_policy_sha256"],
                 "effective source-bound copper generation guard changed")
        must(file_sha(Path(policy_path))==policy_sha,"设计约束已变化，停止")
        if policy_original.get("local_reference_visual_receipt"):
            receipt=Path(policy_original["local_reference_visual_receipt"]).resolve(strict=True)
            plain(receipt,False)
            must(file_sha(receipt)==policy_original["local_reference_visual_receipt_sha256"].lower(),"本地图面参考回执已变化，停止")
    def unchanged():
        local_unchanged()
        if dot is not None:dot.check()
    stage_registry=[]
    def recheck_stages():
        for directory, expected in stage_registry:
            must(file_sha(directory/"stage-result.json")==expected["report_sha256"],"前序阶段报告已变化")
            must(artifact_manifest(directory)==expected["artifacts"],"前序阶段证据或候选已变化")
    def save_stage(key,title,status,issues,evidence,stage_dir,files=None,project=None,in_files=None,feedback=None):
        if study_snapshot is not None and not (status=='blocked' and not evidence):
            evidence=dict(evidence,study_reference_stage=stage_reference(study_snapshot,key,evidence,in_files,files))
        if power_width_receipt is not None and key in ("layout","route","copper"):
            evidence=dict(evidence,effective_power_width_policy=power_width_receipt)
        if copper_generation_receipt is not None and key in ("layout","route","copper"):
            evidence=dict(evidence,effective_copper_generation_guard=copper_generation_receipt)
        stage=dict(stage=key,title=title,status=status,issues=issues,evidence=evidence,feedback=feedback or [],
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
        # Only the original explicit engineering policy can authorize this
        # prospective minimum; derive once against the protected source.
        # All layout/route/copper rounds receive the same effective widths.
        width_effective_base,power_width_receipt=derive_power_minimum(index,policy_original,source_files,policy_sha)
        effective_policy_base,copper_generation_receipt=derive_copper_generation_margin(index,width_effective_base,source_files,policy_sha)
        if power_width_receipt is not None:
            data["effective_power_width_policy"]=power_width_receipt
        if copper_generation_receipt is not None:
            data["effective_copper_generation_guard"]=copper_generation_receipt
        if power_width_receipt is not None or copper_generation_receipt is not None:dump(manifest_path,data)
        local_unchanged()
        skill_version=layout_skill.snapshot()
        data['layout_skill']=skill_version
        progress("读取布局技能、设计案例及原理图功能簇")
        data['skill_preflight']=layout_skill.prepare(index,pre,source_parts)
        study_snapshot=study_capture()
        data['study_snapshot']=study_snapshot
        dump(manifest_path,data)
        progress("完整 Skill · 1/6 原生双网表与源工程预检")
        current_diagnostic_exports={}
        baseline=native_run(index,pcb_scope=True,netlist_authority=True,original_source=original,
                            **({"export_capture":current_diagnostic_exports} if diagnostic_reference is not None else {}))
        source_saved=saved_identity(index)[0]
        dump(pre/"native-baseline.json",baseline)
        authority=require_current(index,baseline.get("native_authority"),original_source=original)
        check=summarize(baseline)
        must(not check["schematic"].get("fatalError") and not check["schematic"].get("error"),"原生原理图存在错误")
        if diagnostic_reference is None:
            must(set(check["pcb"])<= {"No Connection"},"原生未布线基线存在非开路违规")
        else:
            # No old receipt, policy or model result may serve as authority.
            # The original EDA project is opened by native_run only in its
            # independent temporary copy; both native calls must be fresh.
            must(set(check["pcb"])<= {"No Connection","Netlist Error"} and
                 check["pcb"].get("Netlist Error")==1,
                 "Explicit inherited diagnostic requires exactly one current Netlist Error")
            unchanged()
            original_diagnostic_exports={}
            original_diagnostic_native=native_run(diagnostic_reference,pcb_scope=True,
                netlist_authority=True,original_source=diagnostic_reference,
                export_capture=original_diagnostic_exports)
            dump(pre/"diagnostic-original-native.json",original_diagnostic_native)
            dump(pre/"diagnostic-original-exports.json",original_diagnostic_exports)
            dump(pre/"diagnostic-current-exports.json",current_diagnostic_exports)
            from inherited_import_gate import verify as verify_inherited_import
            inherited_diagnostic=verify_inherited_import(diagnostic_reference,index,
                original_diagnostic_native,baseline,original_diagnostic_exports,current_diagnostic_exports,
                original_files=diagnostic_reference_files,current_files=source_files,
                session_id=data["session_id"],policy_sha256=policy_sha)
            dump(pre/"inherited-import-changes-diagnostic.json",inherited_diagnostic)
            data["inherited_import_changes_diagnostic"]={
                "source":str(diagnostic_reference),"state":"needs_review","diagnostic_only":True,
                "release_ready":False,"receipt":str(pre/"inherited-import-changes-diagnostic.json"),
                "receipt_sha256":file_sha(pre/"inherited-import-changes-diagnostic.json"),
                "scope_sha256":digest(inherited_diagnostic)}
            diagnostic_evidence_hashes.update({
                pre/name:file_sha(pre/name) for name in (
                    "native-baseline.json","diagnostic-original-native.json","diagnostic-original-exports.json",
                    "diagnostic-current-exports.json","inherited-import-changes-diagnostic.json")})
            data["diagnostic"]=True
            data["issues"]=[inherited_diagnostic["limitation"]]
            dump(manifest_path,data)
        unchanged()
        from precision_cam_scope import choose as choose_cam_scope
        precision_scope=choose_cam_scope(index,source_files,effective_policy_base,authority["matched_pins"],explicit_dot=bool(dot_requested and not route_api_config_sha256),session_id=data["session_id"],auth=AUTH)
        data["precision_cam_scope"]=precision_scope
        pre_evidence={"native":str(pre/"native-baseline.json"),"matched_pins":authority["matched_pins"],
                      "baseline_errors":check,"precision_cam_scope":precision_scope}
        if inherited_diagnostic is not None:
            pre_evidence["inherited_import_changes_diagnostic"]=data["inherited_import_changes_diagnostic"]
            pre_evidence["inherited_import_changes_diagnostic_sha256"]=digest(inherited_diagnostic)
            hold=inherited_diagnostic["limitation"]
            pre_feedback=[dict(kind="engineering_blocker",source_stage="preflight",message=hold,refs=[],nets=[],metrics={})]
            save_stage("preflight","源工程预检","needs_review",[hold],pre_evidence,pre,source_files,None,source_files,
                       feedback=pre_feedback)
        else:
            save_stage("preflight","源工程预检","passed",[],pre_evidence,pre,source_files,None,source_files)
        preflight=data["stages"][0]
        if dot_requested:
            from full_skill_dot import FullSkillDot
            scope_width=({"effective_policy_sha256":digest(effective_policy_base)}
                         if power_width_receipt is not None or copper_generation_receipt is not None else {})
            if precision_scope['status']=='selected':
                # Existing width/edge effective scope is authoritative and must
                # equal the exact source policy selected for precision CAM.
                effective=precision_scope['effective_policy_sha256']
                must(scope_width.get("effective_policy_sha256",effective)==effective,"precision selection effective local policy changed")
                scope_width["effective_policy_sha256"]=effective
            if inherited_diagnostic is not None:
                scope_width["inherited_import_changes_diagnostic_sha256"]=digest(inherited_diagnostic)
            if warm:
                scope_width.update(prior_agent_candidate=prior_agent_candidate,
                                   prior_agent_manifest_sha256=prior_agent_manifest_sha256,
                                   prior_agent_current_preflight_sha256=preflight["report_sha256"],prior_agent_round=prior_agent_round,
                                   prior_agent_rejected_cam_path=prior_agent_rejected_cam_path,prior_agent_rejected_cam_sha256=prior_agent_rejected_cam_sha256,
                                   prior_agent_finish_history_stage=prior_agent_finish_history_stage,prior_agent_finish_history_stage_sha256=prior_agent_finish_history_stage_sha256,
                                   prior_agent_finish_history_qa=prior_agent_finish_history_qa,prior_agent_finish_history_qa_sha256=prior_agent_finish_history_qa_sha256)
            dot=FullSkillDot(index,original,run_dir,policy_sha,skill_version,dot_full_minutes,data["session_id"],local_guard=local_unchanged,precision_cam_scope_sha256=precision_scope['scope_sha256'],**scope_width)
            data["dot_full_skill"]=dict(workflow_path=dot.manifest,until_minutes=dot_full_minutes,
                                        origin="explicit_full_skill_dot",manufacturing_approval=False)
            dump(manifest_path,data)
        initial_diagnostic=diagnostic
        continuation_diagnostic=False
        completed_layout_plans={}
        completed_copper_geometry_trials={}
        def run_round(iteration_index,iteration_feedback,stage_root):
            policy=json.loads(canonical(effective_policy_base))
            diagnostic=bool(initial_diagnostic or continuation_diagnostic)
            data.update(state="running",diagnostic=diagnostic,stages=[preflight],candidate=None,issues=[],stopped_at=None,diagnostic_continuations=[],derived_power_policy=None,duplicate_layout=None)
            current=index
            current_binding=source_files
            for count,(key,title,module) in enumerate(STAGES,1):
                unchanged()
                if dot is not None:dot.check("Local Skill stage: "+key)
                recheck_stages()
                must(binding(current)==current_binding,"上阶段候选被修改")
                stage_dir=stage_root/f"{count:02d}-{key}"
                stage_dir.mkdir()
                clone=stage_dir/"input"
                copy_project(current.parent,clone)
                staged=clone/current.name
                must(binding(staged)==current_binding,"阶段复制不一致")
                progress(f"联合优化第 {iteration_index} 轮 · {count+1}/{len(STAGES)+1} {title}")
                layout_policy=dict(policy,ground=policy.get("ground",policy["ground_nets"]))
                context=dict(stage_dir=stage_dir,policy=json.loads(canonical(layout_policy if key=="layout" else policy)),
                             rules=layout_rules(policy),
                             iteration_index=iteration_index,iteration_feedback=json.loads(canonical(iteration_feedback)),layout_skill=skill_version,
                             visual_reference_receipt=policy_original.get("local_reference_visual_receipt") if key=="layout" else None,
                             visual_reference_receipt_sha256=policy_original.get("local_reference_visual_receipt_sha256") if key=="layout" else None,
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
                if key in ('copper','finish','release'):
                    # Immutable internal preflight selection. Unsupported source
                    # workflows retain legacy gates, with explicit no-FS46 scope.
                    context['precision_cam_scope']=json.loads(canonical(precision_scope))
                    context['precision_cam_stage_binding']=dict(scope_sha256=precision_scope['scope_sha256'],effective_policy_sha256=digest(effective_policy_base),stage_policy_sha256=digest(context['policy']),candidate_binding_sha256=digest(current_binding))
                    if precision_scope['status']=='selected':
                        from precision_cam_scope import MODE
                        context['native_cam_evidence_mode']=MODE
                result=None
                try:
                    derived={}
                    derived_generation_receipt=None
                    check_power_minimum(policy,power_width_receipt)
                    if dot is not None and key in ("layout","route"):
                        context["dot_authorized"]=True
                        # Local Skill reference extraction must remain local.
                        # Only the narrow route adapter receives the external
                        # AI flag; plan callback owns its sanitized handoff.
                        context["authorization"]["external_ai"]=key=="route"
                    if dot is not None and key=="layout":
                        context["dot_layout_request"]=dot.plan
                    if key=="layout" and (policy.get("route_engine")=="local" or dot is not None) and "power_copper_plan" not in policy:
                        from skill_layout_stage import model
                        from power_topology import infer
                        real_model=model(staged,context)
                        topology=real_model.get("power_topology") or infer(real_model)
                        derived=derive_power_draft(topology,dict(policy,route_engine="local") if dot is not None else policy,source_parts)
                        if derived:
                            policy.update(derived)
                            # An existing auto-generated geometry-only copper
                            # draft must also use the same generation edge in
                            # the prospective layout and actual copper stage.
                            policy,derived_generation_receipt=derive_copper_generation_margin(staged,policy,current_binding,policy_sha)
                            context["policy"].update(policy)
                            context["rules"].update(layout_rules(policy))
                            context["routing_policy"].update({k:v for k,v in derived.items() if k in ("widths","net_layers")})
                            context["diagnostic"]=True
                            diagnostic=True
                            data["diagnostic"]=True
                            data["derived_power_policy"]=derived
                            progress("检测到实际开关/稳压电源拓扑，派生宽铜几何诊断草案，额定工况/磁场证据未通过")
                    # Effectively constrained routing uses the exact chosen placement; never an obsolete rectangle.
                    if key=="route" and policy.get("keepout_plan"):
                        from power_copper import derive_route_keepouts
                        keep=derive_route_keepouts(staged,policy)
                        original_keep=context["routing_policy"].get("mechanical_keepouts",[])
                        context["routing_policy"]["mechanical_keepouts"]=list({canonical(x):x for x in [*original_keep,*keep]}.values())
                    if dot is not None and key=="route":
                        plan=dot.review(staged,context,data["stages"][-1])
                        if plan is None:
                            failure=dot.review_result
                            message="Independent Dot layout review rejected: "+failure["result"]["reason"]
                            save_stage(key,title,"blocked",[message],{"dot_review":failure},stage_dir,
                                       in_files=current_binding,feedback=[dict(kind="retryable_geometry",source_stage=key,message=message,refs=[],nets=[],metrics={})])
                            data.update(state="blocked",issues=[message],stopped_at=key)
                            break
                        context["dot_route_plan"]=plan
                    # Callable comes only from bundled executable code, never user JSON.
                    env_keys=("TEMP","TMP","TMPDIR")
                    old_env={k:os.environ.get(k) for k in env_keys}
                    old_temp=tempfile.tempdir
                    scratch=stage_dir/"_scratch";scratch.mkdir()
                    try:
                        for k in env_keys:os.environ[k]=str(scratch)
                        tempfile.tempdir=str(scratch)
                        if dot is not None and key in ('copper','finish','release') and precision_scope['status']=='selected':
                            from local_stage_progress import owner_scope
                            with owner_scope(dot,key,'stage',stage_dir,staged,current_binding,precision_scope,context['precision_cam_stage_binding']):
                                result=importlib.import_module(module).run(staged,context)
                        else:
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
                    if derived:
                        evidence["derived_power_policy"]={"scope":"geometry_only_no_electrical_rating",**derived}
                        if derived_generation_receipt is not None:evidence["derived_copper_generation_guard"]=derived_generation_receipt
                    if dot is not None and key=="route":
                        evidence["dot_review"]=dot.review_result
                        if status=="passed" or result.get("diagnostic_safe") is True:
                            provenance=evidence.get("route_plan",{})
                            must(provenance.get("origin")=="authorized_dot" and
                                 canonical(provenance.get("dot_receipt"))==canonical(context["dot_route_plan"]["receipt"]),
                                 "Full Dot route lacks verified current-path provenance")
                        # Only a verified response may reach the directed
                        # compiler. Its real rejection supplies rework evidence.
                        if status=="blocked" and evidence.get("attempts"):
                            rows=[str(x) for a in evidence["attempts"] for x in a.get("errors",[]) if x]
                            if rows:
                                result.setdefault("feedback",[]).append(dict(kind="retryable_geometry",source_stage=key,
                                    message="Actual directed route trial rejected: "+"; ".join(rows)[:3500],refs=[],nets=[],metrics={}))
                    measured_stage_feedback(key,result,evidence,policy,source_parts)
                    status=result["status"];issues=result["issues"]
                    path=result.get("candidate_index") or result.get("candidate") or staged
                    candidate=inside(path,stage_dir)
                    prior_board=inspect_project(current)[2]
                    files,board=preserved(index,candidate,source_files,source_parts,source_bom)
                    must(saved_identity(candidate)[0]==source_saved,"阶段变更原生UID、实际封装或全部引脚网络")
                    protected_scope(key,prior_board,board,current,candidate,evidence,policy,context)
                    if key in ("layout","route") and candidate!=staged:
                        evidence["skill_reports"]=layout_skill.placement(stage_dir,prior_board,board,policy["ground_nets"][0])
                    unchanged()
                    must(binding(current)==current_binding,"阶段改写前序候选")
                    if status=="passed" or ((diagnostic or policy.get("route_engine")=="local" or dot is not None) and status=="needs_review" and result.get("diagnostic_safe") is True and key!="release"):
                        if dot is not None and key=='copper' and precision_scope['status']=='selected':
                            from local_stage_progress import owner_scope
                            with owner_scope(dot,key,'evidence',stage_dir,staged,current_binding,precision_scope,context['precision_cam_stage_binding']):
                                evidence_gate(key,evidence,candidate,board,files,current_binding,
                                              precision_scope=precision_scope,precision_stage_binding=context['precision_cam_stage_binding'])
                        else:
                            evidence_gate(key,evidence,candidate,board,files,current_binding,
                                          precision_scope=precision_scope if key=="copper" else None,
                                          precision_stage_binding=context.get("precision_cam_stage_binding") if key=="copper" else None)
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
                            from contextlib import nullcontext
                            owner=nullcontext()
                            if dot is not None and precision_scope['status']=='selected':
                                from local_stage_progress import owner_scope
                                owner=owner_scope(dot,key,'final-native',stage_dir,staged,current_binding,precision_scope,context['precision_cam_stage_binding'])
                            with owner:
                                final=native_run(candidate,pcb_scope=True,netlist_authority=True)
                                proof=require_pair(index,candidate,baseline,final,original_source=original)
                                checks=require_candidate_drc(final)
                                must(validate(board)["passed"],"最终原生格式验证失败")
                                unchanged()
                                must(binding(candidate)==files,"最终候选在制造验收后改变")
                                dump(stage_dir/"native-final.json",final)
                                evidence=dict(evidence,native_final=str(stage_dir/"native-final.json"),native_checks=checks)
                                from local_stage_progress import checkpoint,active
                                if active():checkpoint('release-native-final',(stage_dir/"native-final.json",file_sha(stage_dir/"native-final.json")))
                        if key=="release":
                            # Digital manufacturing evidence is not first-article / user signoff.
                            must(not issues,"独立制造验收存在未解决问题")
                            # Even if a later candidate receives clean DRC, this
                            # explicitly diagnostic-only run cannot self-release.
                            if inherited_diagnostic is not None:
                                status="needs_review"
                                issues=[inherited_diagnostic["limitation"]]
                    feedback=normalize_feedback(key,result,evidence,known_refs,known_nets)
                    if derived:
                        feedback.append(dict(kind="engineering_blocker",source_stage=key,
                          message="自动功率铜区仅几何诊断；缺额定负载、铜厚/温升、真实电感与敏感区设计依据，需验证后才能签收",
                          refs=[],nets=sorted(x["net"] for x in derived["power_copper_plan"]),metrics={}))
                    updates=result.get("policy_updates") or {}
                    must(isinstance(updates,dict),"阶段规则更新格式无效")
                    if key=="layout" and (status=="passed" or result.get("diagnostic_safe") is True):
                        updates=layout_route_updates(updates,evidence,board)
                    for k,v in updates.items():
                        must(key=="layout" and k in {"critical_nets","critical_pairs","priority","ground","mechanical_keepouts","route_probe","power_topology"},"未经授权的派生规则更新")
                        v=json.loads(canonical(v))
                        if k in policy_original and policy_original[k]!=v:
                            if k in ("critical_nets","priority","critical_pairs","mechanical_keepouts") and isinstance(v,list) and isinstance(policy_original[k],list):
                                v=list({canonical(x):x for x in [*policy_original[k],*v]}.values())
                            else:
                                raise ValueError("阶段覆盖用户设计约束: "+k)
                        must(k not in ("approved","authorization","publish","external_ai","stage_dir","review_receipt","candidate"),"阶段试图覆盖执行权限")
                        # Policy is JSON data. Normalize real tuple coordinates once so the protected-scope
                        # gate compares exactly the same semantic policy as the stage context.
                        policy[k]=json.loads(canonical(v))
                    if key=="layout" and policy.get("route_engine")=="local" and status in ("passed","needs_review"):
                        repeat=copper_repeat_input(evidence,candidate,policy)
                        if repeat:evidence["repeat_copper_input"]=repeat
                    elif key=="copper":
                        evidence["repeat_copper_policy_sha256"]=digest(policy)
                        evidence["repeat_copper_engine_sha256"]=copper_repeat_engine_sha256()
                    recheck_stages()
                    save_stage(key,title,status,issues,evidence,stage_dir,files,candidate,current_binding,feedback)
                    if key=="layout" and policy.get("route_engine")=="local" and status in ("passed","needs_review"):
                        signature=layout_plan_signature(evidence,candidate)
                        repeat=evidence.get("repeat_copper_input") or {}
                        repeat_key=repeat.get("key")
                        if repeat_key and repeat_key in completed_layout_plans:
                            prior=completed_layout_plans[repeat_key]
                            reason="same physical layout, bound route, pad identity and complete strategy as previous completed native diagnostic; do not duplicate native writes"
                            data.update(state="needs_review",diagnostic=True,stopped_at="layout",
                                        duplicate_layout=dict(geometry_sha256=signature,previous_round=prior,reason=reason),
                                        issues=list(dict.fromkeys([*issues,reason])))
                            progress("重复实际布局及路径，保留已完成同形制造诊断，停止重复原生写入")
                            dump(manifest_path,data)
                            break
                        repeat=evidence.get("repeat_copper_input") or {}
                        repeat_key=repeat.get("key")
                        if repeat_key and repeat_key in completed_copper_geometry_trials:
                            prior=completed_copper_geometry_trials[repeat_key]
                            reason="same physical layout, bound route, pad identity and complete copper policy/engine as actual previous native copper geometry blocker; skip duplicate native write"
                            data.update(state="needs_review",diagnostic=True,stopped_at="layout",duplicate_layout=dict(geometry_sha256=signature,previous_round=prior,reason=reason,repeat_scope="captured_copper_geometry_blocker",repeat_copper_input=repeat),issues=list(dict.fromkeys([*issues,reason])))
                            progress("重复实际铜区几何阻塞，未改变布局/路径/规则，停止重复原生写入")
                            dump(manifest_path,data)
                            break
                    if status!="passed":
                        data.update(state=status,issues=issues or ["阶段未获有效验收"],stopped_at=key)
                        if (diagnostic or dot is not None or (policy.get("route_engine")=="local" and bool(feedback))) and status=="needs_review" and result.get("diagnostic_safe") is True and key!="release":
                            # Safe, isolated downstream evidence collection is never a release or a pass.
                            diagnostic=True
                            data["diagnostic"]=True
                            # Unresolved findings remain in the ledger; downstream is
                            # evidence gathering in an independent candidate only.
                            data["diagnostic_continuations"]=data.get("diagnostic_continuations",[])+[key]
                            progress(f"诊断模式 · {title} 未通过，仅继续收集后续证据")
                            dump(manifest_path,data)
                        else:
                            break
                    current,current_binding=candidate,files
                except Exception as error:
                    audit_error=dict(validation_error=f"{type(error).__name__}: {error}")
                    if isinstance(result,dict):
                        try:
                            canonical(result)
                            audit_error["unaccepted_stage_result"]=result
                        except (ValueError,TypeError,OverflowError):
                            audit_error["unaccepted_result_repr"]=repr(result)[:20000]
                    save_stage(key,title,"blocked",[f"{type(error).__name__}: {error}"],audit_error,stage_dir,in_files=current_binding,feedback=[dict(kind="evidence_blocker",source_stage=key,message=str(error),refs=[],nets=[],metrics={})])
                    data.update(state="blocked",issues=[str(error)],stopped_at=key)
                    break
            else:
                recheck_stages()
                must([s["stage"] for s in data["stages"]]==["preflight",*[k for k,_,_ in STAGES]],"阶段顺序不完整")
                must(diagnostic or all(s["status"]=="passed" for s in data["stages"]),"阶段未按完整顺序通过")
                blockers=[r for e in data["stages"] for r in e.get("feedback",[]) if r["kind"] in FEEDBACK_KINDS]
                if diagnostic or blockers:
                    data.update(state="needs_review",release_ready=False,issues=[issue for item in data["stages"] for issue in item["issues"]]+[r["message"] for r in blockers]+["质量证据或诊断条件尚未满足，不签发完整流程通过结论。"])
                else:
                    data.update(state="ready_for_user_review",release_ready=False,issues=["已通过已实现的阶段门禁；不自动发布，不代表实体板或最终用户批准。"])

        # Retain every round and select best independently bound candidate.  The
        # source/policy never change; subsequent rounds restart from the clean
        # source and use only validated findings from the prior round.
        best=None
        iteration_index=1
        iteration_feedback=[]
        seen=set()
        stall=0
        while True:
            if iteration_index==1:
                stage_root=run_dir/"stages"
            else:
                stage_root=run_dir/"rounds"/f"round-{iteration_index:04d}"/"stages"
                stage_root.mkdir(parents=True)
            run_round(iteration_index,iteration_feedback,stage_root)
            unchanged()
            recheck_stages()
            stages=data["stages"]
            feedback=[item for s in stages for item in s.get("feedback",[])]
            dot_audit=None
            if dot is not None:
                dot_audit=dot.audit(stages,known_refs,known_nets,stage_root)
                if dot_audit is None and data["state"]=="ready_for_user_review":
                    raise ValueError("Full Dot requires actual routed evidence and independent audit")
                if dot_audit is not None and not dot_audit["result"]["accept"]:
                    findings=[dict(kind=f["kind"],source_stage=f["stage"],message=f["message"],
                                   refs=f["refs"],nets=f["nets"],metrics={}) for f in dot_audit["result"]["findings"]]
                    feedback.extend(findings)
                    if data["state"]=="ready_for_user_review":data["state"]="needs_review"
                    data.update(release_ready=False,issues=[*data["issues"],dot_audit["result"]["reason"]])
            signature=geometry_signature(data["candidate"]) if data["candidate"] else None
            ranking=iteration_rank(stages)
            previous_signature=None
            if complete_native_round(stages):
                layout=next(s for s in stages if s["stage"]=="layout")
                previous_signature=layout_plan_signature(layout.get("evidence",{}),layout.get("candidate"))
                prior_repeat=(layout.get("evidence",{}).get("repeat_copper_input") or {}).get("key")
                if previous_signature and prior_repeat:completed_layout_plans.setdefault(prior_repeat,iteration_index)
            from workflow_repeat_guard import captured_copper_blocker
            captured_key=captured_copper_blocker(stages)
            if captured_key:completed_copper_geometry_trials.setdefault(captured_key,iteration_index)
            repeated=signature is not None and signature in seen
            if signature:seen.add(signature)
            snapshot=dict(round=iteration_index,rank=ranking,geometry_sha256=signature,
                          state=data["state"],candidate=data["candidate"],diagnostic=data["diagnostic"],
                          issues=list(dict.fromkeys([i for e in stages for i in e.get("issues",[])]+list(data["issues"]))),stopped_at=data.get("stopped_at"),feedback=feedback,
                          diagnostic_continuations=list(data.get("diagnostic_continuations",[])),derived_power_policy=data.get("derived_power_policy"),
                          stages=[dict(stage=s["stage"],status=s["status"],report_sha256=s["report_sha256"],candidate=s.get("candidate")) for s in stages],
                          stage_root=str(stage_root),completed_layout_plan_sha256=previous_signature,
                          duplicate_layout=data.get("duplicate_layout"))
            if dot is not None:snapshot["dot_audit"]=dot_audit
            material=best is None or material_improvement(ranking,best["rank"]) or data["state"]=="ready_for_user_review"
            if material:
                best=dict(snapshot,stage_data=list(stages));stall=0
            else:stall+=1
            retry=[r for r in feedback if r["kind"]=="retryable_geometry"]
            if data["state"]=="ready_for_user_review":
                reason="all implemented stage gates passed"
            elif data.get("duplicate_layout"):
                reason=data["duplicate_layout"]["reason"]
            elif policy_original.get("route_engine")!="local" and dot is None:
                reason="explicit route/API/traditional policy cannot authorize a changed bound layout"
            elif any(r["kind"]=="engineering_blocker" for r in feedback) and not initial_diagnostic and not warning_only_geometry_continuation(stages,feedback):
                reason="engineering prerequisite blocks normal optimization"
            elif not retry:
                reason="no executable geometry correction; engineering or evidence blocker remains"
            elif repeated:
                reason="same physical candidate repeated; no progress"
            elif stall>=3:
                reason="three distinct attempts without material gate/geometry score improvement"
            else:
                reason=None
            if dot is not None:
                # Record the actual prefix; V3 must not admit another
                # round when there was no accepted plan or any terminal fault.
                if not dot.flow.round_history() and not reason:reason="no validated Dot plan; stop"
                # Full evidence stays in immutable stage reports. A bounded
                # control manifest carries the actual reasons and hashes.
                summary={"round":iteration_index,"state":data["state"],
                         "stage_reports":snapshot["stages"],"geometry_sha256":signature,
                         "findings":[{"kind":f["kind"],"stage":f["source_stage"],"message":f["message"][:300]}
                                     for f in feedback[:30]],
                         "complete_feedback_sha256":digest(feedback),"stop_reason":reason,
                         "audit_result_sha256":digest(dot_audit) if dot_audit is not None else None}
                dot.record(data["state"]=="ready_for_user_review" and bool(dot_audit and dot_audit["result"]["accept"]),
                           summary,{"round":best["round"],"candidate":best["candidate"],"geometry_sha256":best["geometry_sha256"]},
                           reason is None,material)
            snapshot["stop_reason"]=reason
            snapshot["no_progress_streak"]=stall
            data["rounds"].append(snapshot)
            data["best_round"]=best["round"]
            data["candidate"]=best["candidate"]
            data["iteration_stop_reason"]=reason
            dump(manifest_path,data)
            if reason:break
            # Only actionable geometry feeds the next solver. Engineering
            # and evidence blockers stay in the immutable round ledger.
            if warning_only_geometry_continuation(stages,feedback):
                # The immutable source warning still blocks full acceptance.
                # Later rounds cannot become a normal/release-ready run merely
                # because the source warning disappears from an individual report.
                continuation_diagnostic=True
                data["rounds"][-1]["continuation_scope"]="geometry_only_with_unresolved_native_source_grid_warning"
                dump(manifest_path,data)
            iteration_feedback=retry
            iteration_index+=1
        if best is not None:
            data.update(stages=best["stage_data"],candidate=best["candidate"],best_round=best["round"],
                        state=best["state"],diagnostic=best["diagnostic"],issues=best["issues"],
                        stopped_at=best.get("stopped_at"),diagnostic_continuations=best["diagnostic_continuations"],derived_power_policy=best.get("derived_power_policy"))
            if data["state"]!="ready_for_user_review":
                data["issues"]=list(dict.fromkeys(data["issues"]+["联合优化停止: "+reason]))
        unchanged()
        recheck_stages()
    except Exception as error:
        if dot is not None:
            from dot_flow_runtime import DotFlowStopped
            state=error.terminal_state if isinstance(error,DotFlowStopped) else None
            if dot.flow.cancelled:state="cancelled"
            if dot.flow.state=="invalid_response":state="invalid_response"
            dot.finish(state or "failed",str(error)[:1200])
        if not data["stages"] and (run_dir/"stages"/"00-preflight").is_dir():
            try:
                save_stage("preflight","源工程预检","blocked",[str(error)],{},run_dir/"stages"/"00-preflight",in_files=source_files)
            except Exception:
                pass
        data.update(state="blocked",candidate=None,issues=[f"{type(error).__name__}: {error}"],stopped_at="preflight" if not data["stages"] else data["stages"][-1]["stage"])
    if inherited_diagnostic is not None:
        # The original finding can NEVER be "passed" by a later diagnostic
        # round. Preserve the hold even after errors or best-round selection.
        data["diagnostic"]=True
        data["release_ready"]=False
        data["published"]=False
        if data["state"]=="ready_for_user_review":data["state"]="needs_review"
        data["issues"]=list(dict.fromkeys([*data["issues"],inherited_diagnostic["limitation"]]))
    if dot is not None:
        dot.finish("complete" if data["state"]=="ready_for_user_review" else "failed",
                   "All implemented local gates and independent Dot audit passed; not manufacturing approval"
                   if data["state"]=="ready_for_user_review" else "Full Skill stopped; candidate is unapproved")
        data["dot_full_skill"]["workflow_state"]=dot.flow.state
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
    p.add_argument("--dot-full-minutes",type=int,choices=(-1,30,60,120),help="explicit full Skill current-Dot handoff; -1 until accepted or genuine blocker")
    p.add_argument("--prior-agent-candidate",type=Path,help="Explicit closed prior Dot workflow.json for a new independent plan (not a PCB or response)")
    p.add_argument("--prior-agent-manifest-sha256",help="Independently known SHA256 of that terminal workflow.json")
    p.add_argument("--prior-agent-round",type=int,help="Explicit completed rejected round with actual route and consumed independent audit")
    p.add_argument("--prior-agent-rejected-cam-path",type=Path,help="Optional independently verified rejected CAM readback receipt")
    p.add_argument("--prior-agent-rejected-cam-sha256",help="Independent pin for the rejected CAM receipt")
    p.add_argument("--prior-agent-finish-history-stage",type=Path,help="Optional separately verified standalone held finish report")
    p.add_argument("--prior-agent-finish-history-stage-sha256",help="Independent pin of standalone held finish stage")
    p.add_argument("--prior-agent-finish-history-qa",type=Path,help="Its independent actual finish diagnostic receipt, not approval")
    p.add_argument("--prior-agent-finish-history-qa-sha256",help="Independent pin of held finish QA receipt")
    p.add_argument("--diagnostic",action="store_true",help="only collect downstream evidence when safe; never pass/release")
    p.add_argument("--diagnostic-inherited-import-changes",type=Path,
        help="diagnostic ONLY with a separate exact original native project, two fresh native captures; never release")
    args=p.parse_args()
    try:
        result=execute(args.index,args.run_dir,args.policy,args.original_source,diagnostic=args.diagnostic,route_api_config_sha256=args.route_api_config_sha256,dot_full_minutes=args.dot_full_minutes,
                       diagnostic_inherited_import_changes=args.diagnostic_inherited_import_changes,
                       prior_agent_candidate=args.prior_agent_candidate,prior_agent_manifest_sha256=args.prior_agent_manifest_sha256,
                       prior_agent_round=args.prior_agent_round,prior_agent_rejected_cam_path=args.prior_agent_rejected_cam_path,
                       prior_agent_rejected_cam_sha256=args.prior_agent_rejected_cam_sha256,
                       prior_agent_finish_history_stage=args.prior_agent_finish_history_stage,prior_agent_finish_history_stage_sha256=args.prior_agent_finish_history_stage_sha256,
                       prior_agent_finish_history_qa=args.prior_agent_finish_history_qa,prior_agent_finish_history_qa_sha256=args.prior_agent_finish_history_qa_sha256)
    except Exception as e:
        result=dict(state="blocked",issues=[str(e)],release_ready=False,published=False,error=str(e))
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    return 0 if result["state"]=="ready_for_user_review" else 1

if __name__=="__main__":
    raise SystemExit(main())
