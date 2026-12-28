"""EasyEDA adapter for the installed PCB skill. Native units are mil."""
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import math, os, sys, json, re, uuid
from edit import Document,geometry
from native import read,decode
from local_design import replace
from pcb_visual import collect_visual

def skills():
    root=Path(__file__).resolve().parent.parent/"skills"
    placement=root/"pcb/scripts/placement"
    from layout_skill import SCRIPTS as audit
    for f in [placement/"geom2d.py",placement/"channels.py",audit/"route_audit.py"]:
        if not f.is_file():raise ValueError("缺少内置 PCB skill 文件 "+str(f))
    sys.path[:0]=[str(placement),str(audit)]
    import geom2d,channels,route_audit
    return geom2d,channels,route_audit

def plan(pcb,args):
    from study_feedback import run
    result=run(Path(pcb),args,_attempt)
    if args.geometry_preview and not getattr(args,"use_ai",False) and Path(__file__).with_name("study_private.py").is_file():
        from study_private import lookup
        result["local_maps"]=lookup(args.reference,args.study_nets,result["pin_pairs"])
    return result

def _attempt(pcb,args):
    g,ch,ra=skills()
    doc=Document(pcb,"PCB")
    parts=read(pcb)["parts"]
    visual,libs=collect_visual(pcb,parts)
    global_mode=args.skill_plan=="global"
    from schematic_plan import reference,dimensions,add_frame,compact
    ref=reference(args.index,parts)
    warnings=[]
    if not ref["passed"]:warnings.append("PCB 范围内原理图核对未通过")
    if ref["blocked"]:warnings.append("冲突网已排除 "+" ".join(ref["blocked"]))
    args.reference=ref
    if visual["device_fallback"]:warnings.append("器件库代查封装 "+"、".join(visual["device_fallback"]))
    if visual["missing_footprints"]:raise ValueError("无法解析封装 "+", ".join(visual["missing_footprints"]))
    # Unlinked POURED records are not active copper. Preserve them byte for byte.
    active_pours=any(t=="POUR" and o for _,t,i,o in doc.rows)
    if any(geometry(t,o) and (t!="POURED" or active_pours) for _,t,i,o in doc.rows):
        raise ValueError("板上存在走线、铺铜或其他保护图元。请使用未布线板，已有铜层不会被自动拆除。")
    pins=defaultdict(list)
    boxes={}
    pads=[]
    pad_refs=[]
    for r,p in parts.items():
        corners=[]
        for pad in libs[visual["footprint_bindings"][r]].values():
            dx,dy=g.rot(pad["centerX"],pad["centerY"]*(-1 if p["layerId"]==2 else 1),p["angle"])
            x,y=p["x"]+dx,p["y"]+dy
            d=pad["defaultPad"]
            if pad.get("specialPad") or d["padType"] not in ("RECT","ELLIPSE","OVAL"):
                raise ValueError("不支持的焊盘形状 "+r)
            angle=(p["angle"] or 0)+(pad.get("padAngle",0) or 0)*(1 if p["layerId"]==1 else -1)
            b=g.bbox_of(g.rect_poly(x,y,d["width"],d["height"],angle))
            extra=math.hypot(pad.get("padOffsetX") or 0,pad.get("padOffsetY") or 0)
            b=(b[0]-extra,b[1]-extra,b[2]+extra,b[3]+extra)
            corners.extend([b[:2],b[2:]])
            n=p["pins"].get(str(pad.get("num")),"")
            accessible=(p["layerId"]==1 and pad.get("layerId")==1 or pad.get("layerId")==12 and pad.get("plated"))
            pads.append((n,b))
            layers=("TopLayer","BottomLayer") if pad.get("layerId")==12 else (("TopLayer",) if p["layerId"]==1 else ("BottomLayer",))
            pad_refs.append((r,n,b,str(pad.get("num")),layers))
            if n and n not in ref["blocked"] and n.upper() not in ("NC","N/C") and not n.startswith("NoNet"):
                pins[n].append((r,x,y,accessible))
        if not corners:raise ValueError("缺少物理焊盘 "+r)
        if args.mode in ("place","route"):
            from pcb_visual_graphics import geometry_path,instance_transform
            tr=instance_transform(p)
            for v in visual["footprints"][visual["footprint_bindings"][r]]:
                if v.get("category") not in ("body","silk","hole"):continue
                rect=tr.map(geometry_path(v)).boundingRect()
                w=v.get("width",0)/2
                corners.extend([(rect.left()-w,-rect.bottom()-w),(rect.right()+w,-rect.top()+w)])
        boxes[r]=g.bbox_of(corners)
    from study_rules import weights
    import functional
    args.links=functional.links(ref,parts,pad_refs)
    args.study_nets=list(pins)
    args.study_weights=weights(pins)
    outlines=[o for _,t,i,o in doc.rows if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
    packed=None
    frame=None
    w,h,edge=dimensions(args)
    if outlines:
        path=outlines[0]["path"]
        if len(outlines)!=1 or outlines[0].get("layerId")!=11 or path[:1]!=["R"] or len(path)<5 or (path[5:] and abs(path[5]) not in (0,180)):
            raise ValueError("已存在复杂板框，保留原板框。当前算法无法安全使用这个轮廓。")
        _,x,y,bw,bh,*_=path
        if len(path)>5 and abs(path[5])==180:x-=bw;y+=bh
        radius=path[6] if len(path)>6 else 0
        bounds=x+radius,y-bh+radius,x+bw-radius,y-radius
        size=(bw,bh)
        if w and (abs(bw-w)>.01 or abs(bh-h)>.01):raise ValueError("已有板框，不能用新尺寸覆盖。请清空宽高。")
    ai=getattr(args,"use_ai",False)
    if ai:
        from ai_planner import choose
        bounds,packed=choose(doc,args,parts,boxes,pad_refs,pins,ref,bounds if outlines else None,(w,h,edge),g,ch)
        doc=Document(pcb,"PCB")
        if global_mode and packed and args.mode=="place":
            from study_feedback import _picked
            trials=_picked(dict(packed,ai_policy=args.ai_policy)).get("branch_trials",[])
            if not trials:warnings.append("缺少可试走的关键焊盘对")
            elif any(t["status"]!="geometry_trial" for t in trials):warnings.append("布局关键支路试走未完成，需复核通道")
    if not outlines:
        proposal=(bounds,packed) if ai else compact(doc,args,parts,boxes,pins,ref,g,pad_refs) if global_mode else None
        if proposal:
            bounds,packed=proposal
            if not ai and args.mode=="place":args.targets=sorted(parts)
            doc=Document(pcb,"PCB")
            if args.mode=="route" and packed:
                warnings.append("含自动布局，请先验证布局")
                moves=packed["moves"]
                pins={n:[(r,x+moves[r][0],y+moves[r][1],ok) for r,x,y,ok in pp] for n,pp in pins.items()}
                pad_refs=[(r,n,(a+moves[r][0],b+moves[r][1],c+moves[r][0],d+moves[r][1]),num,layers) for r,n,(a,b,c,d),num,layers in pad_refs]
        else:
            x,y,u,v=g.bbox_of([pt for b in boxes.values() for pt in (b[:2],b[2:])])
            if not w:w,h=math.ceil((u-x+edge*2)*.0254)/.0254,math.ceil((v-y+edge*2)*.0254)/.0254
            if w<u-x+edge*2 or h<v-y+edge*2:raise ValueError("设置的板框无法容纳原有固定器件和边距。")
            bounds=(x-edge,v+edge-h,x-edge+w,v+edge)
        size=bounds[2]-bounds[0],bounds[3]-bounds[1]
        frame=add_frame(doc,bounds)
        doc=Document(pcb,"PCB")
    if not packed and any(b[0]<bounds[0] or b[1]<bounds[1] or b[2]>bounds[2] or b[3]>bounds[3] for b in boxes.values()):
        warnings.append("有器件超出可用板框")
    if args.mode=="place":
        result=packed or layout(doc,parts,pins,boxes,bounds,args,g,ch,global_mode)
    else:
        from skill_router import solve
        result=solve(doc,args,bounds,pad_refs,global_mode,warnings)
        if packed:result.update(compact=True,moves=packed["moves"],metrics=packed.get("metrics",[]))
        if result["segments"]:
            report=ra.audit(SimpleNamespace(board=pcb,before=None,protect=[],ground=getattr(args,"ai_policy",{}).get("plan",{}).get("ground",["GND"]),layers=[1,2],long_mm=10))
            result["audit_failures"]=report["failures"]
            if report["failures"]:warnings.append("route_audit 存在 "+str(len(report["failures"]))+" 项问题")
    result["pin_pairs"]=functional.report(args.links,result.get("moves",{}))
    result["study_matches"]=sorted(args.study_weights)
    result.update(frame=frame,board_mm=[round(v*.0254,3) for v in size],edge_mm=round(edge*.0254,3),reference=ref)
    if ai:
        result["ai_policy"]=args.ai_policy
    import composition
    ground=getattr(args,"ai_policy",{}).get("plan",{}).get("ground",["GND"])
    try:
        review=composition.audit(pcb,ref=ground[0] if ground else None)
        result["composition"]={"skipped":len(review.get("skipped",[])),"pairs":len(review.get("pairs",[])),"planes":review.get("active")}
    except (KeyError,TypeError,ValueError,IndexError) as exc:
        warnings.append("构图复核未完成 "+str(exc)[:80])
    if ai:
        import hashlib
        evidence=[(t,o) for _,t,i,o in Document(pcb,"PCB").rows if t in ("COMPONENT","LINE","VIA","POLY")]
        fingerprint=hashlib.sha256(json.dumps(evidence,sort_keys=True).encode()).hexdigest()
        if getattr(args,"approved_ai",None) and args.approved_ai["geometry"]!=fingerprint:
            raise ValueError("重算几何与预览不一致，请重新预览")
        args.ai_policy["geometry"]=fingerprint
        if args.mode=="route":
            from ai_planner import instructions,progress,label,api
            progress("AI · 复核实际布线与检查结果")
            summary={k:result.get(k) for k in ("segments","via_count","failed","completed","right_angles","clearance_hits","audit_failures","composition","board_mm","corner_points","conflicts_mm","paths_mm","pin_pairs","study_review")}
            summary.update(warnings=warnings,decision=args.ai_policy["plan"],selected=args.ai_policy["review"]["index"],geometry_sha256=fingerprint)
            if getattr(args,"visual_rework",False):
                summary["view"]="Top then bottom in same native XY, y up. Gold pad bounds, white vias, magenta markers. No planes, mask or silk. Give specific reference, pin, net and relocation/priority suggestions in note."
            audit=args.approved_ai["audit"] if getattr(args,"approved_ai",None) else api.structured(args.ai_connection,instructions()+'\nReview actual routing results against the skill and plan. Return {"note":"Chinese issues and fixes","accept":false}. Reject incomplete or unsafe routing. Never claim native DRC.',summary,stage="audit",project=args.index,images=getattr(args,"layer_png",None))
            if type(audit.get("accept")) is not bool:raise ValueError("布线复核缺少明确结论")
            label(audit["note"])
            args.ai_policy["audit"]=audit
            if audit.get("accept") is not True:warnings.append("AI 布线复核未通过")
    result["limitations"]="，".join(warnings)
    if warnings and not args.geometry_preview:raise ValueError(result["limitations"])
    return result

def layout(doc,parts,pins,boxes,bounds,args,g,ch,whole):
    ids={}
    fixed=[]
    owner={r:k for k,rs in args.reference["groups"].items() for r in rs}
    for r in (sorted(parts) if whole else args.targets):
        if r not in parts:raise ValueError("找不到位号 "+r)
        if whole and re.match(r"^(CN|MH|USB|CON|SW|KEY|J)\d",r,re.I):
            fixed.append(r);continue
        try:cid,component=doc.target(r)
        except ValueError:
            fixed.append(r);continue
        if component.get("groupId") or any(o and o.get("parentId")==cid and o.get("locked") for _,t,i,o in doc.rows if t=="ATTR"):
            fixed.append(r);continue
        ids[r]=cid
    nets={n:v for n,v in pins.items() if len(v)>1}
    related={r:[n for n,v in nets.items() if any(q==r for q,*_ in v)] for r in ids}
    def length(n,m):
        points=[(x+m.get(q,(0,0))[0],y+m.get(q,(0,0))[1]) for q,x,y,_ in nets[n]]
        a,b,c,d=g.bbox_of(points)
        return c-a+d-b
    import functional
    def penalty(m,r=None):
        return sum(functional.cost(p,m) for p in args.links if r is None or r in (p["ref"],p["anchor"]))
    def score(m,weighted=False):
        return (penalty(m) if weighted else 0)+sum(length(n,m)*(args.study_weights.get(n,1) if weighted else 1) for n in nets)
    initial=score({})
    best=score({},True)
    chosen={}
    trials=[]
    for style in range(3):
        moves={}
        current=boxes.copy()
        order=sorted(ids,key=lambda r:(-len(related[r]),r),reverse=style==1)
        if style==2:order.sort(key=lambda r:boxes[r][0])
        for r in order:
            x,y=parts[r]["x"],parts[r]["y"]
            others=[(u+moves.get(q,(0,0))[0],v+moves.get(q,(0,0))[1]) for n in related[r] for q,u,v,_ in nets[n] if q!=r and len(nets[n])<=24]
            anchor=owner.get(r)
            if anchor in parts and anchor!=r:
                dx,dy=moves.get(anchor,(0,0))
                others.extend([(parts[anchor]["x"]+dx,parts[anchor]["y"]+dy)]*2)
            if not others:continue
            cx,cy=[sum(a)/len(a) for a in zip(*others)]
            candidates=[(0,0)]
            for u,v in [(cx,cy),*sorted(others,key=lambda p:math.dist(p,(x,y)))[:3]]:
                for f in ([1,.65] if style==0 else [.8,.45] if style==1 else [1,.3]):
                    for dx,dy in [(0,0),(150,0),(-150,0),(0,150),(0,-150)]:
                        candidates.append((round((u-x)*f+dx,4),round((v-y)*f+dy,4)))
            def cost():
                return penalty(moves,r)+sum(args.study_weights.get(n,1)*length(n,moves)/math.sqrt(len(nets[n])) for n in related[r])
            lowest=cost()
            delta=(0,0)
            a,b,c,d=boxes[r]
            for dx,dy in candidates[1:]:
                box=(a+dx,b+dy,c+dx,d+dy)
                if any(v<40 for v in (box[0]-bounds[0],box[1]-bounds[1],bounds[2]-box[2],bounds[3]-box[3])):continue
                gap=min((g.rect_gap(box,z) for q,z in current.items() if q!=r),default=999)
                if gap<40 or ch.lanes_in(gap*.0254,.1524,.1524)<2:continue
                moves[r]=dx,dy
                value=cost()+math.hypot(dx,dy)*(.06,.14,.02)[style]
                if value<lowest:lowest,delta=value,(dx,dy)
            moves[r]=delta
            dx,dy=delta
            current[r]=(a+dx,b+dy,c+dx,d+dy)
        value=score(moves)
        trials.append(round(value,2))
        if score(moves,True)<best:best,chosen=score(moves,True),moves
    shifts={ids[r]:d for r,d in chosen.items() if any(d)}
    for n,t,i,o in doc.rows:
        if not o or t not in ("COMPONENT","ATTR"):continue
        key=i if t=="COMPONENT" else o.get("parentId")
        if key in shifts and o.get("x") is not None and o.get("y") is not None:
            dx,dy=shifts[key]
            replace(doc,n,dict(o,x=o["x"]+dx,y=o["y"]+dy))
    if doc.changes:doc.save()
    if whole:args.targets=list(ids)
    return dict(before_mil=initial,after_mil=score(chosen),moves=chosen,plans=trials,fixed=fixed,eligible=len(ids))
