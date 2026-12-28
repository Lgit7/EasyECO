"""Offline HTML generated only from preflight data. No external resources."""
from html import escape


def table(headings, rows):
    head = "".join(f"<th>{escape(h)}</th>" for h in headings)
    body = "".join("<tr>"+"".join(f"<td>{escape(str(v))}</td>" for v in row)+"</tr>"
                   for row in rows)
    return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def render(data, proposal):
    target = escape(data["target"])
    state = "预检通过" if data["passed"] else "暂停改版"
    tone = "pass" if data["passed"] else "fail"
    native = "已执行原生格式检查" if data["native"] else "未执行原生格式检查"
    stats = data["baseline"]
    cards = "".join(f"<div><small>{label}</small><strong>{count}</strong></div>"
                    for label, count in (("原理图页数",stats["pages"]),("PCB 位号",stats["pcb_parts"]),
                                         ("匹配脚号",stats["matched_pins"]),("布线相关记录",data["routes"]["total"])))
    parts = []
    if data.get("pcb_review"):
        pcb = data["pcb_review"]
        parts.append("<h2>整板初筛 · 未签收</h2><p>换脚预检只判断本次改动能否在副本中执行。"
                     "逐页和逐层结果见 <a href='pcb-review.json'>PCB 检查明细</a>。</p>")
        parts.append(table(["类别", "检查结果"], [
            ("阻塞项", " · ".join(map(str, pcb["blockers"])) or "未发现硬阻塞"),
            ("未完成", " · ".join(map(str, pcb["incomplete"])) or "初筛已执行")]))
    if data["blockers"]:
        parts.append("<h2>阻塞原因</h2><ul>" + "".join(
            f"<li>{escape(reason)}</li>" for reason in data["blockers"]) + "</ul>")
    parts.append("<h2>引脚网络变化</h2>" + table(["物理脚号","原网络","拟改为","新网络的其他端点"],
        ((pin, a, b, " · ".join(proposal["peers"].get(b, [])) or "—")
         for pin,(a,b) in sorted(data["changes"].items()))))
    if data["planned_lines"]:
        parts.append("<h2>拟修改的记录</h2>" + table(["文件","行号"], (
            (path,", ".join(map(str,lines))) for path,lines in data["planned_lines"].items())))
    if data["routes"]["total"]:
        parts.append("<h2>布线影响</h2>" + table(["归类","图元","数量"], (
            (label,tag,n) for key,label in (("affected","涉及网络"),("other","其他网络"),("unassigned","无明确网名"))
            for tag,n in sorted(data["routes"]["counts"][key].items()))))
    if data["issues"]:
        parts.append("<h2>跨文档问题</h2>" + table(["位号","脚号","问题","原理图","PCB"],
            ([issue.get(k,"—") for k in ("ref","pin","issue","schematic","pcb")] for issue in data["issues"])))
    if data["native"]:
        parts.append("<h2>原生格式检查</h2>" + table(["文件","状态","错误","警告"],
            ((key,"通过" if v["passed"] else "未通过",v["summary"].get("error","—"),v["summary"].get("warning","—"))
             for key,v in data["native"].items())))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>EasyECO · {target} 改版预检</title>
<style>
*{{box-sizing:border-box}}body{{margin:auto;max-width:980px;padding:5vw 4vw;color:#162e3a;background:#f5f8f9;font:16px/1.65 system-ui,sans-serif}}
header{{border-top:4px solid #08766f;padding:18px 0;color:#526c76}}b{{color:#075e59;letter-spacing:1px}}
h1{{font-size:clamp(24px,4vw,38px);margin:24px 0 8px}}h2{{font-size:20px;margin:30px 0 10px}}
small,footer{{color:#506873}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}}
section div,.scroll,ul{{background:white;border:1px solid #d4e1e3;border-radius:10px;overflow:auto}}
section div{{padding:16px}}strong{{display:block;font-size:30px}}ul{{padding:18px 36px;color:#9e3419}}
span{{float:right;padding:2px 12px;border-radius:5px;font-weight:600}}.pass{{background:#d9f4eb;color:#046756}}.fail{{background:#ffe5da;color:#9e3419}}
table{{width:100%;text-align:left;border-collapse:collapse}}td,th{{padding:12px 16px;border-bottom:1px solid #e1eaec;overflow-wrap:anywhere}}
th{{color:#47616b;background:#edf3f4;white-space:nowrap}}footer{{font-size:14px;margin-top:32px}}
@media print{{body{{background:white;padding:0}}tr{{break-inside:avoid}}.scroll{{overflow:visible}}}}
</style><body><header><span class="{tone}">{state}</span><b>EasyECO</b> / 工程变更
<h1>{target} · 换脚预检</h1>{native} · 仅供变更评审</header>
<section>{cards}</section>{''.join(parts)}
<footer>预检不写入工程。单单元推断匹配 {stats['single_part_fallbacks']} 处。改版后仍需在 EDA 中重新打开、检查物理连接并执行 ERC 和 DRC。</footer></body></html>"""
