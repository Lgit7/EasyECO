from pathlib import Path
import os,sys,json,hashlib,argparse,uuid
from unittest.mock import patch
repo=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument("--app",default=str(repo/"app" if (repo/"app").is_dir() else repo)); opts=parser.parse_args()
base=Path(__file__).resolve().parent/".artifacts"/("ui-"+uuid.uuid4().hex[:12]);base.mkdir(parents=True)
os.environ["QT_QPA_PLATFORM"]="offscreen"
os.environ["LOCALAPPDATA"]=str(base/"MockLocal")
os.environ["APPDATA"]=str(base/"MockLocal")
os.environ["PYTHONDONTWRITEBYTECODE"]="1"
sys.path[:0]=[str(Path(opts.app).resolve(strict=True))]
import desktop as d
import ai_service,dot_bridge
from PyQt6.QtWidgets import QApplication,QMessageBox,QPushButton,QDialog
from PyQt6.QtCore import QSettings
app=QApplication([])
cfg=dict(enabled=True,mode="dot",provider="fixture",model="",dot_dir=str(base/"Tasks"))
d.QSettings=lambda *a,**kw:QSettings(str(base/"settings.ini"),QSettings.Format.IniFormat)
ai_service.load=lambda:dict(cfg)
dot_bridge.project_binding=lambda *a,**kw:{"path":"fixture-only","source_sha256":"0"*64,"native_binding_sha256":"1"*64}
project=base/"fixture.eprj3"; project.write_bytes(b"isolated UI fixture - no real EDA")
before=project.read_bytes()
w=d.Window(base/"outputs")
w.index=w.source_input=project
w.data={};w.load_blocked=False;w.ai_enabled=True;w.ai_mode="dot";w.ai_provider="fixture"
w.switch("global_place",{})
app.processEvents()
checks={}
def check(name,cond):
 checks[name]=bool(cond)
 if not cond:raise AssertionError(name)
check("automatic policy selected",w.values()["_dot_until_minutes"]==-1 and w.values()["_dot_max_revisions"]==0)
check("automatic budget",d.dot_budget("global_place",w.values())==(0,None))
calls=[];prompts=[]
w.launch=lambda args,title,callback:calls.append((args,title,callback))
w.show_preview=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("failed candidate entered approval"))
QMessageBox.warning=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("unexpected warning: "+str(a[2])))
def answer_no(*a,**kw):
 prompts.append(a);return QMessageBox.StandardButton.No
def answer_yes(*a,**kw):
 prompts.append(a);return QMessageBox.StandardButton.Yes
QMessageBox.question=answer_no;w.start()
check("decline no launch",not calls and "30 分钟" in prompts[-1][2])
QMessageBox.question=answer_yes;w.start()
args=calls[-1][0]
check("automatic explicit CLI",args[args.index("--dot-until-minutes")+1]=="-1" and "--geometry-preview" in args and "--dot-wait" in args and "--use-ai" in args)
check("flow tracks automatic mode",w.dot_flow["until_minutes"]==-1 and w.dot_flow["count"] is None)
check("unchanged isolated input",project.read_bytes()==before)
w.cancel_dot_flow();w.close();app.processEvents()
print(json.dumps({"checks":checks,"passed":sum(checks.values()),"total":len(checks),"native_eda":False,"external_ai":False},ensure_ascii=False))
