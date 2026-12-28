from pathlib import Path
import subprocess
from PyQt6.QtCore import QThread,pyqtSignal,QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QLineEdit,QCheckBox,QPushButton,QMessageBox,QFileDialog
import ai_service as service

class Probe(QThread):
    done=pyqtSignal(object)
    def run(self):
        try:
            mode=self.cfg.get("mode","api")
            if mode=="account":
                info=service.account_probe(self.cfg["provider"])
                result=info.get("detail") or "未取得账号状态。"
                result+="\n此检测不调用模型，不代表实际 PCB 任务已通过或额度可用。"
            elif mode=="dot":
                result="当前 Dot 为手动任务交接：由你在原 Dot 对话送交任务文件。没有自动调用连接，也不需要 API Key。"
            elif self.listing:result=service.call(self.cfg,listing=True)
            else:
                r=service.structured(self.cfg,'Return only JSON.','Return exactly {"ok":true}.')
                if r.get("ok") is not True:raise ValueError("模型未通过结构化响应测试")
                result="通用 JSON 测试通过。布局还需足够的上下文容量。"
        except Exception as exc:result=str(exc) if isinstance(exc,ValueError) else "测试失败，请检查配置。"
        self.done.emit(result)

class Settings(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("AI 设置 · EasyECO")
        self.setMinimumWidth(580)
        layout=QVBoxLayout(self);layout.setContentsMargins(22,18,22,18)
        try:
            c=service.load()
            self._api=service.api_profile()
        except Exception:
            c=dict(mode="api",enabled=False,provider="OpenAI",url=service.PRESETS["OpenAI"],key="",model="")
            self._api={k:c[k] for k in ("provider","url","key","model")}
            QMessageBox.warning(self,"配置不可读","请重新配置当前 Windows 用户的模型。")
        self._account=dict(provider=c["provider"] if c["mode"]=="account" else "OpenAI Codex CLI",model=c["model"] if c["mode"]=="account" else "")
        self._mode=c["mode"]
        from dot_bridge import DEFAULT_ROOT
        self._dot_dir=c.get("dot_dir") or str(DEFAULT_ROOT)
        self.enable=QCheckBox("使用 AI 规划布局布线（关闭则使用离线几何试算）")
        self.enable.setChecked(c["enabled"]);layout.addWidget(self.enable)
        self.mode=QComboBox()
        for label,mode in (("API Key / 本地模型","api"),("官方账号 · 任务 Agent（免 Key）","account"),("当前 Dot · 任务交接（免 Key）","dot")):
            self.mode.addItem(label,mode)
        self.mode.setCurrentIndex(self.mode.findData(self._mode))
        self.provider=QComboBox()
        self.url=QLineEdit();self.url.setPlaceholderText("输入 API 根地址，例如 https://example.com/v1")
        self.key=QLineEdit();self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.model=QComboBox();self.model.setEditable(True)
        self.dot_dir=QLineEdit(self._dot_dir)
        self.dot_pick=QPushButton("选择任务目录")
        self.dot_pick.clicked.connect(self.pick_dot_dir)
        self.labels={}
        for tag,title,w in [("mode","工作方式",self.mode),("provider","服务商 / 官方任务 Agent",self.provider),
                          ("url","Base URL",self.url),("key","API Key · Windows 当前用户加密保存",self.key),
                          ("model","模型名称 · 可手填",self.model),("dot_dir","Dot 本地任务目录",self.dot_dir)]:
            label=QLabel(title);self.labels[tag]=label;layout.addWidget(label);layout.addWidget(w)
        layout.addWidget(self.dot_pick)
        self.help=QLabel();self.help.setWordWrap(True);layout.addWidget(self.help)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        row=QHBoxLayout();layout.addLayout(row)
        self.buttons=[]
        for title,fn in [("获取模型",lambda:self.probe(True)),("测试连接",lambda:self.probe(False)),("官方登录",self.login),
                         ("官方说明",self.docs),("取消",self.reject),("保存",self.persist)]:
            b=QPushButton(title);b.clicked.connect(fn);row.addWidget(b);self.buttons.append(b)
        self.getmodels,self.statusbtn,self.loginbtn,self.docsbtn,_,self.savebtn=self.buttons
        self.savebtn.setObjectName("primary")
        self.worker=None
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.provider.currentTextChanged.connect(self.change_provider)
        self.url.textEdited.connect(lambda _:self.key.clear())
        self.populate(self._mode)

    def show_field(self,tag,widget,on):
        self.labels[tag].setVisible(on);widget.setVisible(on)

    def populate(self,mode):
        self.provider.blockSignals(True)
        self.provider.clear()
        self.model.clear()
        if mode=="api":
            for name in service.PRESETS:self.provider.addItem(name,name)
            self.provider.setCurrentIndex(max(0,self.provider.findData(self._api["provider"])))
            self.url.setText(self._api["url"]);self.key.setText(self._api["key"])
            self.model.setEditText(self._api["model"])
        elif mode=="account":
            for name,spec in service.account_specs().items():self.provider.addItem(spec.get("label",name),name)
            self.provider.setCurrentIndex(max(0,self.provider.findData(self._account["provider"])))
            self.model.setEditText(self._account["model"])
            self.url.clear();self.key.clear()
        else:
            self.provider.addItem("当前 Dot","当前 Dot");self.url.clear();self.key.clear()
        self.provider.blockSignals(False)
        self.show_field("provider",self.provider,mode!="dot")
        self.show_field("url",self.url,mode=="api")
        self.show_field("key",self.key,mode=="api")
        self.show_field("model",self.model,mode!="dot")
        self.show_field("dot_dir",self.dot_dir,mode=="dot");self.dot_pick.setVisible(mode=="dot")
        self.labels["model"].setText("模型名称 · 留空使用官方 CLI 默认；未实测" if mode=="account" else "模型名称 · 可手填")
        self.getmodels.setVisible(mode=="api")
        self.statusbtn.setText("测试连接" if mode=="api" else "检查账户" if mode=="account" else "查看交接方式")
        self.loginbtn.setVisible(mode=="account")
        self.docsbtn.setVisible(mode=="account")
        self.update_help()
        self.status.clear()

    def change_mode(self,_):
        new=self.mode.currentData()
        if self._mode=="api":
            self._api={k:v for k,v in self.values(mode="api").items() if k in ("provider","url","key","model")}
        elif self._mode=="account":
            self._account={k:v for k,v in self.values(mode="account").items() if k in ("provider","model")}
        if self._mode=="dot":self._dot_dir=self.dot_dir.text().strip()
        self._mode=new
        self.populate(new)

    def change_provider(self,name):
        if self._mode=="api":
            self.url.setText(service.PRESETS.get(self.provider.currentData(),""));self.key.clear()
        self.model.clear()
        self.status.clear()
        self.update_help()

    def update_help(self):
        mode=self._mode
        if mode=="api":
            self.help.setText("启用后，每次 PCB AI 任务将向你选择的服务发送内置技能、设计要求、器件位号/型号、网络、几何及检查摘要。不会上传原工程；调用可能计费。")
            return
        if mode=="dot":
            self.help.setText("首次预览 → 复制整个流程指令给当前 Dot → Dot 调用子智能体回填阶段 JSON → 同一窗口自动读取并继续。也可逐阶段手动复制；每次回执由本地校验，不自动连接 Dot 或上传数据。")
            return
        spec=service.account_specs().get(self.provider.currentData(),{})
        supported=service.account_supported(self.provider.currentData())
        msg=(spec.get("status") or spec.get("description") or "")+"\n"+spec.get("login_text","")
        self.help.setText(("已实现任务适配；实际账号模型尚需你验收。" if supported else "人工交接 / 待验证，不可用作自动任务。")+"\n"+str(msg)+
            "\n官方程序自行登录，不复制令牌。任务只发送 PCB 摘要和技能；账号额度可能消耗。打开真实工程后需再次确认。")
        self.loginbtn.setEnabled(bool(spec))
        self.docsbtn.setEnabled(bool(spec.get("help") or spec.get("url")))

    def values(self,mode=None):
        mode=mode or self._mode
        values=dict(mode=mode,enabled=self.enable.isChecked(),provider=self.provider.currentData(),
            url=self.url.text().strip().rstrip("/"),key=self.key.text().strip(),model=self.model.currentText().strip())
        if mode!="api":values.update(url="",key="")
        if mode=="dot":values.update(provider="当前 Dot",model="",dot_dir=self.dot_dir.text().strip())
        return values

    def persist(self):
        try:
            service.save(self.values());self.accept()
        except (ValueError,OSError,KeyError) as e:self.status.setText(str(e))

    def reject(self):
        if not self.worker or not self.worker.isRunning():super().reject()

    def pick_dot_dir(self):
        p=QFileDialog.getExistingDirectory(self,"选择 Dot 本地任务目录",self.dot_dir.text() or str(Path.home()))
        if p:self.dot_dir.setText(p)

    def docs(self):
        spec=service.account_specs().get(self.provider.currentData(),{})
        url=spec.get("help") or spec.get("url")
        if isinstance(url,str) and url.startswith("https://"):QDesktopServices.openUrl(QUrl(url))
        else:self.status.setText("暂无经过确认的官方说明地址。")

    def login(self):
        name=self.provider.currentData()
        try:
            cmd=service.account_login(name)
            if not cmd:
                spec=service.account_specs().get(name,{})
                self.status.setText(spec.get("login_text") or "此入口无已验证的自动登录流程，请看官方说明并自行使用客户端。");return
            if not isinstance(cmd,(tuple,list)) or not cmd or not all(isinstance(a,str) for a in cmd):
                raise ValueError("账号登录命令无效")
            # Only a fixed official executable supplied by the adapter.
            if not Path(cmd[0]).is_absolute() or not Path(cmd[0]).is_file():
                raise ValueError("未找到官方登录程序，请先安装。")
            if QMessageBox.question(self,"打开官方登录",f"启动 {name} 的官方登录，由你自行在官方窗口完成授权；EasyECO 不读取凭据。是否继续？")!=QMessageBox.StandardButton.Yes:
                return
            subprocess.Popen(cmd,creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
            self.status.setText("已启动官方登录。请在官方控制台或浏览器完成后，点击“检查账户”。")
        except (ValueError,OSError,KeyError) as e:self.status.setText(str(e))

    def probe(self,listing):
        self.worker=Probe(self);self.worker.cfg=self.values();self.worker.listing=listing
        self.status.setText("正在检查；不含当前工程数据。")
        controls=[*self.buttons,self.mode,self.enable,self.provider,self.url,self.key,self.model,self.dot_dir,self.dot_pick]
        for b in controls:b.setEnabled(False)
        def finish(result):
            if isinstance(result,list):
                old=self.model.currentText();self.model.clear();self.model.addItems(result)
                if old:self.model.setEditText(old)
                self.status.setText(f"已取得 {len(result)} 个模型。")
            else:self.status.setText(result)
        self.worker.done.connect(finish)
        def reset():
            for b in controls:b.setEnabled(True)
            self.update_help()
        self.worker.finished.connect(reset)
        self.worker.start()
