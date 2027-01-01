"""Adapter between saved EasyEDA Pro geometry, PCB skill and local Freerouting."""
import os, sys, math, json, uuid, tempfile, subprocess, hashlib
from pathlib import Path
from collections import defaultdict
from types import SimpleNamespace
from native import decode,records

MM=.0254
TOOLS=Path(__file__).resolve().parent.parent/"tools"
JAVA=TOOLS/"java/bin/java.exe"
JAR=TOOLS/"freerouting-2.5.0.jar"
LAYERS=("TopLayer","BottomLayer")

def engine(text):
    if not JAR.exists() or not JAVA.exists() or hashlib.sha256(JAR.read_bytes()).hexdigest()!="f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7":
        raise ValueError("未找到已核实的本机 Freerouting 2.5.0 和 Java，已停止。")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        (root/"in.dsn").write_text(text,"ascii")
        env=dict(os.environ,APPDATA=tmp,LOCALAPPDATA=tmp,USERPROFILE=tmp,HOME=tmp)
        cmd=[str(JAVA),"-Xmx1536m","-Djava.awt.headless=true","-Duser.home="+tmp,"-Djava.io.tmpdir="+tmp,
             "-Dhttps.proxyHost=127.0.0.1","-Dhttps.proxyPort=1","-Dhttp.proxyHost=127.0.0.1","-Dhttp.proxyPort=1",
             "-jar",str(JAR),"-de","in.dsn","-do","result.ses","-mp","8","-mt","1","-oit","1",
             "--gui.enabled=false","--api_server.enabled=false","--usage_and_diagnostic_data.disable_analytics=true"]
        try:
            r=subprocess.run(cmd,cwd=root,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=125,creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:raise ValueError("Freerouting 超时，未导入不完整布线。")
        if r.returncode or not (root/"result.ses").exists():
            logs=list(root.rglob("*.log"))
            log=(r.stderr+r.stdout+(logs[0].read_bytes() if logs else b'')).decode("utf8","replace")
            raise ValueError("Freerouting 未返回布线 "+str(r.returncode)+" "+log[-950:])
        return (root/"result.ses").read_text("utf8")

def solve(doc,args,bounds,refs,whole,warnings):
    # The legacy solver has no source-bound zero-pin NPTH obstacle model.
    # Do not route such projects through this bypass of the standard flow.
    from native import read
    if any(not p['pins'] for p in read(doc.path)['parts'].values()):
        raise ValueError('zero-pin components require verified standard Skill routing')
    root=Path(__file__).resolve().parent.parent/"skills"/"pcb/scripts/routing"
    sys.path.insert(0,str(root))
    import dsn_rewrite,ses_import,route_accept
    width,clear=args.width,args.clearance
    if not all(math.isfinite(x) and x>0 for x in (width,clear)):raise ValueError("请检查线宽和间距")
    x,y,u,v=bounds
    pins=[]; stacks=[]; nets=defaultdict(list); pads=[]
    for k,(r,n,b,num,layers) in enumerate(refs):
        a,c,d,e=b
        cx,cy=(a+d)/2,(c+e)/2
        dx,dy=(d-a)/2,(e-c)/2
        shapes=" ".join(f"(shape (rect {l} {-dx:.5f} {-dy:.5f} {dx:.5f} {dy:.5f}))" for l in layers)
        stacks.append(f"(padstack ps{k} {shapes} (attach off))")
        pins.append(f"(pin ps{k} p{k} {cx:.5f} {cy:.5f})")
        nets[n].append(f"board-p{k}")
        pads.append(dict(net=n,des=r,num=num,layers=layers,poly=[(a*MM,c*MM),(d*MM,c*MM),(d*MM,e*MM),(a*MM,e*MM)]))
    wanted=sorted(n for n,pp in nets.items() if n and n.upper() not in ("NC","N/C") and not n.startswith("NoNet") and len(pp)>1) if whole else args.targets
    selected=[n for n in wanted if n not in args.reference["blocked"] and len(nets[n])>1]
    if not selected:raise ValueError("没有可试走的网络。请核对原理图冲突和端点数量。")
    policy=getattr(args,"ai_policy",{}).get("plan",{})
    priority=policy.get("priority",[])
    if not getattr(args,"use_ai",False) and whole:
        focus=getattr(args,"focus",[])
        if getattr(args,"retry",0)==2:selected.reverse()
        selected.sort(key=lambda n:(n not in focus,-getattr(args,"study_weights",{}).get(n,1)))
    selected.sort(key=lambda n:priority.index(n) if n in priority else len(priority))
    alias={f"N{k}":n for k,n in enumerate(selected)}
    widths={k:policy.get("widths",{}).get(n,width)*MM for k,n in alias.items()}
    network=[]
    for key,n in alias.items():
        network.append(f"(net {key} (pins {' '.join(nets[n])}))")
    for key in alias:
        network.append(f"(class c{key} '{key}'\n(circuit\n(use_via via_main)\n)\n(rule\n(width {width})\n(clearance {clear})\n)\n)")
    edge=16
    x+=edge;y+=edge;u-=edge;v-=edge
    raw=f"""(pcb EasyECO (parser (host_cad EasyEDA) (host_version 3)) (resolution mil 1000)
(structure (layer TopLayer (type signal)) (layer BottomLayer (type signal))
(boundary (path signal 0 {x} {y} {u} {y} {u} {v} {x} {v} {x} {y})) (via via_main) (rule (width {width}) (clear {clear})))
(placement (component board (place board 0 0 front 0)))
(library (image board {' '.join(pins)}) {' '.join(stacks)}
(padstack via_main (shape (circle TopLayer 24)) (shape (circle BottomLayer 24)) (attach off)))
(network {' '.join(network)}) (wiring))"""
    try:
        text,report=dsn_rewrite.rewrite(raw,dict(dsn_rewrite.DEFAULT_CONFIG,widths=widths,default_width=width*MM,clearance=(clear+getattr(args,"router_margin",.1))*MM),len(alias),False)
        print("EASYECO_PROGRESS PCB skill · Freerouting 双层试走 "+str(len(alias))+" 网",file=sys.stderr,flush=True)
        session=engine(text)
        tracks,vias,meta=ses_import.parse_ses(session)
    except SystemExit as err:raise ValueError(str(err))
    if not tracks:raise ValueError("SES 中没有有效线段")
    for o in tracks+vias:o["net"]=alias[o["net"]]
    for o in vias:
        if o["padstack"].strip(chr(34))!="via_main":raise ValueError("未知过孔模板")
        o["pad"]=24*MM
    from trace_finish import chamfer,corners
    before_board=SimpleNamespace(tracks=tracks,vias=vias,all_pads=lambda:pads,layers={"copper":LAYERS},rules={"via_pad":24*MM,"clearance":clear*MM})
    # The router may neck down by 25% even with a per-net DSN width.
    # Restore the requested minimum and recheck the final copper, including bends.
    restored=0
    for track in tracks:
        desired=policy.get("widths",{}).get(track["net"],width)*MM
        if track["w"]<desired-1e-7:
            track["w"]=desired
            restored+=1
    original=route_accept.connectivity(before_board)
    trimmed=chamfer(tracks,vias,pads,clear*MM)
    ticket=max(decode(l.split(b"||",1)[0].decode("utf-8-sig")).get("ticket",0) for l in doc.lines if l.strip())
    doc.prepare_append()
    def add(kind,net,**kwargs):
        nonlocal ticket
        ticket+=1
        head=dict(type=kind,ticket=ticket,id=uuid.uuid4().hex[:16])
        o=dict(partitionId="",groupId=0,netName=net,locked=False,zIndex=-1,**kwargs)
        doc.lines.append((json.dumps(head)+"||"+json.dumps(o)+"|\n").encode())
    for t in tracks:
        add("LINE",t["net"],layerId=LAYERS.index(t["layer"])+1,width=t["w"]/MM,startX=t["x1"]/MM,startY=t["y1"]/MM,endX=t["x2"]/MM,endY=t["y2"]/MM)
    for o in vias:
        add("VIA",o["net"],centerX=o["x"]/MM,centerY=o["y"]/MM,viaDiameter=24,holeDiameter=12,viaType="NORMAL",ruleName="",unusedInnerLayers=[],topSolderExpansion=None,bottomSolderExpansion=None)
    doc.path.write_bytes(b"".join(doc.lines))
    # Validate the records actually saved by this adapter, not just the SES.
    lines=[];holes=[]
    for tag,i,o in records(doc.path,"PCB"):
        if not o:continue
        if tag=="LINE":
            lines.append(dict(net=o["netName"],layer=LAYERS[o["layerId"]-1],w=o["width"]*MM,
                              x1=o["startX"]*MM,y1=o["startY"]*MM,x2=o["endX"]*MM,y2=o["endY"]*MM))
        if tag=="VIA":
            holes.append(dict(net=o["netName"],x=o["centerX"]*MM,y=o["centerY"]*MM,pad=o["viaDiameter"]*MM))
    if any(t["w"]<width*MM-1e-7 for t in lines):raise ValueError("线宽重读不符")
    if len(lines)!=len(tracks) or len(holes)!=len(vias):raise ValueError("SES 与 PCB 重读数量不符")
    tracks,vias=lines,holes
    board=SimpleNamespace(tracks=tracks,vias=vias,all_pads=lambda:pads,layers={"copper":LAYERS},rules={"via_pad":24*MM,"clearance":clear*MM})
    con=route_accept.connectivity(board)
    if any(con[n][:2]!=original[n][:2] for n in original):raise ValueError("修角后连通性发生变化，已停止。")
    remaining=list(corners(tracks,vias))
    if remaining:
        detail="、".join(f"{n} {z} ({x:.3f},{y:.3f}) mm" for (n,z,x,y),a,b in remaining[:4])
        warnings.append(f"仍有 {len(remaining)} 处直角待检查 "+detail)
    viol,_,_=route_accept.clearance_violations(board)
    completed=[n for n in selected if con.get(n,(0,))[0]==1 and con[n][1]==len(nets[n]) and con[n][2]]
    failed=[n for n in wanted if n not in completed]
    if failed:warnings.append("未全部连通")
    if viol:warnings.append(f"跨网间距问题 {len(viol)} 处")
    if whole:args.targets=completed
    from study_rules import compare
    length=sum(math.hypot(t["x1"]-t["x2"],t["y1"]-t["y2"]) for t in lines)
    import route_review
    spots=route_review.conflicts(viol,lines,holes,pads)
    affected=[item[0][0] for item in remaining]+[obj[2:] for spot in spots for obj in spot["objects"] if obj.startswith(("T:","V:"))]
    priority_nets=list(dict.fromkeys(failed+affected+list(priority)+[p["net"] for p in getattr(args,"links",[]) if p["net"] in selected]))
    paths=route_review.signal_paths(lines,holes,pads,priority_nets)
    if getattr(args,"visual_rework",False):
        markers=[row["xy_mm"] for row in spots if row["xy_mm"]]+[item[0][2:] for item in remaining]
        args.layer_png=route_review.images(bounds,lines,holes,pads,markers)
    return dict(conflicts_mm=spots,affected=affected,paths_mm=paths,corner_points=[list(item[0]) for item in remaining],corner_nets=sorted({p[0][0] for p in remaining}),study_review=compare(lines,holes),length_mm=round(length,3),restored_widths=restored,trimmed=trimmed,right_angles=len(remaining),segments=len(tracks),completed=completed,failed=failed,total=len(wanted),engine="Freerouting 2.5.0",via_count=len(vias),clearance_hits=len(viol),classes=report["classes"],layers=sorted(set(t["layer"] for t in tracks)))
