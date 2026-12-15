# SPDX-License-Identifier: GPL-3.0-or-later
from math import radians

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QVector3D as V
from PySide6.QtTest import QTest

from core.dimension import Dimension, dimension_end_size, format_dimension_value
from core.scene import Scene
from core.units import format_length
from formats import igz
from views.viewport._dimension_text import (
    dimension_text_layout, dimension_text_transform,
)


def test_only_dimension_display_groups_the_measured_number():
    style = {"units": "mm", "decimals": 2}
    assert format_dimension_value(12.34567, style) == "12,345.67 mm"
    assert format_dimension_value(1.234, {**style, "show_unit": False}) == "1,234.00"
    assert format_length(12.34567, "mm", 2) == "12345.67 mm"
    assert format_length(-1.089, "mm", 1, group_thousands=True) == "-1,089.0 mm"
    assert format_length(-0.00001, "m", 2, group_thousands=True) == "0.00 m"
    assert format_length(304.8, "ft-in-frac", 2, group_thousands=True) == "1,000'0\""
    dim = Dimension(V(0, 0, 0), V(12.34567, 0, 0), V(0, 1, 0),
                    text="A1234 / <>")
    assert dim.display_text(format_dimension_value(dim.value(), style)) == (
        "A1234 / 12,345.67 mm")


@pytest.mark.parametrize("fixed", [False, True])
def test_rendered_centre_is_the_double_click_target(monkeypatch, fixed):
    from PySide6.QtWidgets import QInputDialog
    from views.main_window import MainWindow

    win = MainWindow()
    vp = win.viewport
    vp.resize(900, 650)
    vp.camera.set_aspect(900, 650)
    vp.camera.perspective = False
    vp.camera.yaw = radians(-75)
    vp.camera.pitch = radians(52)
    vp.camera.target = V(2.0, 0, 0)
    vp.camera.distance = 10.0
    vp._occluded_on_screen = lambda _p: False
    d = Dimension(V(0, 0, 0), V(4, 0, 0), V(0, 1, 0))
    vp.scene.dimensions.append(d)
    style = vp.scene.dimension_style
    style.update(units="mm", decimals=0, fixed_text_direction=fixed)
    win._activate_tool("select")
    metric_font = QFont()
    metric_font.setPointSize(style["font_size"])
    metric_font.setBold(True)
    fm = QFontMetrics(metric_font, vp)
    text = format_dimension_value(d.value(), style)
    baseline, hit = dimension_text_layout(fm, text)
    assert baseline.x() == pytest.approx(-fm.horizontalAdvance(text) / 2.0)
    assert hit.bottom() <= 0  # the tolerance ends at the line
    transform = dimension_text_transform(vp, d, vp._world_to_pixel(d.midpoint()), style)
    assert transform is not None
    point = transform.map(QPointF(0, baseline.y() - fm.ascent() / 2))
    assert vp.pick_dimension_text(point.x(), point.y()) is d
    responses = iter(("치수 <>", "<>"))
    asked = []

    def get_text(*args, text="", **kwargs):
        asked.append(text)
        return next(responses), True

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(get_text))
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y())))
    assert asked == ["4,000 mm"]
    assert d.text == "치수 <>"
    assert d.display_text(text) == "치수 4,000 mm"
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y())))
    assert asked[-1] == "치수 <>"
    assert d.text is None
    assert vp.history.undo() and d.text == "치수 <>"
    assert vp.history.undo() and d.text is None
    assert d.value() == pytest.approx(4.0)
    win._saved_version = vp.scene.version
    win.close()


def test_marker_sizes_are_independent_persist_and_refresh(tmp_path):
    from views.main_window import MainWindow

    win = MainWindow()
    vp = win.viewport
    panel = win.dimstyle_panel
    assert panel._marker_sizes["arrow_px"].value() == 10
    assert panel._marker_sizes["tick_px"].value() == 8
    vp.scene.dimension_style["decimals"] = 3
    panel._marker_sizes["arrow_px"].setValue(22)
    panel._marker_sizes["tick_px"].setValue(14)
    assert vp.scene.dimension_style["arrow_px"] == 22
    assert vp.scene.dimension_style["tick_px"] == 14
    assert vp.scene.dimension_style["decimals"] == 3
    path = tmp_path / "sizes.igz"
    igz.save_scene(vp.scene, path)
    loaded = Scene()
    igz.load_into(loaded, path)
    assert dimension_end_size(loaded.dimension_style, "arrow_px") == 22
    assert dimension_end_size(loaded.dimension_style, "tick_px") == 14
    vp.scene.dimension_style.update(arrow_px=7, tick_px=24)
    panel.refresh_view_options()
    assert panel._marker_sizes["arrow_px"].value() == 7
    assert panel._marker_sizes["tick_px"].value() == 24
    assert dimension_end_size({"arrow_px": None}, "arrow_px") == 10
    assert dimension_end_size({"tick_px": 700}, "tick_px") == 80
    win._saved_version = vp.scene.version
    win.close()

