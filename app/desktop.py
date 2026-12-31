"""EasyECO desktop. Qt is needed only by the client, never by the CLI."""
import task_feedback as feedback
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
    QTreeWidget,QTreeWidgetItem,QGraphicsView,QGraphicsScene,QFrame,QStackedWidget,QProgressBar,
    QMenu,QSizePolicy,QGridLayout,QDialogButtonBox)
from desktop_tasks import ROOT,TASKS,GROUPS,DEFAULTS,LABELS,FLAGS,FILES,HINTS,NEXT,WRITES,build,shortcut
from desktop_tasks import words,FULL_ROUTE_MODES,skill_measurements
from full_route_intent import api_config_hash
from project_input import PROJECT_FILTER,CONVERTIBLE,possible_input,saved_project,import_parent
from output_paths import plan_output,normalized_source,recover_origin,allowed_destination
PCB_ONLY_TASKS={"inspect","doctor","replay"}
BLANK_PCB_TASKS={"doctor","replay"}
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainterPath
from PyQt6.QtWidgets import QInputDialog,QDialog
from region_graphics import AreaItem,compiled_path,meta_text,style as area_style,TITLES as AREA_TITLES,COLORS as AREA_COLORS
from pcb_visual import copper_layer as is_copper_layer
from pcb_visual_graphics import (copper_color,SILK as SILK_COLORS,instance_transform,pad_shape,hole_shape,
    text_path,geometry_path,ink_style)

from workbench_ui import stylesheet,PALETTES,STAGES,STAGE_TEXT,issue_text,coord,ensure_system_fonts
STYLE=stylesheet("light")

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


class ProjectSelector(Selector):
    def initStyleOption(self,option):
        super().initStyleOption(option)
        path=self.currentData()
        if path:
            revision=self.itemText(self.currentIndex()).split(" · ")
            option.currentText=Path(path).name
            if len(revision)>1 and revision[1].startswith("设计版本 "):
                option.currentText+="   ·   "+revision[1]

class BoardTools(QWidget):
    def resizeEvent(self,event):
        super().resizeEvent(event)
        layout=self.layout()
        layout.setDirection(QHBoxLayout.Direction.LeftToRight if self.width()>=870 else QHBoxLayout.Direction.TopToBottom)

class _BoardBase(QGraphicsView):
    ROLE = int(Qt.ItemDataRole.UserRole)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#0b1522"))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.on_pick = None
        self.press_pos = None
        self.dragged = False
        self.pick_items = []
        self.area_mode=False
        self.area_items=[]
        self.area_cache={}
        self.area_data=None
        self.area_highlight_key=None
        self.visible_area_ids=set()
        self.full_data=None
        self.full_cache={}

    def wheelEvent(self,e):
        factor=1.18 if e.angleDelta().y()>0 else 1/1.18
        if 0.001<abs(self.transform().m11())*factor<100:
            self.scale(factor,factor)

    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:
            self.press_pos=e.position().toPoint()
            self.dragged=False
        super().mousePressEvent(e)

    def mouseMoveEvent(self,e):
        if self.press_pos is not None and (e.position().toPoint()-self.press_pos).manhattanLength()>=5:
            self.dragged=True
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self,e):
        pos=e.position().toPoint()
        clicked=(e.button()==Qt.MouseButton.LeftButton and self.press_pos is not None
                 and not self.dragged and (pos-self.press_pos).manhattanLength()<5)
        self.press_pos=None
        super().mouseReleaseEvent(e)
        if clicked and self.on_pick:
            self.on_pick(self.hit_objects(pos))

    def fit(self):
        if self.scene().items():
            self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

    def mark(self,item,data):
        item.setData(self.ROLE,data)
        self.pick_items.append((item,QPen(item.pen())))

    def hit_objects(self,pos):
        # Only check exact shapes AFTER excluding the wrong pick category.
        # Huge plane overlays must not perform expensive shape tests or obscure
        # normal component/pad/trace clicks.
        from PyQt6.QtCore import QRect
        rect=QRect(pos.x()-4,pos.y()-4,9,9)
        polygon=self.mapToScene(rect)
        role=self.AREA_ROLE if self.area_mode else self.ROLE
        selected=[]
        for item in self.items(rect,Qt.ItemSelectionMode.IntersectsItemBoundingRect):
            meta=item.data(role)
            if not meta:
                continue
            probe=QPainterPath()
            probe.addPolygon(item.mapFromScene(polygon))
            probe.closeSubpath()
            if item.shape().intersects(probe) or item.shape().contains(probe.currentPosition()):
                selected.append(meta)
        return selected

    def highlight(self,predicate):
        live=[]
        for item,base in self.pick_items:
            try:
                if item.scene() is not self.scene():
                    continue
                pen=QPen(base)
                if predicate(item.data(self.ROLE)):
                    pen.setColor(QColor("#fff36b"))
                    pen.setStyle(Qt.PenStyle.SolidLine)
                    pen.setWidthF(max(base.widthF(),2.0))
                item.setPen(pen)
                live.append((item,base))
            except RuntimeError:
                continue  # old graphics item was destroyed by an intervening reload
        self.pick_items=live

    AREA_ROLE=ROLE+1

    def draw_regions(self,data,layer,net,area_flags):
        rd=data.get("regions",{})
        if self.area_data is not data:
            self.area_data=data
            self.area_cache={}
        self.area_items=[]
        self.visible_area_ids=set()
        for outline in rd.get("outlines",[]):
            key=("board",outline["id"])
            if key not in self.area_cache:
                self.area_cache[key]=compiled_path([outline["commands"]])
            path=self.area_cache[key]
            # Board outline is neutral substrate, never a copper object.
            brush=QBrush(QColor("#123140")) if len(rd["outlines"])==1 else QBrush(Qt.BrushStyle.NoBrush)
            outline_pen=QPen(QColor("#9ed4f6"),2)
            outline_pen.setCosmetic(True)
            self.scene().addPath(path,outline_pen,brush).setZValue(-3)
        for obj in rd.get("objects",[]):
            cat=obj["category"]
            if not area_flags.get(cat,True):
                continue
            if layer and obj.get("layer") not in (layer,12):
                continue
            # A keepout is a restriction, not a net; preserve it during net filtering.
            if net and cat!="keepout" and net!=obj.get("net") and net not in obj.get("networks",[]):
                continue
            meta={k:v for k,v in obj.items() if k!="groups"}
            for index,group in enumerate(obj["groups"]):
                key=(cat,obj["id"],index)
                if key not in self.area_cache:
                    self.area_cache[key]=compiled_path(group["paths"])
                path=self.area_cache[key]
                tint=copper_color(obj.get("layer")) if data.get("visual") and cat=="cached" else None
                pen,brush,filled,hit_width,z=area_style(cat,group["mode"],group["width"],not layer,tint)
                item=AreaItem(path,pen,brush,filled,hit_width)
                item.setData(self.AREA_ROLE,meta)
                item.setToolTip(meta_text(meta))
                item.setZValue(z)
                self.scene().addItem(item)
                self.area_items.append((item,QPen(pen)))
                self.visible_area_ids.add((cat,obj["id"]))

    def highlight_area(self,selected):
        if selected==self.area_highlight_key:
            return
        self.area_highlight_key=selected
        live=[]
        for item,base in self.area_items:
            try:
                if item.scene() is not self.scene():
                    continue
                meta=item.data(self.AREA_ROLE)
                pen=QPen(base)
                if selected and (meta["category"],meta["id"])==selected:
                    pen.setColor(QColor("#fff36b"))
                    pen.setStyle(Qt.PenStyle.SolidLine)
                    pen.setWidthF(max(base.widthF(),3.0))
                item.setPen(pen)
                live.append((item,base))
            except RuntimeError:
                continue
        self.area_items=live

    def visual_path(self,key,build):
        if key not in self.full_cache:
            self.full_cache[key]=build()
        return self.full_cache[key]

    def set_bottom_view(self,enabled):
        center=self.mapToScene(self.viewport().rect().center())
        if (self.transform().m11()<0)!=bool(enabled):
            self.scale(-1,1)
            self.centerOn(center)

    def draw_full(self,data,layer,net):
        visual=data["visual"];scene=self.scene()
        if self.full_data is not data:
            self.full_data=data;self.full_cache={}
        parts=data["parts"]
        def side_visible(z):
            return not layer or z==layer or z==3 and layer==1 or z==4 and layer==2
        def face_visible(z):
            return not layer or layer==z
        def copper_visible(z):
            return (not layer or layer==z or z==12 and is_copper_layer(layer))
        def active_part(ref):
            return not net or net in parts.get(ref,{}).get("pins",{}).values()
        def add_vector(v,key,physical_layer,part=None,ref=None):
            cat=v["category"]
            if cat=="silk" and not side_visible(physical_layer):return False
            if cat in ("body","mark") and not face_visible(physical_layer):return False
            if cat=="copper" and not copper_visible(physical_layer):return False
            if cat=="hole" and layer and not is_copper_layer(layer):return False
            path=self.visual_path(key,lambda:geometry_path(v))
            if part:path=instance_transform(part).map(path)
            active=active_part(ref) if ref else not net or not v.get("net") or v["net"]==net
            pen,brush,filled,width,z=ink_style(v,physical_layer,active)
            # A closed, authentic package outline may be clicked inside as a
            # component hit target; never draw any inferred solid body.
            pick_fill=filled or cat=="body" and any(
                ops[0][0] in ("R","CIRCLE") or ops[-1][0]=="Z" or
                (ops[0][0]=="M" and ops[-1][0]=="L" and ops[0][1:]==ops[-1][1:])
                for ops in v["paths"])
            item=AreaItem(path,pen,brush,pick_fill,width)
            item.setZValue(z);scene.addItem(item)
            if ref and cat in ("silk","body","mark"):
                item.setToolTip(ref+" · 原生封装 "+v["source_type"]+" "+str(v["id"]))
                if active:self.mark(item,dict(kind="part",ref=ref,layer=part["layerId"]))
            elif cat=="copper":
                item.setToolTip(f"{v['source_type']} · {v.get('net') or '未知网'} · L{physical_layer} · ID {v['id']}")
                if active:self.mark(item,dict(kind="arc" if v["source_type"]=="ARC" else "copper",net=v.get("net",""),layer=physical_layer,id=v["id"]))
            return True
        def add_text(o,key,physical_layer,part=None,ref=None):
            if not side_visible(physical_layer):return False
            # Board layer-4 has intrinsic physical mirror (native exporter R4
            # physical-bottom evidence). For library strings, component mirror
            # applies after the local layer's native reflection.
            bottom=o["layer"]==4
            path=self.visual_path(key,lambda:text_path(o,physical_bottom=bottom))
            if part:path=instance_transform(part).map(path)
            if path.isEmpty():
                if o["text"].strip():self.font_omitted.append((o["id"],o["text"]))
                return False
            color=QColor(SILK_COLORS.get(physical_layer,"#ffda4e"))
            if ref and not active_part(ref):color=QColor("#8a7954")
            item=scene.addPath(path,QPen(Qt.PenStyle.NoPen),QBrush(color))
            item.setZValue(4.2);item.setToolTip(o["text"]+" · "+o["origin"]+" · "+str(o["id"]))
            if ref and active_part(ref):
                self.mark(item,dict(kind="part",ref=ref,layer=parts[ref]["layerId"]))
            return True
        # Actual routed lines: all editable trace IDs retain existing metadata.
        for x,y,u,v,w,z,n,i in data.get("paths",[]):
            if not is_copper_layer(z) or not copper_visible(z):continue
            color=copper_color(z)
            if net:color=QColor("#ffcf61" if n==net else "#405063")
            item=scene.addLine(x,-y,u,-v,QPen(color,w,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            item.setToolTip(f"{n} · L{z} · {w} mil · {i}")
            if not net or n==net:self.mark(item,dict(kind="trace",net=n,layer=z,id=i))
            if n==net and net:item.setZValue(2)
        for v in visual["board_graphics"]:
            add_vector(v,("pcb",v["source_type"],v["id"]),v["layer"])
        for ref,part in parts.items():
            uuid=visual.get("footprint_bindings",{}).get(ref,part.get("footprint"))
            drawn=False
            for v in visual["footprints"].get(uuid,[]):
                z=v["layer"]
                if z in (3,4) and part["layerId"]==2:z=7-z
                elif z in (48,49):z=part["layerId"]
                if v["kind"]=="text":
                    drawn=add_text(v,("fp",uuid,v["source_type"],v["id"]),z,part,ref) or drawn
                else:
                    drawn=add_vector(v,("fp",uuid,v["source_type"],v["id"]),z,part,ref) or drawn
            # No made-up body or silkscreen; an explicit tiny center marker is
            # retained only when the native footprint itself is unresolved.
            if ref in visual.get("missing_footprints",[]) and face_visible(part["layerId"]):
                x,y=part["x"],-part["y"]
                color=QColor("#c2a66e")
                marker=scene.addEllipse(x-6,y-6,12,12,QPen(color,1,Qt.PenStyle.DashLine))
                marker.setToolTip(ref+" · 缺失封装几何，仅位置标记")
                if active_part(ref):self.mark(marker,dict(kind="part",ref=ref,layer=part["layerId"]))
        for o in visual["texts"]:
            add_text(o,("pcb-text",o["source_type"],o["id"]),o["layer"],ref=o.get("ref"))
        # True copper pads, including native polygon shapes and standalone pads;
        # the hole is a separate real drill silhouette instead of a solid pad.
        for d in visual["pads"]:
            z=d["layer"]
            if not copper_visible(z):continue
            key=("pad",d.get("ref"),d["id"])
            outer=self.visual_path(key+("outer",),lambda:pad_shape(d))
            hole=self.visual_path(key+("hole",),lambda:hole_shape(d))
            if d.get("instance"):
                tr=instance_transform(d["instance"]);outer=tr.map(outer);hole=tr.map(hole)
            color=QColor("#e6b67a") if z==12 else copper_color(z).lighter(135)
            active=not net or d["net"]==net
            if not active:color=QColor("#657789")
            meta=dict(kind="pad" if d["ref"] and d["pin"] else "board_pad",ref=d["ref"],
                      pin=d["pin"],net=d["net"],known=d["known"],layer=z,id=d["id"])
            if not outer.isEmpty() and (hole.isEmpty() or d["plated"]):
                path=outer.subtracted(hole) if not hole.isEmpty() else outer
                item=scene.addPath(path,QPen(Qt.PenStyle.NoPen),QBrush(color))
                item.setZValue(2)
                item.setToolTip(f"{d['ref'] or '独立焊盘'}.{d['pin']} · {d['net'] or '未知/未标网络'}")
                if active:self.mark(item,meta)
            if not hole.isEmpty():
                item=scene.addPath(hole,QPen(Qt.PenStyle.NoPen),QBrush(QColor("#07131e")))
                item.setZValue(5)
                item.setToolTip("原生钻孔 "+(d["ref"]+"."+d["pin"] if d["ref"] else "独立孔"))
                if active:self.mark(item,meta if d["plated"] else dict(kind="board_pad",ref=d["ref"],pin="",net="",known=False,layer=z,id=d["id"]))
        for d in visual["vias"]:
            if layer and not is_copper_layer(layer):continue
            x,y=d["x"],-d["y"];size=d["diameter"];h=d["hole"]
            active=not net or d["net"]==net
            if layer not in d.get("unused_layers",[]):
                color=QColor("#cba875" if active else "#657789")
                p=QPainterPath();p.addEllipse(QRectF(x-size/2,y-size/2,size,size))
                hp=QPainterPath();hp.addEllipse(QRectF(x-h/2,y-h/2,h,h))
                item=scene.addPath(p.subtracted(hp),QPen(Qt.PenStyle.NoPen),QBrush(color));item.setZValue(2)
                if active:self.mark(item,dict(kind="via",net=d["net"],id=d["id"],layer=12))
            item=scene.addEllipse(x-h/2,y-h/2,h,h,QPen(Qt.PenStyle.NoPen),QBrush(QColor("#07131e")))
            item.setZValue(5);item.setToolTip("原生过孔 "+str(d["id"])+" · "+d["net"])
            if active and layer not in d.get("unused_layers",[]):self.mark(item,dict(kind="via",net=d["net"],id=d["id"],layer=12))

    def draw(self,data,layer,net,area_flags=None,fit_view=True):
        center=self.mapToScene(self.viewport().rect().center())
        scene=self.scene()
        self.pick_items=[]
        self.font_omitted=[]
        self.area_items=[]
        self.area_highlight_key=None
        scene.clear()
        if data.get("outline") and not data.get("regions"):
            x,y,w,h=data["outline"]
            scene.addRect(x,-y,w,h,QPen(QColor("#688ca1"),3),QBrush(QColor("#123140"))).setZValue(-3)
            if max(w,h)<50000:
                for j in range(100,int(w),100):
                    scene.addLine(x+j,-y,x+j,h-y,QPen(QColor("#193c49"),1)).setZValue(-2)
                for j in range(100,int(h),100):
                    scene.addLine(x,j-y,w+x,j-y,QPen(QColor("#193c49"),1)).setZValue(-2)
        self.draw_regions(data,layer,net,area_flags or {})
        if data.get("visual") is not None:
            self.draw_full(data,layer,net)
        else:
            for x,y,u,v,w,z,n,i in data.get("paths",[]):
                if layer and layer!=z:
                    continue
                color={1:"#49d3ae",2:"#60aaff",15:"#cb95f7",16:"#ff9973"}.get(z,"#96b1cc")
                if net:
                    color="#ffce5d" if n==net else "#2b4757"
                item=scene.addLine(x,-y,u,-v,QPen(QColor(color),w))
                item.setToolTip(f"{n}    L{z}    {w} mil    {i}")
                # A dimmed other network in a filtered view remains context, not a pick target.
                if not net or n==net:
                    self.mark(item,dict(kind="trace",net=n,layer=z,id=i))
                if n==net and net:
                    item.setZValue(2)
            for idx,(x,y,d,n) in enumerate(data.get("vias",[])):
                if not (data.get("via_pickable",[]) and data["via_pickable"][idx]):
                    continue   # Blind/buried/unspecified via layer geometry is unsupported
                item=scene.addEllipse(x-d/2,-y-d/2,d,d,QPen(QColor("#d2ac72"),3),QBrush(QColor("#102738")))
                item.setToolTip(n or "未知网络")
                if not net or n==net:
                    self.mark(item,dict(kind="via",net=n,id=idx,layer=12))
            for idx,(x,y,w,h,angle,shape,pin,n,z) in enumerate(data.get("pads",[])):
                if layer and z not in (layer,12):
                    continue
                color=QColor("#efc488" if not net or n==net else "#40596a")
                if shape=="OVAL":
                    path=QPainterPath()
                    radius=min(w,h)/2
                    path.addRoundedRect(QRectF(-w/2,-h/2,w,h),radius,radius,Qt.SizeMode.AbsoluteSize)
                    pad=scene.addPath(path,QPen(color,1),QBrush(color))
                else:
                    draw=scene.addEllipse if shape=="ELLIPSE" else scene.addRect
                    pad=draw(-w/2,-h/2,w,h,QPen(color,1),QBrush(color))
                pad.setPos(x,-y)
                pad.setRotation(-angle)
                pad.setToolTip(f"{pin}   {n or '未知/未标网络'}")
                pad.setZValue(2)
                if data.get("pad_picks") and (not net or n==net):
                    self.mark(pad,data["pad_picks"][idx])
            for ref,o in data.get("parts",{}).items():
                z=o.get("layerId")
                if layer and layer!=z:
                    continue
                x,y=o["x"],-o["y"]
                active=not net or net in o["pins"].values()
                color=QColor("#ffca62" if active else "#57717e")
                marker=scene.addRect(x-9,y-9,18,18,QPen(color,2),QBrush(color))
                marker.setToolTip(ref)
                text=scene.addSimpleText(ref,QFont("Segoe UI",24,QFont.Weight.Bold))
                text.setBrush(QColor("#ffffff" if active else "#71919e"))
                text.setPos(x+12,y-30)
                text.setZValue(3)
                if active:
                    meta=dict(kind="part",ref=ref,layer=z)
                    self.mark(marker,meta)
                    self.mark(text,meta)
        self.setSceneRect(scene.itemsBoundingRect().adjusted(-55,-55,55,55))
        if fit_view:
            QTimer.singleShot(0,self.fit)
        else:
            self.centerOn(center)


from canvas_interaction import CanvasInteractionMixin

class Board(CanvasInteractionMixin,_BoardBase):
    pass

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


GEOMETRY_TASKS={"global_place","global_route","place","route","width","reroute","slide","bridge"}


class ChangePreview(QDialog):
    def __init__(self,parent,key,data,run):
        super().__init__(parent)
        self.setWindowTitle(TASKS[key][1]+" · 变更预览")
        available=(parent.screen() if parent is not None else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(1230,max(620,available.width()-36)),min(760,max(440,available.height()-48)))
        layout=QVBoxLayout(self)
        a,b=data["before"],data["after"]
        edits=data["edits"]
        moves={r:v for r,v in edits.get("moves",{}).items() if any(v)}
        old,new=({tuple(p) for p in d["paths"]} for d in (a,b))
        changed=old^new
        if not moves and not changed and not ("plans" in edits or "completed" in edits):
            raise ValueError("没有可显示的几何变化，请检查网络、线宽或位号。")
        details="目标  "+"  ".join(data["targets"])
        if "plans" in edits:
            details=f"EasyECO 摆位  ·  PCB skill 通道检查    可移动 {edits['eligible']}    已移动 {len(moves)}    保留 {len(edits['fixed'])}"
            if not moves:data["warning"]="没有找到更短的可行方案，保留原位置。 "+data.get("warning","")
            details+=f"    网络包围盒半周长合计  {edits['before_mil']:g} → {edits['after_mil']:g} mil"
            if 0<len(moves)<=6:details+="\n位移 (ΔX, ΔY) mil    "+"    ".join(f"{r} ({x:+.2f}, {y:+.2f})" for r,(x,y) in moves.items())
        else:
            details+=f"    涉及线段  {len(old-new)} → {len(new-old)}    新增过孔  {len(b['vias'])-len(a['vias'])}"
            if key=="width":
                details+="    线宽  "+", ".join(f"{v:g}" for v in sorted({p[4] for p in old-new}))+f" → {edits['width_mil']:g} mil"
        extra=""
        if "completed" in edits:
            details=f"{edits['engine']}  ·  PCB skill 连通复核    完成 {len(edits['completed'])} / {edits['total']} 网    新增 {edits['segments']} 段    过孔 {edits['via_count']}    间距问题 {edits['clearance_hits']}    已修直角 {edits['trimmed']}    剩余 {edits['right_angles']}"
            extra="未完成或隔离  "+"  ".join(edits["failed"])+f"    已恢复设定线宽 {edits['restored_widths']} 段    直角按同层两段连接统计，不含分支与过孔。\n已试通  "+"  ".join(edits["completed"])
        if "plans" in edits:
            extra="候选半周长 (mil)  "+" / ".join(map(str,edits["plans"]))+("    保留  "+" ".join(edits["fixed"]) if edits["fixed"] else "")+"\n移动  "+" ".join(moves)
        reference=edits.get("reference")
        if reference:
            width,height=edits["board_mm"]
            frame=("自动板框" if edits["frame"] else "已有板框")+f"  {width:g} × {height:g} mm"
            if edits["frame"]:frame+=f"   边距 {edits['edge_mm']:g} mm"
            pages="、".join(Path(x["page"]).stem for x in reference["drawings"])
            details=frame+f"    原理图 {pages}  ·  PCB 对应 {reference['matched']}/{len(a['parts'])} 个位号    "+("已核对" if reference["passed"] else "引脚核对未通过")+"\n"+details
            extra="\n".join(reference["conflicts"]+[extra]+[k+"  "+" ".join(v) for k,v in reference["groups"].items()])
        policy=edits.get("ai_policy")
        if policy:
            details="AI · "+policy["model"]+"    "+details.replace("EasyECO 摆位","AI 分组与定位")
            rows=[f"方案 {c.get('index',i)+1}  {c['name']}  半周长 {c['hpwl_mm']:.2f} mm  出口偏窄 {len(c['narrow'])}" for i,c in enumerate(edits.get("metrics",[]))]
            failures=policy.get("candidate_failures") or edits.get("candidate_failures",[])
            rows.extend(f"方案 {c['index']+1}  {c.get('name','')}  未通过本地候选评估：{c['reason']}" for c in failures)
            extra="\n".join([policy["plan"]["reason"],"方案复核  "+policy["review"]["note"],*(["布线复核  "+policy["audit"]["note"]] if "audit" in policy else []),*rows,extra])
        elif reference:details="离线试算  ·  "+details
        if "study_matches" in edits:
            rows=[f"样板统计匹配 {len(edits['study_matches'])} 网，仅作提示，未核对原图"]
            pairs=edits.get("pin_pairs",[])
            rows.append("装配净距、实铜回流、Gerber 与原生 DRC 尚未验收")
            rows.append(f"逐脚关联 {len(pairs)} 对，按焊盘中心直线距离复查")
            rows.extend(f"{p['role']}  {p['ref']}.{p['pin']} → {p['anchor']}.{p['target']}   {p['mm']} mm    参考分档 {p.get('reference_mm') or '—'} mm" for p in sorted(pairs,key=lambda p:-p["mm"]))
            if edits.get("rounds"):
                rows.append(f"试布 {len(edits['rounds'])} 轮，选第 {edits['selected_round']} 轮")
                for i,c in enumerate(edits["rounds"],1):
                    rows.append(f"第 {i} 轮 "+(c["error"] if "error" in c else f"未通 {c['failed']} 网，间距 {c['clearance']}，过孔 {c['vias']}，直角 {c['corners']}，线长 {c['mm']} mm，板框 {c['board_mm']} mm"))
                    if c.get("review"):rows.append("图像复核 "+c["review"])
            for spot in edits.get("conflicts_mm",[]):
                rows.append(f"间距复查 {spot['objects']}  {spot['xy_mm']} mm")
            for c in edits.get("study_review",[]):
                if c["review"]:rows.append(f"建议复查 {c['net']}，线长 {c['length_mm']} mm，过孔 {c['vias']}，样板分档 {c['reference_mm']} mm / {c['reference_vias']} 孔")
            extra="\n".join(rows+edits.get("local_maps",[])+[extra])
        summary=label(details)
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        if extra:
            log=QPlainTextEdit(extra)
            log.setReadOnly(True)
            log.setFixedHeight(134 if policy or "study_matches" in edits else 66)
            layout.addWidget(log)
        row,panels=box(True)
        if reference:
            tabs=QTabWidget()
            layout.addWidget(tabs,1)
            tabs.addTab(row,"PCB 前后对比")
            sheet_views=[]
            for sheet in reference["drawings"]:
                sch=Board()
                sheet_views.append(sch)
                tabs.addTab(sch,"原理图连接简图 · "+sheet["page"])
                scene=sch.scene()
                for x,y,u,v in sheet["lines"]:
                    scene.addLine(x,-y,u,-v,QPen(QColor("#46c8b3"),1))
                for x,y,u,v in sheet["strokes"]:
                    scene.addLine(x,-y,u,-v,QPen(QColor("#9bbce8"),1.2))
                for r,x,y,_ in sheet["nodes"]:
                    text=scene.addSimpleText(r)
                    text.setBrush(QBrush(QColor("#ffdf72")))
                    text.setScale(.75)
                    text.setPos(x+6,-y-16)
                    text.setToolTip(r+"   "+str(a["parts"][r]["pins"]))
                sch.setSceneRect(scene.itemsBoundingRect().adjusted(-20,-20,20,20))
            if edits.get("local_maps") and not policy and ROOT.joinpath("study_private.py").is_file():
                from study_private import allowed_views
                choices=list(allowed_views(edits["local_maps"]))
                if choices:
                    panel,stack=box()
                    picker=QComboBox()
                    for title,path in choices:picker.addItem(title,str(path))
                    stack.addWidget(picker)
                    view=Board()
                    sheet_views.append(view)
                    stack.addWidget(view,1)
                    def load_reference(view=view,picker=picker):
                        from PyQt6.QtGui import QImageReader
                        from PyQt6.QtCore import QSize
                        reader=QImageReader(picker.currentData())
                        size=reader.size()
                        if max(size.width(),size.height())>2400:
                            reader.setScaledSize(size.scaled(QSize(2400,2400),Qt.AspectRatioMode.KeepAspectRatio))
                        image=reader.read()
                        view.scene().clear()
                        if image.isNull():view.scene().addSimpleText("本地图面无法读取")
                        else:view.scene().addPixmap(QPixmap.fromImage(image))
                        view.setSceneRect(view.scene().itemsBoundingRect())
                        view.fit()
                    picker.currentIndexChanged.connect(lambda _:load_reference())
                    page=tabs.addTab(panel,"本机样板图面")
                    tabs.currentChanged.connect(lambda i,idx=page:load_reference() if i==idx else None)
            tabs.currentChanged.connect(lambda i:QTimer.singleShot(0,sheet_views[i-1].fit) if 0<i<=len(sheet_views) else None)
        else:layout.addWidget(row,1)
        views=[]
        focus=QRectF()
        for x,y,u,v,w,*_ in changed:
            focus=focus.united(QRectF(min(x,u)-w,-max(y,v)-w,abs(x-u)+2*w,abs(y-v)+2*w))
        for title,d in (("修改前",a),("预计修改后",b)):
            col,stack=box()
            panels.addWidget(col,1)
            stack.addWidget(label(title+("    ·    "+("原始位置" if d is a else "按原理图分组  /  新板框")+"   独立缩放" if edits.get("compact") else "    ·    亮青色标出变化位置")))
            view=Board()
            views.append(view)
            stack.addWidget(view,1)
            view.draw(d,0,"",{})
            if edits.get("engine"):continue
            for x,y,u,v,w,*_ in (old-new if d is a else new-old):
                pen=QPen(QColor("#34f4e2"),w)
                if key=="global_route":
                    pen.setCosmetic(True)
                    pen.setWidthF(1.6)
                item=view.scene().addLine(x,-y,u,-v,pen)
                item.setZValue(6)
            if edits.get("compact"):continue
            for r in moves:
                part=d["parts"][r]
                x,y=part["x"],-part["y"]
                rect=QRectF(x-55,y-55,110,110)
                focus=focus.united(rect)
                view.scene().addEllipse(rect,QPen(QColor("#34f4e2"),3)).setZValue(6)
                if not any(t.get("text")==r for t in (d.get("visual") or {}).get("texts",[])):
                    name=view.scene().addSimpleText(r)
                    name.setBrush(QBrush(QColor("#34f4e2")))
                    name.setScale(2)
                    name.setPos(x-32,y-94)
                    name.setZValue(7)
        separate=bool(edits.get("compact"))
        original_rects=[v.sceneRect() for v in views]
        whole=views[0].sceneRect().united(views[1].sceneRect())
        if focus.isNull():focus=whole
        focus=focus.adjusted(-120,-120,120,120)
        for v in views:v.setSceneRect(whole.united(focus))
        def fit(rect):
            for v,own in zip(views,original_rects):
                v.fitInView(own if separate else rect,Qt.AspectRatioMode.KeepAspectRatio)
                if separate:v.scale(.94,.94)
        controls,bar=box(True)
        if not separate:bar.addWidget(button("定位变化",lambda:fit(focus)))
        def refit():
            if reference and tabs.currentIndex()>0:sheet_views[tabs.currentIndex()-1].fit()
            else:fit(whole)
        bar.addWidget(button("适合窗口",refit))
        if edits.get("engine"):
            layerbox=QComboBox()
            layerbox.addItems(["双层 · 红色顶层 / 蓝色底层","只看顶层","只看底层"])
            def redraw(layer):
                for view,d in zip(views,(a,b)):
                    view.draw(d,layer,"",{})
                fit(whole)
            layerbox.currentIndexChanged.connect(redraw)
            bar.addWidget(layerbox)
        bar.addStretch()
        bar.addWidget(button("返回调整",self.reject))
        confirm=button("验证并生成独立副本",self.accept,True)
        confirm.setAutoDefault(False)
        bar.addWidget(confirm)
        note=label("全层几何预览，未重铺铜，未做原生电气与设计规则检查。确认后才验证并输出，原工程保持不变。\n输出位置  "+str(run),"muted")
        note.setWordWrap(True)
        if data.get("warning"):
            confirm.setEnabled(False)
            confirm.setStyleSheet("background:#e5e9ee;color:#617082;border:1px solid #cad3db")
            note.setText(data["warning"])
            note.setStyleSheet("color:#ae4200;font-weight:bold")
        layout.addWidget(note)
        layout.addWidget(controls)
        self.initial_fit=lambda:fit(focus)

    def showEvent(self,event):
        super().showEvent(event)
        QTimer.singleShot(0,self.initial_fit)


DOT_FLOW_TIMEOUT_SECONDS=1800
DOT_AUTOMATIC=-1
DOT_GEOMETRY_TASKS={"place","route","global_place","global_route"}

def dot_budget(key,values):
    if (key not in DOT_GEOMETRY_TASKS or not values.get("_ai") or values.get("_ai_mode")!="dot"
            or values.get("_dot_until_minutes")!=DOT_AUTOMATIC or values.get("_dot_max_revisions",0)):
        raise ValueError("仅支持本次明确授权的 Dot 自动优化预览，请重新选择任务。")
    return 0,None

def dot_scope_text(key,values):
    dot_budget(key,values)
    sequence="规划 → 复核 → 试布审查" if key in ("route","global_route") else "规划 → 复核"
    return (f"Dot 自动优化预览 · 每轮{sequence}。不设总时长或轮数。仅处理本次工程和参数。"
            "复核通过、重复失败、输入变化、取消或单个回执等待超过 30 分钟时停止。"
            "需发送一次本流程指令。不会改原工程、发布或替代整板验收。是否开始？")

def dot_feedback_text(value):
    if not value:return ""
    if isinstance(value,str):return value[:2600]
    try:return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)[:2600]
    except (ValueError,TypeError):return str(value)[:2600]

DOT_STAGE_CN={"plan":"布局/布线规划","review":"独立方案复审","audit":"试布结果复核"}

class DotFlowDialog(QDialog):
    """One persistent preview window, not a sequence of approval dialogs."""
    def __init__(self,parent,flow):
        super().__init__(parent)
        self.owner=parent;self.flow=flow;self.closing=False;self.best_candidate=None
        self.setWindowTitle("EasyECO · Dot 协作预览")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        available=(parent.screen() if parent is not None else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(860,max(480,available.width()-36)),min(600,max(400,available.height()-48)))
        layout=QVBoxLayout(self)
        self.stage_label=QLabel("准备只读任务")
        self.stage_label.setObjectName("brand");layout.addWidget(self.stage_label)
        self.progress=QProgressBar();self.receipt_count=0
        self.progress.setRange(0,flow["count"] if flow["count"] is not None else 0)
        self.progress.setValue(0);self.progress.setFormat("已校验回执 %v / %m（不等于电气验收）")
        layout.addWidget(self.progress)
        self.receipt_label=QLabel("已校验回执 0（不设任务总数，不等于电气验收）")
        self.receipt_label.setVisible(flow["count"] is None);layout.addWidget(self.receipt_label)
        self.status_label=QLabel("正在读取工程、PCB Skill 和任务约束。")
        self.status_label.setWordWrap(True);layout.addWidget(self.status_label)
        scope=("独立副本完整 Skill 自动优化至实际验收或阻塞，未通过的候选不放行。" if flow.get("full_skill") else "自动优化至预览复核通过或出现阻塞。")+"每次回执最多等待 30 分钟。"
        guide=QLabel(scope+" 复制整个流程指令发给已有 Dot，它可监测同一个绑定工作流。EasyECO 仅本地等待和复算，不自动发送、不改源工程。")
        guide.setWordWrap(True);layout.addWidget(guide)
        self.command=QPlainTextEdit();self.command.setReadOnly(True);self.command.setPlaceholderText("等待本地请求生成…")
        layout.addWidget(self.command,1)
        self.feedback=QPlainTextEdit();self.feedback.setReadOnly(True)
        self.feedback.setAccessibleName("真实返工反馈与待复核候选")
        self.feedback.setMaximumHeight(112);self.feedback.hide()
        layout.addWidget(self.feedback)
        self.best_btn=QPushButton("只读查看最佳待复核候选")
        self.best_btn.clicked.connect(self.open_best)
        self.best_btn.hide();layout.addWidget(self.best_btn)
        self.paths=QLabel("尚未生成请求文件。")
        self.paths.setWordWrap(True);self.paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_scroll=QScrollArea();self.path_scroll.setWidgetResizable(True);self.path_scroll.setWidget(self.paths)
        self.path_scroll.setMinimumHeight(60);self.path_scroll.setMaximumHeight(105)
        layout.addWidget(self.path_scroll)
        self.deadline=QLabel("等待当前阶段回执，随时可以取消。")
        self.deadline.setWordWrap(True);layout.addWidget(self.deadline)
        bar=QGridLayout();layout.addLayout(bar)
        self.copy_all_btn=QPushButton("复制整个流程指令");self.copy_all_btn.setObjectName("primary")
        self.copy_all_btn.clicked.connect(lambda _:self.copy_workflow());bar.addWidget(self.copy_all_btn,0,0,1,2)
        self.copy_btn=QPushButton("复制当前阶段指令")
        self.copy_btn.clicked.connect(lambda _:QApplication.clipboard().setText(self.command.toPlainText()));bar.addWidget(self.copy_btn,0,2)
        self.folder_btn=QPushButton("打开任务目录");self.folder_btn.clicked.connect(self.open_task);bar.addWidget(self.folder_btn,1,0)
        self.retry_btn=QPushButton("手动重试回执");self.retry_btn.clicked.connect(lambda _:self.owner.retry_dot_flow());bar.addWidget(self.retry_btn,1,1)
        self.cancel_btn=QPushButton("取消本地预览");self.cancel_btn.clicked.connect(lambda _:self.owner.cancel_dot_flow());bar.addWidget(self.cancel_btn,1,2)
        for b in (self.copy_all_btn,self.copy_btn,self.folder_btn,self.retry_btn):b.setEnabled(False)
        self.workflow_command="";self.task_path=None

    def copy_workflow(self):
        if self.workflow_command:
            QApplication.clipboard().setText(self.workflow_command)
            self.status_label.setText("已复制本次有界流程指令；粘贴发送给当前 Dot。等待回执中，不自动发送。")

    def open_task(self):
        if self.task_path and self.task_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.task_path.parent)))

    def set_pending(self,data):
        stage=data["stage"];position=data.get("position",1);count=data.get("count",self.flow["count"])
        ordinal=f"第 {position} 项" if count is None else f"{position}/{count}"
        self.stage_label.setText(f"{ordinal}  {DOT_STAGE_CN.get(stage,stage)}"+self.round_label(data))
        if data.get("feedback"):self.set_feedback("上轮真实反馈",data["feedback"])
        self.update_receipts(max(0,position-1),count)
        self.command.setPlainText(data.get("command",""))
        self.workflow_command=data.get("workflow_command","")
        self.task_path=Path(data["request_path"])
        self.paths.setText("请求："+data["request_path"]+"\n回执："+data["response_path"]+
                           ("\n流程记录："+data.get("workflow_path","") if data.get("workflow_path") else ""))
        self.deadline.setText("当前回执等待至 UTC "+str(data.get("expires_utc",""))+"；取消或到期停止。")
        exists=Path(data.get("response_path","")).is_file()
        self.status_label.setText("检测到回执文件；正在等待稳定并执行本地合法性校验。" if exists else
                                  "等待当前 Dot 保存回执。回执校验通过后，本窗口自动进入下一阶段。")
        self.copy_all_btn.setEnabled(bool(self.workflow_command))
        self.copy_btn.setEnabled(bool(self.command.toPlainText()))
        self.folder_btn.setEnabled(self.task_path.is_file());self.retry_btn.setEnabled(False)

    def update_receipts(self,position,count):
        if count is None:
            self.receipt_count=max(self.receipt_count,position)
            self.progress.setRange(0,0)
            self.receipt_label.setText(f"已校验回执 {self.receipt_count}（不设任务总数，不等于电气验收）")
            self.receipt_label.show()
        else:
            self.progress.setRange(0,count);self.progress.setValue(position)

    def round_label(self,data):
        maximum=data.get("max_rounds",None if self.flow.get("until_minutes") else self.flow.get("max_revisions",0)+1)
        round_no=data.get("round",self.flow.get("round",1))
        if maximum is None:return f"  ·  第 {round_no} 轮"
        if maximum<=1:return ""
        return f"  ·  第 {round_no} / {maximum} 轮"

    def set_feedback(self,title,value):
        text=dot_feedback_text(value)
        if text:
            self.feedback.setPlainText(title+"：\n"+text)
            self.feedback.show()

    def set_rework(self,data):
        self.stage_label.setText("准备按复核反馈自动返工"+self.round_label(data))
        self.status_label.setText(str(data.get("detail","独立复核未通过；开始本地有界返工。")))
        self.set_feedback("上轮真实反馈",data.get("feedback") or data.get("detail"))
        self.copy_btn.setEnabled(False);self.retry_btn.setEnabled(False);self.copy_all_btn.setEnabled(False)

    def set_accepted(self,data):
        self.update_receipts(data.get("position",0),data.get("count",self.flow["count"]))
        self.status_label.setText(data.get("detail","已校验回执，继续本地计算。"))
        self.copy_btn.setEnabled(False);self.retry_btn.setEnabled(False)
        self.copy_all_btn.setEnabled(False)

    def open_best(self):
        candidate=self.best_candidate
        if not isinstance(candidate,dict) or not isinstance(candidate.get("after"),dict):return
        dlg=QDialog(self)
        dlg.setWindowTitle("最佳待复核候选 · 只读／未验收")
        available=self.screen().availableGeometry()
        dlg.resize(min(1120,max(620,available.width()-40)),min(710,max(440,available.height()-52)))
        layout=QVBoxLayout(dlg)
        title=QLabel("独立复核未满足。本窗口仅显示实际试算几何，不代表原生 DRC、电气或制造验收，不会生成工程副本。")
        title.setWordWrap(True);layout.addWidget(title)
        row,panels=box(True);layout.addWidget(row,1)
        views=[]
        for name,key in (("原始几何","before"),("最佳待复核候选","after")):
            snapshot=candidate.get(key)
            if not isinstance(snapshot,dict):continue
            col,stack=box();panels.addWidget(col,1);stack.addWidget(label(name))
            view=Board();stack.addWidget(view,1);views.append(view)
            try:view.draw(snapshot,0,"",{})
            except (KeyError,ValueError,TypeError,IndexError,AttributeError) as exc:
                view.scene().clear();view.scene().addSimpleText("该几何快照无法显示")
                view.setToolTip(str(exc))
        close=QPushButton("关闭只读查看");close.clicked.connect(dlg.reject);layout.addWidget(close)
        QTimer.singleShot(0,lambda:[v.fit() for v in views])
        dlg.exec();dlg.deleteLater()

    def set_error(self,data,terminal=False):
        self.status_label.setText(("流程已停止： " if terminal else "回执未通过，自动等待已暂停： ")+str(data.get("error","未知异常")))
        self.retry_btn.setEnabled(not terminal)
        if terminal:
            if self.flow.get("until_minutes"):
                self.progress.setRange(0,1);self.progress.hide()
            self.copy_all_btn.setEnabled(False);self.copy_btn.setEnabled(False)
            self.cancel_btn.setText("关闭 / 重新确认")
            self.stage_label.setText("本次预览已停止"+self.round_label(data))
            candidate=data.get("best_candidate")
            if isinstance(candidate,dict):
                edits=candidate.get("edits")
                summary={k:v for k,v in edits.items() if k in {
                    "board_mm","before_mil","after_mil","selected_round","rounds","rework_rounds",
                    "metrics","narrow","failed","clearance_hits","via_count","right_angles","total","segments","candidate_failures"
                }} if isinstance(edits,dict) else {}
                if isinstance(edits,dict) and isinstance(edits.get("ai_policy"),dict) and edits["ai_policy"].get("candidate_failures"):
                    summary["candidate_failures"]=edits["ai_policy"]["candidate_failures"]
                self.set_feedback("最佳待复核候选（未通过、不可生成副本）",
                                  summary or "本地保留实际试算几何；独立复核未满足。")
                if candidate.get("published") is False and candidate.get("release_ready") is False and isinstance(candidate.get("after"),dict):
                    self.best_candidate=candidate
                    self.best_btn.show()

    def done_by_owner(self):
        self.closing=True
        self.accept();self.deleteLater()

    def reject(self):
        if self.closing:super().reject()
        else:self.owner.cancel_dot_flow()

    def closeEvent(self,event):
        if self.closing:event.accept()
        else:
            event.ignore()
            self.owner.cancel_dot_flow()


class Window(QMainWindow):
    def __init__(self,output=None):
        super().__init__()
        ensure_system_fonts()
        self.setWindowTitle("EasyECO   ·   硬件工程工作台")
        self.setWindowIcon(QIcon(logo()))
        area=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440,area.width()-30),min(900,area.height()-55))
        self.setMinimumSize(800,560)
        self.settings=QSettings("EasyECO","Desktop" if not output else "DesktopTest")
        self.theme_name=self.settings.value("workbench_theme","light")
        if self.theme_name not in PALETTES:self.theme_name="light"
        self._workspace_ready=False
        self._focus_mode=False
        self._auto_right=False
        self._auto_left=False
        self._last_narrow=None
        self._last_tiny=None
        self._sidebar_widths=[self.settings.value("workbench_left",202,type=int),self.settings.value("workbench_right",300,type=int)]
        self._sidebar_widths=[max(168,min(320,self._sidebar_widths[0])),max(250,min(420,self._sidebar_widths[1]))]
        self._phase_results={}
        self._phase_active=None
        self._pending_problem=None
        self._suppress_panel_open=False
        self._phase_source=None
        self.constructor_output=Path(output).resolve() if output else None
        self.output_override=self.constructor_output
        self.output=self.output_override
        self.source_input=None
        self.requested_source=None
        self.output_error=None
        self.load_blocked=False
        self.index=None
        self.data={}
        self.proc=None
        self.dot_flow=None
        self.run=None
        self.rows=[]
        self.saved={}
        self.inputs={}
        self.key=""
        self.setAcceptDrops(True)
        base,layout=box(False,"base",0,0)
        self.setCentralWidget(base)
        top,h=box(True,"top",7,7)
        mark=label()
        mark.setPixmap(logo().scaled(27,27,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        h.addWidget(mark)
        h.addWidget(label("EasyECO","brand"))
        h.addSpacing(6)

        try:
            self.revisions=json.loads(self.settings.value("recent_revisions","{}"))
            if not isinstance(self.revisions,dict):self.revisions={}
        except (ValueError,TypeError):
            self.revisions={}
        self.project=ProjectSelector()
        self.project.currentIndexChanged.connect(lambda i:self.project.setToolTip(self.project.itemData(i,Qt.ItemDataRole.ToolTipRole) or ""))
        self.project.setMinimumWidth(112)
        self.project.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.project.addItem("选择最近工程")
        for f in self.settings.value("recent",[],type=list):
            if Path(f).is_file():
                self.add_recent(f)
        self.project.activated.connect(lambda i:self.load(self.project.itemData(i)))
        h.addWidget(self.project,1)
        self.openbtn=button("打开工程",self.choose,True)
        self.openbtn.setToolTip("打开工程 · Ctrl+O")
        self.openbtn.setShortcut("Ctrl+O")
        h.addWidget(self.openbtn)
        self.project_folder=button("工程目录",self.choose_folder)
        self.refresh=button("重新读取",lambda:self.load(self.source_input or self.index))
        self.outbtn=button("输出位置",self.set_output)
        self.outbtn.setToolTip(str(self.output) if self.output else "选择工程后自动定位输出目录")
        self.guidebtn=button("使用指南",lambda:open_path(ROOT/"DESKTOP.md"))
        self.more_btn=QPushButton("工程操作");self.more_btn.setObjectName("secondary")
        self.more_menu=QMenu(self.more_btn)
        self.more_actions=[]
        for widget in (self.project_folder,self.refresh,self.outbtn,self.guidebtn):
            widget.setParent(top);widget.hide()
            a=self.more_menu.addAction(widget.text())
            a.triggered.connect(widget.click);self.more_actions.append((a,widget))
        self.more_menu.aboutToShow.connect(lambda:[a.setEnabled(w.isEnabled()) for a,w in self.more_actions])
        self.more_btn.setMenu(self.more_menu)
        h.addWidget(self.more_btn)
        self.ai_button=button("AI 设置",self.configure_ai)
        self.ai_button.setToolTip("API Key / 本地模型、官方账号、Dot 交接")
        h.addWidget(self.ai_button)
        self.refresh_ai()
        self.left_toggle=button("工具",lambda:self.toggle_sidebar("left"))
        self.right_toggle=button("参数",lambda:self.toggle_sidebar("right"))
        self.focus_toggle=button("专注",self.toggle_focus_mode)
        for w,tip in [(self.left_toggle,"显示/收起工具栏 · Ctrl+1"),(self.right_toggle,"显示/收起任务参数 · Ctrl+2"),(self.focus_toggle,"只看工作区 · Ctrl+0")]:
            w.setCheckable(True);w.setToolTip(tip)
        h.addWidget(self.right_toggle)
        self.layout_menu=QMenu(self)
        self.layout_btn=QPushButton("窗口")
        self.layout_btn.setMenu(self.layout_menu)
        h.addWidget(self.layout_btn)
        self.theme_button=button("深色",lambda:self.set_theme("dark" if self.theme_name=="light" else "light"))
        self.theme_button.setToolTip("切换工程工作台浅色/深色主题")
        for w in (self.left_toggle,self.focus_toggle,self.theme_button):
            w.setParent(top);w.hide()
        self.layout_menu.aboutToShow.connect(self.window_actions)
        layout.addWidget(top)
        body,row=box(True,"",7,0)
        layout.addWidget(body,1)
        self.splitter=QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(7);row.addWidget(self.splitter,1)
        rail,rl=box(False,"rail",8,6)
        self.rail=rail;rail.setMinimumWidth(168);rail.setMaximumWidth(320)
        rl.setContentsMargins(10,14,10,10)
        self.search=QLineEdit()
        self.search.setPlaceholderText("搜索工具   Ctrl+K")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_tools)
        rl.addWidget(self.search)
        from PyQt6.QtGui import QShortcut
        self.shortcut=QShortcut("Ctrl+K",self)
        self.shortcut.activated.connect(self.focus_search)
        self._view_shortcuts=[]
        for sequence,fn in [("Ctrl+1",lambda:self.toggle_sidebar("left")),("Ctrl+2",lambda:self.toggle_sidebar("right")),("Ctrl+0",self.toggle_focus_mode)]:
            sc=QShortcut(sequence,self);sc.activated.connect(fn);self._view_shortcuts.append(sc)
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
            head.setForeground(0,QColor(PALETTES[self.theme_name]["muted"]))
            head.setFont(0,QFont("Microsoft YaHei UI",10,QFont.Weight.Bold))
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for key,title,_,hint in tools:
                item=QTreeWidgetItem(head,[title])
                item.setData(0,Qt.ItemDataRole.UserRole,key)
                item.setToolTip(0,hint)
                self.items[key]=item
            head.setExpanded(False)
        self.tree.currentItemChanged.connect(self.select)
        self.search.returnPressed.connect(self.first_tool)
        self.catalog=False
        self.home,nav=box(False,"",0,5)
        nav.addSpacing(12)
        nav.addWidget(label("常用任务","section"))
        self.pins={}
        for key,title,icon in [("audit","一致性检查",4),("inspect","器件与焊盘",0),
                               ("global_place","全局布局",2),("global_route","全局试布",3),
                               ("skill_full","布局布线联合优化",1)]:
            b=button("  "+title,lambda k=key:self.switch(k,{}))
            b.setObjectName("nav");b.setIcon(tool_icon(icon));b.setCheckable(True)
            b.setToolTip(TASKS[key][1]+" · "+TASKS[key][-1])
            self.pins[key]=b;nav.addWidget(b)
        nav.addSpacing(8)
        nav.addStretch()
        self.browse=button("全部工具",self.toggle_catalog)
        self.browse.setObjectName("nav")
        rl.addWidget(self.home,1)
        self.no_hits=label("没有匹配的工具","muted")
        rl.addWidget(self.no_hits)
        rl.addWidget(self.tree,1)
        rl.addWidget(self.browse)
        self.filter_tools("")
        rl.addWidget(button("任务记录",self.history))
        self.splitter.addWidget(rail)
        center,cl=box(False,"",0,5)
        self.center=center;center.setMinimumWidth(320)
        self.splitter.addWidget(center)
        metrics,m=box(True,"metricStrip",5,10)
        self.metrics=[]
        for caption,compact in [("原理图页","页"),("PCB 器件","器件"),("本地静态匹配引脚，不含原生复核","本地匹配"),("本地静态解析网络","本地网络"),("过孔","过孔")]:
            card,c=box(True,"",0,4)
            cap=label(compact,"metricCaption");cap.setToolTip(caption);c.addWidget(cap)
            num=label("—","num");num.setToolTip(caption);self.metrics.append(num)
            c.addWidget(num);c.addStretch(1);m.addWidget(card,1)
        cl.addWidget(metrics)
        self.phase_bar,phase=box(True,"metricStrip",4,4)
        self.phase_labels={}
        for key,title in STAGES:
            l=label(title);l.setProperty("phaseState","pending");l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            l.setWordWrap(True);l.setMinimumWidth(0);l.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            self.phase_labels[key]=l;phase.addWidget(l,1)
        self.phase_bar.hide();cl.addWidget(self.phase_bar)
        pane,pl=box(False,"panel",5,4)
        cl.addWidget(pane,1)
        self.welcome,wl=box(False,"panel",20,12)
        cl.addWidget(self.welcome,1)
        self.work_area=(metrics,pane)
        for w in self.work_area:w.hide()
        wl.addStretch()
        emblem=label()
        emblem.setPixmap(logo().scaled(64,64,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        for w in (emblem,label("打开硬件工程","welcomeTitle"),label("拖入本地工程，或从顶部选择最近工程","muted"),
                  button("  选择工程文件  ",self.choose,True),label("Ctrl + O","muted")):
            wl.addWidget(w,0,Qt.AlignmentFlag.AlignHCenter)
        if self.project.count()>1:
            recent=self.project.itemData(1)
            resume=button("继续打开   "+Path(recent).name,lambda:self.load(recent))
            resume.setToolTip(self.project.itemText(1))
            wl.addWidget(resume,0,Qt.AlignmentFlag.AlignHCenter)
        wl.addStretch()
        self.tabs=QTabWidget()
        pl.addWidget(self.tabs)
        canvas,cv=box(False,"",4,4)
        bar,b=box(True,"",0,4)
        self.layer=Selector()
        self.layer.setMinimumWidth(104)
        self.layer.addItem("全部层（叠加）",0)
        self.net=Selector()
        self.net.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.net.addItem("全部网络","")
        self.layer.currentIndexChanged.connect(self.render)
        self.net.currentIndexChanged.connect(self.render)
        b.addWidget(self.layer)
        b.addWidget(self.net,1)
        self.board=Board()
        self.bottom_view=QCheckBox("底面")
        self.bottom_view.setToolTip("从物理底面看 PCB；取消恢复顶视透视坐标")
        self.bottom_view.toggled.connect(self.change_bottom_view)
        b.addWidget(self.bottom_view)
        self.fit_button=button("适合",self.board.fit);self.fit_button.setToolTip("适合窗口 · F / Home")
        b.addWidget(self.fit_button)
        self.area_toggle=button("铜区/禁区",self.toggle_areas);self.area_toggle.setCheckable(True)
        self.area_toggle.setToolTip("展开铺铜定义、实际缓存、填充和禁区筛选；不是制造层证据")
        b.addWidget(self.area_toggle)
        self.view_btn=QPushButton("视图");self.view_btn.setToolTip("网格、缩放及叠加层强调（不编辑PCB）")
        self.view_menu=QMenu(self.view_btn)
        self.view_menu.aboutToShow.connect(self.populate_view_menu)
        self.view_btn.setMenu(self.view_menu);b.addWidget(self.view_btn)
        controls=BoardTools()
        control_row=QHBoxLayout(controls)
        control_row.setContentsMargins(0,0,0,0)
        control_row.setSpacing(5)
        control_row.addWidget(bar,2)
        cv.addWidget(controls)
        self.zoom_label=label("100%","zoom");self.zoom_label.setMinimumWidth(42)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        self.zoom_label.setToolTip("相对适合窗口比例，不是物理比例或测量")
        self.board.canvas_on_view_changed=self.canvas_status_changed
        # Pick a form field first; the click resolves a real PCB object.
        pickbar,pb=box(True,"",0,4)
        self.pick_field=Selector()
        self.pick_field.addItem("仅查看对象","")
        self.pick_field.addItem("查看区域（只读）","area")
        self.pick_field.setMinimumWidth(104)
        self.pick_add=QCheckBox("累选");self.pick_add.setToolTip("累加（按点击顺序）")
        self.pick_clear=button("清除",self.clear_pick);self.pick_clear.setToolTip("清空当前参数")
        self.pick_hint=label("选择右侧任务后，可直接在 PCB 图上点选参数。","muted")
        self.pick_hint.setWordWrap(True)
        pb.addWidget(self.pick_field,1)
        pb.addWidget(self.pick_add)
        pb.addWidget(self.pick_clear)
        netbtn=button("填入网",self.use_net);netbtn.setToolTip("将当前网络填入任务参数")
        pb.addWidget(netbtn)
        pb.addWidget(self.zoom_label)
        self.netbtn=netbtn
        self.net.currentIndexChanged.connect(lambda:netbtn.setVisible(bool(self.net.currentData())))
        netbtn.hide()
        control_row.addWidget(pickbar,1)
        cv.addWidget(self.pick_hint)
        self.pick_field.currentIndexChanged.connect(self.pick_field_changed)
        self.board.on_pick=self.pick_on_board
        self.area_selected=None
        self.area_panel,area_layout=box(False,"",0,3)
        area_bar,ab=box(True,"",0,4)
        self.area_checks={}
        for category,title in AREA_TITLES.items():
            check=QCheckBox(title)
            check.setChecked(True)
            check.setProperty("areaKind",category)
            check.setToolTip({"pour":"青色虚线：仅定义轮廓，非铜形；点边界查看",
                              "cached":"按层着色的半透明原生计算缓存：顶铜红、底铜蓝；不是最新重铺或 Gerber 证明",
                              "fill":"橙色：原生实心填充/铜层线框；网格或内电层仅轮廓",
                              "keepout":"紫红色斜纹：明确 PROHIBIT；网络筛选时仍可显示"}[category])
            self.area_checks[category]=check
            check.toggled.connect(self.area_changed)
            ab.addWidget(check)
        ab.addStretch()
        area_layout.addWidget(area_bar)
        self.area_summary=label("打开工程后显示原生区域数量","muted")
        self.area_summary.setWordWrap(True)
        area_layout.addWidget(self.area_summary)
        self.area_panel.hide();cv.addWidget(self.area_panel)
        self.stack=QStackedWidget()
        self.stack.addWidget(self.board)
        empty,el=box(False,"",28,14)
        el.addStretch()
        icon=label()
        icon.setPixmap(logo())
        el.addWidget(icon,0,Qt.AlignmentFlag.AlignCenter)
        for s,style in [("从已有硬件工程开始","heading"),("拖入 .eprj3 / .epro2 / .eprj2 / .eprj / .epro 或工程目录。旧格式由嘉立创原生转换副本，原工程保持不变。","muted")]:
            x=label(s,style)
            x.setWordWrap(True)
            x.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(x)
        el.addWidget(button("选择嘉立创工程",self.choose,True),0,Qt.AlignmentFlag.AlignCenter)
        if self.project.count()>1:
            recent_path=self.project.itemData(1)
            recent_button=button("最近打开    "+Path(recent_path).name+" · "+Path(recent_path).parent.name,lambda:self.load(recent_path))
            recent_button.setToolTip(feedback.recent(recent_path,self.revisions.get(recent_path,"")))
            el.addWidget(recent_button,0,Qt.AlignmentFlag.AlignCenter)
        el.addStretch()
        self.stack.addWidget(empty)
        self.stack.setCurrentIndex(1)
        cv.addWidget(self.stack,1)
        self.legend=label("黄：丝印 · 红：顶铜 · 蓝：底铜 · 预览非制造层","muted")
        self.legend.setToolTip("原生封装/图元，系统字体近似。未证实缓存铜形与制造Gerber一致。")
        self.legend.setWordWrap(True)
        legend,legend_row=box(True,"",0,5)
        for title,kind in [("● 顶","top"),("● 底","bottom"),("● 内","inner")]:
            chip=label(title);chip.setProperty("layerKind",kind)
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
        self.task_log=QPlainTextEdit()
        self.task_log.setReadOnly(True)
        self.tabs.addTab(self.task_log,"运行日志")
        # Tab navigation must preserve the actual zoom and pan of the same board.
        tools,tl=box(True,"",0,4)
        self.filter=QLineEdit()
        self.filter.setPlaceholderText("筛选当前表格")
        self.filter.textChanged.connect(self.filter_table)
        self.tabs.currentChanged.connect(self.change_tab)
        self.change_tab(0)
        tl.addWidget(self.filter,1)
        self.command=QLineEdit()
        self.command.setPlaceholderText("快捷指令，例如：分析 R3")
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
        self.action_strip=tools
        self.command_toggle=button("快捷指令",self.toggle_command)
        self.command_toggle.setCheckable(True)
        self.tabs.setCornerWidget(self.command_toggle)
        self.change_tab(0)
        panel,pr=box(False,"panel",11,7)
        self.panel=panel;panel.setMinimumWidth(250);panel.setMaximumWidth(420)
        self.splitter.addWidget(panel)
        self.splitter.setStretchFactor(0,0);self.splitter.setStretchFactor(1,1);self.splitter.setStretchFactor(2,0)
        self.splitter.setCollapsible(0,True);self.splitter.setCollapsible(1,False);self.splitter.setCollapsible(2,True)
        self.splitter.splitterMoved.connect(self.sidebar_moved)
        head,hh=box(True,"",0,4)
        hh.addWidget(label("任务参数","section"));hh.addStretch()
        close=button("收起",lambda:self.toggle_sidebar("right"))
        hh.addWidget(close);pr.addWidget(head)
        self.panel.hide()
        self.badge=label("","badge")
        pr.addWidget(self.badge,0,Qt.AlignmentFlag.AlignLeft)
        self.title=label("","heading");self.title.setWordWrap(True)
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
        footer,fl=box(True,"footer",5,7)
        self.status=label("就绪   ·   支持拖入本地工程","muted")
        self.status.setMinimumWidth(0);self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        fl.addWidget(self.status,1)
        self.timer_label=label("","muted")
        fl.addWidget(self.timer_label)
        self.cancel_task_btn=button("取消任务",self.cancel_task)
        self.cancel_task_btn.setStyleSheet("background:#b42318;color:white;font-weight:bold;padding:5px 14px;")
        self.cancel_task_btn.hide()
        fl.addWidget(self.cancel_task_btn)
        fl.addWidget(label("预览优先    /    原工程保护","badge"))
        layout.addWidget(footer)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.tree.setCurrentItem(self.items["audit"])
        self.items["audit"].parent().setExpanded(False)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemClicked.connect(self.toggle_group)
        self.tree.itemExpanded.connect(self.collapse_others)
        self.tree.itemClicked.connect(lambda item,_:self.open_task_panel() if item.data(0,Qt.ItemDataRole.UserRole) else None)
        self.set_theme(self.theme_name,save=False)
        self._workspace_ready=True
        QTimer.singleShot(0,self.initialize_workspace)

    def initialize_workspace(self):
        self.splitter.setSizes([self._sidebar_widths[0],max(320,self.width()-sum(self._sidebar_widths)-28),self._sidebar_widths[1]])
        self.adjust_workspace()

    def sidebar_moved(self,*_):
        if not self._workspace_ready or self._focus_mode:return
        sizes=self.splitter.sizes()
        if sizes[0]>0:self._sidebar_widths[0]=sizes[0];self.settings.setValue("workbench_left",sizes[0])
        if sizes[2]>0:self._sidebar_widths[1]=sizes[2];self.settings.setValue("workbench_right",sizes[2])
        self.sync_sidebars()

    def sync_pins(self):
        for k,b in self.pins.items():b.setChecked(k==self.key and not self.panel.isHidden())

    def sync_sidebars(self):
        self.sync_pins()
        sizes=self.splitter.sizes()
        self.left_toggle.setChecked(not self.rail.isHidden() and sizes[0]>0)
        self.right_toggle.setChecked(not self.panel.isHidden() and sizes[2]>0)
        self.focus_toggle.setChecked(self._focus_mode)

    def set_sidebar(self,side,visible):
        widget,i=(self.rail,0) if side=="left" else (self.panel,2)
        if visible and self.width()<1000:
            other="right" if side=="left" else "left"
            self.set_sidebar(other,False)
            if other=="right":self._auto_right=False
            else:self._auto_left=True
        sizes=self.splitter.sizes()
        if not visible and sizes[i]>0:
            self._sidebar_widths[0 if i==0 else 1]=sizes[i]
        widget.setVisible(visible)
        sizes[i]=self._sidebar_widths[0 if i==0 else 1] if visible else 0
        sizes[1]=max(320,self.splitter.width()-sizes[0]-sizes[2]-14)
        self.splitter.setSizes(sizes)
        self.sync_sidebars()

    def toggle_sidebar(self,side):
        if self._focus_mode:
            self.toggle_focus_mode()
            self.set_sidebar(side,True)
            return
        w,i=(self.rail,0) if side=="left" else (self.panel,2)
        self.set_sidebar(side,w.isHidden() or self.splitter.sizes()[i]==0)
        if side=="left":self._auto_left=False
        else:self._auto_right=False

    def toggle_focus_mode(self):
        if not self._focus_mode:
            self._pre_focus=(not self.rail.isHidden() and self.splitter.sizes()[0]>0,
                             not self.panel.isHidden() and self.splitter.sizes()[2]>0)
            self._focus_mode=True
            self.set_sidebar("left",False);self.set_sidebar("right",False)
        else:
            self._focus_mode=False
            self.set_sidebar("left",self._pre_focus[0]);self.set_sidebar("right",self._pre_focus[1])
        self.sync_sidebars()

    def open_task_panel(self):
        if self._workspace_ready and not self._focus_mode and not self._suppress_panel_open and (self.panel.isHidden() or self.splitter.sizes()[2]==0):
            self.set_sidebar("right",True);self._auto_right=False

    def focus_search(self):
        if self._focus_mode:self.toggle_focus_mode()
        if self.rail.isHidden() or self.splitter.sizes()[0]==0:self.set_sidebar("left",True)
        self.search.setFocus();self.search.selectAll()

    def adjust_workspace(self):
        if not self._workspace_ready or self._focus_mode:return
        narrow=self.width()<1280;tiny=self.width()<1000
        if narrow and self._last_narrow!=True and not self.panel.isHidden():
            self.set_sidebar("right",False);self._auto_right=True
        elif not narrow and self._auto_right:
            self.set_sidebar("right",True);self._auto_right=False
        if tiny and self._last_tiny!=True and not self.rail.isHidden():
            self.set_sidebar("left",False);self._auto_left=True
        elif not tiny and self._auto_left:
            self.set_sidebar("left",True);self._auto_left=False
        self._last_narrow=narrow;self._last_tiny=tiny
        self.sync_sidebars()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,"_workspace_ready",False):
            self.adjust_workspace()
            if getattr(self,"task",None)=="skill_full" and self.tabs.currentIndex()==4:
                QTimer.singleShot(0,self.results.resizeRowsToContents)

    def set_theme(self,name,save=True):
        if name not in PALETTES:name="light"
        self.theme_name=name
        from string import Template
        self.setStyleSheet(stylesheet(name)+Template("""
        QWidget#rail {background:$base;border:none;}
        QWidget#panel, QWidget#metricStrip {border:none;border-radius:9px;}
        QWidget#top QPushButton:!checked:!hover:!disabled {background:transparent;border-color:transparent;color:$fg;}
        QWidget#top QPushButton#primary:!checked:!hover:!disabled {background:$accent;color:$onaccent;}
        QPushButton#nav {text-align:left;padding:10px 9px;background:transparent;border:none;border-radius:7px;font-weight:500;}
        QPushButton#nav:hover {background:$header;}
        QPushButton#nav:checked {background:$active;color:$activefg;font-weight:700;}
        QPushButton#nav:focus {border:1px solid $accent;}
        QTreeWidget {background:$base;}
        QTreeWidget::item {padding:7px 2px;}
        QLabel#welcomeTitle {font-size:23px;font-weight:bold;}
        QTabWidget::pane {border:none;}
        QMenu {background:$surface;color:$fg;border:1px solid $line;padding:5px;}
        QMenu::item {padding:7px 22px;}
        QMenu::item:selected {background:$active;color:$activefg;}
        """).substitute(PALETTES[name]))
        self.theme_button.setText("浅色" if name=="dark" else "深色")
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setForeground(0,QColor(PALETTES[name]["muted"]))
        if save:self.settings.setValue("workbench_theme",name)

    def populate_view_menu(self):
        self.view_menu.clear()
        status=self.board.canvas_status()
        grid=self.view_menu.addAction("显示网格");grid.setCheckable(True);grid.setChecked(bool(status.get("grid")))
        grid.triggered.connect(self.board.set_grid_visible)
        self.view_menu.addAction("放大").triggered.connect(lambda:self.board.zoom_by(1.18))
        self.view_menu.addAction("缩小").triggered.connect(lambda:self.board.zoom_by(1/1.18))
        self.view_menu.addAction("适合窗口 · F/Home").triggered.connect(self.board.fit)
        self.view_menu.addSeparator()
        reset=self.view_menu.addAction("叠加显示：取消层强调")
        reset.triggered.connect(lambda:self.board.set_layer_focus(None))
        emphasis=self.view_menu.addMenu("叠加显示：强调物理层")
        emphasis.setEnabled(self.layer.currentData()==0)
        for i in range(self.layer.count()):
            z=self.layer.itemData(i)
            if z:
                item=emphasis.addAction(self.layer.itemText(i));item.setCheckable(True)
                item.setChecked(z==status.get("focus_layer"))
                item.triggered.connect(lambda _,layer=z:self.board.set_layer_focus(layer,bool(self.board.canvas_status().get("restrict_pick"))))
        restrict=self.view_menu.addAction("叠加时仅拾取强调层")
        restrict.setCheckable(True);restrict.setChecked(bool(status.get("restrict_pick")))
        restrict.setEnabled(self.layer.currentData()==0 and bool(status.get("focus_layer")))
        restrict.triggered.connect(lambda enabled:self.board.set_layer_focus(self.board.canvas_status().get("focus_layer"),enabled))

    def toggle_areas(self):
        visible=self.area_panel.isHidden()
        self.area_panel.setVisible(visible);self.area_toggle.setChecked(visible)

    def canvas_status_changed(self,data):
        zoom=data.get("relative_zoom_percent")
        self.zoom_label.setText(f"{zoom:.0f}%" if isinstance(zoom,(int,float)) else "适合")
        self.zoom_label.setToolTip("相对适合窗口比例，不是物理比例。滚轮缩放，F/Home适合窗口。")

    def set_stage_status(self,key=None,state=None,results=None):
        if results is not None:
            self.baseline_notice=feedback.baseline(results)
            self._phase_results={s.get("stage"):s.get("status","pending") for s in results}
            self._phase_active=None
        elif key:
            self._phase_active=key if state=="running" else None
            if state!="running":self._phase_results[key]=state
        for stage,title in STAGES:
            value=self._phase_results.get(stage,"pending")
            if self._phase_active==stage and value=="pending":value="running"
            if value not in STAGE_TEXT:value="pending"
            l=self.phase_labels[stage];l.setText(title+" · "+STAGE_TEXT[value])
            l.setToolTip(title+"："+STAGE_TEXT[value]+"；阶段状态不等于制造通过")
            if stage=="preflight" and value=="passed" and getattr(self,"baseline_notice",""):
                l.setToolTip(self.baseline_notice)
                if not self.baseline_notice.startswith("基线无报项"):
                    value="needs_review"
                    l.setText("预检通过 · "+self.baseline_notice.split("，")[0])
            l.setProperty("phaseState",value);l.style().unpolish(l);l.style().polish(l)

    def collapse_others(self,item):
        if self.search.text().strip() or not self.catalog or hasattr(self,"_expanded_before_search"):return
        for i in range(self.tree.topLevelItemCount()):
            group=self.tree.topLevelItem(i)
            if group is not item:group.setExpanded(False)

    def toggle_group(self,item,column):
        if item.parent() is None:
            from PyQt6.QtGui import QCursor
            if self.tree.viewport().mapFromGlobal(QCursor.pos()).x()>self.tree.indentation():
                item.setExpanded(not item.isExpanded())

    def configure_ai(self):
        from ai_settings import Settings
        if Settings(self).exec():
            self.refresh_ai()
            if self.key in ("global_place","global_route","place","route"):
                self.select(self.items[self.key])

    def refresh_ai(self):
        import ai_service
        try:
            c=ai_service.load()
            self.ai_enabled=c["enabled"]
            self.ai_mode=c.get("mode","api")
            self.ai_provider=c.get("provider","")
        except Exception:
            self.ai_enabled=False;self.ai_mode="api";self.ai_provider=""
        self.ai_button.setText("AI 设置")

    def window_actions(self):
        self.layout_menu.clear()
        for title,w in (("工具栏    Ctrl+1",self.left_toggle),("专注模式    Ctrl+0",self.focus_toggle),(self.theme_button.text()+"主题",self.theme_button)):
            a=self.layout_menu.addAction(title)
            if w.isCheckable():a.setCheckable(True);a.setChecked(w.isChecked())
            a.triggered.connect(w.click)

    def toggle_catalog(self):
        self.catalog=not (self.catalog or self.search.text().strip())
        self.search.clear()
        self.filter_tools("")

    def show_work_area(self):
        self.welcome.hide()
        for w in self.work_area:w.show()

    def filter_tools(self,query):
        query=query.strip().lower()
        groups=[self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        if query and not hasattr(self,"_expanded_before_search"):
            self._expanded_before_search=[g.isExpanded() for g in groups]
        for key,item in self.items.items():
            item.setHidden(query not in (item.text(0)+key+item.parent().text(0)+("完整 PCB Skill 流程" if key=="skill_full" else "")).lower())
        for i,g in enumerate(groups):
            g.setHidden(all(g.child(j).isHidden() for j in range(g.childCount())))
            if query:g.setExpanded(not g.isHidden())
            elif hasattr(self,"_expanded_before_search"):g.setExpanded(self._expanded_before_search[i])
        if not query and hasattr(self,"_expanded_before_search"):del self._expanded_before_search
        browsing=bool(query or self.catalog)
        self.home.setVisible(not browsing)
        self.tree.setVisible(browsing)
        self.no_hits.setVisible(all(g.isHidden() for g in groups))
        self.browse.setText("‹   返回常用" if browsing else f"全部工具    {len(self.items)}   ›")

    def first_tool(self):
        for i in self.items.values():
            if not i.isHidden():
                self.tree.setCurrentItem(i)
                self.open_task_panel()
                return

    def values(self):
        result={k:w.isChecked() if k in FLAGS else w.currentData() if k=="route_engine" else w.text() for k,w in self.inputs.items()}
        if self.key in ("place","route","global_place","global_route"):
            result["_ai"]=self.ai_enabled
            result["_ai_mode"]=getattr(self,"ai_mode","api")
            result["_ai_provider"]=getattr(self,"ai_provider","")
        if self.key in DOT_GEOMETRY_TASKS and result.get("_ai") and result.get("_ai_mode")=="dot":
            result.update(_dot_until_minutes=DOT_AUTOMATIC,_dot_max_revisions=0)
        return result

    def select(self,item,*_):
        if not item:
            return
        key=item.data(0,Qt.ItemDataRole.UserRole)
        if not key:
            return
        if self.key:
            self.saved[self.key]=self.values()
            if self.key in ("global_place","global_route"):
                dims={k:v for k,v in self.saved[self.key].items() if k in ("bw","bh","edge")}
                for target in ("global_place","global_route"):
                    self.saved.setdefault(target,{}).update(dims)
        self.key=key
        self.sync_pins()
        self.open_task_panel()
        self.phase_bar.setVisible(key=="skill_full")
        if key=="skill_full":
            if getattr(self,"task",None)=="skill_full" and self.index and self._phase_source==str(self.index) and isinstance(getattr(self,"result",None),dict):
                self.set_stage_status(results=self.result.get("stages",[]))
            else:self.set_stage_status(results=[])
        group,title,fields,hint=TASKS[key]
        write=key in WRITES
        self.badge.setText("工程副本" if write else "评审包" if key in ("intent","request") else "只读任务")
        self.title.setText(title)
        self.hint.setText(hint)
        self.go.setText("预览变更" if key in GEOMETRY_TASKS else "验证并生成副本" if write else "运行"+title)
        self.note.setText("输出到独立目录。原生检查可能需要数分钟，结果仍需人工复核。" if write else "结果保存在任务目录。带 * 的项目为必填项。")
        if key=="skill_full":
            self.badge.setText("完整流程 · 独立候选")
            self.go.setText("开始联合优化")
            self.note.setText("本地模式从实际功率回路与样板证据联合布局试布，按几何反馈迭代；重复或无实质进展、真实工程/证据阻塞时停止。每轮保留原工程，诊断铜区不等于载流或制造验收。")
        if key in ("guided","via_trial"):
            self.badge.setText("独立候选 · 未发布")
            self.go.setText("生成路径候选" if key=="guided" else "运行过孔实证")
        if key in GEOMETRY_TASKS:
            self.badge.setText("先预览")
            self.note.setText("先看修改前后对比。返回调整不会生成工程副本。")
        if key in ("global_place","global_route","place","route"):
            backend=getattr(self,"ai_mode","api")
            self.badge.setText(("Dot 交接" if backend=="dot" else "账号 AI 规划" if backend=="account" else "AI 规划") if self.ai_enabled else "离线试算")
            self.go.setText(("开始 Dot 协作预览" if backend=="dot" else "AI 规划并预览") if self.ai_enabled else "预览变更")
            self.note.setText(("生成本地 Dot 流程，首次确认后持续等待并自动读取合法回执，不需反复点击。指令仍由你主动发送，不自动上传。" if backend=="dot" else "将向已配置的服务发送 PCB 摘要及内置技能。预览不会生成工程副本。") if self.ai_enabled else "离线几何试算。点击顶部 AI 设置启用技能规划与复核。")
        form,l=box(False,"panel",1,7)
        self.inputs={}
        for field in fields:
            k=field.rstrip("!")
            if k=="instructions" and not self.ai_enabled:continue
            value=self.saved.get(key,{}).get(k,DEFAULTS.get(k,""))
            if k=="route_engine":
                l.addWidget(label(LABELS[k]))
                w=Selector()
                for mode,text in FULL_ROUTE_MODES:w.addItem(text,mode)
                w.setCurrentIndex(max(0,w.findData(value)));w.setToolTip("默认不使用 Freerouting；混合保护明确路径；传统须主动选择")
                l.addWidget(w)
            elif k in FLAGS:
                checkbox_text={"preserve_layout":"保留已验证现有布局","copper_confirm":"已核对整片 GND 适用",
                               "diagnostic":"仅诊断试做（不发布）"}.get(k,LABELS[k])
                if key=="skill_full" and k=="ask_ai":checkbox_text="授权 API 生成候选路径（指定/混合模式）"
                w=QCheckBox(checkbox_text);w.setToolTip(LABELS[k])
                w.setChecked(bool(value))
                l.addWidget(w)
                if k in ("copper_confirm","diagnostic"):
                    explanation=label(LABELS[k],"muted");explanation.setWordWrap(True);l.addWidget(explanation)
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
            if key=="replay" and k=="decisions":
                example=ROOT/"examples"/"agent"/"reference.json"
                w.setPlaceholderText("选择决策 JSON 或填入公开示例")
                sample=button("填入公开决策示例",lambda:w.setText(str(example)))
                sample.setToolTip(str(example))
                sample.setEnabled(example.is_file())
                l.addWidget(sample)
                self.note.setText("示例位于 examples/agent/reference.json。仅回放已保存的决策。")
        if key in DOT_GEOMETRY_TASKS and self.ai_enabled and getattr(self,"ai_mode","")=="dot":
            hint=label("自动优化 · 复核未通过时按反馈重算。重复失败、回执中断或工程变化时停止。整板联合试布与验收请用「布局布线联合优化」。","muted")
            hint.setWordWrap(True);l.addWidget(hint)
        if not fields:
            text=label("此任务无需额外参数。","muted")
            l.addWidget(text)
        l.addStretch()
        self.scroll.setWidget(form)
        if self.load_blocked:
            self.go.setEnabled(False)
            self.note.setText("工程加载失败，旧工程已清空，请重新打开。")
        elif self.data.get("blank_pcb"):
            self.go.setEnabled(key in BLANK_PCB_TASKS and not self.proc)
            self.note.setText("空 PCB：没有器件或焊盘，原理图页面与物料只读；不能运行 PCB 变更或电气核对。")
        elif self.data.get("pcb_only"):
            allowed=key in PCB_ONLY_TASKS
            self.go.setEnabled(allowed and not self.proc)
            self.note.setText("仅 PCB 工程：只读预览与器件检查；缺少原理图的任务禁止执行。")
        elif not self.proc:
            self.go.setEnabled(True)
        self.note.setToolTip("")
        if key in ("route","routes") and self.data.get("routing_readiness") and not self.load_blocked and not self.data.get("blank_pcb") and not self.data.get("pcb_only"):
            e=self.data["routing_readiness"]
            msg=(f"当前原生图元：直线 {e['lines']} / 圆弧 {e['arcs']} / 铺铜定义 {e['pours']}；仍有过孔 {e['vias']} / 实铜填充 {e['copper_fills']} / 泪滴 {e['teardrops']} / 孤立铺铜缓存 {e['orphan_poured']}（不当实铜）。\n"
                 f"旋转或底层器件 {e['rotated_or_bottom_parts']}，复杂板框：{'是' if e['complex_outline'] else '否'}。请核对本次规划方式及已有走线和铺铜。无板框时预览新增矩形框；不会自动清除原板。")
            audit=self.data.get("audit",{})
            if audit.get("passed") is not True:
                summary=audit.get("summary",{})
                if "issues" in summary:
                    msg+=f"\n电气一致性尚未通过：{summary.get('matched_pins','?')} 脚匹配，{summary['issues']} 项需核验。"
                else:msg+="\n原理图一致性审计仍有警告，不能判通过。"
            if key=="route":
                self.note.setText(msg);self.note.setToolTip(msg)
        if key=="routes" and self.data.get("parts") and not (self.data.get("blank_pcb") or self.data.get("pcb_only")):
            issues=self.screen_issues()
            if issues:
                self.go.setEnabled(False)
                self.note.setText("当前板况不支持筛查\n"+"\n".join(issues[:3]))
                self.note.setToolTip("\n".join(issues))
                l.insertWidget(0,button("查看全部不支持对象",self.show_restrictions))
            else:
                self.note.setText("独立筛查双焊盘网络，仅支持未旋转顶层器件及未布线板。")
        form.setAutoFillBackground(False)
        for k,w in self.inputs.items():
            if k in self.PICK_FIELDS:
                w.textChanged.connect(self.highlight_picks)
        if "bynet" in self.inputs and "pair" in self.inputs:
            self.inputs["bynet"].toggled.connect(lambda _:self.inputs["pair"].clear())
        self.refresh_pick_fields()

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
        if self.catalog:self.items[key].parent().setExpanded(True)
        self.tree.setCurrentItem(self.items[key])
        self.open_task_panel()
        self.sync_pins()
        for k,v in values.items():
            if k in self.inputs:
                if k in FLAGS:
                    self.inputs[k].setChecked(bool(v))
                elif k=="route_engine":
                    i=self.inputs[k].findData(v)
                    if i<0:raise ValueError("未知整板布线模式")
                    self.inputs[k].setCurrentIndex(i)
                else:
                    self.inputs[k].setText(str(v))

    def pick(self,k):
        spec="审核文档 (*.*)" if k=="document" else PROJECT_FILTER if k in ("before","after") else "工程资源 (*.esch2 *.epcb2)" if k=="assets" else "JSON (*.json)"
        if k=="assets":
            files,_=QFileDialog.getOpenFileNames(self,"图框来源",str(self.output or (self.source_input.parent if self.source_input else Path.home())),spec)
            if files:
                self.inputs[k].setText("|".join(files))
            return
        f,_=QFileDialog.getOpenFileName(self,"选择文件",str(self.output or (self.source_input.parent if self.source_input else Path.home())),spec)
        if f:
            self.inputs[k].setText(f)
            if k=="rules" and self.key=="skill_full":
                try:
                    if Path(f).stat().st_size>2*1024*1024:raise ValueError("约束文件过大")
                    config=json.loads(Path(f).read_text("utf-8-sig"))
                    if not isinstance(config,dict):raise ValueError("约束文件应为 JSON 对象")
                    for field,name in (("width","width_mil"),("clearance","clearance_mil"),("critical","critical_nets"),("ground","ground_nets")):
                        v=config.get(name)
                        if isinstance(v,list) and all(isinstance(x,str) for x in v):self.inputs[field].setText(" ".join(v))
                        elif type(v) in (float,int):self.inputs[field].setText(str(v))
                    self.say("已读取文件中的设计参数。请核对线宽、间距、网络和铺铜约束。")
                except (OSError,ValueError) as exc:self.say(str(exc))

    def set_output(self):
        path=QFileDialog.getExistingDirectory(self,"选择当前工程的输出位置",str(self.output or (self.source_input.parent if self.source_input else Path.home())))
        if path:
            self.output_override=Path(path).resolve(strict=True)
            self.output=self.output_override
            self.output_error=None
            self.outbtn.setToolTip(str(self.output))
            self.say("当前工程输出位置   "+str(self.output))

    def choose(self):
        f,_=QFileDialog.getOpenFileName(self,"选择工程",str(self.source_input.parent if self.source_input else Path.home()),PROJECT_FILTER)
        if f:
            self.load(f)

    def choose_folder(self):
        f=QFileDialog.getExistingDirectory(self,"选择含 .eprj3 的工程目录",str(self.source_input.parent if self.source_input else Path.home()))
        if f:
            self.load(f)

    def dragEnterEvent(self,event):
        urls=event.mimeData().urls()
        if not self.proc and len(urls)==1 and urls[0].isLocalFile() and possible_input(urls[0].toLocalFile()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self,event):
        urls=event.mimeData().urls()
        if not self.proc and len(urls)==1 and urls[0].isLocalFile() and possible_input(urls[0].toLocalFile()):
            event.acceptProposedAction()
            self.load(urls[0].toLocalFile())
        else:
            event.ignore()

    def add_recent(self,path):
        name=feedback.recent(path,self.revisions.get(path,"")) if path else "选择最近工程"
        self.project.addItem(name,path)
        self.project.setItemData(self.project.count()-1,name,Qt.ItemDataRole.ToolTipRole)

    def screen_issues(self):
        return feedback.restrictions(self.data.get("parts",{}), self.data.get("screen_geometry",[]))

    def show_restrictions(self):
        self.raw.setPlainText("当前板况不支持布线筛查，未启动任务。\n"+"\n".join(self.screen_issues()))
        self.tabs.setCurrentIndex(5)
        self.say("不支持布线筛查 · 详情中列出全部对象")

    def tick(self):
        self.timer_label.setText(f"{self.activity} · {int(time.monotonic()-self.started)} s")

    def log_event(self,message):
        line=datetime.now().strftime("%H:%M:%S")+"  "+message
        self.task_log.appendPlainText(line)
        if getattr(self,"log_dir",None):
            try:
                with (self.log_dir/"progress.log").open("a",encoding="utf8") as log:
                    print(line,file=log)
            except OSError:
                self.log_dir=None
                self.task_log.appendPlainText("日志文件写入失败，本次仅在界面显示。")

    def cancel_task(self):
        proc=self.proc
        if not proc or self.cancelling:return
        self.cancelling=True
        self.activity="正在取消"
        self.tick()
        self.cancel_task_btn.setEnabled(False)
        self.log_event("用户请求取消")
        if getattr(self,"dot_flow",None):
            self.cancel_dot_flow()
            return
        if not self.worker_job.stop():
            self.log_event("结束当前任务进程，外部工具状态需另行核实")
            proc.kill()

    def say(self,message):
        self.status.setText(message.replace("\n"," ")[:90])
        self.status.setToolTip(message)
        if getattr(self,"task",None)=="skill_full" and message.startswith("完整 Skill · "):
            import re
            match=re.search(r"完整 Skill · ([1-6])/6",message)
            if match:
                self.phase_bar.show()
                # Progress label alone is not proof a prior stage passed. Read the
                # active run's actual local ledger for display only.
                try:
                    ledger_path=self.run/"skill-flow.json"
                    if ledger_path.is_file() and ledger_path.stat().st_size<32*1024*1024:
                        ledger=json.loads(ledger_path.read_text("utf8"))
                        if ledger.get("protocol")=="easyeco-skill-flow-v1" and Path(ledger.get("source","")).resolve()==self.index.resolve():
                            self.set_stage_status(results=ledger.get("stages",[]))
                except (OSError,ValueError,TypeError,AttributeError):pass
                self.set_stage_status(STAGES[int(match.group(1))-1][0],"running")

    def load_failed(self,error,text=None):
        self.show_work_area()
        # A failed new selection must never leave the previously loaded design
        # available for execution under the user's new-project expectation.
        self.load_blocked=True
        self._pending_problem=None
        self.index=None;self.source_input=None;self.requested_source=None
        self.output=None;self.output_override=self.constructor_output;self.output_error=str(error)
        self.data={};self.saved.clear();self.run=None;self.rows=[];self.action=None
        self.command.clear();self.folder.setEnabled(False);self.report.setEnabled(False);self.nextbtn.hide()
        self.net.blockSignals(True);self.layer.blockSignals(True)
        self.net.clear();self.layer.clear();self.net.blockSignals(False);self.layer.blockSignals(False)
        self.board.draw({},0,"",{})
        for t in self.tables:t.setRowCount(0)
        for l in self.metrics:l.setText("—")
        self.project.setCurrentIndex(0);self.project.setToolTip("未打开工程")
        self.outbtn.setToolTip("加载失败，请重新打开源工程")
        self.stack.setCurrentIndex(0);self.raw.setPlainText(feedback.diagnostic(error,text));self.tabs.setCurrentIndex(5)
        self.go.setEnabled(False);self.note.setText("旧工程已清空，请重新打开。")
        self.say("工程读取失败："+str(error))

    def load(self,path):
        if not path or self.proc:
            return
        try:
            requested=normalized_source(path)
            trusted=[import_parent(None),ROOT.parent.parent/"EasyECO-Imports"]
            old=self.settings.value("output","")
            if old:trusted.append(Path(old)/"_imports")
            requested=recover_origin(requested,trusted)
            if requested.parent.parent.name.startswith("load-") and (requested.parent.parent/"conversion-cache-evidence.json").exists():
                raise ValueError("旧转换位置无法核实，请选择原始工程")
        except (OSError,ValueError,KeyError,TypeError) as exc:
            self.load_failed(exc);return
        if requested!=self.requested_source:
            self.output_override=self.constructor_output
        self.load_blocked=False
        self.requested_source=requested
        self.source_input=requested
        self.output=self.output_override
        self.output_error=None
        self.index=requested
        self.data={}
        self.saved.clear()
        self.command.clear()
        self.key=""
        self._phase_source=None
        self._suppress_panel_open=True
        try:
            self.switch("audit",{})
            self.key=""
            self.select(self.items["audit"])
        finally:self._suppress_panel_open=False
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
        self.update_strip()
        self.raw.clear()
        self.board.scene().clear()
        self.rows=[]
        for t in self.tables:
            t.setRowCount(0)
        for l in self.metrics:
            l.setText("—")
        self.project.setToolTip(str(self.index))
        self.project.setCurrentIndex(0)
        load_args=[str(ROOT/"desktop_tasks.py"),str(self.index)]
        if self.constructor_output:load_args.append(str(self.constructor_output))
        self.launch(load_args,"读取工程 / 需要时原生导入",self.loaded)

    def loaded(self,code,data,text):
        self.show_work_area()
        if code:
            self.load_failed(data.get("error","未知错误"),text)
            return
        self.load_blocked=False
        # The importer returns an actual saved index outside the original archive.
        # Keep that resolved index for all 30 downstream tools and recent projects.
        self.index=Path(data.get("project_index",str(self.index))).resolve()
        self.project.setToolTip(str(self.index)+(("\n原始工程："+data["source_input"]) if data.get("source_input") and data["source_input"]!=str(self.index) else ""))
        self.data=data
        # Only the selected original input, never the cache working index, decides output.
        self.source_input=normalized_source(self.requested_source or data.get("source_input") or self.index)
        if self.output_override is None:
            try:
                self.output=plan_output(self.source_input)
                self.output_error=None
            except (OSError,ValueError) as exc:
                self.output=None;self.output_error=str(exc)
        else:self.output=self.output_override
        self.outbtn.setToolTip(str(self.output) if self.output else self.output_error or "请选择输出目录")
        path=str(self.source_input)
        recent=[path]+[self.project.itemData(i) for i in range(1,self.project.count()) if self.project.itemData(i)!=path]
        self.settings.setValue("recent",recent[:10])
        self.revisions[path]=data.get("design_revision","")
        self.revisions={k:self.revisions.get(k,"") for k in recent[:10]}
        self.settings.setValue("recent_revisions",json.dumps(self.revisions))
        self.project.clear()
        for p in [""]+recent[:10]:
            self.add_recent(p)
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
        rd=data.get("regions",{})
        area_nets={n for o in rd.get("objects",[]) for n in [o.get("net"),*o.get("networks",[])] if n}
        for n in sorted(set(nets)|{r[6] for r in data["paths"] if r[6]}|area_nets):
            self.net.addItem(n,n)
        self.layer.clear()
        self.layer.addItem("全部层（叠加）",0)
        active=rd.get("copper_layers",[])
        used={r[5] for r in data["paths"]}|{o["layerId"] for o in data["parts"].values() if o.get("layerId") in (1,2)}|set(active)
        for z in list(active)+sorted(used-set(active)):
            name=rd.get("layer_names",{}).get(str(z),"")
            label_name={1:"顶层",2:"底层",3:"顶丝印",4:"底丝印"}.get(z,name or "层")
            self.layer.addItem(f"L{z} · {label_name}",z)
        top=self.layer.findData(1)
        if top>=0:self.layer.setCurrentIndex(top)
        self.bottom_view.blockSignals(True)
        self.bottom_view.setChecked(False)
        self.bottom_view.blockSignals(False)
        self.board.set_bottom_view(False)
        self.board.set_layer_focus(None)
        self.layer.blockSignals(False)
        self.net.blockSignals(False)
        self.stack.setCurrentIndex(0)
        self.render()
        items=data["bom"].get("items",{})
        fill(self.material,["位号","参数","供应商料号","制造商型号","器件"],[
            [r,o.get("Value"),o.get("Supplier Part"),o.get("Manufacturer Part"),o.get("Name")] for r,o in items.items()])
        fill(self.networks,["网络","引脚数","端点"],[
            [n,len(p),"   ".join(f"{v['ref']}.{v['pin']}" for v in p)] for n,p in nets.items()])
        self.tracks.clearSpans()
        self.tracks.setRowCount(0)
        fill(self.tracks,["网络","线段 ID","层","线宽 / mil","起点","终点"],[
            [n,i,z,w,f"{x}, {y}",f"{u}, {v}"] for x,y,u,v,w,z,n,i in data["paths"]])
        if not data["paths"]:
            self.tracks.setRowCount(1)
            self.tracks.setSpan(0,0,1,self.tracks.columnCount())
            self.tracks.setItem(0,0,QTableWidgetItem("当前 PCB 没有直线走线可列出。仅有圆弧、过孔或铺铜时，请在 PCB 预览查看。"))
        self.raw.setPlainText(feedback.audit_details(audit))
        source="原生转换副本" if data.get("source_input") and data.get("source_input")!=str(self.index) else "工程"
        self.tabs.setTabText(self.tabs.indexOf(self.material),"PCB器件（非BOM）" if data.get("pcb_only") else "物料")
        if data.get("blank_pcb"):
            self._suppress_panel_open=True
            try:self.switch("doctor",{})
            finally:self._suppress_panel_open=False
            self.raw.setPlainText(json.dumps({"audit":audit,"schematic_pages":data["schematic_pages"],"bom_error":data["bom"].get("error")},ensure_ascii=False,indent=2))
            self.say(source+"已载入：空 PCB 只读，原理图 "+str(data["pages"])+" 页；未进行电气一致性核对")
        elif data.get("pcb_only"):
            self._suppress_panel_open=True
            try:self.switch("inspect",{})
            finally:self._suppress_panel_open=False
            self.note.setText("仅 PCB 工程：只读预览与器件检查；缺少原理图的任务禁止执行。")
            self.say(source+"已载入 · 仅 PCB 只读，未进行原理图一致性核对")
        elif audit.get("error") or data["bom"].get("error"):
            detail=json.dumps({"audit":audit,"bom_error":data["bom"].get("error")},ensure_ascii=False,indent=2)
            self.raw.setPlainText(detail)
            self.say(source+"已载入，审计/物料证据不完整；不能判通过，详情见右侧")
        else:
            self.say(source+"已载入    ·    本地解析待核项 "+str(audit.get("summary",{}).get("issues","未完成"))+"    ·    单击预览或双击表格行可带入参数")
        if self._pending_problem:
            expected,meta,proof=self._pending_problem;self._pending_problem=None
            from transaction import binding
            try:
                if self.index.resolve()==expected and binding(self.index)==proof:self.show_problem(meta,proof)
                else:self.say("候选版本在加载期间变化，停止问题定位")
            except (ValueError,OSError):self.say("候选证据无法核对，停止问题定位")

    def change_bottom_view(self,enabled):
        if enabled and self.layer.currentData() not in (2,4):
            bottom=self.layer.findData(2)
            if bottom>=0:self.layer.setCurrentIndex(bottom)
            else:
                self.bottom_view.blockSignals(True);self.bottom_view.setChecked(False);self.bottom_view.blockSignals(False)
                enabled=False
        self.board.set_bottom_view(enabled)
        self.render()

    def render(self,*_):
        if self.bottom_view.isChecked() and self.layer.currentData() not in (2,4):
            self.bottom_view.blockSignals(True);self.bottom_view.setChecked(False);self.bottom_view.blockSignals(False)
        self.board.set_bottom_view(self.bottom_view.isChecked())
        self.board.draw(self.data,self.layer.currentData(),self.net.currentData(),self.area_visibility())
        self.update_area_summary()
        self.highlight_picks()

    def area_changed(self,*_):
        self.board.draw(self.data,self.layer.currentData(),self.net.currentData(),
                        self.area_visibility(),fit_view=False)
        self.update_area_summary()
        self.highlight_picks()

    def area_visibility(self):
        return {k:w.isChecked() for k,w in self.area_checks.items()}

    def update_area_summary(self):
        rd=self.data.get("regions")
        if not rd:
            self.area_summary.setText("没有可用的原生区域源数据")
            self.area_summary.setToolTip("无法从板框或覆铜定义推断铜形")
            return
        counts={k:sum(c==k for c,_ in self.board.visible_area_ids) for k in AREA_TITLES}
        total=rd.get("totals",{})
        names={"pour":"定义","cached":"缓存","fill":"填充/折线","keepout":"禁区"}
        msg="  ·  ".join(f"{names[k]} {counts[k]}/{total.get(k,0)}" for k in names)
        missing=len(rd.get("missing_cache",[]));skipped=len(rd.get("omitted",[]))
        ignored=sum(o.get("ignored_paths",0) for o in rd.get("objects",[]))
        if missing:msg+=f"  ·  {missing} 个铺铜无缓存"
        if skipped:msg+=f"  ·  {skipped} 个不支持/异常未绘制"
        if ignored:msg+=f"  ·  {ignored} 个原生忽略的子路径"
        visual=self.data.get("visual",{})
        missing_fp=len(visual.get("missing_footprints",[]))
        skipped_visual=len(visual.get("omitted",[]))
        if missing_fp:msg+=f"  ·  {missing_fp} 器件缺封装"
        if skipped_visual:msg+=f"  ·  {skipped_visual} 图元未绘制"
        missing_fonts=getattr(self.board,"font_omitted",[])
        if missing_fonts:msg+=f"  ·  {len(missing_fonts)} 文本缺可用字体"
        excluded=rd.get("excluded",{})
        empty=excluded.get("orphan_cache_empty",0)
        stale=excluded.get("orphan_cache_shapes",0)
        if empty+stale:msg+=f"  ·  未关联缓存 {empty} 空 / {stale} 有图形（不计为铺铜）"
        else:msg+="  ·  缓存不等于制造铜层"
        self.area_summary.setText(msg)
        self.area_toggle.setToolTip(msg+"；点击查看区域选项")
        notes=["数量：当前显示 / 原生对象。区域只是读取和预览，不执行修改或重铺铜。",
               "普通路径按 mil；POURED 缓存按 10 mil。缓存可能过期，制造前请在 EDA 重铺铜并验证 Gerber。",
               "禁区与网络无关，过滤网络时仍可显示；非铜层 FILL/POLY、槽孔及其他 REGION 不冒充铜。",
               "排除对象："+json.dumps(rd.get("excluded",{}),ensure_ascii=False),
               "无有效缓存的 POUR："+", ".join(rd.get("missing_cache",[]))]
        notes += [f"{o['source_type']} {o['id']}：{o['reason']}" for o in rd.get("omitted",[])[:20]]
        if visual:
            notes.append("原生视觉源："+json.dumps(visual.get("counts",{}),ensure_ascii=False))
            notes.append("可见文字取原生内容、锚点、角度与镜像；内置字形用系统字体近似。未验证孔偏移与字形制造精度。")
            if missing_fonts:notes.append("无法描绘字形："+"；".join(f"{i} {t}" for i,t in missing_fonts[:20]))
            notes.append("缺失封装："+", ".join(visual.get("missing_footprints",[])))
            if visual.get("device_fallback"):notes.append("原生 DEVICE 精确补读封装（不改变工程）："+json.dumps(visual["device_fallback"],ensure_ascii=False))
            notes.extend(f"{o['domain']} {o['source_type']} {o['id']}：{o['reason']}" for o in visual.get("omitted",[])[:15])
        self.area_summary.setToolTip("\n".join(notes))

    def view_area(self,obj):
        self.area_selected=(obj["category"],obj["id"])
        self.board.highlight_area(self.area_selected)
        self.pick_hint.show();self.pick_hint.setText(meta_text(obj).replace("\n"," · "))
        self.raw.setPlainText(json.dumps(obj,ensure_ascii=False,indent=2))
        self.say("区域只读详情 · "+obj["source_type"]+" · "+str(obj["id"]))



    PICK_FIELDS=("ref","donor","refs","pair","net","nets","ids","nc","protect","ground")
    MULTI_FIELDS={"refs","pair","nets","ids","nc","protect"}

    def refresh_pick_fields(self):
        self.pick_field.blockSignals(True)
        self.pick_field.clear()
        self.pick_field.addItem("仅查看对象","")
        self.pick_field.addItem("查看区域（只读）","area")
        # For a route adjustment, prefer exact segments. For pin exchange, choose
        # the component first; the user can select the pair field next.
        fields=[k for k in self.PICK_FIELDS if k in self.inputs]
        for k in fields:
            title="保护器件" if k=="refs" and self.key=="request" else LABELS[k]
            self.pick_field.addItem("点选："+title,k)
        default=next((k for k in ("ids","ref","refs","nc","nets","net","ground","protect") if k in fields),"")
        self.pick_field.setCurrentIndex(self.pick_field.findData(default))
        self.pick_field.blockSignals(False)
        self.pick_field_changed()

    def pick_field_changed(self,*_):
        field=self.pick_field.currentData() or ""
        self.pick_add.setVisible(field in self.MULTI_FIELDS)
        self.pick_clear.setVisible(bool(field))
        self.pick_add.setEnabled(field in self.MULTI_FIELDS)
        self.pick_add.setChecked(field in self.MULTI_FIELDS)
        self.pick_clear.setEnabled(bool(field))
        self.board.area_mode=field=="area"
        self.area_selected=None
        self.pick_hint.setVisible(bool(field))
        self.pick_field.setToolTip("点击 PCB 对象查看属性，或切换点选参数")
        self.pick_hint.setText("点击区域查看原生属性；定义只选边界，缓存并非制造铜层，不填写修改参数。" if field=="area" else
                              "点击 PCB 对象查看真实属性" if not field else
                              "点击图中对象，自动填入当前参数；重叠候选会要求确认。")
        self.highlight_picks()

    def clear_pick(self):
        field=self.pick_field.currentData()
        if field=="area" and not self.proc:
            self.area_selected=None
            self.board.highlight_area(None)
            self.pick_hint.show();self.pick_hint.setText("已清空区域选择")
            return
        if field in self.inputs and not self.proc:
            self.inputs[field].clear()
            if field=="ref" and self.key=="request":
                self.inputs["pair"].clear()
            self.pick_hint.show();self.pick_hint.setText("已清空 "+LABELS[field])
            self.highlight_picks()

    def pick_values(self,field):
        return words(self.inputs[field].text()) if field in self.inputs else []

    def highlight_picks(self,*_):
        field=self.pick_field.currentData() or ""
        selected=set(self.pick_values(field))
        ref=self.inputs["ref"].text().strip() if "ref" in self.inputs else ""
        bynet="bynet" in self.inputs and self.inputs["bynet"].isChecked()
        def matches(o):
            if not o:
                return False
            if field in ("ref","donor","refs"):
                return o.get("ref") in selected
            if field in ("net","nets","protect","ground"):
                return o.get("net") in selected
            if field=="ids":
                return o.get("kind")=="trace" and o.get("id") in selected
            if field=="nc":
                return o.get("kind")=="pad" and o.get("known") and o.get("net")=="NC" and f"{o['ref']}.{o['pin']}" in selected
            if field=="pair":
                return o.get("kind")=="pad" and o.get("ref")==ref and o.get("net" if bynet else "pin") in selected
            return False
        self.board.highlight(matches)
        self.board.highlight_area(self.area_selected if field=="area" else None)

    def describe_pick(self,o):
        kind=o["kind"]
        if kind=="region":return meta_text(o).replace("\n"," · ")
        net=o.get("net") or "未知/未标网络"
        if kind=="part":
            return f"器件 {o['ref']} · L{o['layer']}"
        if kind=="pad":
            layer="通孔" if o["layer"]==12 else f"L{o['layer']}"
            return f"焊盘 {o['ref']}.{o['pin']} · {net} · {layer}"
        if kind=="board_pad":
            return f"独立焊盘/孔 {net} · L{o['layer']} · ID {o['id']}"
        if kind=="trace":
            return f"走线 {net} · L{o['layer']} · ID {o['id']}"
        if kind in ("arc","copper"):
            return f"{'圆弧走线' if kind=='arc' else '泪滴/铜图元'} {net} · L{o['layer']} · ID {o['id']}"
        return f"过孔 {net} · 通孔"

    def pick_on_board(self,hits):
        if self.proc:
            return
        field=self.pick_field.currentData() or ""
        options={}
        for o in hits:
            kind=o["kind"]
            target=None
            if field=="area":
                if kind=="region":target=(o["category"],o["id"])
            elif kind=="region":
                continue
            elif field in ("ref","donor","refs"):
                target=o.get("ref") if kind in ("part","pad") else None
            elif field in ("net","nets","protect","ground"):
                net=o.get("net")
                target=net if net and net!="NC" else None
            elif field=="ids" and kind=="trace" and o.get("net") and o.get("net")!="NC":
                target=(o["id"],o["net"],o["layer"])
            elif field=="pair" and kind=="pad":
                target=(o["ref"],o["pin"])
            elif field=="nc" and kind=="pad" and o.get("known") and o.get("net")=="NC":
                target=(o["ref"],o["pin"])
            elif not field:
                target=tuple(sorted(o.items()))
            if target:
                options.setdefault(target,o)
        if not options:
            if field=="area":
                self.pick_hint.show();self.pick_hint.setText("此处没有可用区域。请检查层、网络、区域开关和未绘制提示；定义需点击边界。")
                return
            self.pick_hint.show();self.pick_hint.setText("没有适用的可选对象。请切换点选参数、层或网络；未知网络不是 NC。" if field=="nc" else
                                   "没有适用的可选对象。请切换点选参数、层或网络；未绘制的几何请用列表。")
            return
        choices=list(options.values())
        if len(choices)>1:
            titles=[f"{i+1}. {self.describe_pick(o)}" for i,o in enumerate(choices)]
            chosen,ok=QInputDialog.getItem(self,"确认重叠对象","此处有多个可选对象，请确认：",titles,0,False)
            if not ok:
                return
            obj=choices[titles.index(chosen)]
        else:
            obj=choices[0]
        if field=="area":
            self.view_area(obj)
            return
        if not field:
            self.pick_hint.show();self.pick_hint.setText(self.describe_pick(obj))
            self.board.highlight(lambda o:o==obj)
            return
        try:
            self.apply_pick(field,obj)
        except ValueError as exc:
            self.pick_hint.show();self.pick_hint.setText(str(exc))
            self.say(str(exc))
            return
        self.pick_hint.show();self.pick_hint.setText("已带入 "+LABELS[field]+" · "+self.describe_pick(obj))
        self.highlight_picks()

    def apply_pick(self,field,o):
        if field not in self.inputs:
            raise ValueError("请选择可点选的当前任务参数")
        def token(value):
            if not isinstance(value,str) or words(value)!=[value]:
                raise ValueError("该标识无法由当前表单安全表示，请使用其他工具")
            return value
        def values_for(value,limit=None):
            value=token(value)
            vals=self.pick_values(field) if self.pick_add.isChecked() and field in self.MULTI_FIELDS else []
            if value not in vals:
                vals.append(value)
            if limit is not None and len(vals)>limit:
                raise ValueError("该字段最多允许 "+str(limit)+" 个对象，请先清空或取消累加")
            return vals
        def put(k,vals):
            self.inputs[k].setText(" ".join(vals))
        if field in ("ref","donor","refs"):
            ref=token(o["ref"])
            if self.key=="substitute":
                other="donor" if field=="ref" else "ref"
                if self.inputs[other].text().strip()==ref:
                    raise ValueError("目标和参考器件必须不同")
                item=self.data.get("bom",{}).get("items",{}).get(ref,{})
                self.inputs["old" if field=="ref" else "new"].setText(str(item.get("Supplier Part") or ""))
            if field=="ref" and self.key=="request" and self.inputs["ref"].text().strip()!=ref:
                self.inputs["pair"].clear()
            put(field,values_for(ref))
        elif field in ("net","nets","protect","ground"):
            net=token(o.get("net"))
            if net=="NC":
                raise ValueError("NC 不能作为走线或电源网络")
            vals=values_for(net)
            if field in ("net","nets") and self.pick_values("ids"):
                byid={r[7]:r[6] for r in self.data.get("paths",[])}
                if any(byid.get(i) not in vals for i in self.pick_values("ids")):
                    raise ValueError("已选线段与该网络不一致，请先清空线段 ID")
            put(field,vals)
        elif field=="ids":
            if o.get("kind")!="trace":
                raise ValueError("请选择可见的直走线")
            ident=token(o.get("id"))
            vals=values_for(ident,3 if self.key=="slide" else 1 if self.key=="bridge" else None)
            byid={}
            for r in self.data.get("paths",[]):
                byid.setdefault(r[7],[]).append(r)
            nets=[]
            for i in vals:
                matches=byid.get(i,[])
                if len(matches)!=1:
                    raise ValueError("线段 ID 不存在或不唯一，请清空后重新选择")
                n=token(matches[0][6])
                if n=="NC":
                    raise ValueError("NC 不能作为走线网络")
                if n not in nets:
                    nets.append(n)
            if "net" in self.inputs and len(nets)!=1:
                raise ValueError("此任务的线段必须属于同一网络")
            # Keep IDs in click order (important for three-segment slide).
            put(field,vals)
            if "net" in self.inputs:
                put("net",nets)
            if "nets" in self.inputs:
                put("nets",nets)
        elif field=="pair":
            if o.get("kind")!="pad":
                raise ValueError("请选择目标器件上的焊盘")
            ref=token(o["ref"])
            target=self.inputs["ref"].text().strip()
            if target and target!=ref:
                raise ValueError("请选择当前目标器件 "+target+" 上的焊盘；改目标前请清空配对")
            bynet=self.inputs["bynet"].isChecked()
            v=o.get("net") if bynet else o.get("pin")
            if bynet and (not o.get("known") or v=="NC"):
                raise ValueError("该焊盘没有已知可交换的信号网络")
            vals=values_for(v,2)
            if not target:
                put("ref",[ref])
            put(field,vals)
        elif field=="nc":
            if o.get("kind")!="pad" or not o.get("known") or o.get("net")!="NC":
                raise ValueError("仅可填入源数据显式标记为 NC 的焊盘；未知网络不视作 NC")
            pin=token(f"{o['ref']}.{o['pin']}")
            vals=values_for(pin)
            if QMessageBox.question(self,"确认 NC",f"请确认 {pin} 确实为应隔离的悬空引脚。\n确认后仅填写参数，不立即修改工程。",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                raise ValueError("已取消 NC 选择")
            put(field,vals)
        else:
            raise ValueError("此参数不支持图上点选")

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
        if not self.data.get("paths"):return
        n=self.tracks.item(r,0).text()
        self.switch(self.key if "ids" in self.inputs else "reroute",dict(net=n,nets=n,ids=self.tracks.item(r,1).text()))
        self.net.setCurrentIndex(self.net.findData(n))
        self.tabs.setCurrentIndex(0)

    def toggle_command(self):
        self.update_strip()
        if self.command_toggle.isChecked():self.command.setFocus()

    def update_strip(self):
        can_type=self.tabs.currentIndex() in (0,5)
        self.command_toggle.setVisible(can_type)
        typing=can_type and self.command_toggle.isChecked()
        self.quickbtn.setVisible(typing)
        self.command.setVisible(typing)
        self.action_strip.setVisible(typing or not can_type or self.folder.isEnabled() or self.report.isEnabled() or not self.nextbtn.isHidden())

    def change_tab(self,i):
        self.filter.clear()
        self.filter.setVisible(i in (1,2,3,4))
        if hasattr(self,"action_strip"):self.update_strip()
        if i in (1,2,3,4):
            self.filter_table("")

    def filter_table(self,q):
        t=self.tabs.currentWidget()
        if isinstance(t,QTableWidget):
            for r in range(t.rowCount()):
                t.setRowHidden(r,bool(q) and not any(q.lower() in t.item(r,c).text().lower() for c in range(t.columnCount()) if t.item(r,c)))

    def comparison_loaded(self,field,code,data,text):
        if code or not data.get("project_index"):
            self.raw.setPlainText(feedback.diagnostic(data.get("error",text),text))
            self.tabs.setCurrentIndex(5)
            self.say("对比工程导入失败；源工程不变，查看详情")
            return
        self.inputs[field].setText(data["project_index"])
        self.start()

    def begin_dot_flow(self,key,values,run,args,config):
        from dot_bridge import project_binding
        config=dict(config,dot_source=str(self.source_input or self.index))
        source_identity=project_binding(config,self.index)
        revisions,count=dot_budget(key,values)
        minutes=values.get("_dot_until_minutes",0)
        flow=dict(key=key,values=dict(values),run=run,index=self.index,source=self.source_input,
                  state="running",stage=None,count=count,max_revisions=revisions,until_minutes=minutes,session_id=None,
                  config=config,identity=source_identity,dialog=None)
        dialog=DotFlowDialog(self,flow)
        flow["dialog"]=dialog
        self.dot_flow=flow
        dialog.show()
        import hashlib
        from dot_bridge import _json_bytes
        expected_binding=hashlib.sha256(_json_bytes(source_identity)).hexdigest()
        args.extend(["--dot-source",str(self.source_input or self.index),"--dot-wait",
                     "--dot-binding-sha",expected_binding,"--dot-wait-seconds",str(minutes*60 if minutes>0 else DOT_FLOW_TIMEOUT_SECONDS),"--geometry-preview"])
        args.extend(["--dot-until-minutes",str(DOT_AUTOMATIC)])
        self.launch(args,"Dot 只读预览",lambda c,d,t:self.dot_flow_result(flow,c,d,t))

    def show_dot_pending(self,data):
        flow=self.dot_flow
        if not flow or flow["state"] in ("cancelled","stopping","stopped"):return
        session=data.get("session_id")
        if not session or (flow["session_id"] and session!=flow["session_id"]):
            self.cancel_dot_flow()
            return
        flow["session_id"]=session
        flow["state"]="waiting";flow["stage"]=data["stage"];flow["round"]=data.get("round",1)
        self.say("等待 Dot 回执 · 本地独立副本自动续跑" if flow.get("full_skill") else "等待 Dot 回执 · 本地自动续跑，未生成工程副本")
        flow["dialog"].set_pending(data)

    def dot_event(self,kind,data):
        flow=self.dot_flow
        if not flow or flow["state"] in ("cancelled","stopping","stopped"):return
        if kind=="PENDING":
            self.show_dot_pending(data);return
        if data.get("session_id")!=flow.get("session_id"):return
        if kind=="ACCEPTED":
            flow["state"]="running"
            flow["dialog"].set_accepted(data)
            self.say("已校验 Dot 回执；正在本地继续")
        elif kind=="REWORK":
            flow["state"]="running";flow["round"]=data.get("round",flow.get("round",1))
            flow["dialog"].set_rework(data)
            self.say("独立复核要求修订 · 仅在本次授权范围内返工")
        elif kind=="ERROR":
            terminal=bool(flow.get("max_revisions") or flow.get("until_minutes"))
            flow["state"]="stopping" if terminal else "error"
            flow["dialog"].set_error(data,terminal=terminal)
            self.say("Dot 回执异常，有界流程停止" if terminal else "Dot 回执异常，等待手动重试或取消")

    def retry_dot_flow(self):
        flow=self.dot_flow
        if flow and flow["state"]=="error" and self.proc:
            flow["state"]="waiting";flow["dialog"].retry_btn.setEnabled(False)
            flow["dialog"].status_label.setText("已请求手动重试，等待文件稳定和重新校验。")
            self.proc.write(b"retry\n")

    def _close_dot_dialog(self,flow):
        dialog=flow.get("dialog")
        if dialog:dialog.done_by_owner();flow["dialog"]=None
        if self.dot_flow is flow:self.dot_flow=None

    def cancel_dot_flow(self):
        flow=self.dot_flow
        if not flow:return
        if self.proc:
            self.cancelling=True
            self.activity="正在取消"
            self.cancel_task_btn.setEnabled(False)
            flow["state"]="cancelled"
            active=self.proc
            def stop_cancelled_worker():
                if self.proc is active and self.cancelling:
                    if not self.worker_job.stop():active.kill()
            if not flow.get("full_skill"):
                QTimer.singleShot(5000,stop_cancelled_worker)
            self.proc.write(b"cancel\n")
            self.proc.closeWriteChannel()
            # The active process may be finishing local geometry. Wait for its
            # graceful exit, and never present/approve a cancelled result.
            self.say("已请求取消完整 Skill，保留独立诊断候选" if flow.get("full_skill") else "已请求取消 Dot 预览，正在结束本地只读进程")
            if flow.get("dialog"):
                flow["dialog"].done_by_owner();flow["dialog"]=None
        else:
            self._close_dot_dialog(flow)
            self.say("Dot 预览已关闭；没有生成工程副本")

    def dot_flow_result(self,flow,code,data,text):
        if self.dot_flow is not flow:return
        if flow["state"]=="cancelled":
            self._close_dot_dialog(flow)
            self.say("已取消 Dot 预览；没有生成工程副本")
            return
        accepted=not flow.get("until_minutes") or (isinstance(data.get("edits"),dict) and data["edits"].get("rework_status")=="accepted")
        if code or not data.get("after") or not accepted or flow["state"] in ("stopping","stopped"):
            flow["state"]="stopped"
            failed=dict(data,error=str(data.get("error",text or "未确认通过的预览；需要重新授权。")))
            flow["dialog"].set_error(failed,terminal=True)
            self.say("Dot 预览已停止；需要重新确认，不会生成副本")
            return
        try:
            import ai_service
            from dot_bridge import project_binding
            active=ai_service.load()
            conf=flow["config"]
            if (self.key!=flow["key"] or self.index!=flow["index"] or self.source_input!=flow["source"] or
                    self.values()!=flow["values"] or any(active.get(k)!=conf.get(k) for k in ("enabled","mode","provider","model","dot_dir")) or
                    project_binding(conf,self.index)!=flow["identity"]):
                raise ValueError("工程、参数或 AI 设置已变化，请重新确认预览。")
        except (OSError,ValueError,KeyError) as exc:
            flow["state"]="stopped";flow["dialog"].set_error(dict(error=str(exc)),terminal=True)
            return
        self._close_dot_dialog(flow)
        self.show_preview(flow["key"],flow["values"],flow["run"],code,data,text)

    def show_preview(self,key,values,run,code,data,text):
        if data.get("dot_pending") is True:
            if self.dot_flow:self.show_dot_pending(data)
            else:QMessageBox.warning(self,"请重新确认 Dot 预览","本次未建立持续等待流程，请重新点击预览；已生成的请求会保留。")
            return
        if code or not data.get("after"):
            self.say("未生成副本，参数或板况不满足预览条件")
            message=data.get("error",text)
            message={"unsupported pad geometry":"当前布线算法无法处理板上部分焊盘的形状、角度或偏移，未生成走线。",
                     "layout and direct routing require an unrouted board":"已有走线或铜层几何，不能直接自动布局或布线。",
                     "only unrotated top placement supported":"当前算法要求全板器件均在顶层且无旋转。",
                     "no bounding-box wirelength improvement":"试排后没有更短的方案，建议保留原位置。"}.get(message,message)
            reason,action=feedback.explain(message)
            self.raw.setPlainText(reason+"\n"+action+"\n\n"+text)
            self.tabs.setCurrentIndex(5)
            box=QMessageBox(self)
            box.setWindowTitle("无法预览")
            box.setText(reason)
            box.setInformativeText(action)
            box.setDetailedText(text)
            box.exec()
            return
        self.say("预览已就绪，尚未生成副本")
        try:
            if self.output is None:data["warning"]=(data.get("warning","")+"  请先设置输出目录后再生成副本。")
            dialog=ChangePreview(self,key,data,run)
            accepted=dialog.exec()
            dialog.deleteLater()
            if not accepted or data.get("warning"):
                self.say("已返回调整，未生成工程副本")
                return
            from transaction import binding
            if self.key!=key or self.values()!=values or binding(self.index)!=data["files"]:
                raise ValueError("工程或参数已变化，请重新预览。")
            self.start(approved_run=run,policy=data.get("edits",{}).get("ai_policy"))
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"请检查预览",str(exc))

    def confirm_paths(self,title,message,paths):
        dlg=QDialog(self)
        dlg.setWindowTitle(title);dlg.setModal(True)
        available=self.screen().availableGeometry()
        dlg.resize(min(660,max(440,available.width()-100)),min(440,max(330,available.height()-100)))
        l=QVBoxLayout(dlg);l.setContentsMargins(14,14,14,14);l.setSpacing(9)
        heading=label(title,"heading");heading.setWordWrap(True);l.addWidget(heading)
        info=label(message);info.setWordWrap(True);l.addWidget(info)
        fields=QPlainTextEdit();fields.setReadOnly(True)
        from PyQt6.QtGui import QTextOption
        fields.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        fields.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
        raw="\n\n".join(str(name)+"\n"+str(path) for name,path in paths)
        fields.setPlainText(raw);fields.setAccessibleName("完整原始工程与输出路径")
        l.addWidget(fields,1)
        bar,row=box(True,"",0,8)
        copybtn=button("复制完整路径",lambda:QApplication.clipboard().setText(raw))
        copybtn.setAutoDefault(False);copybtn.setDefault(False)
        copybtn.setToolTip("复制真实完整路径，无省略号、无自动插入换行")
        row.addWidget(copybtn);row.addStretch()
        choices=QDialogButtonBox(QDialogButtonBox.StandardButton.Yes|QDialogButtonBox.StandardButton.No)
        yes=choices.button(QDialogButtonBox.StandardButton.Yes);no=choices.button(QDialogButtonBox.StandardButton.No)
        yes.setText("确认执行");yes.setObjectName("primary")
        no.setText("取消");no.setAutoDefault(True);no.setDefault(True);yes.setAutoDefault(False);yes.setDefault(False)
        choices.accepted.connect(dlg.accept);choices.rejected.connect(dlg.reject)
        row.addWidget(choices);l.addWidget(bar)
        def focus_cancel():
            no.setFocus(Qt.FocusReason.OtherFocusReason);no.setDefault(True)
        focus_cancel();QTimer.singleShot(0,focus_cancel)
        return dlg.exec()==QDialog.DialogCode.Accepted

    def start(self,*,approved_run=None,policy=None):
        if self.proc or self.dot_flow:
            return
        key=self.key
        if key=="routes" and self.screen_issues():
            self.show_restrictions()
            return
        route_api_approval=None
        try:
            if self.load_blocked:
                raise ValueError("工程加载失败，旧工程已清空，请重新打开。")
            if key not in ("doctor","replay") and not self.index:
                raise ValueError("请先打开工程")
            if self.data.get("blank_pcb") and key not in BLANK_PCB_TASKS:
                raise ValueError("空 PCB 只读；该任务需要真实 PCB 证据。")
            if self.data.get("pcb_only") and key not in PCB_ONLY_TASKS:
                raise ValueError("该工程只有 PCB，缺少原理图；此任务不能执行。")
            if self.output is None and (key not in GEOMETRY_TASKS or approved_run is not None):
                raise ValueError(self.output_error or "请先选择工程或手动选择输出位置。")
            comparisons=[]
            for field in ("before","after"):
                other=self.values().get(field)
                if not other:continue
                path=Path(other).expanduser().resolve(strict=True)
                if path.is_file() and path.suffix.lower() in CONVERTIBLE:
                    self.launch([str(ROOT/"project_input.py"),str(path)],
                                "在独立目录转换对比工程",lambda c,d,t,f=field:self.comparison_loaded(f,c,d,t))
                    return
                normalized=saved_project(path)
                from pcb_review import inspect_project
                inspect_project(normalized)
                self.inputs[field].setText(str(normalized))
                comparisons.append(normalized)
            run=approved_run or (self.output or Path("."))/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+key)
            if key in GEOMETRY_TASKS and approved_run is None:
                values=self.values()
                visual_enabled=False
                if values.get("_ai"):
                    import ai_service
                    c=ai_service.load()
                    if not c["enabled"] or c.get("mode","api")!=values.get("_ai_mode") or c.get("provider","")!=values.get("_ai_provider"):
                        raise ValueError("AI 设置已变化，请重新选择工具和参数。")
                    mode=c.get("mode","api")
                    if mode=="dot":
                        info=dot_scope_text(key,values)
                    else:
                        info=f"将由 {c['provider']} 处理 PCB 规划/复核，发送内置技能、设计要求、器件位号/型号、网络、几何和检查摘要；不发送原工程。可能消耗模型额度或产生费用。"
                    if key=="global_route" and mode=="api":
                        question=QMessageBox(self)
                        question.setWindowTitle("确认 AI 任务范围")
                        question.setText(info+"\n可选图像复核要求模型支持图片，将发送本次试布顶底层图，最多两轮规划、试布与审核。无私人样板图。")
                        visual=QCheckBox("发送试布图并允许一次 AI 返工（额外模型用量）",question)
                        question.setCheckBox(visual)
                        question.setStandardButtons(QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
                        question.setDefaultButton(QMessageBox.StandardButton.No)
                        if question.exec()!=QMessageBox.StandardButton.Yes:return
                        visual_enabled=visual.isChecked()
                    elif QMessageBox.question(self,"确认 AI 任务范围",info if mode=="dot" else info+"\n\n是否开始预览？",
                                             QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                             QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                        return
                args,_=build(key,self.index,values,run)
                if visual_enabled:args.append("--visual-rework")
                if values.get("_ai") and values.get("_ai_mode")=="dot":
                    self.begin_dot_flow(key,values,run,args,c)
                    return
                self.launch(args+["--geometry-preview"],"计算变更预览",
                            lambda c,d,t:self.show_preview(key,values,run,c,d,t))
                return
            if key=="guided" and self.values().get("ask_ai"):
                import ai_service
                config=ai_service.load()
                if not config.get("enabled") or config.get("mode","api")!="api":
                    raise ValueError("关键路径 AI 规划需先在 AI 设置中启用 API 模式")
                if QMessageBox.question(self,"授权 API 规划",f"向 {config.get('provider')} 发送当前板框、焊盘、网名、关键端点与几何约束到已配置 API 生成路径。不会发送私人样板。可能产生费用。是否继续？",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            if key=="skill_full" and self.values().get("ask_dot"):
                v=self.values()
                if v.get("ask_ai") or v.get("preserve_layout") or v.get("route_engine")!="specified":
                    raise ValueError("完整 Dot 流程请选择指定路径，禁用 API 和保留旧布局")
                if QMessageBox.question(self,"授权当前 Dot 完整 Skill",
                    "从原始同一工程在独立副本执行 AI 三套功能布局、独立复核并指定所有实际网络的具体走线路径，再由本地精确执行和制造层复核。仅向当前 Dot 交接本案实际必要设计数据及本机 Skill，不上传完整工程或私人样板，不需要 API Key。真实反馈返工至通过或出现阻塞，可取消，每份请求最多等待30分钟。不会签收制造或发布。是否允许？",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            if key=="skill_full" and self.values().get("ask_ai"):
                if self.values().get("route_engine") in ("local","freerouting"):raise ValueError("请先选择 AI 指定路径或混合模式，再授权 API")
                import ai_service
                config=ai_service.load();route_api_approval=api_config_hash(config)
                if QMessageBox.question(self,"授权完整 Skill 路径规划",f"布局完成后向已配置的 {config.get('provider')} / {config.get('model')} 发送实际候选的板框、终端焊盘坐标/层/网络、关键网和工程约束，获取路径 JSON，不发送工程文件。可能产生费用；仍由本地几何与制造证据严格检查。是否允许？",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            if key=="skill_full":
                mode="诊断模式：未通过的必要阶段仍记未通过，仅有安全证据才继续收集，不签发结论。" if self.values().get("diagnostic") else "严格验收。仅当本地铺铜几何复核通过、仍待工程审核时，在副本继续收集诊断证据，不能签收。"
                if self.values().get("rules"):
                    mode+="\n额外约束文件可能包含板框、连接器和铺铜规则。请确认本次采用 "+self.values()["rules"]
                if not self.confirm_paths("完整 Skill · 操作独立副本",
                        mode+"\n将在独立副本执行原生预检、布局、试走布线、铺铜、精修和验收。缺项即停止，仅留下中间候选；未明确授权不调用 AI，不上传完整源工程或自动发布。仅显式授权的 API 或当前 Dot 可使用本案必要几何与约束数据。请暂停编辑源工程。",
                        [("源工程",self.source_input or self.index),("输出位置",run)]):
                    return
            if key in WRITES and key not in GEOMETRY_TASKS and key!="skill_full" and not self.confirm_paths("生成独立副本",
                    TASKS[key][1]+" · "+self.index.name+"\n请暂停编辑原工程；仅执行已确认范围。",
                    [("原始工程",self.source_input or self.index),("输出位置",run)]):
                return
            if self.output_override is None:
                actual=plan_output(self.source_input,create=True)
                if actual!=self.output:
                    raise ValueError("归档位置发生变化，请重新加载工程后确认")
            for project in ([self.index] if self.index else [])+comparisons:
                if not allowed_destination(project.parent,run):
                    raise ValueError("请选择独立输出目录，不能混入源工程文档")
            run.mkdir(parents=True,exist_ok=False)
            values=self.values()
            if route_api_approval:
                if api_config_hash(ai_service.load())!=route_api_approval:raise ValueError("API 配置已变化，请重新确认")
                values["_route_api_confirmed_sha256"]=route_api_approval
            if key=="skill_full" and values.get("ask_dot"):
                values["_dot_full_confirmed"]=True
            args,suffix=build(key,self.index,values,run)
            if key=="skill_full":
                args.extend(["--original-source",str(self.source_input or self.index)])
            elif values.get("_ai") and values.get("_ai_mode")=="dot":
                args.extend(["--dot-source",str(self.source_input or self.index)])
            if policy:
                receipt=run/"approved-plan.json"
                receipt.write_text(json.dumps(policy,ensure_ascii=False),"utf8")
                args.extend(["--reviewed-plan",str(receipt)])
            self.run=run
            self.suffix=suffix
            self.task=key
            self.params=values
            if key=="skill_full":self.set_stage_status(results=[]);self.phase_bar.show()
            self.rows=[]
            self.nextbtn.hide()
            self.report.setEnabled(False)
            self.folder.setEnabled(True)
            self.update_strip()
            self.filter.clear()
            self.raw.clear()
            fill(self.results,["任务","状态"],[[TASKS[key][1],"正在运行"]])
            self.tabs.setCurrentIndex(4)
            if key=="skill_full" and values.get("ask_dot"):
                flow=dict(key=key,values=dict(values),run=run,index=self.index,source=self.source_input,
                          state="running",stage=None,count=None,max_revisions=0,until_minutes=-1,
                          session_id=None,dialog=None,full_skill=True)
                dialog=DotFlowDialog(self,flow)
                dialog.setWindowTitle("EasyECO · 当前 Dot 完整 PCB Skill")
                dialog.cancel_btn.setText("取消完整 Skill 流程")
                flow["dialog"]=dialog
                self.dot_flow=flow
                dialog.show()
            self.launch(args,TASKS[key][1],self.finished)
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"请检查输入",str(exc))

    def launch(self,args,title,callback):
        self.show_work_area()
        self.cancelling=False
        self.activity="处理中"
        self.log_dir=self.run if callback==self.finished else None
        self.task_log.clear()
        self.results.horizontalHeader().setStretchLastSection(False)
        self.log_event(title+" · 启动")
        self.cancel_task_btn.setEnabled(True)
        self.cancel_task_btn.show()
        self.say(title+"   ·   正在处理，请勿修改工程")
        self.started=time.monotonic()
        self.tick();self.timer.start(500)
        for w in [self.ai_button,self.openbtn,self.refresh,self.project,self.outbtn,self.tree,self.search,self.home,self.browse,self.scroll,self.go]:
            w.setEnabled(False)
        proc=self.proc=QProcess(self)
        job=self.worker_job=feedback.TaskJob()
        proc.started.connect(lambda:job.attach(proc.processId()))
        if "--dot-wait" in args or any(x.startswith("--dot-full-minutes=") for x in args):
            def cancelled_before_start():
                if self.dot_flow and self.dot_flow["state"]=="cancelled":
                    proc.write(b"cancel\n");proc.closeWriteChannel()
            proc.started.connect(cancelled_before_start)
        env=QProcessEnvironment.systemEnvironment()
        env.insert("EASYECO_DESKTOP_PROGRESS","1")
        env.insert("PYTHONUTF8","1")
        env.insert("PYTHONDONTWRITEBYTECODE","1")
        if self.run and "--geometry-preview" not in args:
            scratch=self.run/"_temp"
            scratch.mkdir(exist_ok=True)
            env.insert("TEMP",str(scratch));env.insert("TMP",str(scratch))
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(ROOT))
        err_chunks=[]
        progress_tail=bytearray()
        def stream_progress():
            chunk=bytes(proc.readAllStandardError())
            if not chunk:
                return
            err_chunks.append(chunk)
            progress_tail.extend(chunk)
            while bytes([10]) in progress_tail:
                line,_,rest=progress_tail.partition(bytes([10]))
                progress_tail[:]=rest
                message=line.decode("utf8",errors="replace").strip()
                if message.startswith("EASYECO_PROGRESS "):
                    detail=message.removeprefix("EASYECO_PROGRESS ")
                    self.log_event(detail)
                    if not self.cancelling:
                        self.activity="等待原生回执" if "等待原生检查回执" in detail else "处理中"
                        self.tick()
                        self.say(detail)
                elif message.startswith("EASYECO_DOT_") and ("--dot-wait" in args or any(x.startswith("--dot-full-minutes=") for x in args)):
                    try:
                        kind,body=message.removeprefix("EASYECO_DOT_").split(" ",1)
                        data=json.loads(body)
                        if kind in ("PENDING","ACCEPTED","ERROR","REWORK") and isinstance(data,dict):
                            if not self.cancelling:
                                self.activity="等待 Dot 回执" if kind=="PENDING" else "处理中"
                                self.log_event({"PENDING":"等待 Dot 回执","ACCEPTED":"回执已校验","REWORK":"进入返工","ERROR":"回执异常"}[kind])
                                self.tick()
                                self.dot_event(kind,data)
                    except (ValueError,KeyError,TypeError):
                        self.cancel_dot_flow()
        proc.readyReadStandardError.connect(stream_progress)
        def done(code,*_):
            if self.proc is not proc:
                return
            self.timer.stop()
            stream_progress()
            self.timer_label.setText(f"{time.monotonic()-self.started:.1f} s")
            self.proc=None
            for w in [self.ai_button,self.openbtn,self.refresh,self.project,self.outbtn,self.tree,self.search,self.home,self.browse,self.scroll,self.go]:
                w.setEnabled(True)
            out=bytes(proc.readAllStandardOutput()).decode("utf-8-sig",errors="replace")
            err=b"".join(err_chunks).decode("utf8",errors="replace")
            job.close()
            proc.deleteLater()
            self.cancel_task_btn.hide()
            if self.cancelling:
                self.log_event("已取消 · 丢弃未完成结果")
                if getattr(self,"dot_flow",None):
                    self._close_dot_dialog(self.dot_flow)
                if callback==self.finished:
                    self.action=None
                    self.nextbtn.hide()
                    fill(self.results,["任务","状态"],[[title,"已取消，输出不完整，请勿采用"]])
                    try:
                        (self.run/"task.json").write_text(json.dumps(dict(task=self.task,title=title,state="cancelled",index=str(self.index or ""),output_directory=str(self.run)),ensure_ascii=False),encoding="utf8")
                    except OSError:pass
                elif callback==self.loaded and hasattr(self,"load_failed"):
                    self.load_failed("已取消读取")
                elif callback==self.loaded:
                    self.index=None
                if getattr(self,"task",None)=="skill_full" and callback==self.finished and hasattr(self,"phase_bar"):
                    self.phase_bar.hide()
                self.say(title+" · 已取消")
                return
            if getattr(self,"dot_flow",None) and self.dot_flow.get("full_skill"):
                self._close_dot_dialog(self.dot_flow)
            data,text=feedback.decode_result(code,out,err,proc.errorString())
            self.log_event(f"进程退出 · 退出码 {code}")
            if data.get("error") and callback!=self.finished:
                self.log_event(feedback.explain(data["error"])[0])
            if err and self.log_dir:
                try:
                    (self.log_dir/"stderr.log").write_text(err,encoding="utf8")
                except OSError:
                    self.log_event("无法保存诊断文件")
            try:
                callback(code,data,text)
                if not self.proc and self.data.get("blank_pcb"):
                    self.go.setEnabled(self.key in BLANK_PCB_TASKS)
                elif not self.proc and self.data.get("pcb_only"):
                    self.go.setEnabled(self.key in PCB_ONLY_TASKS)
            except Exception as exc:
                self.say("处理结果失败   "+str(exc))
                self.raw.setPlainText(feedback.diagnostic(str(exc),text))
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
        if key=="dossier" and (self.run/"evidence/dossier.html").is_file():
            self.result_file=self.run/"evidence/dossier.html"
        title=TASKS[key][1]
        state="完成" if code==0 else "有差异或未通过" if code==1 else "执行失败"
        if key=="skill_full":
            state={"ready_for_user_review":"阶段通过 · 待用户复核（未发布）","needs_review":"阶段待复核 · 未完成","blocked":"阶段阻塞 · 未完成"}.get(data.get("state"),"未完成")
        if code==0 and key=="apply" and self.params.get("preview"):
            state="仅离线预览"
        candidate_field="candidate_lengths_mil" if key=="routes" else "options"
        empty=(key in NEXT and code in (0,1) and not data.get("error")
               and data.get(candidate_field)==({} if key=="routes" else []))
        if data.get("status")=="unsupported":state="当前板况不支持"
        elif empty:state="筛查完成 · 无候选"
        elif data.get("error"):state="未完成 · 请核对原因"
        if data.get("error"):self.log_event(feedback.explain(data["error"])[0])
        self.log_event(title+" · "+state)
        self.say(title+"   ·   "+state+"   ·   "+self.run.name)
        (self.run/"task.json").write_text(json.dumps(dict(task=key,title=title,state=state,
            index=str(self.index or ""),source_input=str(self.source_input or ""),output_directory=str(self.run),parameters=self.params,exit_code=code),ensure_ascii=False,indent=2),encoding="utf8")
        self.report.setEnabled(True)
        self.update_strip()
        self.rows=[]
        self.nextbtn.hide()
        self.action=None
        self.filter.clear()
        for c in range(self.results.columnCount()):self.results.horizontalHeader().setSectionResizeMode(c,QHeaderView.ResizeMode.Interactive)
        self.results.setWordWrap(False);self.results.verticalHeader().setDefaultSectionSize(26)
        if key=="skill_full":
            self.phase_bar.show()
            self._phase_source=str(self.index)
            self.set_stage_status(results=data.get("stages",[]))
            rows=[["流程状态",state],["完成阶段",str(data.get("stage_pass_count",0))+"/"+str(data.get("stage_required_count",6))]]
            if self.baseline_notice:
                rows.insert(1,["原生基线",self.baseline_notice])
                self.log_event(self.baseline_notice)
            if data.get("error"):
                reason,action=feedback.explain(data["error"])
                rows.extend([["原因",reason],["处理建议",action]])
            role_rows={}
            for stage in data.get("stages",[]):
                stage_status=STAGE_TEXT.get(stage.get("status"),"未验证")
                reasons=stage.get("issues",[])
                rows.append([stage.get("title",stage.get("stage","")),stage_status+(f" · {len(reasons)} 项待核对" if reasons else "")])
                for reason in reasons:
                    rows.append(["需处理",issue_text(reason)])
                rows.extend(skill_measurements(stage))
                layout_feedback=stage.get("evidence",{}).get("layout_feedback",{})
                if layout_feedback.get("retry_required") is True:
                    rows.append(["布局回退","回到布局核对实际失败位置；不要原位无依据重复布线。"])
                    for hit in layout_feedback.get("gap_hits",[])[:30]:
                        meta={"ref":hit.get("ref"),"net":hit.get("net"),"kind":"gap"}
                        role_rows[len(rows)]=meta
                        layer={"TopLayer":"顶层","BottomLayer":"底层"}.get(hit.get("layer"),hit.get("layer",""))
                        rows.append(["焊盘间隙 "+str(hit.get("ref","")),f"网络 {hit.get('net','')} · {layer} · 器件坐标（mm）{coord(hit.get('component_xy_mm'))} · 间隙范围 {coord(hit.get('gap_bbox_mm'))}；双击定位摆位候选"])
                    for item in layout_feedback.get("unconnected_nets",[])[:20]:
                        meta={"net":item.get("net"),"kind":"unconnected"}
                        endpoints=item.get("pad_endpoints",[])
                        if endpoints:meta["ref"]=endpoints[0].get("ref")
                        role_rows[len(rows)]=meta
                        names=[f"{x.get('ref','')}.{x.get('pin','')}" for x in endpoints]
                        rows.append(["待连网络 "+str(item.get("net","")), "端点 "+("、".join(names[:14]) or "未提供")+(f" 等（共{len(names)}）" if len(names)>14 else "")+"；完整坐标见详情，双击定位首个端点"])
                    for action in layout_feedback.get("actions",[])[:10]:
                        rows.append(["建议动作",issue_text(action)])
            for issue in data.get("issues",[]):
                text=issue_text(issue)
                if not any(line[1]==text for line in rows):
                    rows.append(["未完成原因",text])
            rows.append(["发布状态","未发布；原工程不变；阶段通过不等于制造验收"])
            if data.get("candidate"):
                candidate=Path(data["candidate"]).resolve()
                if candidate.is_relative_to(self.run.resolve()) and candidate.is_file() and candidate.suffix.lower()==".eprj3":
                    rows.append(["中间候选（仅供检查）",str(candidate)])
                    self.action="skill_inspect"
            fill(self.results,["阶段 / 问题","实际结果 · 双击有定位信息的行"],rows)
            self.results.setWordWrap(True)
            self.results.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
            self.results.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
            for row,meta in role_rows.items():
                for c in range(2):
                    self.results.item(row,c).setData(Qt.ItemDataRole.UserRole,meta)
                    self.results.item(row,c).setToolTip(self.results.item(row,c).text()+"\n仅在同一独立候选加载后定位；不是错误线路通过证明。")
            self.results.resizeRowsToContents()
        elif key in NEXT and data.get("options" if key!="routes" else "candidate_lengths_mil"):
            self.rows=data.get("options") or [dict(net=n,new_mil=size) for n,size in data["candidate_lengths_mil"].items()]
            fill(self.results,["候选网络","线段 ID","长度 / mil","间距 / mil","电阻增量 / mΩ"],[
                [o["net"],o.get("segment"," ".join(o.get("segments",[]))),o.get("new_mil","—"),
                 o.get("gap_mil",o.get("min_trace_via_gap_mil","—")),o.get("electrical",{}).get("dc_delta_mohm","—")] for o in self.rows])
            self.say(f"{len(self.rows)} 个独立候选    ·    双击带入改版，尚未通过原生检查")
            self.results.selectRow(0)
            self.action="candidate"
        else:
            rows=[["任务",title],["执行状态",state]]
            if key in ("dossier","guided","via_trial","qualify"):
                rows.append(["核对结果",str(data.get("status",data.get("error",state)))])
                rows.extend(["需复核",str(x)] for x in data.get("issues",[])[:25])
                if data.get("candidate"):rows.append(["候选副本",data["candidate"]])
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
                reason,action=feedback.explain(data["error"])
                rows.extend([["原因",reason],["处理建议",action]])
            elif data.get("status")=="unsupported":
                rows.extend(["不支持",x] for x in data.get("issues",[]))
            elif key=="bom-diff" and not data and code==0 and text.strip()=="{}":
                rows.append(["物料核对","两个版本的物料清单相同。走线和布局需另行比较。"])
            elif key=="replay" and isinstance(data.get("results"),list):
                rows.append(["范围","仅回放公开样例，不发起模型推理。"])
                for case in data["results"]:
                    rows.append([case.get("case","样例"),("符合预期" if case.get("passed") else "需复核")+"\n"+feedback.readable(case.get("evidence"))])
            elif empty:
                rows.append(["无候选",feedback.empty_reason(key,data,self.data)])
                for item in data.get("blocked",[]):
                    if isinstance(item,dict):
                        rows.append(["受阻对象",feedback.readable(item)])
            elif data:
                for name,value in data.items():
                    if name in ("networks","schematic","items","parts","design_files","options","paths"):
                        rows.append([name,f"{len(value)} 项，见详情"] if isinstance(value,(list,dict)) else [name,value])
                    elif name=="issues" and isinstance(value,list):
                        rows.extend(["检查报项",feedback.readable(x)] for x in value)
                    elif isinstance(value,(dict,list)) and len(value)>25:
                        rows.append([name,f"{len(value)} 项，见详情"])
                    else:
                        rows.append([name,feedback.readable(value)])
            else:
                rows.append(["输出",text])

            fill(self.results,["项目","结果  ·  完整内容见详情"],rows)
            if key in ("guided","via_trial") and data.get("candidate_binding") and code in (0,1):
                self.action="review_copy"
            elif code==0 and not data.get("error") and data.get("status")!="unsupported":
                if key in ("intent","request") and (self.run/"review/proposal.json").exists():
                    self.action="qualify"
                elif key=="plan":
                    self.action="preflight"
                elif key=="preflight":
                    self.action="qualify"
                elif key=="qualify":
                    self.action="apply"
                elif key in WRITES and key not in ("guided","via_trial"):
                    self.action="open"
        if self.action:
            self.nextbtn.setText(dict(qualify="转到资格校验",review_copy="查看候选副本",candidate="带入改版",apply="转到执行",preflight="转到预检",open="加载副本",skill_inspect="查看阶段候选（未发布）")[self.action])
            self.nextbtn.show()
        self.tabs.setCurrentIndex(4)
        if key=="skill_full":QTimer.singleShot(0,self.results.resizeRowsToContents)
        if self.results.columnCount()==2:
            self.raw.setPlainText("\n".join(f"{a}  {b}" for a,b in rows)+"\n\n完整输出\n"+text)
            self.results.setWordWrap(True)
            self.results.horizontalHeader().setStretchLastSection(True)
            self.results.resizeRowsToContents()

    def use_result(self,r,c=0):
        if getattr(self,"task",None)=="skill_full" and not self.proc:
            item=self.results.item(r,c)
            meta=item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(meta,dict):self.locate_problem(meta)
            return
        if not self.rows or self.proc:
            return
        o=self.rows[r]
        params=dict(self.params)
        params.update(net=o["net"],nets=o["net"],ids=o.get("segment"," ".join(o.get("segments",[]))),auto=True)
        self.switch(NEXT[self.task],params)
        self.net.setCurrentIndex(self.net.findData(o["net"]))
        self.tabs.setCurrentIndex(0)
        self.say("已带入 "+o["net"]+"    ·    请核对参数后生成副本")

    def verified_skill_candidate(self):
        # UI-only review navigation: never locate against a stale or different PCB.
        from transaction import binding
        try:
            path=Path(self.result.get("candidate","")).resolve(strict=True)
            if not (self.run and path.is_relative_to(self.run.resolve()) and path.is_file() and path.suffix.lower()==".eprj3"):
                raise ValueError("候选不在当前任务目录")
            matching=[]
            for stage in self.result.get("stages",[]):
                if stage.get("candidate") and stage.get("output_binding") and Path(stage["candidate"]).resolve()==path:
                    matching.append(stage["output_binding"])
            if not matching or not isinstance(matching[-1],dict) or binding(path)!=matching[-1]:
                raise ValueError("中间候选与本次阶段证据不一致，请重新执行")
            return path,matching[-1]
        except (OSError,ValueError,AttributeError,TypeError,KeyError) as exc:
            self.say("停止查看中间候选："+str(exc));return None

    def locate_problem(self,meta):
        verified=self.verified_skill_candidate()
        if not verified:return
        path,expected=verified
        if self.index and self.index.resolve()==path:
            self.show_problem(meta,expected);return
        if QMessageBox.question(self,"在独立阶段候选定位","将打开未发布的独立摆位候选，定位问题器件；被拒绝的试布线路仍以报告为准。不会修改原工程。是否继续？")!=QMessageBox.StandardButton.Yes:return
        if self.verified_skill_candidate()!=(path,expected):return
        self._pending_problem=(path,dict(meta),expected)
        self.load(path)

    def show_problem(self,meta,proof=None):
        if not self.index:return
        index=self.index.resolve()
        self.tabs.setCurrentIndex(0)
        self.layer.setCurrentIndex(0);self.net.setCurrentIndex(0);self.board.set_layer_focus(None)
        ref=meta.get("ref");net=meta.get("net")
        # render() schedules a normal fit when layer/net change; perform the
        # explicit problem zoom after those queued fits, not before them.
        def complete():
            if not self.index or self.index.resolve()!=index or self.proc:return
            if proof is not None:
                from transaction import binding
                try:
                    if binding(index)!=proof:
                        self.say("候选证据已变，停止问题定位");return
                except (ValueError,OSError):
                    self.say("候选证据无法核对，停止问题定位");return
            found=self.board.focus_object(ref=ref if ref else None,net=net if not ref else None,zoom=True)
            if isinstance(found,dict) and found.get("status")=="focused" and found.get("count",0)>0:
                self.say("已定位独立摆位候选 · "+str(ref or net)+"；错误线路详见未通过报告")
            else:self.say("该对象在当前候选画布不可定位，请打开报告核对。")
        QTimer.singleShot(0,complete)

    def follow(self):
        if self.proc:
            return
        if self.action=="candidate":
            r=self.results.currentRow()
            if r>=0 and not self.results.isRowHidden(r):
                self.use_result(r)
            else:
                self.tabs.setCurrentIndex(4)
        elif self.action=="review_copy":
            from transaction import binding
            try:
                path=Path(self.result["candidate"]).resolve(strict=True)
                if not path.is_relative_to(self.run.resolve()) or binding(path)!=self.result["candidate_binding"]:
                    raise ValueError("候选文件发生变化，请重新运行")
                self.load(path)
            except (ValueError,OSError,KeyError) as exc:self.say(str(exc))
        elif self.action=="open":
            self.load(next((self.run/"project").glob("*.eprj3"),None))
        elif self.action=="skill_inspect":
            verified=self.verified_skill_candidate()
            if verified:
                path,proof=verified
                if QMessageBox.question(self,"查看阶段候选","这是本次同版本中间候选，不是正式交付。是否只加载检查？") == QMessageBox.StandardButton.Yes and self.verified_skill_candidate()==verified:
                    self.load(path)
        else:
            path=self.run/"review/proposal.json" if self.task in ("request","intent") else self.result_file if self.task=="plan" else self.params["proposal"]
            values={k:v for k,v in self.params.items() if k in ("intent","proof","document","approval","digest")}
            if self.task=="request":values["intent"]=str(self.run/"intent.json")
            self.switch(self.action,dict(values,proposal=str(path),preview=False))

    def view_report(self):
        review=self.run/"review/review.html"
        reports=sorted((self.run/"project").glob("design-review*.json"),key=lambda p:p.stat().st_mtime)
        open_path(review if review.exists() else reports[-1] if reports and self.task in DESIGN else self.result_file)

    def history(self):
        if self.output is None or not self.output.exists():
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
            if self.dot_flow:self.cancel_dot_flow()
            else:self.say("任务仍在运行。为保护工程，请等任务结束再关闭。")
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
