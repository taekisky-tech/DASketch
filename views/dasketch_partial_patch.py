# SPDX-License-Identifier: GPL-3.0-or-later
"""Image-space patch preparation and exact bounded compositing."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QRegion, QTransform
from views.dasketch_brush_mask import RegionBlend, as_region, inward_bands
from views.dasketch_patch_tone import boundary_tone_patch
from math import ceil, floor

def prepare_patch(base, region):
    if region.width()<12 or region.height()<12 or not base.rect().contains(region):
        raise ValueError("이미지 안에서 너비와 높이가 12픽셀 이상인 영역을 선택하세요.")
    crop=base.copy(region)
    if max(crop.width(),crop.height())>1536:
        crop=crop.scaled(1536,1536,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
    w,h=crop.width(),crop.height()
    side=max(w,h,256)
    x,y=(side-w)//2,(side-h)//2
    frame=QImage(side,side,QImage.Format.Format_RGB32)
    frame.fill(Qt.GlobalColor.black)
    frame.setColorSpace(crop.colorSpace())
    painter=QPainter(frame)
    try:
        painter.drawImage(x,y,crop)
        # Extend edge pixels into padding; never send neighbors outside the selected region.
        for target,source in (
            (QRect(0,y,x,h),QRect(0,0,1,h)),
            (QRect(x+w,y,side-x-w,h),QRect(w-1,0,1,h)),
            (QRect(x,0,w,y),QRect(0,0,w,1)),
            (QRect(x,y+h,w,side-y-h),QRect(0,h-1,w,1)),
            (QRect(0,0,x,y),QRect(0,0,1,1)),
            (QRect(x+w,0,side-x-w,y),QRect(w-1,0,1,1)),
            (QRect(0,y+h,x,side-y-h),QRect(0,h-1,1,1)),
            (QRect(x+w,y+h,side-x-w,side-y-h),QRect(w-1,h-1,1,1)),
        ):
            if not target.isEmpty():
                painter.drawImage(target,crop,source)
    finally:
        painter.end()
    return frame,QRect(x,y,w,h)

def prepare_marked_patch(base, marks, *, blend=False):
    """Prepare a single image with pixel-coordinate instructions for disjoint marks."""
    if not 1 <= len(marks) <= 4:
        raise ValueError("색상 영역을 1~4개 지정하세요.")
    regions=[]
    shapes=[]
    slots=[]
    for label, shape, note in marks:
        shape=as_region(shape)
        rect=shape.boundingRect()
        if not isinstance(note,str) or not note.strip() or len(note.encode("utf-16-le"))//2 > 700:
            raise ValueError("색상마다 추가할 내용을 1~700자로 입력하세요.")
        if rect.width()<12 or rect.height()<12 or not base.rect().contains(rect):
            raise ValueError("이미지 안에서 각 영역의 폭과 높이를 12픽셀 이상으로 표시하세요.")
        if any(shape.intersects(other) for other in shapes):
            raise ValueError("서로 다른 색상 영역이 겹치지 않도록 다시 표시하세요.")
        regions.append(QRect(rect));shapes.append(shape);slots.append((label,note.strip()))
    union=QRect(regions[0])
    for rect in regions[1:]:
        union=union.united(rect)
    if blend:
        margin=max(32,min(128,round(max(union.width(),union.height())*.12)))
        union=union.adjusted(-margin,-margin,margin,margin).intersected(base.rect())
    frame, inner=prepare_patch(base,union)
    sx,sy=inner.width()/union.width(),inner.height()/union.height()
    mapped=[]
    for rect,(label,note) in zip(regions,slots):
        x,y=rect.x()-union.x(),rect.y()-union.y()
        left,top=floor(x*sx),floor(y*sy)
        width,height=ceil((x+rect.width())*sx)-left,ceil((y+rect.height())*sy)-top
        if min(width,height)<8:
            raise ValueError("표시 영역이 너무 작습니다. 영역을 크게 하거나 더 가까운 영역끼리 수정하세요.")
        mapped.append((label,(inner.x()+left,inner.y()+top,width,height),note))
    masks=tuple(RegionBlend(s,max(2,min(6,round(min(r.width(),r.height())*.08)))) for s,r in zip(shapes,regions)) if blend else tuple(regions)
    return frame, union, inner, masks, tuple(mapped)


def composite_patch(base, generated, region, stored_rect, side, masks=None):
    if abs(generated.width()/generated.height()-1)>.035:
        raise ValueError("부분 결과가 정사각형이 아니어서 합성하지 않았습니다. 선택 범위를 조정해 다시 시도하세요.")
    framed=generated.scaled(side,side,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
    patch=framed.copy(stored_rect).scaled(region.size(),Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
    if base.colorSpace().isValid() and patch.colorSpace().isValid() and patch.colorSpace()!=base.colorSpace():
        patch=patch.convertedToColorSpace(base.colorSpace())
    out=base.convertToFormat(QImage.Format.Format_RGBA8888).copy()
    if out.isNull() or patch.isNull():
        raise ValueError("부분 수정 이미지를 합성하지 못했습니다.")
    painter=QPainter(out)
    try:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        if masks is None:
            painter.drawImage(region.topLeft(),patch)
        else:
            marked=QRegion()
            for entry in masks:
                marked=marked.united(entry.pixels if isinstance(entry,RegionBlend) else QRegion(entry))
            for entry in masks:
                if isinstance(entry,RegionBlend):
                    rect=entry.pixels.boundingRect()
                    if not region.contains(rect) or rect.isEmpty():
                        raise ValueError("선택 영역을 벗어난 합성은 적용하지 않았습니다.")
                    matched=boundary_tone_patch(base,patch,region,entry.pixels,marked)
                    stamp,origin=matched if matched is not None else (patch,region.topLeft())
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                    for clip,opacity in inward_bands(entry.pixels,entry.feather):
                        painter.setClipRegion(clip)
                        painter.setOpacity(opacity)
                        painter.drawImage(origin,stamp)
                    painter.setClipping(False)
                    painter.setOpacity(1.0)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    continue
                rect=entry
                if not region.contains(rect) or rect.isEmpty():
                    raise ValueError("선택 영역을 벗어난 합성은 적용하지 않았습니다.")
                local=rect.translated(-region.x(),-region.y())
                painter.drawImage(rect,patch,local)
    finally:
        painter.end()
    return out

def marked_guide(frame, inner, union, masks, labels):
    """An aligned color mask kept separate from the clean source photograph."""
    guide=QImage(frame.size(),QImage.Format.Format_RGB32)
    guide.fill(Qt.GlobalColor.black)
    sx,sy=inner.width()/union.width(),inner.height()/union.height()
    scale=QTransform(sx,0,0,sy,inner.x()-union.x()*sx,inner.y()-union.y()*sy)
    palette={"빨강":"#f25f62","파랑":"#518ef5","초록":"#43bf83","노랑":"#f6c448"}
    painter=QPainter(guide)
    try:
        for entry,label in zip(masks,labels):
            pixels=scale.map(entry.pixels).intersected(QRegion(inner))
            painter.setClipRegion(pixels)
            painter.fillRect(guide.rect(),QColor(palette[label]))
    finally:
        painter.end()
    return guide
