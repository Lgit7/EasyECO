"""Route review data built from the saved line/via records and transformed pads."""
import base64,math
from collections import defaultdict

def conflicts(viol,tracks,vias,pads):
    if not viol:return []
    from shapely.geometry import LineString,Point,Polygon
    from shapely.ops import nearest_points
    objects=defaultdict(list)
    for t in tracks:
        objects["T:"+t["net"]].append(([t["layer"]],LineString([(t["x1"],t["y1"]),(t["x2"],t["y2"])]),t["w"]/2))
    for v in vias:
        objects["V:"+v["net"]].append((["TopLayer","BottomLayer"],Point(v["x"],v["y"]),v["pad"]/2))
    for p in pads:
        objects["P:"+p["des"]+"."+p["num"]].append((p["layers"],Polygon(p["poly"]),0))
    report=[]
    for d,x,y,layers in sorted(viol)[:24]:
        match=None
        for l1,a,r in objects[x]:
            for l2,b,s in objects[y]:
                if not set(layers).intersection(l1,l2):continue
                if abs(a.distance(b)-r-s-d)>1e-5:continue
                p,q=nearest_points(a,b)
                center=[round((p.x+q.x)/2,4),round((p.y+q.y)/2,4)]
                if any(row["xy_mm"]==center and row["objects"]==[x,y] for row in report):continue
                match=center
                break
            if match:break
        report.append(dict(objects=[x,y],layers=layers,gap_mm=round(d,5),xy_mm=match))
    return report

def signal_paths(lines,holes,pads,selected):
    result={}
    for n in selected[:12]:
        ts=[t for t in lines if t["net"]==n]
        result[n]=dict(pads=[(p["des"],p["num"],[round(sum(v)/len(v),3) for v in zip(*p["poly"])]) for p in pads if p["net"]==n][:48],
            tracks=[(t["layer"],*[round(t[k],4) for k in ("x1","y1","x2","y2","w")]) for t in ts[:60]],
            via_xy=[(round(t["x"],4),round(t["y"],4)) for t in holes if t["net"]==n][:32],
            segments=len(ts),length_mm=round(sum(math.hypot(t["x1"]-t["x2"],t["y1"]-t["y2"]) for t in ts),3))
    return result

def images(bounds,lines,holes,pads,markers):
    from PyQt6.QtGui import QImage,QPainter,QPen,QColor
    from PyQt6.QtCore import QPointF,QRectF,QBuffer,QIODevice
    x,y,u,v=[n*.0254 for n in bounds]
    scale=980/max(u-x,v-y)
    def point(a,b):return QPointF(22+(a-x)*scale,22+(v-b)*scale)
    out=[]
    for layer,color in (("TopLayer","#fd836f"),("BottomLayer","#50b6ff")):
        image=QImage(math.ceil((u-x)*scale)+44,math.ceil((v-y)*scale)+44,QImage.Format.Format_RGB32)
        image.fill(QColor("#101925"))
        painter=QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#8796a8"),1))
            painter.drawRect(QRectF(point(x,v),point(u,y)))
            for t in lines:
                if t["layer"]!=layer:continue
                painter.setPen(QPen(QColor(color),max(1.,scale*t["w"])))
                painter.drawLine(point(t["x1"],t["y1"]),point(t["x2"],t["y2"]))
            for p in pads:
                if layer not in p["layers"]:continue
                a,b=p["poly"][0];c,d=p["poly"][2]
                painter.fillRect(QRectF(point(a,d),point(c,b)),QColor("#f1c774"))
            painter.setPen(QPen(QColor("#f4fbff"),1.3))
            for h in holes:
                radius=max(1.5,scale*h["pad"]/2)
                painter.drawEllipse(point(h["x"],h["y"]),radius,radius)
            painter.setPen(QPen(QColor("#eb43ff"),2))
            for a,b in markers:painter.drawEllipse(point(a,b),7.,7.)
        finally:painter.end()
        buf=QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buf,"PNG"):raise ValueError("试布图无法生成")
        out.append(base64.b64encode(bytes(buf.data())).decode("ascii"))
    return out
