# SPDX-License-Identifier: GPL-3.0-or-later
import math

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPainter, QVector3D as V

from core.dimension import Dimension
from core.scene import Scene
from formats import igz
from views.viewport._dimension_text import dimension_text_axes, dimension_text_transform


def _prepared():
    from views.viewport import Viewport
    vp = Viewport(None)
    vp.resize(900, 650)
    vp.camera.set_aspect(900, 650)
    vp.camera.perspective = False
    vp.camera.target = V(0.0, 0.0, 0.0)
    vp.camera.distance = 8.0
    vp._occluded_on_screen = lambda _p: False
    dim = Dimension(V(-2, 0, 0), V(2, 0, 0), V(0, -1, 0))
    vp.scene.dimensions.append(dim)
    return vp, dim


def _pose(vp, dim):
    mid = vp._world_to_pixel(dim.midpoint())
    assert mid is not None
    return dimension_text_transform(vp, dim, mid, vp.scene.dimension_style)


def test_direction_resides_in_drawing_plane_and_keeps_sign_when_endpoints_reverse():
    first = Dimension(V(0, 0, 0), V(2, 0, 0), V(0, -1, 0))
    second = Dimension(V(2, 0, 0), V(0, 0, 0), V(0, -1, 0))
    wall = Dimension(V(0, 0, 0), V(2, 0, 0), V(0, 0, -1))
    assert dimension_text_axes(first) == dimension_text_axes(second) == (
        V(1, 0, 0), V(0, 1, 0))
    assert dimension_text_axes(wall) == (V(1, 0, 0), V(0, 0, 1))


def test_camera_orbits_leaving_fixed_text_on_line_and_selectable():
    vp, dim = _prepared()
    vp.scene.dimension_style["fixed_text_direction"] = True
    ap, bp = dim.line_points()
    headings = []
    for yaw in (-90, -30, 37):
        vp.camera.yaw = math.radians(yaw)
        vp.camera.pitch = math.radians(58)
        pose = _pose(vp, dim)
        assert pose is not None
        origin = pose.map(QPointF())
        edge = pose.map(QPointF(10, 0))
        p0, p1 = vp._world_to_pixel(ap), vp._world_to_pixel(bp)
        u = (edge.x() - origin.x(), edge.y() - origin.y())
        line = (p1[0] - p0[0], p1[1] - p0[1])
        assert abs(u[0] * line[1] - u[1] * line[0]) < 0.01
        headings.append(math.atan2(u[1], u[0]))
        ink_point = pose.map(QPointF(20, -9))
        assert vp.pick_dimension_text(ink_point.x(), ink_point.y()) is dim
    assert max(headings) - min(headings) > 0.5

    vp.scene.dimension_style["fixed_text_direction"] = False
    default = _pose(vp, dim)
    assert default.m11() == default.m22() == 1
    assert default.m12() == default.m21() == 0
    assert default.dx() == pytest.approx(vp._world_to_pixel(dim.midpoint())[0])


def test_checkbox_persists_in_igz_and_old_documents_keep_horizontal_text(tmp_path):
    from views.main_window import MainWindow
    legacy = Scene()
    assert legacy.dimension_style.pop("fixed_text_direction") is False
    old_file = tmp_path / "old.igz"
    igz.save_scene(legacy, old_file)
    recovered = Scene()
    igz.load_into(recovered, old_file)
    assert recovered.dimension_style["fixed_text_direction"] is False

    win = MainWindow()
    panel = win.dimstyle_panel
    vp = win.viewport
    assert not panel._fixed_text.isChecked()
    vp.scene.dimension_style["decimals"] = 3
    panel._fixed_text.click()
    assert vp.scene.dimension_style["fixed_text_direction"]
    assert vp.scene.dimension_style["decimals"] == 3
    output = tmp_path / "fixed.igz"
    igz.save_scene(vp.scene, output)
    igz.load_into(recovered, output)
    assert recovered.dimension_style["fixed_text_direction"]
    assert recovered.dimension_style["decimals"] == 3
    vp.scene.dimension_style.update(legacy.dimension_style)
    vp.scene.dimension_style["fixed_text_direction"] = False
    panel.refresh_fixed_text()
    assert not panel._fixed_text.isChecked()
    win._saved_version = vp.scene.version
    win.close()


def test_fixed_text_uses_same_painter_path_at_multiple_angles(tmp_path):
    vp, dim = _prepared()
    vp._draw_occluded_segment = lambda *args: None
    vp.scene.dimension_style.update(ends="none", fixed_text_direction=True)
    for i, yaw in enumerate((-76, -23)):
        vp.camera.yaw = math.radians(yaw)
        vp.camera.pitch = math.radians(54)
        image = QImage(vp.width(), vp.height(), QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            vp._draw_dimensions(painter)
        finally:
            painter.end()
        pose = _pose(vp, dim)
        centre = pose.map(QPointF(24, -10))
        hit = False
        for y in range(round(centre.y()) - 21, round(centre.y()) + 22):
            for x in range(round(centre.x()) - 21, round(centre.x()) + 22):
                if image.valid(x, y) and image.pixelColor(x, y).alpha():
                    if vp.pick_dimension_text(x, y) is dim:
                        hit = True
        assert hit
        assert image.save(str(tmp_path / f"fixed-angle-{i}.png"))

