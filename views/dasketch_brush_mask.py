
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixel-coordinate paint selections, independent of viewport zoom."""
from dataclasses import dataclass
from math import floor, hypot
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QPainterPath, QPolygon, QRegion

def ellipse_region(rect):
    return QRegion(rect,QRegion.RegionType.Ellipse)

def _round(n):
    return floor(n+0.5)

def _dab(point, diameter):
    r=diameter/2
    return ellipse_region(QRect(_round(point.x()-r),_round(point.y()-r),diameter,diameter))

def brush_segment(start,end,diameter,bounds):
    """Union two circular caps and the connecting strip; retracing cannot erase pixels."""
    dx,dy=end.x()-start.x(),end.y()-start.y()
    size=hypot(dx,dy)
    pixels=_dab(start,diameter)
    if size>0:
        radius=diameter/2
        nx,ny=-dy*radius/size,dx*radius/size
        polygon=QPolygon([QPoint(_round(p.x()+sign*nx),_round(p.y()+sign*ny))
                          for p,sign in ((start,1),(end,1),(end,-1),(start,-1))])
        pixels=pixels.united(QRegion(polygon,Qt.FillRule.WindingFill)).united(_dab(end,diameter))
    return pixels.intersected(QRegion(bounds))

def stroke_region(path,first,diameter,bounds):
    prev=first
    pixels=brush_segment(first,first,diameter,bounds)
    for i in range(1,path.elementCount()):
        v=path.elementAt(i)
        point=QPointF(v.x,v.y)
        pixels=pixels.united(brush_segment(prev,point,diameter,bounds))
        prev=point
    return pixels

def painted_outline(pixels):
    path=QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addRegion(pixels)
    return path

def as_region(shape):
    return QRegion(shape)

@dataclass(frozen=True)
class RegionBlend:
    pixels: QRegion
    feather: int

def inward_bands(mask, radius):
    """Approximate Euclidean distance ramps, entirely inside the selection."""
    previous=mask
    for d in range(1,radius+1):
        c=max(1,round(d*0.7071))
        inner=previous
        for dx,dy in ((d,0),(-d,0),(0,d),(0,-d),(c,c),(c,-c),(-c,c),(-c,-c)):
            inner=inner.intersected(mask.translated(dx,dy))
        band=previous.subtracted(inner)
        if not band.isEmpty():
            yield band,(d-.25)/max(1,radius)
        previous=inner
        if previous.isEmpty():
            return
    yield previous,1.0
