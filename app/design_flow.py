"""Staged PCB edits. Never publish a candidate on a missing or regressed check."""
from pathlib import Path
from output_paths import copy_project,allowed_destination
import json
import shutil
import tempfile
from bom import inventory
from crosscheck import audit
from design_job import job
from identity import align, isolate, embed_devices
from local_design import edit_board
from native import decode, read, records
from native_drc import compare, run, summarize
from pcb_review import inspect_project, review
from transaction import binding, publish, validate


def check_scope(base, candidate, mode, targets, replacement=None, *, frame=None,pcb_scope=False):
    a, b = read(base), read(candidate)
    approved=inventory(base)
    if mode=="substitute":
        approved[targets[0]]=replacement
    if approved!=inventory(candidate) or not audit(candidate,pcb_scope=pcb_scope)["passed"]:
        raise ValueError("material or connectivity regression")
    if a["parts"].keys()!=b["parts"].keys():
        raise ValueError("part set changed")
    moved=[]
    for ref,old in a["parts"].items():
        new=b["parts"][ref]
        if old==new:
            continue
        if mode!="place" or ref not in targets or dict(old,x=new["x"],y=new["y"])!=new:
            raise ValueError("protected component changed: "+ref)
        moved.append(ref)
    if frame:
        from native import digest
        if mode not in ("route","place") or frame.get("polyType")!="BOARD_OUTLINE" or frame.get("layerId")!=11:
            raise ValueError("unexpected frame")
        before_frames=[o for t,i,o in records(inspect_project(base)[2],"PCB") if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
        after_frames=[o for t,i,o in records(inspect_project(candidate)[2],"PCB") if t=="POLY" and o and o.get("polyType")=="BOARD_OUTLINE"]
        if before_frames or after_frames!=[frame]:raise ValueError("unexpected outline change")
        if mode=="place":
            geom=[json.dumps([t,o],sort_keys=True) for t,i,o in records(inspect_project(candidate)[2],"PCB") if o and t in {"LINE","VIA","ARC","POLY","POUR","TEARDROP","REGION"} and o!=frame]
            if digest(geom)!=a["geometry"]:raise ValueError("unexpected geometry beyond frame")
    if not frame and mode in ("place","repair","substitute") and a["geometry"]!=b["geometry"]:
        raise ValueError("protected geometry changed")
    if mode=="repair" and a["parts"]!=b["parts"]:
        raise ValueError("repair changed pad map")
    if mode=="place" and not moved:
        raise ValueError("no move")
    return moved


def pad_translations(base, candidate, moved):
    old, new = read(base)["parts"], read(candidate)["parts"]
    def pads(index):
        rows=list(records(inspect_project(index)[2],"PCB"))
        names={o["parentId"]:o["value"] for t,i,o in rows
               if t=="ATTR" and o.get("key")=="Designator"}
        result={}
        for t,i,o in rows:
            if t!="PAD_NET" or not o:
                continue
            _,cid,num,suffix=decode(i)
            ref=names[cid]
            if ref in moved:
                result[cid+suffix]=(ref,num,o["padNet"])
        return result
    selected=pads(base)
    if selected!=pads(candidate):
        raise ValueError("pad identity changed during placement")
    return {key:tuple(new[ref][axis]-old[ref][axis] for axis in ("x","y"))
            for key,(ref,_,_) in selected.items()}


def reconcile_moves(delta, translations):
    # Preserve the raw native report. Only match the same previously open pad.
    matched=[]
    for row in list(delta["added"]):
        kind, item = row
        pad=item.get("obj1")
        if kind!="pcb" or item.get("errorType")!="No Connection" or pad not in translations:
            continue
        for prev in delta["removed"]:
            src=prev[1]
            if prev[0]!=kind or dict(src,position=item.get("position"))!=item:
                continue
            if all(abs(item["position"][axis]-src["position"][axis]-shift)<1e-5
                   for axis,shift in zip(("x","y"),translations[pad])):
                delta["added"].remove(row)
                delta["removed"].remove(prev)
                matched.append(pad)
                break
    return matched


def gate(before, after, mode, translations=None):
    previous, current = summarize(before), summarize(after)
    delta=compare(before,after)
    matched=reconcile_moves(delta,translations or {}) if mode=="place" else []
    if not previous["unchanged_readback"] or not current["unchanged_readback"]:
        raise ValueError("native readback changed")
    if "error" in before["netlists"] or after["netlists"].get("differences")!=[]:
        raise ValueError("incomplete or unequal exported netlists")
    if current["pcb"].get("Netlist Error") or delta["added"]:
        raise ValueError("unresolved netlist or new native violations" + str(delta["added"][:3]))
    if mode=="route" and current["pcb"].get("No Connection",0)>=previous["pcb"].get("No Connection",0):
        raise ValueError("no verified connection improvement")
    if mode in ("width","reroute") and current["pcb"]:
        raise ValueError("trace change requires clean PCB DRC")
    return dict(before=previous,after=current,retained=delta["retained"],translated_open_pads=matched,removed=len(delta["removed"]))


def verify_routed_pads(board, targets, before, after):
    """Every selected pin must lose its original open-pad finding, and only those pins."""
    expected = {net: [] for net in targets}
    for tag, key, obj in records(board, "PCB"):
        if tag == "PAD_NET" and obj.get("padNet") in expected:
            _, component, _, pad = decode(key)
            expected[obj["padNet"]].append(component + pad)
    selected = {pad for pads in expected.values() for pad in pads}
    if not selected or len(selected) != sum(map(len,expected.values())) or any(len(v)<2 for v in expected.values()):
        raise ValueError("expected distinct native pads per net")

    def opens(report):
        return {v["obj1"] for v in report["results"]["pcb"]["violations"]
                if v["errorType"]=="No Connection"}

    if opens(before) - opens(after) != selected:
        raise ValueError("resolved pad findings differ from selected endpoints")
    return expected


def geometry_edit(pcb,args,preview_bindings=None):
    mode=args.mode
    if getattr(args,"skill_plan",None):
        from skill_plan import plan
        return plan(pcb,args)
    if mode=="reroute":
        from local_design import reroute,joint_reroute
        if args.bridge:
            import layer_bridge
            edits=layer_bridge.bridge(pcb,args.targets[0],args.segment[0],args.clearance)
            edits["electrical"]=layer_bridge.electrical(pcb,edits,args.plating_um)
            layer_bridge.budgets(edits["electrical"],args.max_added_mm,args.max_delta_mohm)
        elif args.slide:
            from local_design import slide_chain
            edits=slide_chain(pcb,args.targets[0],args.segment,args.offset,args.clearance)
        elif len(args.segment)==1 and len(args.targets)==1:
            edits=reroute(pcb,args.targets[0],args.segment[0],args.offset,args.clearance,args.auto_side)
        else:
            edits=joint_reroute(pcb,args.targets,args.segment,args.offset,args.clearance,args.auto_side)
    else:
        edits=edit_board(pcb,mode,args.targets,args.width,args.clearance,preview_bindings=preview_bindings)
    return edits


def preview(idx,files,board,args):
    from desktop_tasks import snapshot
    if args.mode not in ("place","route","width","reroute"):
        raise ValueError("不支持几何预览")
    if args.mode=="place" and not getattr(args,"skill_plan",None):
        refs=args.targets
        parts=read(board)["parts"]
        bad=[r for r in refs if r not in parts or not r.startswith(("R","C"))]
        if bad or not 3<=len(refs)<=6 or len({parts[r]["footprint"] for r in refs})!=1:
            raise ValueError(f"已选 {len(refs)} 个。请选择 3～6 个同封装电阻或电容。"+
                             ("不适用或不存在的位号 "+", ".join(bad) if bad else ""))
    with tempfile.TemporaryDirectory() as tmp:
        pcb=Path(tmp)/board.name
        shutil.copyfile(board,pcb)
        from task_feedback import progress
        progress("几何预览 1/3 · 读取原始板况")
        before=snapshot(idx,preview_board=pcb)
        warning=""
        readiness=before["routing_readiness"]
        if args.mode in ("place","route") and not getattr(args,"skill_plan",None) and readiness["orphan_poured"]:
            raise ValueError("旧版计算不支持孤立缓存，请使用 PCB skill 预览。")
        bindings=None
        if args.mode in ("place","route"):
            visual=before.get("visual") or {}
            if visual.get("missing_footprints"):
                raise ValueError("封装缺失 "+", ".join(visual["missing_footprints"]))
            if visual.get("device_fallback") and not getattr(args,"skill_plan",None):
                bindings=visual["footprint_bindings"]
                warning+="  仅模拟 · 通过器件库解析封装 "+", ".join(visual["device_fallback"])+"，请先核实封装绑定。"
        progress("几何预览 2/3 · 在临时副本计算变更")
        edits=geometry_edit(pcb,args,bindings)
        if edits.get("limitations"):
            warning+=("  " if warning else "仅模拟 · ")+edits["limitations"]
        progress("几何预览 3/3 · 对比图元与源工程版本")
        after=snapshot(idx,preview_board=pcb)
    if binding(idx)!=files:
        raise ValueError("工程已变化，请重新预览")
    return dict(before=before,after=after,edits=edits,targets=args.targets,files=files,warning=warning)


def execute(args):
    idx,files,board,pages=inspect_project(args.index)
    dest=Path(args.destination).absolute()
    if not getattr(args,"geometry_preview",False) and (dest.exists() or dest.is_symlink() or not dest.parent.is_dir() or not allowed_destination(idx.parent,dest)):
        raise ValueError("new external destination required")
    mode=args.mode
    if getattr(args,"bridge",False):
        if (mode!="reroute" or len(args.targets)!=1 or len(args.segment or [])!=1 or args.slide
                or args.auto_side or args.width is not None or args.offset is not None):
            raise ValueError("bridge needs one net and one segment, without slide/offset/width")
    elif any(getattr(args,k,None) is not None for k in ("plating_um","max_added_mm","max_delta_mohm")):
        raise ValueError("electrical options require bridge")
    elif mode=="reroute":
        if not args.targets or not args.segment or args.offset is None or args.width is not None:
            raise ValueError("reroute requires target nets, --segment and --offset, preserving width")
        if args.slide and (args.auto_side or len(args.targets)!=1 or len(args.segment)!=3):
            raise ValueError("slide needs one net and three ordered traces without auto-side")
    elif getattr(args,"slide",False) or getattr(args,"auto_side",False) or getattr(args,"segment",None) is not None or getattr(args,"offset",None) is not None:
        raise ValueError("segment and offset require reroute")
    if mode=="width" and args.width is None:
        raise ValueError("an explicit width in mil is required")
    if args.width is None:
        args.width=6
    skill=getattr(args,"skill_plan",None)
    if getattr(args,"use_ai",False):
        if not skill:raise ValueError("AI 仅支持布局和自动布线")
        if not args.geometry_preview:
            if not args.reviewed_plan:raise ValueError("请先生成并确认 AI 预览")
            args.approved_ai=json.loads(Path(args.reviewed_plan).read_text("utf8"))
    if skill and (mode not in ("place","route") or skill=="global" and args.targets):
        raise ValueError("invalid skill scope")
    if mode!="repair" and (args.isolate_nc or (not args.targets and skill!="global")):
        raise ValueError("supply targets; --isolate-nc is only for repair")
    if mode=="repair" and args.targets:
        raise ValueError("repair uses explicit --isolate-nc ref.pin entries only")
    if len(set(args.targets))!=len(args.targets):
        raise ValueError("duplicate targets")
    if mode=="substitute":
        if len(args.targets)!=2 or not args.from_part or not args.to_part:
            raise ValueError("substitute needs target, donor, --from-part and --to-part")
    elif args.from_part or args.to_part:
        raise ValueError("supplier part options require substitute")
    if getattr(args,"geometry_preview",False):
        return preview(idx,files,board,args)
    capture={}
    before=run(idx,export_capture=capture,pcb_scope=bool(skill))
    if before["design_files"]!=files:
        raise ValueError("baseline changed")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/"copy"
        copy_project(idx.parent,stage)
        candidate=stage/idx.name
        if binding(candidate)!=files:
            raise ValueError("copy mismatch")
        pcb=stage/board.relative_to(idx.parent)
        if mode=="substitute":
            from substitution import substitute, check_exports
            edits=substitute(candidate,pcb,args.targets,args.from_part,args.to_part)
            check_exports(capture,edits["target"],edits["before"])
            check_exports(capture,edits["donor"],edits["after"])
        elif mode=="repair":
            changes=align(pcb,capture)
            requested=set(args.isolate_nc)
            if requested:
                allowed={i["ref"]+"."+i["pin"] for i in before["netlists"]["differences"]
                         if i["field"]=="net" and i["schematic"]=="NC" and i["pcb"]==""}
                if not requested<=allowed:
                    raise ValueError("no matching native NC evidence")
                done=set().union(*(isolate(stage/p.relative_to(idx.parent),requested) for p in pages))
                if done!=requested:
                    raise ValueError("NC coverage mismatch")
            edits=dict(bindings=changes,isolated=sorted(requested),embedded=embed_devices(pcb))
        else:
            if not audit(idx,pcb_scope=bool(skill))["passed"]:
                raise ValueError("repair baseline first")
            edits=geometry_edit(pcb,args)
            if mode in ("width","reroute") and any(t=="POUR" and o for t,_,o in records(pcb,"PCB")):
                rebuilt=Path(tmp)/"rebuild"
                edits["repour"]=job(candidate,rebuilt,"repour",[])
                if edits["repour"].get("saved") is not True:
                    raise ValueError("repour not saved")
                # The Windows editor may keep the opened directory locked after close.
                stage=Path(tmp)/"verified-copy"
                copy_project(rebuilt,stage)
                if binding(stage/idx.name)!=binding(rebuilt/idx.name):
                    raise ValueError("repour copy mismatch")
                candidate=stage/idx.name
        if getattr(args,"bridge",False):
            layer_bridge.verify(board,stage/board.relative_to(idx.parent),edits)
        elif mode=="reroute":
            from local_design import verify_detour
            verify_detour(board,stage/board.relative_to(idx.parent),edits)
        moved=check_scope(idx,candidate,mode,args.targets,edits.get("after"),frame=edits.get("frame"),pcb_scope=bool(skill))
        report=review(candidate,idx,pcb_scope=bool(skill))
        changes=report["route_audit"].get("changes",{})
        if report["incomplete"] or (mode in ("route","width","reroute") and set(changes)!=set(args.targets)):
            raise ValueError("incomplete skill evidence or unexpected changed nets")
        if mode in ("width","reroute") and (report["route_audit"]["failures"] or report["teardrop_review"]["issues"]):
            raise ValueError("route or teardrop regression")
        checked={}
        for rel,h in binding(candidate).items():
            if files.get(rel)!=h and rel.endswith((".esch2",".epcb2")):
                checked[rel]=validate(stage/rel)
                if not checked[rel]["passed"] or checked[rel]["summary"].get("byCode",{}).get("REF_DANGLING"):
                    raise ValueError("native format error: "+rel)
        updated={}
        after=run(candidate,export_capture=updated,pcb_scope=bool(skill))
        if mode=="substitute":
            check_exports(updated,edits["target"],edits["after"])
            check_exports(updated,edits["donor"],edits["after"])
        if (files!=binding(idx) or binding(candidate)!=report["design_files"]
                or after["design_files"]!=report["design_files"]):
            raise ValueError("concurrent edit")
        shifts=pad_translations(idx,candidate,moved) if moved else {}
        summary=gate(before,after,mode,shifts)
        if mode=="route":
            summary["resolved_pads"]=verify_routed_pads(board,args.targets,before,after)
        data=dict(mode=mode,edits=edits,moved=moved,summary=summary,release_ready=False)
        evidence=stage/"design-review.json"
        version=1
        while evidence.exists():
            version+=1
            evidence=stage/f"design-review-{version}.json"
        with evidence.open("x",encoding="utf8") as stream:
            json.dump(dict(**data,skills=report,baseline=before,verification=after,formats=checked),stream,indent=2)
        publish(stage,dest)
        return dict(published=True,project=str(dest/idx.name),**data)
