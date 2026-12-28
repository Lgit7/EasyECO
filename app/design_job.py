from native_drc import cli, CODE, uuid
from pcb_review import inspect_project
from transaction import binding
from pathlib import Path
from output_paths import copy_project,allowed_destination
import json,shutil
JOB=CODE.split("for (const id of pages)")[0]+"""
await open(board);
const api=eda.pcb_Document;
const {mode,nets}=__CLI__.args;
if(mode==="repour"){
 const regions=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
 if(!regions.length) throw Error("no copper rebuilt");
 return {regions:regions.length,saved:await api.save()};
}
const job=mode==="layout"?await api.startAutoLayout():
 await api.startAutoRouting({existingPrimitiveMode:"keep",RoutingNets:nets,optimization:0});
let state;
for(let i=0;i<58;i++){
 state=await api.getAutoJobStatus(job.jobId);
 if(["completed","failed","cancelled","canceled"].includes(state.state))break;
 await new Promise(resolve=>setTimeout(resolve,1000));
}
if(state.state!=="completed"){
 await api.cancelAutoJob(job.jobId).catch(()=>false);
 return {state,saved:false};
}
const saved=await api.save();
return {state,saved};
"""

def job(index,dest,mode,nets):
 index,files,board,pages=inspect_project(index)
 dest=Path(dest).resolve()
 if not allowed_destination(index.parent,dest):raise ValueError("nested")
 copy_project(index.parent,dest,symlinks=False)
 target=dest/index.name
 session=cli("open","--path",str(target),"--mode","offline","--headless")
 sid=str(session['sessionId'])
 try:
  if Path(session["path"]).resolve()!=target or not session["headless"]:raise ValueError("unexpected session")
  args=dict(board=uuid(board,"PCB"),mode=mode,nets=nets)
  data=cli("invoke","--session",sid,"--timeout","120000","--args",json.dumps(args),"--code",JOB)
 finally:cli("session","close","--session",sid)
 if binding(index)!=files:raise ValueError("source changed")
 return data
