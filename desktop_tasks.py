"""Desktop task registry. Only fixed, local entry points can be executed."""
import json
import math
from pathlib import Path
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
        ("apply","执行换脚","proposal! preview","默认严格验证。离线预览仅供检查，不可用于生产。"),
        ("verify","联合回归","after! proposal!","比对原理图、PCB、BOM 和目标变更。"),
        ("check","PCB 差异核验","after! proposal!","按已批准计划验证改版 PCB。")],
    "设计与修复": [
        ("repair","网表修复","nc","对齐器件身份。仅对已确认悬空的引脚填写 NC 清单。"),
        ("format","原生格式修复","assets","按原生诊断修复缺失字段，可补充可信图框资源。"),
        ("diagnose","格式差异","after!","对照两版原生格式诊断。"),
        ("substitute","同封装换料","ref! donor! old! new!","仅同页两端电阻，复用参考器件。请独立核验电气兼容性。"),
        ("place","局部布局","refs!","未布线板上选择 3 至 6 个同封装电阻或电容换位。"),
        ("routes","布线筛查","width! clearance!","未布线板的双焊盘网络逐网试走。"),
        ("route","自动布线","nets! width! clearance!","未布线板上按输入顺序联合试走，使用直连、折线与 A*。"),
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
DESIGN={"repair","substitute","place","route","width","reroute","slide","bridge"}
WRITES=DESIGN|{"format","apply"}
SCRIPTS={"doctor":"doctor","format":"repair_format","diagnose":"diagnose",
         "roundtrip":"slide_replay","routes":"route_screen","replay":"replay"}
LABELS=dict(ref="目标位号",donor="参考位号",old="原供应商料号",new="新供应商料号",
    refs="器件位号",pair="两个引脚或网络",bynet="按网络名交换",protect="保护网络",
    nc="已确认的 NC 脚",ids="线段 ID",net="网络名",nets="网络列表",ground="地网",
    offset="偏移 / mil",width="线宽 / mil",clearance="间距 / mil",plating="假设孔铜 / µm",
    length="新增上限 / mm",resistance="电阻增量上限 / mΩ",before="对比基线",after="改版工程",
    proposal="变更计划 JSON",intent="变更意图 JSON",mapping="引脚映射 JSON",decisions="决策 JSON",
    assets="图框来源文件",drc="执行原生 DRC",native="原生格式检查",pcb="附 PCB 审查",
    html="导出 HTML",csv="导出 CSV",auto="自动选择绕行侧",preview="仅离线预览")
FLAGS=dict(drc="--drc",native="--native",pcb="--pcb",html="--html",csv="--csv",
           auto="--auto-side",preview="--preview",bynet=None)
FILES={"before","after","proposal","intent","assets","decisions"}
NUMBERS=dict(width="--width",offset="--offset",clearance="--clearance",plating="--plating-um",
             length="--max-added-mm",resistance="--max-delta-mohm")
DEFAULTS=dict(ground="GND",offset="12",width="6",clearance="6",auto=True)
HINTS=dict(ref="如 R3",donor="如 R2",pair="如 1 2",ids="从筛查表双击带入",nc="如 J1.2 J1.4",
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
        val=values.get(k,False if k in FLAGS else "")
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
            val=str(Path(val).resolve())
        v[k]=val
    if v.get("resistance") and not v.get("plating"):
        raise ValueError("计算电阻增量需要孔铜厚度")
    if key not in ("doctor","replay") and (not index or not Path(index).is_file()):
        raise ValueError("请选择 .eprj3 工程")
    idx=str(index)
    dest=str(run/"project")
    args=[key,idx]
    if key in DESIGN:
        args=["design","reroute" if key in ("slide","bridge") else key,idx,dest]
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
    if key=="apply":
        args.append(dest)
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


def snapshot(index):
    from native import read, records
    from pcb_review import inspect_project
    from crosscheck import audit
    import bom
    idx,_,board,pages=inspect_project(index)
    result=read(board)
    result["paths"]=[]
    result["vias"]=[]
    for t,i,o in records(board,"PCB"):
        if not o:
            continue
        if t=="POLY" and o.get("polyType")=="BOARD_OUTLINE" and o.get("path",[])[:1]==["R"]:
            result["outline"]=o["path"][1:5]
        if t=="LINE":
            result["paths"].append([o["startX"],o["startY"],o["endX"],o["endY"],o["width"],o["layerId"],o.get("netName",""),i])
        if t=="VIA":
            result["vias"].append([o["centerX"],o["centerY"],o["viaDiameter"],o.get("netName","")])
    result["pages"]=len(pages)
    from local_design import pads
    result["pads"]=[]
    try:
        lib=pads(board)
        for ref,part in result["parts"].items():
            if part["layerId"]!=1:
                continue
            angle=math.radians(part["angle"])
            for pad in lib.get(part["footprint"],{}).values():
                x,y=pad["centerX"],pad["centerY"]
                shape=pad["defaultPad"]
                num=str(pad["num"])
                result["pads"].append([part["x"]+x*math.cos(angle)-y*math.sin(angle),
                    part["y"]+x*math.sin(angle)+y*math.cos(angle),shape["width"],shape["height"],
                    pad["padAngle"]+part["angle"],shape["padType"],ref+"."+num,
                    part["pins"].get(num,""),pad["layerId"]])
    except (KeyError,ValueError,TypeError):
        result["pads"]=[]
    for name,reader in [("audit",audit),("bom",bom.summary)]:
        try:
            result[name]=reader(idx)
        except Exception as exc:
            result[name]={"error":str(exc)}
    return result


if __name__=="__main__":
    import sys
    try:
        print(json.dumps(snapshot(sys.argv[1])))
    except Exception as exc:
        print(json.dumps({"error":str(exc)}))
        sys.exit(2)
