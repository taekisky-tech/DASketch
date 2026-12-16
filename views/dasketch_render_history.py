# SPDX-License-Identifier: GPL-3.0-or-later
"""Local render history and wheel zoom for the image-result window."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import floor, ceil
from pathlib import Path
import stat
from uuid import uuid4
from PySide6.QtCore import QPointF,QRect,QRectF,QSize,Qt,Signal,QFile
from PySide6.QtGui import QIcon,QImageReader,QPixmap,QPainter,QPen
from PySide6.QtWidgets import (QFrame,QGraphicsScene,QGraphicsView,QHBoxLayout,
    QLabel,QListWidget,QListWidgetItem,QPushButton,QVBoxLayout)

MAX_PIXELS=40_000_000

def safe_node(p,directory=False):
    try:
        s=p.lstat()
        if p.is_symlink() or getattr(s,"st_file_attributes",0)&0x400:
            return False
        return stat.S_ISDIR(s.st_mode) if directory else (stat.S_ISREG(s.st_mode) and 0<s.st_size<=200*1024**2)
    except OSError:
        return False

@dataclass(frozen=True)
class HistoryEntry:
    result: Path
    original: Path|None
    timestamp: float
    demo: bool

def discover(roots):
    """Read only immediate, known DASketch render-job directories."""
    found={}
    for root in roots:
        root=Path(root)
        if not safe_node(root,True):
            continue
        try:
            jobs=list(root.iterdir())
        except OSError:
            continue
        for job in jobs:
            if not job.name.startswith(("DASketch-","보정샘플-")) or not safe_node(job,True):
                continue
            original=job/"원본.png"
            try:
                images=[p for p in job.iterdir() if p.suffix.lower()==".png" and p.name!="원본.png" and safe_node(p)]
                for path in images:
                    key=str(path.resolve()).casefold()
                    found[key]=HistoryEntry(path.resolve(),original.resolve() if safe_node(original) else None,
                                            path.stat().st_mtime,job.name.startswith("보정샘플-"))
            except OSError:
                continue
    return sorted(found.values(),key=lambda e:(e.timestamp,str(e.result)),reverse=True)[:80]

def read_image(p, thumbnail=None):
    if p is None or not safe_node(p):
        raise OSError("결과 이미지 파일을 찾을 수 없거나 안전하게 열 수 없습니다.")
    reader=QImageReader(str(p))
    dims=reader.size()
    if not dims.isValid() or dims.width()*dims.height()>MAX_PIXELS:
        raise ValueError("이미지의 크기가 지원 범위를 벗어났습니다.")
    if thumbnail:
        reader.setScaledSize(dims.scaled(thumbnail,Qt.AspectRatioMode.KeepAspectRatio))
    img=reader.read()
    if img.isNull():
        raise OSError("이미지를 열 수 없습니다.")
    return img

class HistoryPanel(QFrame):
    chosen=Signal(object)
    delete_requested=Signal(object)
    def __init__(self,roots,parent=None):
        super().__init__(parent)
        self.roots=tuple(roots)
        self.setObjectName("dasketchRenderHistory")
        self.setMinimumWidth(151); self.setMaximumWidth(196)
        layout=QVBoxLayout(self);layout.setContentsMargins(6,6,6,6)
        row=QHBoxLayout()
        row.addWidget(QLabel("작업 기록"))
        row.addStretch()
        self.refresh_button=QPushButton("새로 고침")
        row.addWidget(self.refresh_button)
        layout.addLayout(row)
        self.items=QListWidget()
        self.items.setAccessibleName("실사화 작업 기록")
        self.items.setIconSize(QSize(54,38))
        self.items.setWordWrap(True)
        self.note=QLabel("저장된 결과가 없습니다.")
        self.note.setWordWrap(True)
        layout.addWidget(self.items,1);layout.addWidget(self.note)
        self.delete_button=QPushButton("선택 결과 삭제")
        self.delete_button.setToolTip("선택한 이미지 파일만 휴지통 또는 복구 폴더로 이동합니다.")
        self.delete_button.setEnabled(False)
        layout.addWidget(self.delete_button)
        self.items.currentRowChanged.connect(lambda row:self.delete_button.setEnabled(0<=row<len(self.entries)))
        self.delete_button.clicked.connect(self._request_delete)
        self.items.itemClicked.connect(self._choose)
        self.items.itemActivated.connect(self._choose)
        self.refresh_button.clicked.connect(lambda:self.refresh())
        self.entries=[]
    def _request_delete(self):
        row=self.items.currentRow()
        if 0<=row<len(self.entries):
            self.delete_requested.emit(self.entries[row])
    def trash(self,entry):
        if not any(entry==e for e in discover(self.roots)):
            raise OSError("현재 작업 기록의 안전한 결과 파일만 삭제할 수 있습니다.")
        file=QFile(str(entry.result))
        if file.moveToTrash():
            return "휴지통"
        job=entry.result.parent
        recycle=job/"삭제된 결과"
        recycle.mkdir(exist_ok=True)
        if not safe_node(job,True) or not safe_node(recycle,True) or recycle.resolve().parent!=job:
            raise OSError("안전한 복구 폴더를 만들 수 없습니다. 파일은 삭제하지 않았습니다.")
        target=recycle/entry.result.name
        if target.exists():
            target=recycle/(entry.result.stem+"-"+uuid4().hex[:8]+".png")
        entry.result.rename(target)
        return "결과 폴더의 ‘삭제된 결과’ 폴더"
    def _choose(self,item):
        idx=self.items.row(item)
        if 0<=idx<len(self.entries):
            self.chosen.emit(self.entries[idx])
    def refresh(self,active=None):
        if active is None and 0<=self.items.currentRow()<len(self.entries):
            active=self.entries[self.items.currentRow()].result
        self.entries=discover(self.roots)
        self.items.clear()
        selected=-1
        for idx,h in enumerate(self.entries):
            kind="부분 수정 결과" if h.result.parent.name.startswith("DASketch-부분-") else "실사화 결과"
            prefix="공개 샘플" if h.demo else (kind if h.result.name=="결과.png" else h.result.stem)
            time=datetime.fromtimestamp(h.timestamp).strftime("%m-%d %H:%M")
            item=QListWidgetItem(f"{prefix}\n{time}")
            item.setToolTip(h.result.name+" · "+h.result.parent.name)
            if idx<30:
                try:item.setIcon(QIcon(QPixmap.fromImage(read_image(h.result,QSize(54,38)))))
                except (OSError,ValueError,MemoryError): pass
            self.items.addItem(item)
            if h.result==active:
                selected=idx
        if selected>=0:self.items.setCurrentRow(selected)
        self.note.setText(f"최근 결과 {len(self.entries)}개 · 클릭하여 열기" if self.entries else "저장된 결과가 없습니다.")
        return self.entries

# Keep the same contrast while painting and after release; rect shading is unchanged.
BRUSH_OVERLAY_ALPHA=100

class ZoomImageView(QGraphicsView):
    zoom_text=Signal(str)
    region_changed=Signal(object)
    stroke_committed=Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.canvas=QGraphicsScene(self)
        self.setScene(self.canvas)
        self.picture=self.canvas.addPixmap(QPixmap())
        self.picture.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setBackgroundBrush(Qt.GlobalColor.black)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setToolTip("마우스 휠: 위치 중심 확대/축소 · 드래그: 이동 · 더블클릭: 화면 맞춤")
        self.logical_size=QSize()
        self.relative=1.0
        self.setMinimumSize(150,120)
        self.selecting=False
        self.region=QRect()
        self._anchor=None
        from PySide6.QtGui import QColor,QPainterPath,QRegion
        self._paint_mode="brush"
        self._diameter=48
        self._stroke=None
        self._stroke_position=None
        self._active_committed=QRegion()
        self._active_paint="#f25f62"
        self._stroke_item=self.canvas.addPath(QPainterPath())
        self._stroke_item.setZValue(2)
        self._stroke_item.hide()
        self._last_brush_point=None
        halo=QPen(QColor(12,14,18,225));halo.setCosmetic(True);halo.setWidth(3)
        ring=QPen(QColor("white"));ring.setCosmetic(True);ring.setWidth(1)
        self._brush_halo=self.canvas.addEllipse(QRectF(),halo)
        self._brush_halo.setZValue(3)
        self._brush_tip=self.canvas.addEllipse(QRectF(),ring)
        self._brush_tip.setZValue(4)
        self._hide_brush_tip()
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        pen=QPen(Qt.GlobalColor.cyan);pen.setCosmetic(True);pen.setWidth(2)
        self._box=self.canvas.addRect(QRectF(),pen)
        self._box.setZValue(1)
        self._box.hide()
        self._oval=self.canvas.addEllipse(QRectF(),pen)
        self._oval.setZValue(2)
        self._oval.hide()
    def set_marked_rectangles(self, choices, active_color):
        from PySide6.QtGui import QColor,QBrush
        pen=QPen(QColor(active_color));pen.setCosmetic(True);pen.setWidth(2)
        self._box.setPen(pen)
        self._oval.setPen(pen)
        self._box.hide()
        self._oval.hide()
        for item in getattr(self,"_marked_items",()):
            self.canvas.removeItem(item)
        self._marked_items=[]
        if not self.selecting:
            return
        from PySide6.QtGui import QRegion
        from views.dasketch_brush_mask import painted_outline
        self._active_paint=active_color
        self._active_committed=QRegion()
        for color,rect in choices:
            if color==active_color:
                self._active_committed=QRegion(rect)
            edge=QPen(QColor(color));edge.setCosmetic(True);edge.setWidth(3)
            shade=QColor(color);shade.setAlpha(54)
            if isinstance(rect,QRegion):
                shade.setAlpha(BRUSH_OVERLAY_ALPHA)
                item=self.canvas.addPath(painted_outline(rect),QPen(Qt.PenStyle.NoPen),QBrush(shade))
            else:
                item=self.canvas.addRect(QRectF(rect),edge,QBrush(shade))
            item.setZValue(1)
            self._marked_items.append(item)

    def set_paint_tool(self, mode, diameter):
        self._paint_mode=mode
        self._diameter=max(12,min(256,diameter))
        self._stroke=None
        self._anchor=None
        self._stroke_item.hide()
        self._box.hide()
        self._oval.hide()
        self._hide_brush_tip()

    def _hide_brush_tip(self):
        self._brush_tip.hide()
        self._brush_halo.hide()

    def set_brush_diameter(self,diameter,*,show=False):
        self._diameter=max(12,min(256,diameter))
        if not (show and self.selecting and self._paint_mode=="brush" and not self.sceneRect().isEmpty()):
            return
        area=self.sceneRect().intersected(self.mapToScene(self.viewport().rect()).boundingRect())
        if area.isEmpty():
            return
        point=self._last_brush_point
        if point is None or not area.contains(point):
            point=area.center()
        self._paint_tip(point)

    def _paint_tip(self,point):
        visible=self.selecting and self._paint_mode=="brush" and self.sceneRect().contains(point)
        if not visible:
            self._hide_brush_tip()
            return
        self._last_brush_point=QPointF(point)
        r=self._diameter/2
        rect=QRectF(point.x()-r,point.y()-r,self._diameter,self._diameter)
        self._brush_halo.setRect(rect)
        self._brush_tip.setRect(rect)
        self._brush_halo.show()
        self._brush_tip.show()

    def leaveEvent(self,event):
        self._hide_brush_tip()
        super().leaveEvent(event)

    def set_selection(self, enabled):
        self.selecting=enabled
        self._anchor=None
        self.region=QRect()
        self._stroke=None
        self._stroke_item.hide()
        self._last_brush_point=None
        self._hide_brush_tip()
        self._box.hide()
        self._oval.hide()
        self.setDragMode(QGraphicsView.DragMode.NoDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.OpenHandCursor)
        self.region_changed.emit(QRect())
    def _selection_point(self,event):
        p=self.mapToScene(event.position().toPoint())
        return QPointF(max(0.,min(p.x(),float(self.logical_size.width()))),
                       max(0.,min(p.y(),float(self.logical_size.height()))))
    def _draw_selection(self,end,circle=False):
        if circle and self._paint_mode=="ellipse":
            dx,dy=(end-self._anchor).x(),(end-self._anchor).y()
            span=min(abs(dx),abs(dy))
            end=self._anchor+QPointF(span if dx>=0 else -span,span if dy>=0 else -span)
        rect=QRectF(self._anchor,end).normalized()
        x,y=floor(rect.left()),floor(rect.top())
        w,h=ceil(rect.right())-x,ceil(rect.bottom())-y
        if circle and self._paint_mode=="ellipse":
            w=h=min(w,h)
        self.region=QRect(x,y,w,h)
        item=self._oval if self._paint_mode=="ellipse" else self._box
        item.setRect(QRectF(self.region))
        item.setVisible(not self.region.isEmpty())

    def _add_brush_point(self,point):
        from views.dasketch_brush_mask import brush_segment,painted_outline
        bounds=QRect(0,0,self.logical_size.width(),self.logical_size.height())
        self._stroke=self._stroke.united(brush_segment(self._stroke_position,point,self._diameter,bounds))
        self._stroke_position=point
        self._stroke_item.setPath(painted_outline(self._stroke.subtracted(self._active_committed)))

    def mousePressEvent(self,event):
        if self.selecting and event.button()==Qt.MouseButton.LeftButton:
            if self.sceneRect().contains(self.mapToScene(event.position().toPoint())):
                point=self._selection_point(event)
                if self._paint_mode=="brush":
                    from PySide6.QtGui import QColor,QBrush,QRegion
                    self._stroke_position=point
                    self._stroke=QRegion()
                    color=QColor(self._active_paint);color.setAlpha(BRUSH_OVERLAY_ALPHA)
                    self._stroke_item.setPen(QPen(Qt.PenStyle.NoPen))
                    self._stroke_item.setBrush(QBrush(color))
                    self._add_brush_point(point)
                    self._stroke_item.show()
                    self._paint_tip(point)
                else:
                    self._anchor=point
                    self._draw_selection(self._anchor)
            event.accept();return
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.selecting and self._paint_mode=="brush":
            self._paint_tip(self.mapToScene(event.position().toPoint()))
        if self._stroke is not None:
            point=self._selection_point(event)
            if (self._stroke_position-point).manhattanLength()>=1:
                self._add_brush_point(point)
            event.accept();return
        if self._anchor is not None:
            self._draw_selection(self._selection_point(event),bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept();return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self.selecting and event.button()==Qt.MouseButton.LeftButton:
            if self._stroke is not None:
                point=self._selection_point(event)
                if self._stroke_position!=point:
                    self._add_brush_point(point)
                pixels=self._stroke
                self._stroke=None
                self._stroke_item.hide()
                if not pixels.isEmpty():self.stroke_committed.emit(pixels)
            if self._anchor is not None:
                self._draw_selection(self._selection_point(event),bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                self._anchor=None
                from views.dasketch_brush_mask import ellipse_region
                self.region_changed.emit(ellipse_region(self.region) if self._paint_mode=="ellipse" else QRect(self.region))
            event.accept();return
        super().mouseReleaseEvent(event)
    def _fit_factor(self):
        rect=self.sceneRect()
        if rect.isEmpty():return 1.0
        area=self.viewport().size()
        return min(max(1,area.width()-4)/rect.width(),max(1,area.height()-4)/rect.height())
    def set_image(self,image,logical=None):
        if image is None or image.isNull():
            self.picture.setPixmap(QPixmap())
            self.logical_size=QSize()
            self.canvas.setSceneRect(QRectF())
            return
        size=logical or image.size()
        changed=size!=self.logical_size
        self.logical_size=QSize(size)
        self.picture.setPixmap(QPixmap.fromImage(image))
        actual=self.picture.pixmap().deviceIndependentSize()
        from PySide6.QtGui import QTransform
        self.picture.setTransform(QTransform.fromScale(size.width()/actual.width(),size.height()/actual.height()))
        self.canvas.setSceneRect(0.0,0.0,float(size.width()),float(size.height()))
        if changed:self.fit_image()
    def fit_image(self):
        self.relative=1.0
        self._apply_zoom(None)
    def _apply_zoom(self,point):
        if self.sceneRect().isEmpty():return
        pos=point if point is not None else self.viewport().rect().center()
        before=self.mapToScene(pos)
        self.resetTransform()
        factor=self._fit_factor()*self.relative
        self.scale(factor,factor)
        if point is None and self.relative==1.0:
            self.centerOn(self.sceneRect().center())
        else:
            diff=before-self.mapToScene(pos)
            self.centerOn(self.mapToScene(self.viewport().rect().center())+diff)
        self.zoom_text.emit("맞춤" if self.relative==1.0 else f"맞춤의 {self.relative*100:.0f}%")
    def wheelEvent(self,event):
        if self.sceneRect().isEmpty():
            event.ignore();return
        steps=event.angleDelta().y()/120 or event.pixelDelta().y()/72
        if steps:
            self.relative=max(.25,min(8.0,self.relative*(1.2**steps)))
            self._apply_zoom(event.position().toPoint())
            event.accept()
        else:
            event.ignore()
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            if self.selecting and self._paint_mode=="brush":
                # Qt sends a double-click event instead of the second press.
                self.mousePressEvent(event)
                return
            if not self.selecting:self.fit_image()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.relative==1.0 and not self.sceneRect().isEmpty():
            self._apply_zoom(None)
