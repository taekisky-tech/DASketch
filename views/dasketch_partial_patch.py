# SPDX-License-Identifier: GPL-3.0-or-later
"""Image-space patch preparation and exact bounded compositing."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter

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

def composite_patch(base, generated, region, stored_rect, side):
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
        painter.drawImage(region.topLeft(),patch)
    finally:
        painter.end()
    return out
