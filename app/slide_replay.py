"""Replay every eligible three-trace slide on separate temporary PCB copies."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from local_design import screen_slides, slide_chain, verify_detour
from native import records
from pcb_review import inspect_project
from transaction import binding


def traces(path):
    return sorted((i,o) for t,i,o in records(path,"PCB") if t=="LINE" and o)


def replay(index,offset,clearance):
    idx,files,src,_=inspect_project(index)
    baseline=traces(src)
    cases=[]
    if offset<=0:
        raise ValueError("positive offset required")
    with TemporaryDirectory() as temp:
        for distance in (offset,-offset):
            for opt in screen_slides(src,distance,clearance)["options"]:
                path=Path(shutil.copy(src,temp))
                args=opt["net"],opt["segments"]
                case=dict(net=args[0],segments=args[1],offset=distance,restored=False)
                cases.append(case)
                try:
                    plan=slide_chain(path,*args,distance,clearance)
                    verify_detour(src,path,plan)
                    slide_chain(path,*args,-distance,clearance)
                    case["restored"]=traces(path)==baseline
                except ValueError as exc:
                    case["error"]=str(exc)
    if binding(idx)!=files:
        raise ValueError("concurrent edit")
    return dict(native_checked=False,total=len(cases),
                restored=sum(c["restored"] for c in cases),cases=cases)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index")
    parser.add_argument("--offset",type=float,required=True)
    parser.add_argument("--clearance",type=float,default=6)
    args=parser.parse_args()
    result=replay(args.index,args.offset,args.clearance)
    print(json.dumps(result,indent=2))
    raise SystemExit(int(not result["total"] or result["total"]!=result["restored"]))
