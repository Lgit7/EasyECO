"""Shared preflight and desktop messages. No Qt dependency in workers."""
from datetime import datetime
from pathlib import Path
import json
import os
import sys


def progress(message):
    if os.environ.get("EASYECO_DESKTOP_PROGRESS"):
        print("EASYECO_PROGRESS "+message, file=sys.stderr, flush=True)


def recent(path,revision=""):
    p=Path(path)
    try:
        st=p.stat()
        stamp=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        version=f"文件版本（修改时间）{stamp} · {st.st_size} B"
    except OSError:
        version="文件版本未知"
    tag=f"设计版本 {revision} · " if revision else ""
    return f"{p.name} · {tag}{p.parent.name} · {version} · {p}"


def restrictions(parts, geometry=()):
    issues=[]
    for ref,p in sorted(parts.items()):
        if p["layerId"]!=1 or p["angle"]!=0:
            layer={1:"顶层",2:"底层"}.get(p["layerId"],"层 "+str(p["layerId"]))
            issues.append(f"{ref}（{layer}，{p['angle']}°）")
    if issues:
        issues.insert(0,"仅支持未旋转顶层器件。请核对以下对象的层与方向，勿为筛查直接旋转原板。")
    if geometry:
        issues.append("已有线路或铜层几何，请使用局部重布线或另选未布线副本。涉及 "+ "、".join(geometry))
    return issues


def baseline(stages):
    for s in stages:
        if s.get("stage")!="preflight" or s.get("status")!="passed":
            continue
        b=s.get("evidence",{}).get("baseline_errors") or {}
        findings=[f"{label} {k} × {v}" for field,label in (("schematic","原理图"),("pcb","PCB"))
                  for k,v in (b.get(field) or {}).items() if v]
        if findings or b.get("clean") is False or b.get("unchanged_readback") is False:
            if b.get("unchanged_readback") is False:
                findings.append("回读不一致")
            return "基线不干净，预检通过不代表 DRC 通过。请复核原生报告。"+"、".join(findings)
        if b.get("clean") is True:
            return "基线无报项，仍需单独验收最终候选。"
        return "基线未确认，预检通过不代表 DRC 通过。"
    return ""


def explain(error):
    msg=str(error).strip()
    if "ambiguous binding:" in msg:
        obj=msg.rsplit("ambiguous binding:",1)[1].strip()
        return ("网表绑定冲突 · "+obj,
                "对照原理图与 PCB，确认位号唯一、Channel ID 非空且唯一，并核对封装标识。在副本中消歧后重新导出网表，先做一致性检查。")
    if "duplicate channel ID" in msg:
        return msg,"核对所列器件，修正重复的 Channel ID 后重新导出网表。"
    return (msg.splitlines()[-1] if msg else "未收到有效结果","核对输入和工具适用条件，查看详情中的完整诊断及运行日志。")


def decode_result(code,out,err,fallback):
    text=out or err or fallback
    try:
        data=json.loads(text)
        if isinstance(data,dict) and (not code or data):
            return data,json.dumps(data,indent=2,ensure_ascii=False)
    except ValueError:
        pass
    if code:
        for line in reversed(err.splitlines()):
            try:
                item=json.loads(line)
            except ValueError:
                continue
            if isinstance(item,dict) and item.get("error"):
                return item,json.dumps(item,indent=2,ensure_ascii=False)
        diagnostic=[s for s in (err or out).splitlines() if s.strip() and not s.startswith("EASYECO_")]
        return {"error":diagnostic[-1] if diagnostic else fallback},out+("\n" if out else "")+err or fallback
    return {},text


def readable(v):
    if isinstance(v,dict):
        return "\n".join(f"{k}  {readable(x)}" for k,x in v.items()) or "无"
    if isinstance(v,list):
        return "\n".join("• "+readable(x) for x in v) or "无"
    return str(v) if v is not None else "未提供"


def empty_reason(key,data,snapshot):
    if key=="routes":
        blocked=data.get("blocked",[])
        if blocked:
            return "指定线宽和间距下未找到可用路径。请核对障碍与约束。受阻网络 "+"、".join(blocked)
        return "没有符合条件的双焊盘网络。请核对网络连接和焊盘数量。"
    if "paths" in snapshot and not snapshot["paths"]:
        return "当前没有可分析的直线段，请加载有走线的工程。"
    return "现有线段没有满足筛选条件的候选。请检查目标网络、空间及间距限制。"

class TaskJob:
    """Track only the worker's descendants. Normal exit never kills a process."""
    def __init__(self):
        self.handle=None

    def attach(self,pid):
        if sys.platform!="win32" or not pid:
            return
        import ctypes as c
        k=self.api=c.WinDLL("kernel32",use_last_error=True)
        handle=c.c_void_p
        k.CreateJobObjectW.restype=handle
        k.OpenProcess.restype=handle
        k.CloseHandle.argtypes=[handle]
        k.AssignProcessToJobObject.argtypes=[handle,handle]
        k.TerminateJobObject.argtypes=[handle,c.c_uint]
        worker=k.OpenProcess(0x0101,False,pid)  # SET_QUOTA | TERMINATE
        if not worker:
            return
        try:
            self.handle=k.CreateJobObjectW(None,None)
            if self.handle and not k.AssignProcessToJobObject(self.handle,worker):
                self.close()
        finally:
            k.CloseHandle(worker)

    def stop(self):
        return bool(self.handle and self.api.TerminateJobObject(self.handle,1))

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle=None


def diagnostic(error,text):
    reason,action=explain(error)
    return f"{reason}\n{action}\n\n完整诊断\n{text or error}"


def audit_details(data):
    raw=json.dumps(data,ensure_ascii=False,indent=2)
    if data.get("error"):
        return diagnostic(data["error"],raw)
    heading="一致性核对通过" if data.get("passed") is True else "一致性尚未确认，请核对位号、脚号和网络。"
    return heading+"\n"+readable(data.get("summary",{}))+"\n检查报项\n"+readable(data.get("issues",[]))+"\n\n完整输出\n"+raw
