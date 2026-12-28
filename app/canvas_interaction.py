"""Non-editing navigation and display affordances for the existing EasyECO Board.
Mix in ahead of the unmodified graphics Board. No native data or project writes.
"""
import math
from PyQt6.QtCore import Qt,QPoint,QPointF,QRectF,QTimer,QLineF
from PyQt6.QtGui import QColor,QPen
from PyQt6.QtWidgets import QApplication,QGraphicsView

MM_PER_MIL=.0254

class CanvasInteractionMixin:
    """MRO: class Board(CanvasInteractionMixin, _OriginalBoard): pass."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.canvas_on_view_changed=None
        self._fit_scale=None
        self._fit_mode=True
        self._pan_pos=None
        self._space=False
        self._pan_button=None
        self._canvas_layer=None
        self._canvas_net=""
        self._canvas_data=None
        self._focus_layer=None
        self._restrict_pick=False
        self._grid_visible=False
        self._canvas_refit_pending=False
        self._last_view_status=None

    def canvas_status(self):
        scale=abs(self.transform().m11())
        return dict(relative_zoom_percent=round(100*scale/self._fit_scale) if self._fit_scale else None,
                    pixels_per_mm=round(scale/MM_PER_MIL,3),fit_mode=self._fit_mode,
                    bottom_view=self.transform().m11()<0,layer=self._canvas_layer,net=self._canvas_net,
                    focus_layer=self._focus_layer,restrict_pick=self._restrict_pick,
                    grid=self._grid_visible)

    def _emit_view(self):
        status=self.canvas_status()
        if status!=self._last_view_status:
            self._last_view_status=status
            if callable(self.canvas_on_view_changed):self.canvas_on_view_changed(status)

    def fit(self):
        if not self.scene().items():return
        super().fit()
        self._fit_scale=abs(self.transform().m11())
        self._fit_mode=True
        self._emit_view()

    def zoom_by(self,factor,at=None):
        if not self.scene().items() or not math.isfinite(factor) or factor<=0:return False
        scale=abs(self.transform().m11())
        high=100.0
        low=.001
        target=max(low,min(high,scale*factor))
        if abs(target-scale)<1e-12:return False
        vp=self.viewport().rect()
        anchor=at if isinstance(at,QPoint) else at.toPoint() if isinstance(at,QPointF) else vp.center()
        if not vp.contains(anchor):anchor=vp.center()
        before=self.mapToScene(anchor)
        self.scale(target/scale,target/scale)
        after=self.mapToScene(anchor)
        current=self.mapToScene(vp.center())
        self.centerOn(current+(before-after))
        self._fit_mode=False
        self._emit_view()
        return True

    def wheelEvent(self,event):
        delta=event.angleDelta().y()
        if delta:
            factor=math.exp(max(-4,min(4,delta/120))*math.log(1.18))
        else:
            raw=event.pixelDelta().y()
            if not raw:
                event.ignore();return
            factor=math.exp(max(-4,min(4,raw/80))*math.log(1.18))
        self.zoom_by(factor,event.position());event.accept()

    def _start_pan(self,event):
        self._pan_pos=event.position().toPoint()
        self._pan_button=event.button()
        self.press_pos=None
        self.dragged=False
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self._fit_mode=False

    def _stop_pan(self):
        self._pan_pos=None
        self._pan_button=None
        self.viewport().unsetCursor()
        self.press_pos=None
        self.dragged=False

    def mousePressEvent(self,event):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button()==Qt.MouseButton.MiddleButton or self._space and event.button()==Qt.MouseButton.LeftButton:
            self._start_pan(event);event.accept();return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._pan_pos is not None:
            pos=event.position().toPoint()
            delta=pos-self._pan_pos;self._pan_pos=pos
            h=self.horizontalScrollBar();v=self.verticalScrollBar()
            h.setValue(h.value()-delta.x());v.setValue(v.value()-delta.y())
            self._emit_view();event.accept();return
        if self.press_pos is not None and (event.position().toPoint()-self.press_pos).manhattanLength()>=QApplication.startDragDistance():
            self._fit_mode=False
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self._pan_pos is not None:
            if event.button()==self._pan_button:self._stop_pan()
            self._emit_view();event.accept();return
        super().mouseReleaseEvent(event)
        self._emit_view()

    def keyPressEvent(self,event):
        key=event.key();mods=event.modifiers()
        if key==Qt.Key.Key_Space and mods==Qt.KeyboardModifier.NoModifier and not self._space:
            self._space=True
            if self._pan_pos is None:self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept();return
        if key in (Qt.Key.Key_Home,Qt.Key.Key_F) and mods==Qt.KeyboardModifier.NoModifier:
            self.fit();event.accept();return
        if key in (Qt.Key.Key_Plus,Qt.Key.Key_Equal,Qt.Key.Key_Minus) and mods in (Qt.KeyboardModifier.ControlModifier,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier):
            self.zoom_by(1.18 if key!=Qt.Key.Key_Minus else 1/1.18);event.accept();return
        super().keyPressEvent(event)

    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space=False
            if self._pan_pos is None:self.viewport().unsetCursor()
            event.accept();return
        super().keyReleaseEvent(event)

    def focusOutEvent(self,event):
        self._space=False
        if self._pan_pos is not None:self._stop_pan()
        self.viewport().unsetCursor()
        super().focusOutEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Auto-fit only while still in fit mode. Manual zoom never jumps on resize.
        if getattr(self,"_fit_mode",False) and not self._canvas_refit_pending and self.scene() and self.scene().items():
            self._canvas_refit_pending=True
            QTimer.singleShot(0,self._maybe_refit)

    def _maybe_refit(self):
        self._canvas_refit_pending=False
        if self._fit_mode:self.fit()

    def set_bottom_view(self,enabled):
        super().set_bottom_view(enabled);self._emit_view()

    def draw(self,data,layer,net,area_flags=None,fit_view=True):
        self._canvas_layer=layer
        self._canvas_net=net or ""
        self._canvas_data=data
        super().draw(data,layer,net,area_flags=area_flags,fit_view=fit_view)
        self._apply_layer_focus()
        self._emit_view()

    @staticmethod
    def _layer_matches(meta,layer):
        if not layer:return True
        z=meta.get('layer')
        if z is None:return True # do not invent unknown object's physical layer
        if z==12:
            return layer in (1,2) or isinstance(layer,int) and 15<=layer<=46
        return z==layer or (z==3 and layer==1) or (z==4 and layer==2)

    def set_layer_focus(self,layer=None,restrict_pick=False):
        """Overlay emphasis only; does not alter existing layer/net visibility.
        Dim explicit-layer marked objects via opacity. Unknown/unmarked geometry remains as context.
        """
        self._focus_layer=layer
        self._restrict_pick=bool(restrict_pick and layer)
        self._apply_layer_focus();self._emit_view()

    def _apply_layer_focus(self):
        if not hasattr(self,"pick_items"):return
        for items,role in [(self.pick_items,self.ROLE),(self.area_items,self.AREA_ROLE)]:
            for item,_ in items:
                try:
                    if item.scene() is not self.scene():continue
                    meta=item.data(role)
                    item.setOpacity(1.0 if not self._focus_layer or not meta or self._layer_matches(meta,self._focus_layer) or bool(self._canvas_layer) else .23)
                except RuntimeError:continue

    def hit_objects(self,pos):
        hits=super().hit_objects(pos)
        if self._restrict_pick and not self._canvas_layer:
            hits=[x for x in hits if self._layer_matches(x,self._focus_layer)]
        return hits

    def focus_object(self,*,ref=None,net=None,id=None,kind=None,zoom=True):
        """Find exact visible real draw metadata; never auto-change layer/net or PCB.
        Returns a structured result so the toolbar can explain a hidden/missing target.
        """
        if ref is None and net is None and id is None and kind is None:return dict(status="empty",count=0)
        def match(meta):
            return meta is not None and (ref is None or meta.get("ref")==ref) and (net is None or meta.get("net")==net or net in meta.get("networks",[])) and (id is None or meta.get("id")==id) and (kind is None or meta.get("kind",meta.get("category"))==kind)
        bounds=None;count=0;seen=set()
        for rows,role in [(self.pick_items,self.ROLE),(self.area_items,self.AREA_ROLE)]:
            for item,_ in rows:
                try:
                    if item.scene() is not self.scene() or not item.isVisible():continue
                    meta=item.data(role)
                    if not match(meta):continue
                    if self._restrict_pick and not self._canvas_layer and not self._layer_matches(meta,self._focus_layer):continue
                    itemrect=item.sceneBoundingRect()
                    if itemrect.isNull():continue
                    bounds=QRectF(itemrect) if bounds is None else bounds.united(itemrect)
                    # Dedup repeated component body/pad geometry by actual metadata, not inferred names.
                    seen.add((meta.get("kind",meta.get("category")),meta.get("ref"),meta.get("id"),meta.get("pin")))
                except RuntimeError:continue
        count=len(seen)
        if bounds is None:return dict(status="not_visible",count=0)
        if zoom:
            margin=max(30,bounds.width()*.12,bounds.height()*.12)
            box=bounds.adjusted(-margin,-margin,margin,margin)
            # Tiny objects should not zoom to absurd pixel sizes.
            if box.width()<180:box.adjust(-(180-box.width())/2,0,(180-box.width())/2,0)
            if box.height()<180:box.adjust(0,-(180-box.height())/2,0,(180-box.height())/2)
            self.fitInView(box,Qt.AspectRatioMode.KeepAspectRatio)
        self.centerOn(bounds.center());self._fit_mode=False;self._emit_view()
        return dict(status="focused",count=count,rect_mil=[bounds.left(),-bounds.bottom(),bounds.right(),-bounds.top()])

    def set_grid_visible(self,visible):
        self._grid_visible=bool(visible);self.viewport().update();self._emit_view()

    def drawForeground(self,painter,rect):
        super().drawForeground(painter,rect)
        if not self._grid_visible:return
        scale=abs(self.transform().m11())
        if scale<=0:return
        # Visual grid: 1/2/5 nominal mil spacing, adapt to >=18 screen pixels.
        # Bounded count, no scene items or pick targets, no snapping.
        pitches=[x*10**k for k in range(-1,6) for x in (1,2,5)]
        step=next((p for p in pitches if p*scale>=18),None)
        if not step:return
        l,b,r,t=rect.left(),rect.top(),rect.right(),rect.bottom()
        nx=math.floor(r/step)-math.ceil(l/step)+1
        ny=math.floor(t/step)-math.ceil(b/step)+1
        if nx<=0 or ny<=0 or nx*ny>15000:return
        painter.save()
        pen=QPen(QColor(125,170,187,80));pen.setCosmetic(True);pen.setWidthF(1.0)
        painter.setPen(pen)
        points=[QPointF(x*step,y*step) for x in range(math.ceil(l/step),math.floor(r/step)+1) for y in range(math.ceil(b/step),math.floor(t/step)+1)]
        painter.drawPoints(*points)
        painter.restore()
