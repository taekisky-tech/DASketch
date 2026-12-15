# SPDX-License-Identifier: GPL-3.0-or-later
"""A stamped copy must show the same texture at corresponding points."""
from copy import deepcopy

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QVector3D as V

from core.group import Group
from core.mesh import Mesh
from core.texture import face_uv_axes
from tools.base import ToolContext
from tools.move import MoveTool
from tools.paste import PasteTool

OFF = V(2.37, -0.41, 0.0)
PTS = [V(0.13, 0.22, 0), V(0.83, 0.22, 0),
       V(0.83, 1.74, 0), V(0.13, 1.74, 0)]


def _tex(tmp_path, mapped=False):
    path = tmp_path / "asymmetric.png"
    image = QImage(12, 12, QImage.Format_RGB32)
    for x in range(12):
        for y in range(12):
            image.setPixel(x, y, 0xff000000 | (x * 21 << 16) | (y * 21 << 8))
    assert image.save(str(path))
    out = {"path": str(path), "sw": 0.73, "sh": 1.24, "rot": 26.0}
    if mapped:
        out["uvw"] = [0.87, 0.41, 0.0, 0.24, -0.36, 0.72, 0.0, 0.39]
    return out


def _uv(face, texture, point):
    u, a, v, b = face_uv_axes(texture, face.normal())
    return [V.dotProduct(u, point) + a, V.dotProduct(v, point) + b]


def _tex_on(face, side):
    return face.attrs["texture"] if side == "front" else face.attrs["back"]["texture"]


def _same_mapping(src, dst, side, *, offset=OFF):
    for p in [*PTS, V(0.37, 1.02, 0.0)]:
        a = _uv(src, _tex_on(src, side), p)
        b = _uv(dst, _tex_on(dst, side), p + offset)
        assert b == pytest.approx(a, abs=3e-6)


@pytest.mark.parametrize("copy_kind", ["paste", "move_copy"])
@pytest.mark.parametrize("side,mapped", [("front", False), ("front", True),
                                         ("back", False), ("back", True)])
def test_textured_face_copy_preserves_pattern(tmp_path, copy_kind, side, mapped):
    from views.viewport import Viewport
    vp = Viewport(None)
    vp.flash_status = lambda *args: None
    f = vp.scene.mesh.add_face(PTS)
    texture = _tex(tmp_path, mapped)
    f.attrs = ({"texture": texture, "mat": "panel"} if side == "front" else
               {"back": {"texture": texture, "mat": "back panel", "opacity": 0.9}})
    saved = deepcopy(f.attrs)
    vp.scene.selection.add(f)
    if copy_kind == "paste":
        assert vp.copy_selection()
        tool = PasteTool()
        tool.on_activate(vp)
        ref = vp.clipboard["ref"]
        ctx = ToolContext(viewport=vp, world=ref + OFF, screen=QPointF(),
                          modifiers=Qt.NoModifier, snap=None)
        tool.on_hover(ctx)
        ghost, = tool.preview_faces()
        _same_mapping(f, ghost, side)
        assert tool.stamp(vp, OFF)
    else:
        tool = MoveTool()
        start = ToolContext(viewport=vp, world=V(0, 0, 0), screen=QPointF(),
                            modifiers=Qt.NoModifier, snap=None)
        end = ToolContext(viewport=vp, world=OFF, screen=QPointF(),
                          modifiers=Qt.NoModifier, snap=None)
        tool.on_click(start)
        assert tool.on_key(vp, Qt.Key_Control, Qt.NoModifier)
        tool.on_click(end)
    assert not vp.history.last_error
    copied, = [g for g in vp.scene.mesh.faces if g is not f]
    _same_mapping(f, copied, side)
    assert f.attrs == saved
    if side == "back":
        assert copied.attrs["back"]["mat"] == "back panel"
        assert copied.attrs["back"]["opacity"] == 0.9
    assert vp.history.undo() and len(vp.scene.mesh.faces) == 1
    assert vp.history.redo() and len(vp.scene.mesh.faces) == 2
    copied, = [g for g in vp.scene.mesh.faces if g is not f]
    _same_mapping(f, copied, side)


def test_classic_group_copy_preserves_positioned_back_texture(tmp_path):
    from core.group import copy_group
    shape = Mesh()
    f = shape.add_face(PTS)
    f.attrs["back"] = {"texture": _tex(tmp_path, mapped=True), "mat": "back panel"}
    g = Group(shape)
    dst, = copy_group(g, OFF).mesh.faces
    _same_mapping(f, dst, "back")

