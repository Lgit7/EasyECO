"""Desktop task registry. Only fixed, local entry points can be executed."""
import json
import math
from pathlib import Path
from full_route_intent import MODES as FULL_ROUTE_MODES,validate as validate_full_route
import re

ROOT = Path(__file__).resolve().parent
# Required fields end in !. Output paths are generated per run.
GROUPS = {
    "工程分析": [
        ("audit","一致性检查","","比对原理图和 PCB，逐项列出引脚与网络差异。"),
        ("inspect","器件与焊盘","","查看 PCB 器件位置、封装、旋转与引脚网络。"),
        ("impact","影响分析","ref!","沿引脚网络追踪关联器件及原理图页。"),
        ("pcb-review","PCB 综合审查","before protect ground drc","调用 PCB 技能。基线可选，勾选 DRC 后会启动原生检查。"),
        ("bom","物料清单","csv","按位号读取物料，支持导出 Excel 可读的 CSV。"),
        ("bom-diff","物料差异","after!","当前工程作为基线，选择改版后的工程。")],
    "引脚变更": [
        ("request","换脚评审","ref! pair! bynet protect refs native pcb","生成评审包。预检通过后可将计划带入执行。"),
        ("intent","导入变更意图","intent! native pcb","导入含 target 和 swap_pins 或 swap_nets 的 JSON。"),
        ("plan","引脚重映射","ref! mapping!","填写完整旧脚到新脚的 JSON 映射，生成绑定工程的计划。"),
        ("preflight","计划预检","proposal! native html","核对工程摘要、保护范围和写入条件。"),
        ("qualify","换脚资格校验","proposal! intent! proof! approval! document! digest!","独立审核电压域、方向、功能和可换脚组。审批与哈希须由可信审核方单独提供。"),
        ("apply","执行换脚","proposal! intent! proof! approval! document! digest! preview","按独立批准的换脚对生成副本，离线预览同样要资格校验。"),
        ("dossier","逐对象差异审查","after! proposal!","核对原理图、PCB、BOM 和逐对象变动，生成 HTML 证据。"),
        ("verify","联合回归","after! proposal!","比对原理图、PCB、BOM 和目标变更。"),
        ("check","PCB 差异核验","after! proposal!","按已批准计划验证改版 PCB。")],
    "设计与修复": [
        ("repair","网表修复","nc","对齐器件身份。仅对已确认悬空的引脚填写 NC 清单。"),
        ("format","原生格式修复","assets","按原生诊断修复缺失字段，可补充可信图框资源。"),
        ("diagnose","格式差异","after!","对照两版原生格式诊断。"),
        ("substitute","同封装换料","ref! donor! old! new!","仅同页两端电阻，复用参考器件。请独立核验电气兼容性。"),
        ("place","局部自动布局","refs! instructions","未布线板，可混选不同封装和类型的器件。锁定及成组器件保留。"),
        ("global_place","全局自动布局","bw bh edge instructions","只排 PCB 已导入器件。无板框时按原理图分组，排针按连接就近试排，自动画框。已有板框保持不变。"),
        ("global_route","全局自动试布与图像复核","width! clearance! bw bh edge instructions","双层几何试布，不创建铺铜，不代表完整 PCB Skill 验收。"),
        ("via_trial","过孔泪滴实证","nets!","仅供无铺铜双层板的 +5V / VEE 小范围实验。在离线副本执行原生重开、DRC 与前后 CAM 对照，不发布。"),
        ("guided","关键网指定路径","route_rules! ask_ai hybrid","按约束 JSON 指定端点、转折及换层。可选择 API 规划及 Freerouting 补普通网络，仅输出候选。"),
        ("skill_full","布局布线联合优化","width! clearance! ground! critical route_engine ask_ai ask_dot preserve_layout via_nets copper_layers copper_edge copper_confirm rules diagnostic","独立候选。原生预检 → 功能簇布局 → 关键回路及完整布线 → 原生铺铜 → 丝印泪滴 → 独立图面/CAM 验收；真实阻塞停止；本地模式按已证实拓扑、关键回路和实际制造几何反馈联合迭代，保留最佳独立候选，不将诊断草案视作验收。API须确认，指定路径须绑定；传统模式需明确选择。不自动发布。"),
        ("routes","布线筛查","width! clearance!","未布线板的双焊盘网络逐网试走。"),
        ("route","局部自动布线","nets! width! clearance! instructions","PCB skill + Freerouting，双层联合试走选定网络。"),
        ("width","线宽调整","net! width!","调整已有网络线宽，必要时重铺铜。")],
    "局部重布线": [
        ("detour","绕行筛查","nets offset! clearance!","独立搜索两侧候选，双击结果带入改版。"),
        ("reroute","单段与联合绕行","nets! ids! offset! clearance! auto","多段时联合搜索。自动选侧需正偏移，手动时正值向左。"),
        ("slides","连续折线筛查","nets offset! clearance!","识别可联动平移的三段走线，双击带入改版。"),
        ("slide","连续折线平移","net! ids! offset! clearance!","按顺序填写三段 ID，保持外端和中段方向。"),
        ("bridges","跨层筛查","nets clearance! plating length resistance","筛选外层直线及通孔位置。电阻估算需要孔铜厚度。"),
        ("bridge","跨层布线","net! ids! clearance! plating length resistance","中段切换至另一外层，新增两个通孔。需另查回流与阻抗。")],
    "工具与验证": [
        ("doctor","EDA 环境诊断","","检查嘉立创 CLI、连接状态和版本。"),
        ("roundtrip","折线往返测试","offset! clearance!","在临时副本逐段试改再恢复，比对走线 ID 和属性。"),
        ("replay","模型决策回放","decisions!","使用公开测试样例回放已保存的模型决策，不发起推理。")]
}
TASKS={key:(group,title,fields.split(),hint) for group,items in GROUPS.items()
       for key,title,fields,hint in items}
DESIGN={"global_place","global_route","repair","substitute","place","route","width","reroute","slide","bridge"}
WRITES=DESIGN|{"format","apply","skill_full","via_trial","guided"}
SCRIPTS={"doctor":"doctor","format":"repair_format","diagnose":"diagnose",
         "roundtrip":"slide_replay","routes":"route_screen","replay":"replay"}
LABELS=dict(ask_dot="当前 Dot + AI 全流程（无需 API Key）",via_nets="铺铜前过孔泪滴试验（选填）",route_engine="整板布线模式",route_rules="指定路径约束 JSON",ask_ai="允许 API 规划关键网路径",hybrid="使用 Freerouting 补齐普通网络",proof="等效证据 JSON",approval="独立审批 JSON",document="审核依据文档",digest="审核方提供的证据 SHA256",preserve_layout="优先保留经过本次实证的现有摆位",copper_confirm="已核对选层允许整片GND铜，且无须额外敏感区禁铺",copper_layers="新建地铜层（1 顶层、2 底层）",copper_edge="地铜距板边 / mm",diagnostic="仅诊断试做（未通过也只在安全前提下收集证据）",critical="关键网络（空格分隔）",rules="工程约束 JSON（载流、铜区、禁区与封装证据；选填）",instructions="AI 设计要求（选填）",bw="新板宽 / mm",bh="新板高 / mm",edge="新板边距 / mm",ref="目标位号",donor="参考位号",old="原供应商料号",new="新供应商料号",
    refs="器件位号",pair="两个引脚或网络",bynet="按网络名交换",protect="保护网络",
    nc="已确认的 NC 脚",ids="线段 ID",net="网络名",nets="网络列表",ground="地网",
    offset="偏移 / mil",width="线宽 / mil",clearance="间距 / mil",plating="假设孔铜 / µm",
    length="新增上限 / mm",resistance="电阻增量上限 / mΩ",before="对比基线",after="改版工程",
    proposal="变更计划 JSON",intent="变更意图 JSON",mapping="引脚映射 JSON",decisions="决策 JSON",
    assets="图框来源文件",drc="执行原生 DRC",native="原生格式检查",pcb="附 PCB 审查",
    html="导出 HTML",csv="导出 CSV",auto="自动选择绕行侧",preview="仅离线预览")
FLAGS=dict(ask_dot=None,ask_ai=None,hybrid=None,preserve_layout=None,copper_confirm=None,diagnostic=None,drc="--drc",native="--native",pcb="--pcb",html="--html",csv="--csv",
           auto="--auto-side",preview="--preview",bynet=None)
FILES={"route_rules","proof","approval","document","before","after","proposal","intent","assets","decisions","rules"}
NUMBERS=dict(bw="--board-width",bh="--board-height",edge="--edge-mm",width="--width",offset="--offset",clearance="--clearance",plating="--plating-um",
             length="--max-added-mm",resistance="--max-delta-mohm")
DEFAULTS=dict(route_engine="local",ground="GND",offset="12",width="6",clearance="6",auto=True)
HINTS=dict(via_nets="仅 +5V 或 VEE，空格分开，默认不加",copper_layers="例如 1 2；留空由额外约束明确指定",copper_edge="新建地铜时必填，至少 0.3mm",critical="输入真实网络，如 ADC_IN VREF；可由布局阶段根据实证补充",rules="板层、真实电感禁布禁铺、额定电流、局部电源铜区等结构化约束；未知参数仅诊断，不能作为制造通过",instructions="例如：采样回路优先，测试点就近",bw="宽高均留空则自动估算",bh="宽高均留空则自动估算",edge="默认 3 mm",ref="如 R3",donor="如 R2",pair="如 1 2",ids="从筛查表双击带入",nc="如 J1.2 J1.4",
           mapping='{"1":"2","2":"1"}',nets="多个用空格分隔",refs="如 R1 R2 R3",net="如 ADC_IN",
           plating="留空则不估算电阻",resistance="填写时必须提供孔铜厚度")
NEXT={"bridges":"bridge","detour":"reroute","slides":"slide","routes":"route"}


def words(value):
    return [s for s in re.split(r"[\s,，]+",value.strip()) if s]


def build(key, index, values, run):
    """Return script path, arguments and output suffix. No shell interpolation."""
    v={}
    for field in TASKS[key][2]:
        k=field.rstrip("!")
        val=values.get(k,False if k in FLAGS else "local" if k=="route_engine" else "")
        if isinstance(val,str):
            val=val.strip()
        if field.endswith("!") and not val:
            raise ValueError("请填写"+LABELS[k])
        if val and k in NUMBERS:
            x=float(val)
            if not math.isfinite(x) or (x<=0 and k not in ("offset","length","resistance")) or (x<0 and k in ("length","resistance")) or (k=="offset" and x==0):
                raise ValueError("请检查"+LABELS[k])
        if val and k=="assets":
            paths=[Path(f).resolve() for f in val.split("|")]
            if not all(p.is_file() for p in paths):
                raise ValueError("图框来源文件不存在")
            val="|".join(map(str,paths))
        elif val and k in FILES:
            if not Path(val).is_file():
                raise ValueError("文件不存在 "+val)
            if k in ("before","after") and Path(val).suffix.lower()!=".eprj3":
                raise ValueError("请选择或先原生导入完整 .eprj3 对比工程")
            val=str(Path(val).resolve())
        v[k]=val
    if v.get("resistance") and not v.get("plating"):
        raise ValueError("计算电阻增量需要孔铜厚度")
    if key not in ("doctor","replay") and (not index or not Path(index).is_file()):
        raise ValueError("请选择 .eprj3 工程")
    idx=str(index)
    dest=str(run/"project")
    args=[key,idx]
    if key in ("apply","qualify"):
        opts=[val for k in ("intent","proof","approval","document","digest") for val in ("--"+k,v[k])]
        if key=="qualify":
            return [str(ROOT/"merge_tasks.py"),key,idx,v["proposal"],*opts],"json"
        return [str(ROOT/"easyeco.py"),key,idx,v["proposal"],dest,*opts,*(["--preview"] if v["preview"] else [])],"json"
    if key=="dossier":
        return [str(ROOT/"eco_dossier.py"),idx,v["after"],v["proposal"],str(run/"evidence")],"json"
    if key=="via_trial":
        return [str(ROOT/"merge_tasks.py"),key,idx,str(run/"trial"),*words(v["nets"])],"json"
    if key=="guided":
        return [str(ROOT/"merge_tasks.py"),key,idx,str(run/"guided"),v["route_rules"],*(["--ask-ai"] if v["ask_ai"] else []),*(["--hybrid"] if v["hybrid"] else [])],"json"
    if key=="skill_full":
        from native import decode
        policy={}
        if v.get("rules"):
            raw=Path(v["rules"]).read_bytes()
            if len(raw)>2*1024*1024:raise ValueError("工程约束文件太大")
            policy=decode(raw.decode("utf-8-sig"))
            if not isinstance(policy,dict):raise ValueError("工程约束必须是JSON对象")
        fields=dict(width_mil=float(v["width"]),clearance_mil=float(v["clearance"]),ground_nets=words(v["ground"]))
        if v.get("via_nets"):
            nets=words(v["via_nets"])
            if not set(nets)<={"+5V","VEE"}:raise ValueError("过孔泪滴仅支持 +5V 和 VEE 小范围试验")
            fields["teardrop_allowed_nets"]=nets
        if v.get("critical"):fields["critical_nets"]=words(v["critical"])
        if v.get("preserve_layout"):fields["preserve_layout"]=True
        if v.get("copper_layers") or v.get("copper_edge"):
            if not v.get("copper_layers") or not v.get("copper_edge"):
                raise ValueError("新建地铜层和边距必须同时填写")
            if not v.get("copper_confirm"):
                raise ValueError("请先确认敏感电路、晶振、电感、回流与禁铺区域；有特殊限制请用额外约束JSON")
            if "copper_plan" in policy:
                raise ValueError("界面与额外JSON不能同时指定铜区")
            ground=fields["ground_nets"]
            if ground!=["GND"]:
                raise ValueError("简化新建铜区仅支持单一GND地网，复杂分割请提供项目约束")
            layers=[int(x) for x in words(v["copper_layers"])]
            edge=float(v["copper_edge"])
            if not layers or len(set(layers))!=len(layers) or any(x not in (1,2) for x in layers) or not math.isfinite(edge) or not .3<=edge<=3:
                raise ValueError("仅支持明确选择顶/底层及0.3～3mm板边")
            policy["copper_plan"]={"net":"GND","layers":layers,"edge_clearance_mm":edge,"excluded_regions_mm":[],
                                  "rationale":"用户明确选择表层GND铜及板边间距；复杂轮廓、现存禁区和未知敏感区必须停并复核"}
        for k,x in fields.items():
            if k in policy and policy[k]!=x:raise ValueError("工程约束与界面设置冲突 "+k)
            policy[k]=x
        approval=values.get("_route_api_confirmed_sha256") if v.get("ask_ai") else None
        if v.get("ask_ai") and not approval:
            raise ValueError("API 路径规划尚未获得显式授权")
        dot=v.get("ask_dot") is True
        if dot and (values.get("_dot_full_confirmed") is not True or v.get("ask_ai")):
            raise ValueError("完整 Dot 流程须单独确认，不能同时授权 API")
        policy=validate_full_route(policy,api_fingerprint=approval,ui_mode=v["route_engine"],dot_authorized=dot)
        receipt=run/"engineering-policy.json"
        with receipt.open("x",encoding="utf8") as f:json.dump(policy,f,ensure_ascii=False,indent=2,allow_nan=False)
        return [str(ROOT/"skill_pipeline.py"),"run",idx,str(run),"--policy",str(receipt),*(["--diagnostic"] if v.get("diagnostic") else []),*(["--dot-full-minutes=-1"] if dot else []),*(["--route-api-config-sha256",approval] if approval else [])],"json"
    if key in DESIGN:
        args=["design","reroute" if key in ("slide","bridge") else key.removeprefix("global_"),idx,dest]
        if key in ("place","route","global_place","global_route"):
            args+=["--skill-plan","global" if key.startswith("global_") else "local"]
            if values.get("_ai"):
                args.append("--use-ai")
                if v.get("instructions"):args.append("--intent-text="+v["instructions"])
            elif v.get("instructions"):raise ValueError("填写 AI 设计要求后，请先在 AI 设置中启用模型。")
        if key in ("bridge","slide"):
            args+=["--"+key]
        if key=="substitute":
            args+=["--targets",v["ref"],v["donor"],"--from-part",v["old"],"--to-part",v["new"]]
        if key=="place":
            args+=["--targets",*words(v["refs"])]
    elif key in ("request","intent"):
        if key=="request":
            pair=words(v["pair"])
            if len(set(pair))!=2 or len(pair)!=2:
                raise ValueError("需要两个不同的引脚或网络")
            data={"target":v["ref"],"swap_nets" if v["bynet"] else "swap_pins":pair,
                  "protect_nets":words(v["protect"]),"protect_refs":words(v["refs"])}
            v["intent"]=str(run/"intent.json")
            Path(v["intent"]).write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
        args=["request",idx,v["intent"],str(run/"review")]
    elif key=="plan":
        f=run/"mapping.json"
        f.write_text(json.dumps(json.loads(v["mapping"])),encoding="utf8")
        args += [v["ref"],str(f)]
    elif key=="impact":
        args.append(v["ref"])
    elif key in ("verify","check","bom-diff"):
        args.append(v["after"])
    elif key=="doctor":
        args=[]
    elif key=="replay":
        args=[v["decisions"]]
    elif key in SCRIPTS:
        args=[idx]
        if key=="format":
            args.append(dest)
        if key=="diagnose":
            args.append(v["after"])
    elif key in ("detour","slides","bridges"):
        args=["bridge-screen" if key=="bridges" else "detour-screen",idx]
        if key=="slides":
            args.append("--slide")
    if v.get("proposal"):
        args.append(v["proposal"])
    for k,opt in {**NUMBERS,**FLAGS,"before":"--before","assets":"--assets"}.items():
        if opt and v.get(k):
            if k=="assets":
                for file in v[k].split("|"):
                    args.extend([opt,file])
                continue
            args.append(opt)
            if k not in FLAGS:
                args.append(v[k])
    for k,opt in dict(net="--targets",nets="--targets",ids="--segment",nc="--isolate-nc",
                      protect="--protect",ground="--ground").items():
        if v.get(k) and key!="request":
            args.extend([opt,*words(v[k])])
    return [str(ROOT/(SCRIPTS.get(key,"easyeco")+".py")),*args],("html" if v.get("html") else "csv" if v.get("csv") else "json")


def shortcut(text):
    """Recognize a small set of complete local commands. Never run them."""
    s=text.strip().rstrip("。")
    simple={"检查工程":"audit","检查一致性":"audit","检查PCB":"pcb-review","查看物料":"bom",
            "网表修复":"repair","检查环境":"doctor","导出BOM":"bom"}
    if s in simple:
        return simple[s],{"csv":s=="导出BOM"}
    ident=r"([A-Za-z0-9_.+/-]+)"
    m=re.fullmatch(r"交换\s*"+ident+r"\s*(?:的|\s)\s*(\d+)\s*脚?\s*(?:和|与|、)\s*(\d+)\s*脚?",s)
    if m:
        return "request",dict(ref=m[1],pair=m[2]+" "+m[3],bynet=False,protect="",refs="")
    m=re.fullmatch(r"(?:分析|影响分析)\s*"+ident,s)
    if m:
        return "impact",dict(ref=m[1])
    m=re.fullmatch(r"(跨层筛查|绕行筛查|布线)\s*"+ident,s)
    if m:
        return {"跨层筛查":"bridges","绕行筛查":"detour","布线":"route"}[m[1]],dict(nets=m[2])
    m=re.fullmatch(r"(?:将|把)?\s*"+ident+r"\s*(?:的)?线宽(?:改为|调整为)?\s*(\d+(?:\.\d+)?)\s*mil",s,re.I)
    if m:
        return "width",dict(net=m[1],width=m[2])
    raise ValueError("可输入  检查工程、导出BOM、分析 R3、交换 SW4 的 1 脚和 2 脚、跨层筛查 I2C_SCL、将 ADC_IN 线宽改为 7mil")


def snapshot(index, *, preview_board=None):
    from native import read, records, decode
    from collections import Counter
    from pcb_review import inspect_project
    from crosscheck import audit
    import bom
    idx,files,board,pages=inspect_project(index,allow_pcb_only=True)
    if preview_board is not None:board=preview_board
    result=read(board,allow_empty=not pages,allow_blank=True)
    result["pcb_only"]=not bool(pages)
    result["paths"]=[]
    result["vias"]=[]
    result["via_pickable"]=[]
    from region_preview import TAGS,collect_regions
    region_rows=[];live_counts=Counter();pour_ids=set();poured_ids=[];outline_complex=False
    from edit import geometry
    from task_feedback import progress
    progress("读取 PCB 图元与走线")
    existing=set()
    import hashlib
    result["design_revision"]=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()[:10]
    for t,i,o in records(board,"PCB"):
        if o and geometry(t,o):
            existing.add(t)
        if t in TAGS:
            region_rows.append((t,i,o))
        if not o:
            continue
        live_counts[t]+=1
        if t=="POUR":pour_ids.add(i)
        if t=="POURED":
            try:
                k=decode(i)
                if isinstance(k,list) and len(k)==2 and k[0]=="POURED":poured_ids.append(k[1])
            except (ValueError,TypeError):pass
        if t=="POLY" and o.get("polyType")=="BOARD_OUTLINE":
            path=o.get("path",[])
            outline_complex|=path[:1]!=["R"] or any(path[5:])
        if t=="POLY" and o.get("polyType")=="BOARD_OUTLINE" and o.get("path",[])[:1]==["R"]:
            result["outline"]=o["path"][1:5]
        if t=="LINE":
            result["paths"].append([o["startX"],o["startY"],o["endX"],o["endY"],o["width"],o["layerId"],o.get("netName",""),i])
        if t=="VIA":
            result["vias"].append([o["centerX"],o["centerY"],o["viaDiameter"],o.get("netName","")])
            result["via_pickable"].append(o.get("viaType","NORMAL")=="NORMAL" and not o.get("unusedInnerLayers") and not o.get("startLayer") and not o.get("endLayer"))
    result["screen_geometry"]=sorted(existing)
    progress("核对原理图、器件和网表")
    result["regions"]=collect_regions(region_rows)
    result["routing_readiness"]={"lines":live_counts["LINE"],"arcs":live_counts["ARC"],"pours":live_counts["POUR"],
        "vias":live_counts["VIA"],"teardrops":live_counts["TEARDROP"],"copper_fills":result["regions"].get("drawn",{}).get("fill",0),
        "orphan_poured":sum(i not in pour_ids for i in poured_ids),"rotated_or_bottom_parts":sum(p["layerId"]!=1 or (p.get("angle") or 0)%360!=0 for p in result["parts"].values()),"complex_outline":outline_complex}
    result["pages"]=len(pages)
    result["schematic_pages"]=[p.name for p in pages]
    from pcb_visual import collect_visual
    result["pads"],result["pad_picks"]=[],[]
    result["pad_skipped"]=0
    try:
        result["visual"],lib=collect_visual(board,result["parts"])
    except (KeyError,ValueError,TypeError,AttributeError) as exc:
        result["pad_preview_error"]=str(exc)
        result["visual"]=None
        lib={}
    for ref,part in result["parts"].items():
        # Mirror the footprint's local Y axis before rotation on the bottom
        # layer (same board frame as EasyEDA native physical-pad readback).
        if part["layerId"] not in (1,2):
            continue
        angle=math.radians(part["angle"] or 0)
        mirrored=part["layerId"]==2
        for pad in lib.get(part["footprint"],{}).values():
            try:
                s=pad["defaultPad"]
                typ=s["padType"]
                if typ not in ("RECT","ELLIPSE","OVAL") or (typ=="RECT" and s.get("radius")) or pad.get("specialPad"):
                    raise ValueError("unsupported shape")
                w,h=float(s["width"]),float(s["height"])
                x,y=float(pad["centerX"]),float(pad["centerY"])
                rot=float(pad.get("padAngle") or 0)
                if not all(math.isfinite(v) for v in (x,y,w,h,rot)) or min(w,h)<=0:
                    raise ValueError("invalid pad geometry")
                if pad.get("hole"):
                    if pad.get("layerId")!=12 or not pad.get("plated"):
                        raise ValueError("unsupported hole")
                    z=12
                elif pad.get("layerId")==1:
                    z=part["layerId"]
                else:
                    raise ValueError("unsupported pad layer")
                num=str(pad["num"])
                if pad["num"] is None or not num.strip():
                    raise ValueError("missing pin number")
                pins=part["pins"]
                known=num in pins and isinstance(pins[num],str)
                net=pins[num] if known else ""
                if mirrored:
                    y=-y
                    rot=-rot
                result["pads"].append([part["x"]+x*math.cos(angle)-y*math.sin(angle),
                    part["y"]+x*math.sin(angle)+y*math.cos(angle),w,h,rot+(part["angle"] or 0),
                    typ,ref+"."+num,net,z])
                result["pad_picks"].append(dict(kind="pad",ref=ref,pin=num,net=net,known=known,layer=z))
            except (KeyError,ValueError,TypeError,AttributeError):
                result["pad_skipped"]+=1
    if preview_board is not None:return result
    if result.get("blank_pcb"):
        result["audit"]={"passed":False,"error":"PCB document is blank; no physical connection evidence. Schematic pages only, read-only preview.","schematic_pages":result["schematic_pages"],"networks":{}}
        try:
            result["bom"]=bom.summary(idx) if pages else {"error":"No schematic pages; no BOM"}
        except Exception as exc:
            result["bom"]={"error":str(exc)}
    elif result["pcb_only"]:
        networks={}
        for ref,part in sorted(result["parts"].items()):
            for pin,net in sorted(part["pins"].items()):
                if isinstance(net,str) and net.strip():
                    networks.setdefault(net,[]).append(dict(ref=ref,pin=pin))
        result["audit"]={"passed":False,"error":"仅 PCB 工程：缺少原理图，跨文档网表未核对。此网络列表来自 PCB，不是审计通过。","networks":networks}
        result["bom"]={"error":"仅 PCB 器件参考信息，不是完整 BOM。","items":{ref:{"Name":part.get("footprint")} for ref,part in result["parts"].items()}}
    else:
        for name,reader in [("audit",lambda p:audit(p,pcb_scope=True)),("bom",bom.summary)]:
            try:
                result[name]=reader(idx)
            except Exception as exc:
                result[name]={"error":str(exc)}
    return result


if __name__=="__main__":
    import sys
    try:
        from project_input import resolve_project,progress
        source=Path(sys.argv[1]).expanduser().resolve(strict=True)
        index=resolve_project(source,sys.argv[2] if len(sys.argv)>2 else None)
        progress("正在读取实际保存的 PCB、器件、走线、区域及原理图")
        data=snapshot(index)
        data.update(project_index=str(index),source_input=str(source))
        print(json.dumps(data,ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"error":str(exc)}))
        sys.exit(2)

def skill_measurements(stage):
    """Compact, measured results only. Trial values never confer phase approval."""
    ev=stage.get('evidence',{})
    rows=[]
    for i,c in enumerate(ev.get('candidates',[]),1):
        screen=c.get('route_screen')
        if not screen:continue
        selected=ev.get('selected')==c.get('candidate')
        title=f"布局 {i}"+(" · 已选" if selected else "")
        history=screen.get('attempts',[])
        last=history[-1] if history else {}
        if screen.get('score') is None:
            reason=screen.get('error') or '、'.join(last.get('errors',[])) or f"未布通 {len(last.get('unrouted',[]))} 条分支"
            rows.append([title,f"{len(history)} 轮 · {reason}"])
            continue
        moved=' · 移动 '+', '.join(c['moved']) if c.get('moved') else ''
        rows.append([title,f"{len(history)} 轮 · 总长 {last['total_length_mm']:.2f} mm · 关键链路 {screen['critical_length_mm']:.2f} mm · {last['vias']} 孔 · 短段 {last['short_segments']}"+moved])
        if selected:
            for ch in last.get('critical_chains',[]):
                rows.append([ch['net'],' → '.join('.'.join(map(str,ch[k])) for k in ('from','to'))+f"　{ch['route_length_mm']:.2f} mm"])
    if ev.get('planner')=='local_grid':
        rows.append(['路径来源','本地双层寻路 · 按选中 PCB 的 SHA-256 校验后直布'])
    via=ev.get('via_trial')
    if via:
        status={'verified_subset':'通过局部核对','rejected':'已退回原路线','no_eligible_contact':'无合格接入点'}.get(via.get('status'),'待核对')
        rows.append(['原生过孔泪滴',f"{via.get('count',0)} 处 · {status}"])
    for n,a in ev.get('cam',{}).get('after',{}).get('reference_projection',{}).items():
        rows.append([n+' · 回流初筛',f"对层地铜未覆盖 {a['uncovered_mm']:.2f} / {a['length_mm']:.2f} mm"])
    if ev.get('silk_candidate'):
        s=ev['silk_candidate']
        rows.append(['丝印包围框相交',f"{s['baseline_envelope_intersections']} → {s['remaining_envelope_intersections']} 处 · 待核对实际制造层"])
    for k,x in ev.get('both_side_legend',{}).items():
        rows.append([('顶层' if k=='top' else '底层')+'丝印 ∩ 开窗',f"{x['overlap_mm2']:.4f} mm²"])
    return rows
