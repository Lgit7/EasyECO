"""EasyECO desktop. Qt is needed only by the client, never by the CLI."""
import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime
from PyQt6.QtCore import Qt, QProcess, QProcessEnvironment, QSettings, QTimer, QUrl
from PyQt6.QtGui import QColor,QPen,QBrush,QPainter,QDesktopServices,QIcon,QPixmap,QFont
from PyQt6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,
    QPushButton,QLineEdit,QCheckBox,QComboBox,QFileDialog,QMessageBox,QSplitter,QScrollArea,
    QPlainTextEdit,QTableWidget,QTableWidgetItem,QAbstractItemView,QHeaderView,QTabWidget,
    QTreeWidget,QTreeWidgetItem,QGraphicsView,QGraphicsScene,QFrame,QStackedWidget)
from desktop_tasks import ROOT,TASKS,GROUPS,DEFAULTS,LABELS,FLAGS,FILES,HINTS,NEXT,WRITES,build,shortcut

STYLE="""
* {font-family:'Microsoft YaHei UI';font-size:13px;color:#22384b;}
QMainWindow,QWidget#base {background:#f1f5f8;}
#top,#rail,#panel,#card {background:white;border-radius:10px;}
#top {border-radius:0;border-bottom:1px solid #dfe6eb;}
#brand {font:bold 21px 'Segoe UI';color:#093f44;}
#heading {font-size:18px;font-weight:bold;}
#muted {color:#63778b;font-size:12px;}
#badge {color:#006b62;background:#e2f5ef;border-radius:5px;padding:5px 9px;}
#num {font:bold 22px 'Segoe UI';color:#103b4c;}
QLineEdit,QComboBox,QPlainTextEdit {background:white;border:1px solid #d8e2e8;border-radius:6px;padding:6px;selection-background-color:#007b71;}
QComboBox::drop-down {border:0;width:22px;}
QComboBox {padding-right:18px;}
QLineEdit:focus,QComboBox:focus {border-color:#008578;}
QPushButton {background:#fff;border:1px solid #d5e0e7;border-radius:6px;padding:7px 11px;font-weight:500;}
QPushButton:hover {background:#edf8f6;border-color:#60b8ae;}
QPushButton#primary {background:#007b70;color:white;font-weight:bold;border:0;padding:10px 14px;}
QPushButton#primary:hover {background:#00645e;}
QPushButton:disabled {color:#96a7b3;background:#edf1f4;}
QTreeWidget,QTableWidget {background:white;border:0;outline:none;alternate-background-color:#f6f9fb;selection-background-color:#d9f3ed;selection-color:#00645e;}
QTreeWidget::item:selected {background:#d9f3ed;color:#00695e;}
QTreeWidget::item {padding:6px;border-radius:5px;}
QTreeWidget::item:hover {background:#eef8f6;}
QHeaderView::section {background:#eef3f6;color:#496071;padding:7px;border:0;font-weight:bold;}
QTabWidget::pane {border:0;background:white;}
QTabBar::tab {background:white;padding:9px 11px;color:#52697a;border-bottom:2px solid white;}
QTabBar::tab:selected {color:#00796d;font-weight:bold;border-bottom:2px solid #008679;}
QScrollArea,QGraphicsView {border:0;background:transparent;}
QScrollBar:vertical {border:0;background:transparent;width:10px;}
QScrollBar::handle:vertical {background:#c7d5db;border-radius:4px;min-height:25px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QSplitter::handle {background:transparent;}
QCheckBox {spacing:8px;padding:3px;}
"""
def box(horizontal=False,name="",pad=0,space=8):
    w=QWidget()
    w.setObjectName(name)
    layout=(QHBoxLayout if horizontal else QVBoxLayout)(w)
    layout.setContentsMargins(pad,pad,pad,pad)
    layout.setSpacing(space)
    return w,layout


def label(text="",name=""):
    l=QLabel(str(text))
    l.setTextFormat(Qt.TextFormat.PlainText)
    l.setObjectName(name)
    return l


def button(title,fn,primary=False):
    b=QPushButton(title)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(lambda:fn())
    return b


def table():
    t=QTableWidget()
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.verticalHeader().hide()
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(t,headers,rows):
    t.setSortingEnabled(False)
    t.clear()
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setRowCount(len(rows))
    for y,row in enumerate(rows):
        for x,value in enumerate(row):
            item=QTableWidgetItem(str(value if value is not None else ""))
            item.setToolTip(item.text()[:600])
            t.setItem(y,x,item)
    t.resizeColumnsToContents()
    for i in range(t.columnCount()):
        t.setColumnWidth(i,max(70,min(290,t.columnWidth(i))))


def open_path(path):
    if not path or not Path(path).exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve()))):
        QMessageBox.warning(None,"打开失败","请检查文件路径和系统默认打开方式。")


class Selector(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#537588"),1.5))
        x,y=self.width()-14,self.height()//2
        painter.drawLine(x-4,y-2,x,y+2)
        painter.drawLine(x,y+2,x+4,y-2)
        painter.end()


class Board(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#102738"))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def wheelEvent(self,e):
        factor=1.18 if e.angleDelta().y()>0 else 1/1.18
        if 0.001<self.transform().m11()*factor<100:
            self.scale(factor,factor)

    def fit(self):
        if self.scene().items():
            self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

    def draw(self,data,layer,net):
        scene=self.scene()
        scene.clear()
        if data.get("outline"):
            x,y,w,h=data["outline"]
            scene.addRect(x,-y,w,h,QPen(QColor("#688ca1"),3),QBrush(QColor("#123140"))).setZValue(-3)
            if max(w,h)<50000:
                for j in range(100,int(w),100):
                    scene.addLine(x+j,-y,x+j,h-y,QPen(QColor("#193c49"),1)).setZValue(-2)
                for j in range(100,int(h),100):
                    scene.addLine(x,j-y,w+x,j-y,QPen(QColor("#193c49"),1)).setZValue(-2)
        for x,y,u,v,w,z,n,i in data.get("paths",[]):
            if layer and layer!=z:
                continue
            color={1:"#49d3ae",2:"#60aaff",15:"#cb95f7",16:"#ff9973"}.get(z,"#96b1cc")
            if net:
                color="#ffce5d" if n==net else "#2b4757"
            item=scene.addLine(x,-y,u,-v,QPen(QColor(color),w))
            item.setToolTip(f"{n}    L{z}    {w} mil    {i}")
            if n==net and net:
                item.setZValue(2)
        for x,y,d,n in data.get("vias",[]):
            scene.addEllipse(x-d/2,-y-d/2,d,d,QPen(QColor("#d2ac72"),3),QBrush(QColor("#102738"))).setToolTip(n)
        for x,y,w,h,angle,shape,pin,n,z in data.get("pads",[]):
            if layer and z not in (layer,12):
                continue
            color=QColor("#efc488" if not net or n==net else "#40596a")
            draw=scene.addEllipse if shape=="ELLIPSE" else scene.addRect
            pad=draw(-w/2,-h/2,w,h,QPen(color,1),QBrush(color))
            pad.setPos(x,-y)
            pad.setRotation(-angle)
            pad.setToolTip(f"{pin}   {n}")
            pad.setZValue(2)
        for ref,o in data.get("parts",{}).items():
            x,y=o["x"],-o["y"]
            active=not net or net in o["pins"].values()
            color=QColor("#ffca62" if active else "#57717e")
            scene.addRect(x-9,y-9,18,18,QPen(color,2),QBrush(color)).setToolTip(ref)
            text=scene.addSimpleText(ref,QFont("Segoe UI",24,QFont.Weight.Bold))
            text.setBrush(QColor("#ffffff" if active else "#71919e"))
            text.setPos(x+12,y-30)
            text.setZValue(3)
        self.setSceneRect(scene.itemsBoundingRect().adjusted(-55,-55,55,55))
        QTimer.singleShot(0,self.fit)


def logo():
    pix=QPixmap(64,64)
    pix.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#007b70"))
    painter.drawRoundedRect(0,0,64,64,15,15)
    painter.setPen(QPen(QColor("white"),4))
    for y,end in [(16,44),(32,35),(48,44)]:
        painter.drawLine(17,y,end,y)
        painter.drawEllipse(end-4,y-4,8,8)
    painter.drawLine(17,16,17,48)
    painter.end()
    return pix


def tool_icon(group):
    pix=QPixmap(40,40)
    pix.fill(Qt.GlobalColor.transparent)
    pen=QPainter(pix)
    pen.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen.setPen(QPen(QColor("#357d80"),3))
    if group==0:
        pen.drawEllipse(5,5,21,21)
        pen.drawLine(23,23,34,34)
    elif group==1:
        for a,b,y in [(5,33,12),(33,5,28)]:
            pen.drawLine(a,y,b,y)
            for dy in [-7,7]:
                pen.drawLine(b,y,b+(a-b)//4,y+dy)
    elif group==2:
        pen.drawRect(9,9,22,22)
        pen.drawRect(15,15,10,10)
        for i in [14,25]:
            for a,b in [(3,9),(31,37)]:
                pen.drawLine(a,i,b,i)
                pen.drawLine(i,a,i,b)
    elif group==3:
        pen.drawEllipse(2,23,10,10)
        pen.drawEllipse(28,6,10,10)
        pen.drawLine(12,28,19,28)
        pen.drawLine(19,28,19,11)
        pen.drawLine(19,11,28,11)
    else:
        pen.drawEllipse(4,4,32,32)
        pen.drawLine(11,20,18,27)
        pen.drawLine(18,27,29,13)
    pen.end()
    return QIcon(pix)


class Window(QMainWindow):
    def __init__(self,output=None):
        super().__init__()
        self.setWindowTitle("EasyECO   ·   硬件工程工作台")
        self.setWindowIcon(QIcon(logo()))
        area=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440,area.width()-30),min(900,area.height()-55))
        self.setMinimumSize(1020,620)
        self.settings=QSettings("EasyECO","Desktop" if not output else "DesktopTest")
        self.output=Path(output or self.settings.value("output",str(Path.home()/"Documents"/"EasyECO Results")))
        self.index=None
        self.data={}
        self.proc=None
        self.run=None
        self.rows=[]
        self.saved={}
        self.inputs={}
        self.key=""
        self.setAcceptDrops(True)
        base,layout=box(False,"base",0,0)
        self.setCentralWidget(base)
        top,h=box(True,"top",12,12)
        mark=label()
        mark.setPixmap(logo().scaled(36,36,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        h.addWidget(mark)
        h.addWidget(label("EasyECO","brand"))
        h.addSpacing(18)
        h.addWidget(label("工程  /","muted"))
        self.project=Selector()
        self.project.setMinimumWidth(190)
        self.project.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.project.addItem("选择最近工程")
        for f in self.settings.value("recent",[],type=list):
            if Path(f).is_file():
                self.project.addItem(Path(f).stem,f)
        self.project.activated.connect(lambda i:self.load(self.project.itemData(i)))
        h.addWidget(self.project,1)
        self.openbtn=button("打开工程   Ctrl+O",self.choose,True)
        self.openbtn.setShortcut("Ctrl+O")
        h.addWidget(self.openbtn)
        self.refresh=button("重新读取",lambda:self.load(self.index))
        h.addWidget(self.refresh)
        self.outbtn=button("输出位置",self.set_output)
        self.outbtn.setToolTip(str(self.output))
        h.addWidget(self.outbtn)
        h.addWidget(button("使用指南",lambda:open_path(ROOT/"DESKTOP.md")))
        layout.addWidget(top)
        body,row=box(True,"",12,12)
        layout.addWidget(body,1)
        rail,rl=box(False,"rail",10,10)
        rail.setFixedWidth(200)
        self.search=QLineEdit()
        self.search.setPlaceholderText("搜索工具      Ctrl+K")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_tools)
        rl.addWidget(self.search)
        from PyQt6.QtGui import QShortcut
        self.shortcut=QShortcut("Ctrl+K",self)
        self.shortcut.activated.connect(self.search.setFocus)
        self.tree=QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items={}
        for gi,(group,tools) in enumerate(GROUPS.items()):
            head=QTreeWidgetItem(self.tree,[group])
            head.setIcon(0,tool_icon(gi))
            head.setForeground(0,QColor("#526c80"))
            head.setFont(0,QFont("Microsoft YaHei UI",10,QFont.Weight.Bold))
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for key,title,_,hint in tools:
                item=QTreeWidgetItem(head,[title])
                item.setData(0,Qt.ItemDataRole.UserRole,key)
                item.setToolTip(0,hint)
                self.items[key]=item
            head.setExpanded(True)
        self.tree.currentItemChanged.connect(self.select)
        self.search.returnPressed.connect(self.first_tool)
        rl.addWidget(self.tree,1)
        rl.addWidget(button("任务记录",self.history))
        row.addWidget(rail)
        center,cl=box(False,"",0,12)
        row.addWidget(center,1)
        metrics,m=box(True,"",0,9)
        self.metrics=[]
        for caption in ["原理图页","PCB 器件","匹配引脚","网络","过孔"]:
            card,c=box(False,"card",12,2)
            c.addWidget(label(caption,"muted"))
            num=label("—","num")
            self.metrics.append(num)
            c.addWidget(num)
            m.addWidget(card,1)
        cl.addWidget(metrics)
        pane,pl=box(False,"panel",9,6)
        cl.addWidget(pane,1)
        self.tabs=QTabWidget()
        pl.addWidget(self.tabs)
        canvas,cv=box()
        bar,b=box(True)
        self.layer=Selector()
        self.layer.addItem("全部层",0)
        self.net=Selector()
        self.net.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.net.addItem("全部网络","")
        self.layer.currentIndexChanged.connect(self.render)
        self.net.currentIndexChanged.connect(self.render)
        b.addWidget(self.layer)
        b.addWidget(self.net,1)
        self.board=Board()
        b.addWidget(button("适合窗口",self.board.fit))
        b.addWidget(button("填入网络",self.use_net))
        cv.addWidget(bar)
        self.stack=QStackedWidget()
        self.stack.addWidget(self.board)
        empty,el=box(False,"",28,14)
        el.addStretch()
        icon=label()
        icon.setPixmap(logo())
        el.addWidget(icon,0,Qt.AlignmentFlag.AlignCenter)
        for s,style in [("从已有硬件工程开始","heading"),("拖入 .eprj3 工程，或选择本地文件。原工程保持不变。","muted")]:
            x=label(s,style)
            x.setWordWrap(True)
            x.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(x)
        el.addWidget(button("选择嘉立创工程",self.choose,True),0,Qt.AlignmentFlag.AlignCenter)
        if self.project.count()>1:
            recent_path=self.project.itemData(1)
            el.addWidget(button("最近打开    "+Path(recent_path).stem[:35],lambda:self.load(recent_path)),0,Qt.AlignmentFlag.AlignCenter)
        el.addStretch()
        self.stack.addWidget(empty)
        self.stack.setCurrentIndex(1)
        cv.addWidget(self.stack,1)
        self.legend=label("滚轮缩放   ·   拖动平移   ·   焊盘为示意，未显示铺铜与完整制造层","muted")
        self.legend.setWordWrap(True)
        legend,legend_row=box(True)
        for title,color in [("●  顶层","#007b70"),("●  底层","#2667be"),("●  内层","#a85e30")]:
            chip=label(title)
            chip.setStyleSheet("font-size:12px;color:"+color)
            legend_row.addWidget(chip)
        legend_row.addStretch()
        legend_row.addWidget(self.legend,1)
        cv.addWidget(legend)
        self.tabs.addTab(canvas,"PCB 预览")
        self.tables=[]
        for title in ["物料","网络","走线","结果"]:
            t=table()
            self.tables.append(t)
            self.tabs.addTab(t,title)
        self.material,self.networks,self.tracks,self.results=self.tables
        self.material.cellDoubleClicked.connect(self.part_selected)
        self.networks.cellDoubleClicked.connect(self.net_selected)
        self.tracks.cellDoubleClicked.connect(self.trace_selected)
        self.results.cellDoubleClicked.connect(self.use_result)
        self.raw=QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setPlaceholderText("运行任务后，可在这里查看完整输出。")
        self.tabs.addTab(self.raw,"详情")
        self.tabs.currentChanged.connect(lambda i:QTimer.singleShot(0,self.board.fit) if i==0 else None)
        tools,tl=box(True)
        self.filter=QLineEdit()
        self.filter.setPlaceholderText("筛选当前表格")
        self.filter.textChanged.connect(self.filter_table)
        self.tabs.currentChanged.connect(self.change_tab)
        self.change_tab(0)
        tl.addWidget(self.filter,1)
        self.command=QLineEdit()
        self.command.setPlaceholderText("快捷指令    如：分析 R3、跨层筛查 I2C_SCL")
        self.command.setToolTip("按 Enter 填入表单，不会自动运行。可用指令见使用指南。")
        self.command.returnPressed.connect(self.quick)
        tl.addWidget(self.command,1)
        self.quickbtn=button("填入",self.quick)
        tl.addWidget(self.quickbtn)
        self.nextbtn=button("带入下一步",self.follow)
        self.nextbtn.hide()
        tl.addWidget(self.nextbtn)
        self.report=button("打开报告",self.view_report)
        self.report.setEnabled(False)
        tl.addWidget(self.report)
        self.folder=button("任务目录",lambda:open_path(self.run))
        self.folder.setEnabled(False)
        tl.addWidget(self.folder)
        pl.addWidget(tools)
        panel,pr=box(False,"panel",16,12)
        panel.setFixedWidth(298)
        row.addWidget(panel)
        self.badge=label("","badge")
        pr.addWidget(self.badge,0,Qt.AlignmentFlag.AlignLeft)
        self.title=label("","heading")
        pr.addWidget(self.title)
        self.hint=label("","muted")
        self.hint.setWordWrap(True)
        pr.addWidget(self.hint)
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pr.addWidget(self.scroll,1)
        self.note=label("","muted")
        self.note.setWordWrap(True)
        pr.addWidget(self.note)
        self.go=button("运行",self.start,True)
        pr.addWidget(self.go)
        footer,fl=box(True,"top",9)
        self.status=label("就绪   ·   支持拖入本地工程","muted")
        self.status.setMinimumWidth(0)
        fl.addWidget(self.status,1)
        self.timer_label=label("","muted")
        fl.addWidget(self.timer_label)
        fl.addWidget(label("本地执行    /    原工程保护","badge"))
        layout.addWidget(footer)
        self.timer=QTimer(self)
        self.timer.timeout.connect(lambda:self.timer_label.setText(f"运行中   {int(time.monotonic()-self.started)} s"))
        self.tree.setCurrentItem(self.items["audit"])
        for i in range(1,self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(False)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemClicked.connect(self.toggle_group)

    def toggle_group(self,item,column):
        if item.parent() is None:
            from PyQt6.QtGui import QCursor
            if self.tree.viewport().mapFromGlobal(QCursor.pos()).x()>self.tree.indentation():
                item.setExpanded(not item.isExpanded())

    def filter_tools(self,query):
        for key,item in self.items.items():
            item.setHidden(query.lower() not in (item.text(0)+key+item.parent().text(0)).lower())
        for i in range(self.tree.topLevelItemCount()):
            g=self.tree.topLevelItem(i)
            g.setHidden(all(g.child(j).isHidden() for j in range(g.childCount())))
            if query:
                g.setExpanded(True)

    def first_tool(self):
        for i in self.items.values():
            if not i.isHidden():
                self.tree.setCurrentItem(i)
                return

    def values(self):
        return {k:w.isChecked() if k in FLAGS else w.text() for k,w in self.inputs.items()}

    def select(self,item,*_):
        if not item:
            return
        key=item.data(0,Qt.ItemDataRole.UserRole)
        if not key:
            return
        if self.key:
            self.saved[self.key]=self.values()
        self.key=key
        group,title,fields,hint=TASKS[key]
        write=key in WRITES
        self.badge.setText("工程副本" if write else "评审包" if key in ("intent","request") else "只读任务")
        self.title.setText(title)
        self.hint.setText(hint)
        self.go.setText("验证并生成副本" if write else "运行"+title)
        self.note.setText("输出到独立目录。原生检查可能需要数分钟，结果仍需人工复核。" if write else "结果保存在任务目录。带 * 的项目为必填项。")
        form,l=box(False,"panel",1,7)
        self.inputs={}
        for field in fields:
            k=field.rstrip("!")
            value=self.saved.get(key,{}).get(k,DEFAULTS.get(k,""))
            if k in FLAGS:
                w=QCheckBox(LABELS[k])
                w.setChecked(bool(value))
                l.addWidget(w)
            else:
                name="保护器件" if k=="refs" and key=="request" else LABELS[k]
                l.addWidget(label(name+(" *" if field.endswith("!") else "")))
                w=QLineEdit(str(value))
                w.setMinimumWidth(20)
                w.setPlaceholderText(HINTS.get(k,""))
                if k in FILES:
                    f,h=box(True)
                    h.addWidget(w,1)
                    h.addWidget(button("浏览",lambda k=k:self.pick(k)))
                    l.addWidget(f)
                else:
                    l.addWidget(w)
                l.addSpacing(3)
            self.inputs[k]=w
        if not fields:
            text=label("此任务无需额外参数。","muted")
            l.addWidget(text)
        l.addStretch()
        self.scroll.setWidget(form)
        form.setAutoFillBackground(False)

    def quick(self):
        if self.proc:
            return
        try:
            key,values=shortcut(self.command.text())
            self.switch(key,values)
            self.say("已填入"+TASKS[key][1]+"   ·   核对参数后点击右侧运行")
        except ValueError as exc:
            self.say(str(exc))

    def switch(self,key,values):
        self.search.clear()
        self.items[key].parent().setExpanded(True)
        self.tree.setCurrentItem(self.items[key])
        for k,v in values.items():
            if k in self.inputs:
                if k in FLAGS:
                    self.inputs[k].setChecked(bool(v))
                else:
                    self.inputs[k].setText(str(v))

    def pick(self,k):
        spec="嘉立创工程 (*.eprj3)" if k in ("before","after") else "工程资源 (*.esch2 *.epcb2)" if k=="assets" else "JSON (*.json)"
        if k=="assets":
            files,_=QFileDialog.getOpenFileNames(self,"图框来源",str(self.output),spec)
            if files:
                self.inputs[k].setText("|".join(files))
            return
        f,_=QFileDialog.getOpenFileName(self,"选择文件",str(self.output),spec)
        if f:
            self.inputs[k].setText(f)

    def set_output(self):
        path=QFileDialog.getExistingDirectory(self,"选择任务输出位置",str(self.output))
        if path:
            self.output=Path(path)
            self.outbtn.setToolTip(path)
            self.settings.setValue("output",path)
            self.say("输出位置   "+path)

    def choose(self):
        f,_=QFileDialog.getOpenFileName(self,"选择工程",str(self.index.parent if self.index else Path.home()),"嘉立创专业版 (*.eprj3)")
        if f:
            self.load(f)

    def dragEnterEvent(self,event):
        if not self.proc and event.mimeData().hasUrls() and event.mimeData().urls()[0].toLocalFile().lower().endswith(".eprj3"):
            event.acceptProposedAction()

    def dropEvent(self,event):
        self.load(event.mimeData().urls()[0].toLocalFile())

    def say(self,message):
        self.status.setText(message.replace("\n"," ")[:90])
        self.status.setToolTip(message)

    def load(self,path):
        if not path or self.proc:
            return
        self.index=Path(path).resolve()
        self.data={}
        self.saved.clear()
        self.command.clear()
        self.key=""
        self.switch("audit",{})
        self.key=""
        self.select(self.items["audit"])
        self.saved.clear()
        self.run=None
        self.folder.setEnabled(False)
        self.report.setEnabled(False)
        self.nextbtn.hide()
        self.net.clear()
        self.layer.clear()
        for t in self.tables:
            t.clearContents()
        self.stack.setCurrentIndex(1)
        self.tabs.setCurrentIndex(0)
        self.raw.clear()
        self.board.scene().clear()
        self.rows=[]
        for t in self.tables:
            t.setRowCount(0)
        for l in self.metrics:
            l.setText("—")
        self.project.setToolTip(str(self.index))
        self.project.setCurrentIndex(0)
        self.launch([str(ROOT/"desktop_tasks.py"),str(self.index)],"读取工程",self.loaded)

    def loaded(self,code,data,text):
        if code:
            self.raw.setPlainText(text)
            self.tabs.setCurrentIndex(5)
            self.index=None
            self.say("工程读取失败，请检查详情")
            return
        self.data=data
        path=str(self.index)
        recent=[path]+[self.project.itemData(i) for i in range(1,self.project.count()) if self.project.itemData(i)!=path]
        self.settings.setValue("recent",recent[:10])
        self.project.clear()
        for p in [""]+recent[:10]:
            self.project.addItem(Path(p).stem if p else "选择最近工程",p)
        self.project.setCurrentIndex(1)
        audit=data["audit"]
        nets=audit.get("networks",{})
        for l,value in zip(self.metrics,[data["pages"],len(data["parts"]),audit.get("summary",{}).get("matched_pins","—"),
                                       len(nets) if "networks" in audit else "—",len(data["vias"])]):
            l.setText(str(value))
        self.layer.blockSignals(True)
        self.net.blockSignals(True)
        self.net.clear()
        self.net.addItem("全部网络","")
        for n in sorted(set(nets)|{r[6] for r in data["paths"] if r[6]}):
            self.net.addItem(n,n)
        self.layer.clear()
        self.layer.addItem("全部层",0)
        for z in sorted({r[5] for r in data["paths"]}):
            self.layer.addItem({1:"顶层   L1",2:"底层   L2"}.get(z,f"内层   L{z}"),z)
        self.layer.blockSignals(False)
        self.net.blockSignals(False)
        self.stack.setCurrentIndex(0)
        self.render()
        items=data["bom"].get("items",{})
        fill(self.material,["位号","参数","供应商料号","制造商型号","器件"],[
            [r,o.get("Value"),o.get("Supplier Part"),o.get("Manufacturer Part"),o.get("Name")] for r,o in items.items()])
        fill(self.networks,["网络","引脚数","端点"],[
            [n,len(p),"   ".join(f"{v['ref']}.{v['pin']}" for v in p)] for n,p in nets.items()])
        fill(self.tracks,["网络","线段 ID","层","线宽 / mil","起点","终点"],[
            [n,i,z,w,f"{x}, {y}",f"{u}, {v}"] for x,y,u,v,w,z,n,i in data["paths"]])
        self.raw.setPlainText(json.dumps(audit,ensure_ascii=False,indent=2))
        self.say("工程已载入    ·    引脚匹配问题 "+str(audit.get("summary",{}).get("issues","未完成"))+"    ·    双击表格行可带入参数" if not data["bom"].get("error") else "物料读取失败   "+data["bom"]["error"])

    def render(self,*_):
        self.board.draw(self.data,self.layer.currentData(),self.net.currentData())

    def use_net(self):
        n=self.net.currentData()
        if n:
            if "nets" in self.inputs or "net" in self.inputs:
                self.switch(self.key,dict(net=n,nets=n))
            else:
                self.switch("detour",dict(nets=n))

    def part_selected(self,r,c):
        ref=self.material.item(r,0).text()
        if self.key=="substitute":
            donor=bool(self.inputs["ref"].text())
            self.inputs["donor" if donor else "ref"].setText(ref)
            self.inputs["new" if donor else "old"].setText(self.material.item(r,2).text())
        else:
            self.switch(self.key if "ref" in self.inputs else "impact",dict(ref=ref))

    def net_selected(self,r,c):
        self.net.setCurrentIndex(self.net.findData(self.networks.item(r,0).text()))
        self.tabs.setCurrentIndex(0)
        self.use_net()

    def trace_selected(self,r,c):
        n=self.tracks.item(r,0).text()
        self.switch(self.key if "ids" in self.inputs else "reroute",dict(net=n,nets=n,ids=self.tracks.item(r,1).text()))
        self.net.setCurrentIndex(self.net.findData(n))
        self.tabs.setCurrentIndex(0)

    def change_tab(self,i):
        self.filter.clear()
        self.filter.setVisible(i in (1,2,3,4))
        if hasattr(self,"command"):
            self.command.setVisible(i in (0,5))
            self.quickbtn.setVisible(i in (0,5))
        if i in (1,2,3,4):
            self.filter_table("")

    def filter_table(self,q):
        t=self.tabs.currentWidget()
        if isinstance(t,QTableWidget):
            for r in range(t.rowCount()):
                t.setRowHidden(r,bool(q) and not any(q.lower() in t.item(r,c).text().lower() for c in range(t.columnCount()) if t.item(r,c)))

    def start(self):
        if self.proc:
            return
        key=self.key
        try:
            if key not in ("doctor","replay") and not self.index:
                raise ValueError("请先打开工程")
            for field in ("before","after"):
                other=self.values().get(field)
                if other and self.output.resolve().is_relative_to(Path(other).resolve().parent):
                    raise ValueError("请将输出位置设在对比工程目录之外")
            if self.index and self.output.resolve().is_relative_to(self.index.parent):
                raise ValueError("请将输出位置设在原工程目录之外")
            if key in WRITES and QMessageBox.question(self,"生成独立副本",f"{TASKS[key][1]}\n{self.index.name}\n\n输出位置  {self.output}\n请暂停编辑原工程。继续执行？")!=QMessageBox.StandardButton.Yes:
                return
            run=self.output/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+key)
            run.mkdir(parents=True)
            values=self.values()
            args,suffix=build(key,self.index,values,run)
            self.run=run
            self.suffix=suffix
            self.task=key
            self.params=values
            self.rows=[]
            self.nextbtn.hide()
            self.report.setEnabled(False)
            self.folder.setEnabled(True)
            self.filter.clear()
            self.raw.clear()
            fill(self.results,["任务","状态"],[[TASKS[key][1],"正在运行"]])
            self.tabs.setCurrentIndex(4)
            self.launch(args,TASKS[key][1],self.finished)
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"请检查输入",str(exc))

    def launch(self,args,title,callback):
        self.say(title+"   ·   正在处理，请勿修改工程")
        self.started=time.monotonic()
        self.timer.start(500)
        for w in [self.openbtn,self.refresh,self.project,self.outbtn,self.tree,self.search,self.scroll,self.go]:
            w.setEnabled(False)
        proc=self.proc=QProcess(self)
        env=QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUTF8","1")
        env.insert("PYTHONDONTWRITEBYTECODE","1")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(ROOT))
        def done(code,*_):
            if self.proc is not proc:
                return
            self.timer.stop()
            self.timer_label.setText(f"{time.monotonic()-self.started:.1f} s")
            self.proc=None
            for w in [self.openbtn,self.refresh,self.project,self.outbtn,self.tree,self.search,self.scroll,self.go]:
                w.setEnabled(True)
            out=bytes(proc.readAllStandardOutput()).decode("utf-8-sig",errors="replace")
            err=bytes(proc.readAllStandardError()).decode("utf8",errors="replace")
            proc.deleteLater()
            text=out or err or proc.errorString()
            try:
                data=json.loads(text)
                text=json.dumps(data,indent=2,ensure_ascii=False)
            except ValueError:
                data={}
            if out and err and self.run:
                try:
                    (self.run/"stderr.log").write_text(err,encoding="utf8")
                except OSError:
                    pass
            try:
                callback(code,data,text)
            except Exception as exc:
                self.say("处理结果失败   "+str(exc))
                self.raw.setPlainText(str(exc)+"\n"+text)
                self.tabs.setCurrentIndex(5)
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda e:done(2) if e==QProcess.ProcessError.FailedToStart else None)
        exe=Path(sys.executable)
        if exe.name.lower()=="pythonw.exe":
            exe=exe.with_name("python.exe")
        proc.start(str(exe),["-X","utf8",*args])

    def finished(self,code,data,text):
        key=self.task
        self.result=data
        self.raw.setPlainText(text)
        suffix=self.suffix if not data.get("error") and code in (0,1) else "json"
        path=self.run/("result."+suffix)
        path.write_text(text,encoding="utf-8-sig" if suffix=="csv" else "utf8")
        self.result_file=path
        title=TASKS[key][1]
        state="完成" if code==0 else "有差异或未通过" if code==1 else "执行失败"
        if code==0 and key=="apply" and self.params.get("preview"):
            state="仅离线预览"
        self.say(title+"   ·   "+state+"   ·   "+self.run.name)
        (self.run/"task.json").write_text(json.dumps(dict(task=key,title=title,state=state,
            index=str(self.index or ""),parameters=self.params,exit_code=code),ensure_ascii=False,indent=2),encoding="utf8")
        self.report.setEnabled(True)
        self.rows=[]
        self.nextbtn.hide()
        self.action=None
        self.filter.clear()
        if key in NEXT and data.get("options" if key!="routes" else "candidate_lengths_mil"):
            self.rows=data.get("options") or [dict(net=n,new_mil=size) for n,size in data["candidate_lengths_mil"].items()]
            fill(self.results,["候选网络","线段 ID","长度 / mil","间距 / mil","电阻增量 / mΩ"],[
                [o["net"],o.get("segment"," ".join(o.get("segments",[]))),o.get("new_mil","—"),
                 o.get("gap_mil",o.get("min_trace_via_gap_mil","—")),o.get("electrical",{}).get("dc_delta_mohm","—")] for o in self.rows])
            self.say(f"{len(self.rows)} 个独立候选    ·    双击带入改版，尚未通过原生检查")
            self.results.selectRow(0)
            self.action="candidate"
        else:
            rows=[["任务",title],["执行状态",state]]
            summary=data.get("summary",{})
            if isinstance(summary,dict):
                for keyname,caption in [("pages","原理图页"),("pcb_parts","PCB 器件"),("matched_pins","匹配引脚"),("issues","一致性问题")]:
                    if keyname in summary:
                        rows.append([caption,summary[keyname]])
                if isinstance(summary.get("after"),dict):
                    after=summary["after"]
                    rows.extend([["原生 PCB 检查",after.get("pcb") or "无报项"],
                                 ["原理图检查",after.get("schematic") or "无报项"],
                                 ["保存后回读","一致" if after.get("unchanged_readback") else "请核查"]])
            if data.get("release_ready") is False:
                rows.append(["交付状态","工程候选，仍需人工复核"])
            electric=data.get("edits",{}).get("electrical") if isinstance(data.get("edits"),dict) else None
            if electric:
                rows.append(["新增垂直长度",f"{electric['added_vertical_mm']:.4f} mm"])
                if electric.get("dc_delta_mohm") is not None:
                    rows.append(["直流电阻增量",f"{electric['dc_delta_mohm']:.4f} mΩ（估算）"])
            if data.get("error"):
                rows.append(["原因",data["error"]])
            elif data:
                for name,value in data.items():
                    if name in ("networks","schematic","items","parts","design_files","options","paths","summary"):
                        continue
                    rows.append([name,json.dumps(value,ensure_ascii=False)[:500]])
            else:
                rows.append(["输出",text[:300]])
            fill(self.results,["项目","结果  ·  完整内容见详情"],rows)
            if code==0:
                if key in ("intent","request") and (self.run/"review/proposal.json").exists():
                    self.action="apply"
                elif key=="plan":
                    self.action="preflight"
                elif key=="preflight":
                    self.action="apply"
                elif key in WRITES:
                    self.action="open"
        if self.action:
            self.nextbtn.setText(dict(candidate="带入改版",apply="转到执行",preflight="转到预检",open="加载副本")[self.action])
            self.nextbtn.show()
        self.tabs.setCurrentIndex(4)
        if code not in (0,1) or data.get("error"):
            self.tabs.setCurrentIndex(5)

    def use_result(self,r,c=0):
        if not self.rows or self.proc:
            return
        o=self.rows[r]
        params=dict(self.params)
        params.update(net=o["net"],nets=o["net"],ids=o.get("segment"," ".join(o.get("segments",[]))),auto=True)
        self.switch(NEXT[self.task],params)
        self.net.setCurrentIndex(self.net.findData(o["net"]))
        self.tabs.setCurrentIndex(0)
        self.say("已带入 "+o["net"]+"    ·    请核对参数后生成副本")

    def follow(self):
        if self.proc:
            return
        if self.action=="candidate":
            r=self.results.currentRow()
            if r>=0 and not self.results.isRowHidden(r):
                self.use_result(r)
            else:
                self.tabs.setCurrentIndex(4)
        elif self.action=="open":
            self.load(next((self.run/"project").glob("*.eprj3"),None))
        else:
            path=self.run/"review/proposal.json" if self.task in ("request","intent") else self.result_file if self.task=="plan" else self.params["proposal"]
            self.switch(self.action,dict(proposal=str(path),preview=False))

    def view_report(self):
        review=self.run/"review/review.html"
        reports=sorted((self.run/"project").glob("design-review*.json"),key=lambda p:p.stat().st_mtime)
        open_path(review if review.exists() else reports[-1] if reports and self.task in DESIGN else self.result_file)

    def history(self):
        if not self.output.exists():
            self.say("还没有任务记录，运行后将保存在 "+str(self.output))
            return
        from PyQt6.QtWidgets import QDialog
        dlg=QDialog(self)
        dlg.setWindowTitle("任务记录   ·   双击打开任务目录")
        dlg.resize(810,480)
        l=QVBoxLayout(dlg)
        t=table()
        l.addWidget(t)
        rows=[]
        paths=[]
        for f in sorted(self.output.glob("*/task.json"),reverse=True):
            try:
                d=json.loads(f.read_text(encoding="utf8"))
                rows.append([f.parent.name[:15],d["title"],d["state"],Path(d["index"]).stem])
                paths.append(f.parent)
            except (ValueError,OSError,KeyError,TypeError):
                continue
        fill(t,["时间","任务","状态","工程"],rows)
        t.cellDoubleClicked.connect(lambda r,c:open_path(paths[r]))
        l.addWidget(button("打开输出目录",lambda:open_path(self.output)))
        dlg.exec()

    def closeEvent(self,event):
        if self.proc:
            self.say("任务仍在运行。为保护工程，请等任务结束再关闭。")
            event.ignore()
        else:
            event.accept()


def main():
    app=QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    w=Window()
    w.show()
    if len(sys.argv)>1:
        w.load(sys.argv[1])
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
