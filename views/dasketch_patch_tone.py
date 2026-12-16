
# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative color matching on the inside of a localized edit only."""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage,QPainter,QRegion
from views.dasketch_brush_mask import inward_bands

def _paint_region(image,clip,roi,color):
    p=QPainter(image)
    try:
        p.setClipRegion(clip.translated(-roi.x(),-roi.y()))
        p.fillRect(image.rect(),color)
    finally:
        p.end()

def _pixels(image):
    return np.frombuffer(image.bits(),dtype=np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4)

def boundary_tone_patch(base,patch,region,selected,all_selected):
    """Estimate a color cast from paired pixels in the preserved area.

    Return a small corrected patch if the paired differences are reliable.
    Corrections taper out toward the interior so deliberate new colors survive.
    """
    box=selected.boundingRect()
    roi=box.adjusted(-12,-12,12,12).intersected(region)
    if roi.isEmpty() or roi.width()*roi.height()>4_000_000:
        return None
    ring=QRegion(selected)
    for r in (4,8,12):
        diag=round(r*.707)
        for dx,dy in ((r,0),(-r,0),(0,r),(0,-r),(diag,diag),(diag,-diag),(-diag,diag),(-diag,-diag)):
            ring=ring.united(selected.translated(dx,dy))
    ring=ring.intersected(QRegion(roi)).subtracted(all_selected)
    if ring.isEmpty():
        return None
    flag=QImage(roi.size(),QImage.Format.Format_RGBA8888)
    flag.fill(Qt.GlobalColor.black)
    _paint_region(flag,ring,roi,Qt.GlobalColor.white)
    source=base.copy(roi).convertToFormat(QImage.Format.Format_RGBA8888)
    target=patch.copy(roi.translated(-region.x(),-region.y())).convertToFormat(QImage.Format.Format_RGBA8888)
    x,y=_pixels(source),_pixels(target)
    valid=(_pixels(flag)[:,:,0]>200)&(x[:,:,3]>=244)&(y[:,:,3]>=244)
    total=int(np.count_nonzero(valid))
    if total<48:
        return None
    delta=x[:,:,:3][valid].astype(np.int16)-y[:,:,:3][valid].astype(np.int16)
    delta=delta[::max(1,len(delta)//18000)]
    median=np.median(delta,axis=0)
    noise=np.median(np.abs(delta-median),axis=0)
    # Moved or regenerated background is not a reliable calibration target.
    if np.max(np.abs(median))>68 or np.max(noise)>15 or np.max(np.abs(median))<3:
        return None
    median=np.clip(median,-30,30).astype(np.float32)
    flag.fill(Qt.GlobalColor.black)
    from PySide6.QtGui import QColor
    radius=max(4,min(18,round(min(box.width(),box.height())*.20)))
    for band,k in inward_bands(selected,radius):
        strength=round(255*.92*(1.0-k)**1.35)
        if strength:
            _paint_region(flag,band,roi,QColor(strength,strength,strength))
    weight=_pixels(flag)[:,:,:1].astype(np.float32)/255.0
    y[:,:,:3]=np.rint(np.clip(y[:,:,:3].astype(np.float32)+weight*median,0,255)).astype(np.uint8)
    del y
    return target,roi.topLeft()
