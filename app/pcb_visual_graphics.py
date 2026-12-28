"""Qt drawing helpers; native paths remain in mil, screen Y downward."""
from pathlib import Path
import os
from functools import lru_cache
from PyQt6.QtCore import QRectF,Qt
from PyQt6.QtGui import QPainterPath,QTransform,QFont,QFontMetricsF,QFontDatabase,QColor,QPen,QBrush
from region_graphics import compiled_path,AreaItem

COPPER={1:"#da4249",2:"#3e7ed6",15:"#8a71cc",16:"#df9564",17:"#77c267",18:"#69bfc3"}
SILK={3:"#ffda4e",4:"#e4cb76"}
def copper_color(layer):
    return QColor(COPPER.get(layer,"#93a6c4"))
def instance_transform(part):
    """Native footprint local Y mirror, then component rotation and translation."""
    tr=QTransform()
    tr.translate(part["x"],-part["y"])
    tr.rotate(-(part.get("angle") or 0))
    if part.get("layer")==2 or part.get("layerId")==2:
        tr.scale(1,-1)
    return tr
def pad_local_transform(x,y,angle):
    tr=QTransform();tr.translate(x,-y);tr.rotate(-angle);return tr

def pad_shape(d):
    s=d.get("shape")
    if not s:return QPainterPath()
    if s["type"]=="POLYGON":
        return compiled_path(s["paths"])
    p=QPainterPath()
    w,h=s["width"],s["height"]
    rect=QRectF(-w/2,-h/2,w,h)
    if s["type"]=="ELLIPSE":p.addEllipse(rect)
    elif s["type"]=="OVAL":
        r=min(w,h)/2;p.addRoundedRect(rect,r,r,Qt.SizeMode.AbsoluteSize)
    elif s.get("radius"):
        p.addRoundedRect(rect,s["radius"],s["radius"],Qt.SizeMode.AbsoluteSize)
    else:p.addRect(rect)
    return pad_local_transform(d["x"],d["y"],d["angle"]).map(p)

def hole_shape(d):
    h=d.get("hole")
    if not h:return QPainterPath()
    p=QPainterPath();w,height=h["width"],h["height"]
    rect=QRectF(-w/2,-height/2,w,height)
    if h["type"]=="ROUND":p.addEllipse(rect)
    elif h["type"]=="SLOT":
        r=height/2;p.addRoundedRect(rect,r,r,Qt.SizeMode.AbsoluteSize)
    elif h["type"]=="ROUND_RECT" and h["radius"]:
        p.addRoundedRect(rect,h["radius"],h["radius"],Qt.SizeMode.AbsoluteSize)
    else:p.addRect(rect)
    # Source offset is in pad axes, relative angle is the drill orientation
    # relative to the pad itself (native SLOT readback evidence).
    tr=pad_local_transform(d["x"],d["y"],d["angle"])
    tr.translate(h["dx"],-h["dy"]);tr.rotate(-h["relative_angle"])
    return tr.map(p)

@lru_cache(maxsize=1)
def fallback_font_family():
    # Windows platform registers these normally. Offscreen / alternate Qt
    # platforms may have no loaded fonts: register real installed font data
    # lazily, with no downloads or synthetic missing-glyph squares.
    preferred=("Microsoft YaHei UI","Microsoft YaHei","SimHei","SimSun","Segoe UI")
    families=set(QFontDatabase.families())
    if not families.intersection(preferred[:4]):
        folder=Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"
        for name in ("msyh.ttc","segoeui.ttf"):
            file=folder/name
            if file.is_file():QFontDatabase.addApplicationFont(str(file))
        families=set(QFontDatabase.families())
    return next((name for name in preferred if name in families),None)

def text_path(o,physical_bottom=False):
    # Native fonts default/default2 are editor-internal outline fonts. Use
    # a local system font for shape approximation only, preserving real text
    # content, nominal height, origin, angle and intrinsic bottom reflection.
    family=o.get("font_family")
    fallback=fallback_font_family()
    if not family or family in ("default","default2","Serif","Sans Serif") or family not in QFontDatabase.families():
        family=fallback
    p=QPainterPath()
    if not family:return p
    f=QFont(family);f.setPixelSize(100)
    def has_glyphs(font):
        metrics=QFontMetricsF(font)
        return all(ch.isspace() or metrics.inFontUcs4(ord(ch)) for ch in o["text"])
    if not has_glyphs(f):
        if not fallback:return p
        f.setFamily(fallback)
        if not has_glyphs(f):return p
    p.addText(0,0,f,o["text"])
    b=p.boundingRect()
    if b.isEmpty():return p
    cap=QFontMetricsF(f).capHeight()
    if cap<=0:cap=b.height()
    scale=o["size"]/max(cap,1)
    tr=QTransform();tr.scale(scale,scale);p=tr.map(p);b=p.boundingRect()
    h,v=o["origin"].split("_")
    x=b.left() if h=="LEFT" else b.center().x() if h=="CENTER" else b.right()
    y=b.top() if v=="TOP" else b.center().y() if v=="MIDDLE" else b.bottom()
    tr=QTransform();tr.translate(o["x"],-o["y"]);tr.rotate(-o["angle"])
    if bool(o["mirror"])^bool(physical_bottom):tr.scale(-1,1)
    tr.translate(-x,-y)
    return tr.map(p)

def geometry_path(v):
    # FILL child paths are independent; use union rather than odd/even between
    # overlapping independent shapes (POURED continues through region_graphics).
    if v["mode"]=="solid" and len(v["paths"])>1:
        out=QPainterPath()
        for commands in v["paths"]:
            out=out.united(compiled_path([commands]))
        return out
    return compiled_path(v["paths"])

def ink_style(v,side_layer,active=True):
    cat=v["category"];filled=v["mode"]=="solid"
    width=v["width"]
    if cat=="silk":color=QColor(SILK.get(side_layer,"#ffda4e"));z=4
    elif cat=="mark":color=QColor("#e9cf84");z=3.5
    elif cat=="body":
        color=QColor("#b7a77e");z=.8
        if filled:color=QColor("#242c33");color.setAlpha(170)
    elif cat=="hole":color=QColor("#07131e");z=5
    else:color=copper_color(side_layer);z=.1
    if not active and cat not in ("hole",):
        color=QColor("#536572");color.setAlpha(100)
    if filled:
        return QPen(Qt.PenStyle.NoPen),QBrush(color),True,0,z
    pen=QPen(color,width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)
    return pen,QBrush(Qt.BrushStyle.NoBrush),False,width,z
