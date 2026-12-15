# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared drawing and hit-test pose for a model dimension's value text."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QTransform, QVector3D as V


def dimension_text_layout(metrics, text):
    """The baseline and hit rectangle, centred above the dimension line."""
    width = metrics.horizontalAdvance(text)
    x = -width / 2.0
    y = -metrics.descent() - 4.0
    return (QPointF(x, y),
            QRectF(x - 3, y - metrics.ascent() - 3, width + 7,
                   metrics.ascent() + metrics.descent() + 7))


def dimension_text_axes(dim, points=None):
    """World-space baseline and up directions in the dimension's own plane."""
    a, b = dim.line_points() if points is None else points
    x = b - a
    if x.lengthSquared() < 1e-18:
        return None
    x = x.normalized()
    components = (x.x(), x.y(), x.z())
    if max(components, key=abs) < 0.0:
        x = -x
    world_up = (V(0, 0, 1), V(0, 1, 0), V(1, 0, 0))
    for candidate in (a - dim.a, b - dim.b, *world_up):
        y = candidate - x * V.dotProduct(candidate, x)
        if y.lengthSquared() >= 1e-16:
            y = y.normalized()
            # A stable drafting orientation, never flipped by the camera.
            sign = next(V.dotProduct(y, v) for v in world_up
                        if abs(V.dotProduct(y, v)) > 1e-6)
            return x, y if sign > 0 else -y
    return None


def dimension_text_transform(viewport, dim, mid, style, points=None):
    """Project the fixed text plane, or keep the legacy horizontal label.

    Give text the ordinary font scale when viewed square-on. A grazing view
    foreshortens it with the model instead of swinging it to face the viewer.
    The same transform is inverted by the selection path.
    """
    if not style.get("fixed_text_direction", False):
        return QTransform.fromTranslate(*mid)
    axes = dimension_text_axes(dim, points)
    if axes is None:
        return None
    a, b = dim.line_points() if points is None else points
    world_mid = (a + b) * 0.5
    camera = viewport.camera
    if camera.perspective:
        depth = V.dotProduct(world_mid - camera.eye(), camera.forward())
    else:
        depth = camera.distance
    step = max(1e-6, depth * 0.01)
    if not math.isfinite(step):
        return None
    x, y = axes
    px = viewport._world_to_pixel(world_mid + x * step)
    py = viewport._world_to_pixel(world_mid - y * step)  # Qt y points down.
    ref = viewport._world_to_pixel(world_mid + camera.right_vector() * step)
    if px is None or py is None or ref is None:
        return None
    scale = math.hypot(ref[0] - mid[0], ref[1] - mid[1])
    if not math.isfinite(scale) or scale < 1e-9:
        return None
    xx, xy = (px[0] - mid[0]) / scale, (px[1] - mid[1]) / scale
    yx, yy = (py[0] - mid[0]) / scale, (py[1] - mid[1]) / scale
    if abs(xx * yy - xy * yx) < 0.025:
        return None  # an edge-on plane has no sensible text area
    return QTransform(xx, xy, yx, yy, mid[0], mid[1])

