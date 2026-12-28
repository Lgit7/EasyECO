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
check("unchecked default",not w.dot_rework_toggle.isChecked() and not w.dot_rework_limit.isEnabled() and w.values()["_dot_max_revisions"]==0)
check("default budget",d.dot_budget("global_place",w.values())==(0,2))
calls=[];prompts=[]
w.launch=lambda args,title,callback:calls.append((args,title,callback))
w.show_preview=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("failed candidate entered approval"))
QMessageBox.warning=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("unexpected warning: "+str(a[2])))
def ask_no(*a,**kw):
 prompts.append(a)
 return QMessageBox.StandardButton.No
def ask_yes(*a,**kw):
 prompts.append(a)
 return QMessageBox.StandardButton.Yes
QMessageBox.question=ask_no
w.start()
check("decline no launch",not calls and prompts[-1][-1]==QMessageBox.StandardButton.No and "最多 2 个任务" in prompts[-1][2])
QMessageBox.question=ask_yes
w.start()
check("legacy no extra flag",len(calls)==1 and "--dot-max-revisions" not in calls[-1][0] and w.dot_flow["count"]==2)
w.cancel_dot_flow();app.processEvents()
w.dot_rework_toggle.setChecked(True)
check("explicit default two",w.dot_rework_limit.isEnabled() and w.values()["_dot_max_revisions"]==2 and d.dot_budget("global_place",w.values())==(2,6))
QMessageBox.question=ask_no
w.start()
check("extended decline",len(calls)==1 and "共 3 轮、最多 6 个任务" in prompts[-1][2] and "待复核" in prompts[-1][2])
QMessageBox.question=ask_yes
w.start()
args=calls[-1][0]
check("explicit CLI",args[args.index("--dot-max-revisions")+1]=="2" and "--geometry-preview" in args and "--dot-wait" in args and "--use-ai" in args)
check("explicit flow count",w.dot_flow["max_revisions"]==2 and w.dot_flow["count"]==6)
request=base/"fake-request.json";request.write_text("{}",encoding="utf8")
response=base/"fake-response.json"
session="isolated-session"
w.dot_event("PENDING",dict(session_id=session,stage="plan",round=1,max_rounds=3,count=6,position=1,request_path=str(request),response_path=str(response),workflow_path=str(base/"fake-workflow.json"),command="fixture-stage",workflow_command="fixture-bounded-command",expires_utc="2099-01-01T00:00:00+00:00"))
dlg=w.dot_flow["dialog"]
check("actual stage and round",dlg.progress.maximum()==6 and "第 1 / 3 轮" in dlg.stage_label.text())
dlg.copy_workflow()
check("copy unchanged backend authorization",app.clipboard().text()=="fixture-bounded-command")
w.dot_event("ACCEPTED",dict(session_id=session,position=1,count=6,detail="real response-validated",round=1,max_rounds=3))
check("accepted receipt progress",dlg.progress.value()==1 and not dlg.copy_all_btn.isEnabled())
w.dot_event("REWORK",dict(session_id=session,round=2,max_rounds=3,detail="bounded repair",feedback={"reason":"LEG 60.44mm"}))
check("actual feedback event","第 2 / 3 轮" in dlg.stage_label.text() and "LEG 60.44mm" in dlg.feedback.toPlainText())
w.dot_event("PENDING",dict(session_id=session,stage="plan",round=2,max_rounds=3,count=6,position=3,request_path=str(request),response_path=str(response),workflow_path=str(base/"fake-workflow.json"),command="fixture-stage2",workflow_command="fixture-bounded-command",expires_utc="2099-01-01T00:00:00+00:00",feedback={"revision":1}))
check("round two progress",dlg.progress.value()==2 and "第 2 / 3 轮" in dlg.stage_label.text() and '"revision": 1' in dlg.feedback.toPlainText())
w.dot_event("ERROR",dict(session_id=session,round=2,max_rounds=3,error="invalid fixture response"))
check("v2 invalid terminal no retry",w.dot_flow["state"]=="stopping" and not dlg.retry_btn.isEnabled())
w.dot_flow_result(w.dot_flow,2,{"error":"budget exhausted","best_candidate":{"after":{},"edits":{"board_mm":[76,58],"failed":["LEG"]},"published":False,"release_ready":False}},"")
check("terminal candidate safety",w.dot_flow["state"]=="stopped" and "不可生成副本" in dlg.feedback.toPlainText() and not dlg.copy_btn.isEnabled() and not dlg.copy_all_btn.isEnabled() and not dlg.best_btn.isHidden() and dlg.best_candidate["published"] is False)
# Call actual viewer, inspect button labels before closing without any generation.
original_exec=QDialog.exec
def inspect_view(self):
 texts=[b.text() for b in self.findChildren(QPushButton)]
 check("viewer only close",texts==["关闭只读查看"])
 return 0
QDialog.exec=inspect_view
try:dlg.open_best()
finally:QDialog.exec=original_exec
w.cancel_dot_flow();app.processEvents()
w.switch("global_route",{})
check("new task default independent",w.values()["_dot_max_revisions"]==0)
w.dot_rework_toggle.setChecked(True);w.dot_rework_limit.setCurrentIndex(0)
check("route one revision budget",d.dot_budget("global_route",w.values())==(1,6))
w.dot_rework_limit.setCurrentIndex(1)
check("route two revision budget",d.dot_budget("global_route",w.values())==(2,9))
for v in (-1,3,True,"2"):
 try:d.dot_budget("global_route",dict(_dot_max_revisions=v,_ai=True,_ai_mode="dot"))
 except ValueError:continue
 raise AssertionError("accepted invalid count")
check("invalid count rejected",True)
w.ai_mode="api";w.select(w.items["global_route"])
check("non-dot mode no extension",w.dot_rework_toggle is None and "_dot_max_revisions" not in w.values())
check("unchanged isolated input",project.read_bytes()==before)
w.close();app.processEvents()
report={"checks":checks,"passed":sum(checks.values()),"total":len(checks),"scope":"Actual Qt entry point, real build() and dialog state; QProcess launch, project binding, account settings and modal confirmations mocked; no EDA or API."}
(base/"ui-test-results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
print(json.dumps(report,ensure_ascii=False))
