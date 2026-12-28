"""Read-only comparison for saved designs. Geometry is distinct from manufacturing evidence."""
import hashlib,math,json,zipfile
from collections import defaultdict
from pathlib import Path
from pcb_review import inspect_project
from desktop_tasks import snapshot
from transaction import binding

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,"sha256").hexdigest()

def cam_files(pcb,cam,manifest):
    if not cam and not manifest:return None
    if not cam or not manifest:raise ValueError("需要成对提供 Gerber ZIP 与导出清单")
    data=json.loads(Path(manifest).read_text("utf-8-sig"))
    if data.get("sourcePCB_SHA256")!=digest(pcb) or data.get("GerberSHA256")!=digest(Path(cam)):
        raise ValueError("Gerber 与 PCB 版本不符")
    with zipfile.ZipFile(cam) as z:
        items=[i for i in z.infolist() if not i.is_dir()]
        if not items or len(items)>500 or sum(i.file_size for i in items)>268435456 or len({i.filename for i in items})!=len(items):
            raise ValueError("无效或超限的制造包")
        return {i.filename:hashlib.sha256(z.read(i)).hexdigest() for i in items}

def measure(index,cam,manifest):
    idx,files,pcb,_=inspect_project(index)
    data=snapshot(idx)
    parts=data["parts"]
    spans=defaultdict(float)
    short=0
    for x,y,u,v,w,l,n,i in data["paths"]:
        mm=math.hypot(x-u,y-v)*.0254
        spans[n]+=mm
        short+=mm<.127
    identities={r:(p["pins"],p["footprint"]) for r,p in parts.items()}
    coords={r:(p["x"],p["y"],p["angle"],p["layerId"]) for r,p in parts.items()}
    aligned=sum(any(r!=s and p[3]==q[3] and min(abs(p[i]-q[i]) for i in (0,1))*.0254<=.1 for s,q in coords.items()) for r,p in coords.items())
    report=dict(pcb_sha256=digest(pcb),aligned_origins=aligned,components=len(parts),vias=len(data["vias"]),
        trace_mm={n:round(v,4) for n,v in spans.items()},short_segments=short,
        cam=cam_files(pcb,cam,manifest))
    if binding(idx)!=files:raise ValueError("工程在对比期间发生变化")
    return identities,coords,report

def compare(args):
    a,x,left=measure(args.before,args.before_cam,args.before_manifest)
    b,y,right=measure(args.after,args.after_cam,args.after_manifest)
    if a!=b:raise ValueError("两版位号、逐脚网络或封装不同，不作同板排名")
    la,lb=left['trace_mm'],right['trace_mm']
    ca,cb=left["cam"],right["cam"]
    return dict(before=left,after=right,moved=sorted(r for r in x if x[r]!=y[r]),
        delta_line_mm={n:round(lb.get(n,0)-la.get(n,0),4) for n in sorted(la.keys()|lb.keys())},
        changed_cam_members=sorted(k for k in ca.keys()|cb.keys() if ca.get(k)!=cb.get(k)) if ca and cb else None,
        scope="直线段长度，不含圆弧、孔深或实际电流路径。CAM 仅核对绑定及文件变化。",
        unverified=["机械装配净距","真实回流","制造铜几何","原生 ERC/DRC"],release_ready=False)
