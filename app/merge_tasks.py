"""Registered, copy-only desktop actions shared with the CLI."""
from pathlib import Path
import argparse,json,sys
from native import decode
from transaction import binding
from output_paths import allowed_destination
from pcb_review import inspect_project

def execute(a):
    src,files,pcb,_=inspect_project(a.index)
    if a.action=="qualify":
        from swap_eligibility import check_files
        return check_files(src,decode(a.proposal.read_text("utf-8-sig")),vars(a))
    out=a.out.resolve()
    if out.exists() or not allowed_destination(src.parent,out):
        raise ValueError("需要未占用的独立结果目录")
    if a.action=="via_trial":
        if not set(a.nets)<={"+5V","VEE"}:raise ValueError("泪滴实证仅支持 +5V 和 VEE")
        from skill_teardrop_stage import run
        out.mkdir()
        result=run(src,dict(source_binding=files,stage_dir=out,
            authorization=dict(operate_copies=True,native_offline=True,publish=False,external_ai=False),
            policy=dict(teardrop_allowed_nets=a.nets)))
        result["candidate"]=result.get("candidate_index")
    else:
        from skill_route_stage import board_model,normalize_policy,route_candidate,sha
        from directed_paths import propose
        raw=a.rules.read_bytes()
        if len(raw)>2097152:raise ValueError("约束文件过大")
        policy=decode(raw.decode("utf-8-sig"))
        if not isinstance(policy,dict):raise ValueError("需要 JSON 对象")
        if policy.pop("source_pcb_sha256",None)!=sha(pcb):raise ValueError("缺少或不匹配的 source_pcb_sha256，请核对摆位版本")
        mode="hybrid" if a.hybrid else "specified"
        if policy.get("route_engine",mode)!=mode:raise ValueError("布线引擎选项冲突")
        policy["route_engine"]=mode
        if not all(k in policy for k in ("width_mil","clearance_mil","ground_nets","critical_nets")):
            raise ValueError("需要明确线宽、间距、地网和关键网络")
        if a.ask_ai:
            if "route_paths" in policy:raise ValueError("不能覆盖已指定的关键路径")
            model=board_model(src)
            if model["files"]!=files:raise ValueError("板图已变化")
            policy["route_paths"]=propose(model,normalize_policy(dict(policy,route_paths=[]),model))
        if binding(src)!=files:raise ValueError("规划期间源工程有变化")
        result=route_candidate(src,out,policy,critical_only=True)
        result["engine"]=mode
        result["ai_planned"]=a.ask_ai
        for trial in result.get("evidence",{}).get("attempts",[]):
            for err in trial.get("errors",[]):result["issues"].append(str(err))
    if binding(src)!=files:raise ValueError("源工程有变化，放弃本次结果")
    if result.get("candidate"):
        path=Path(result["candidate"]).resolve(strict=True)
        if not path.is_relative_to(out):raise ValueError("候选副本超出任务范围")
        result["candidate_binding"]=binding(path)
    result.update(release_ready=False,published=False)
    (out/"candidate-report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),"utf8")
    return result

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    for key in ("qualify","guided","via_trial"):
        q=sub.add_parser(key);q.add_argument("index",type=Path)
        if key=="qualify":
            q.add_argument("proposal",type=Path)
            for k in ("intent","proof","approval","document","digest"):q.add_argument("--"+k,required=True)
        else:q.add_argument("out",type=Path)
        if key=="guided":
            q.add_argument("rules",type=Path)
            q.add_argument("--ask-ai",action="store_true")
            q.add_argument("--hybrid",action="store_true")
        if key=="via_trial":q.add_argument("nets",nargs="+")
    try:
        result=execute(p.parse_args())
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
        return 0 if result["status"] in ("qualified_only","passed") else 1
    except (KeyError,ValueError,TypeError,OSError,RuntimeError,IndexError,AttributeError) as exc:
        print(json.dumps(dict(status="blocked",issues=[str(exc)],release_ready=False),ensure_ascii=False))
        return 2
if __name__=="__main__":sys.exit(main())
