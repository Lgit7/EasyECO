"""Qt-only rendering for validated native area geometry."""
from PyQt6.QtCore import Qt,QRectF
from PyQt6.QtGui import QColor,QPainterPath,QPainterPathStroker,QPen,QBrush
from PyQt6.QtWidgets import QGraphicsPathItem

TITLES={"pour":"铺铜定义","cached":"缓存铜形","fill":"填充/铜折线","keepout":"禁止区域"}
COLORS={"pour":"#62e2ef","cached":"#31b8a6","fill":"#ffad54","keepout":"#ee78c7"}

def compiled_path(paths):
    result=QPainterPath()
    result.setFillRule(Qt.FillRule.OddEvenFill)
    for ops in paths:
        p=QPainterPath()
        for op,*v in ops:
            if op=="M":p.moveTo(v[0],-v[1])
            elif op=="L":p.lineTo(v[0],-v[1])
            elif op=="A":
                cx,cy,r,start,sweep,x,y=v
                p.arcTo(QRectF(cx-r,-cy-r,2*r,2*r),start,sweep)
                current=p.currentPosition()
                if abs(current.x()-x)+abs(current.y()+y)>1e-8:
                    p.lineTo(x,-y)
            elif op=="Z":p.closeSubpath()
            elif op=="R":
                x,y,w,h,r=v
                rect=QRectF(x,-y,w,h)
                if r:p.addRoundedRect(rect,r,r,Qt.SizeMode.AbsoluteSize)
                else:p.addRect(rect)
            elif op=="CIRCLE":
                x,y,r=v;p.addEllipse(QRectF(x-r,-y-r,2*r,2*r))
            else:raise ValueError("unvalidated area renderer command "+op)
        result.addPath(p)
    return result

def meta_text(o):
    cat=o["category"]
    names=o.get("net") or "无网络/未知"
    if o.get("networks"):
        names+="；桥接 "+",".join(o["networks"])
    if cat=="keepout":
        names="禁止 "+"/".join(o["prohibit_labels"])
    layer="多层" if o.get("layer")==12 else f"L{o.get('layer')}"
    parts=[f"{TITLES[cat]} · {o['source_type']} · {layer} · {names}"]
    if o.get("name"):parts.append(str(o["name"]))
    parts.append("ID "+str(o["id"]))
    if o.get("parent_id"):parts.append("父 POUR "+str(o["parent_id"]))
    parts.append(o.get("source_status",""))
    if cat=="pour" and not o.get("cache_available"):
        parts.append("没有可用的缓存铜形")
    if o.get("ignored_paths"):parts.append("原生解码忽略后续 "+str(o["ignored_paths"])+" 个子路径")
    return "\n".join(parts)

class AreaItem(QGraphicsPathItem):
    """Explicit hit shape: filled contours preserve holes, open strokes never
    hit their notional enclosed polygon. The inspection hit shape is stable
    even when the item is highlighted with a different visual pen."""
    def __init__(self,path,pen,brush,filled,hit_width):
        super().__init__(path)
        self.setPen(pen);self.setBrush(brush)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.filled=filled;self.hit_width=hit_width;self._hit=None
    def shape(self):
        if self._hit is None:
            if self.filled:self._hit=self.path()
            else:
                stroker=QPainterPathStroker()
                stroker.setWidth(max(self.hit_width,0.2))
                stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
                stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                self._hit=stroker.createStroke(self.path())
        return self._hit

def style(category,mode,width,all_layers=False,copper_tint=None):
    color=QColor(copper_tint) if copper_tint is not None else QColor(COLORS[category])
    if mode=="solid":
        fill=QColor(color);fill.setAlpha((32 if all_layers else 180) if copper_tint is not None else (22 if all_layers else 75) if category=="cached" else 105)
        # Cached fill polygons already include their exact contour: no extra stroke.
        pen=QPen(Qt.PenStyle.NoPen)
        return pen,QBrush(fill),True,0,-1.8 if category=="cached" else -1.4
    if mode=="stroke":
        # The apparent width comes from the actual native copper stroke, not a cosmetic line.
        color.setAlpha((55 if all_layers else 230) if copper_tint is not None else (55 if all_layers else 105) if category=="cached" else 180)
        pen=QPen(color,width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)
        return pen,QBrush(Qt.BrushStyle.NoBrush),False,width,-1.75 if category=="cached" else -1.35
    if mode=="keepout":
        hatch=QColor(color);hatch.setAlpha(155)
        pen=QPen(color,2,Qt.PenStyle.DashDotLine)
        return pen,QBrush(hatch,Qt.BrushStyle.BDiagPattern),True,2,-1.1
    pen=QPen(color,2,Qt.PenStyle.DashLine)
    return pen,QBrush(Qt.BrushStyle.NoBrush),False,2,-1.2
