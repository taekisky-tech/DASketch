# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the desktop Qt viewport and core editing tools in an isolated profile."""

import argparse
import json
import os
from pathlib import Path
import sys
import time
import traceback


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def closed_loop(points):
    return list(zip(points, points[1:] + points[:1]))


def exercise(window, out, report):
    from PySide6.QtGui import QVector3D as V
    from PySide6.QtWidgets import QApplication

    from core import i18n, units
    from core._native import engine
    from core.edits import build_add_edges
    from core.group import copy_group
    from core.history import AddFaceCommand, InsertGroupCommand, SetFaceColorCommand
    from core.orient import is_closed
    from core.scene import Scene
    from formats import igz
    from tools.pushpull import PushPullTool
    from tools.rectangle import RectangleTool

    vp = window.viewport
    scene = vp.scene
    report["desktop"] = getattr(vp, "gl_info", {})
    report["qt_platform"] = QApplication.platformName()
    assert window.windowTitle().startswith("DASketch")
    assert vp.isValid() and vp.gl_info.get("supported")
    assert engine() == "Rust"
    assert i18n.current_language() == "ko" and scene.units == units.NEW_DOCUMENT_UNITS
    assert scene.show_axes and vp.camera.perspective and not scene.display_style.sky
    assert tuple(scene.display_style.background) == (0.91, 0.92, 0.93)
    assert window._tool_actions["select"].shortcut().toString() == "Space"
    assert window._nav_actions["orbit"].shortcut().toString() == "O"
    assert window._nav_actions["pan"].shortcut().toString() == "H"
    assert window._act_zoom_extents.shortcut().toString() == "Shift+Z"
    report["defaults"] = scene.units.copy()

    def rectangle(anchor, hover, dimensions):
        tool = RectangleTool()
        tool.start_point = anchor
        tool.hover_point = hover
        assert tool.on_value(vp, dimensions)
        return max(scene.faces, key=lambda face: face.area())

    def push(face, distance):
        tool = PushPullTool()
        tool.base_face = face
        tool.dragging = True
        tool._anchor = face.centroid()
        tool._normal = face.normal()
        tool._attached, tool._prism_cap = tool._classify_base(scene)
        tool._cap_positions = tool._cap_loop_positions(face)
        tool.extrusion = distance
        tool._commit(vp)

    floor = rectangle(V(0, 0, 0), V(6, 4, 0), (6.0, 4.0))
    assert abs(floor.area() - 24) < 1e-5
    scene.selection.clear()
    scene.selection.add(floor)
    window._on_make_group()
    assert len(scene.groups) == 1 and not scene.faces
    report["floor_mm"] = [6000, 4000]

    footprint = rectangle(V(0, 0, 0), V(6, 0.2, 0), (6.0, 0.2))
    assert abs(footprint.area() - 1.2) < 1e-5
    push(footprint, 2.7)
    assert is_closed(scene.mesh)
    coords = [v for face in scene.faces for v in face.vertices]
    assert abs(max(v.z() for v in coords) - 2.7) < 1e-5
    assert abs(max(v.y() for v in coords) - 0.2) < 1e-5
    report["wall_mm"] = [200, 2700]

    def opening(x1, x2, z1, z2):
        points = [V(x1, 0, z1), V(x2, 0, z1), V(x2, 0, z2), V(x1, 0, z2)]
        vp.history.execute(build_add_edges(scene, closed_loop(points), detect_faces=False,
                                           extra=[AddFaceCommand(points, auto=True)]))
        face = next(f for f in scene.faces if all(
            abs(v.y()) < 1e-5 and x1 - 1e-5 <= v.x() <= x2 + 1e-5 and z1 - 1e-5 <= v.z() <= z2 + 1e-5
            for v in f.vertices))
        push(face, -0.24)
        assert is_closed(scene.mesh)

    opening(3.0, 4.2, 0.9, 2.1)
    assert sum(len(f.holes) for f in scene.faces) == 2
    report["window_through"] = True
    opening(0.8, 1.7, 0.0, 2.1)
    front = max((f for f in scene.faces if all(abs(v.y()) < 1e-5 for v in f.vertices)),
                key=lambda f: f.area())
    back = max((f for f in scene.faces if all(abs(v.y() - 0.2) < 1e-5 for v in f.vertices)),
               key=lambda f: f.area())
    assert len(front.vertices) >= 8 and len(back.vertices) >= 8
    report["door_notch_through"] = True

    color = (0.24, 0.62, 0.50)
    vp.history.execute(SetFaceColorCommand([front], color))
    assert tuple(front.attrs["color"]) == color
    report["material"] = True
    scene.selection.clear()
    scene.selection.update(scene.faces)
    window._on_make_group()
    wall = scene.groups[-1]
    copy = copy_group(wall)
    from PySide6.QtGui import QMatrix4x4
    transform = QMatrix4x4(copy.xform) if copy.xform is not None else QMatrix4x4()
    transform.translate(0, 4, 0)
    copy.xform = transform
    copy.name = "복사한 벽"
    vp.history.execute(InsertGroupCommand(copy))
    assert len(scene.groups) == 3
    assert vp.history.undo() and len(scene.groups) == 2
    assert vp.history.redo() and len(scene.groups) == 3
    report["groups_copy_undo_redo"] = True

    window._on_zoom_extents()
    QApplication.processEvents()
    path = out / "한글 검수" / "바닥과 벽.igz"
    path.parent.mkdir(exist_ok=True)
    window.write_document(path)
    restored = Scene()
    igz.load_into(restored, path)
    assert len(restored.groups) == 3 and restored.units == units.NEW_DOCUMENT_UNITS
    report["igz_path"] = str(path)
    window.grab().save(str(out / "model.png"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "windows-smoke")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for variable in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        folder = out / variable
        folder.mkdir(exist_ok=True)
        os.environ[variable] = str(folder)

    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out / "settings"))
    import main as entrypoint
    from views.main_window import MainWindow

    settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "DASketch", "DASketch")
    settings.remove("language")
    settings.remove("units/new_document")
    settings.setValue("new_document/scale_figure", "0")
    settings.sync()
    report = {}
    sys.argv = ["main.py", "--new-window"]

    deadline = time.monotonic() + 90

    def verify():
        window = next((w for w in QApplication.topLevelWidgets()
                       if isinstance(w, MainWindow) and w.isVisible()), None)
        if (window is None or not hasattr(window.viewport, "gl_info")) and time.monotonic() < deadline:
            QTimer.singleShot(500, verify)
            return
        exit_code = 1
        try:
            assert window is not None, "The desktop never displayed the main window"
            exercise(window, out, report)
            exit_code = 0
        except Exception:
            report["failure"] = traceback.format_exc()
        finally:
            (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
            entrypoint._exit_now(exit_code)

    class CheckedApp(entrypoint._App):
        def __init__(self, argv):
            super().__init__(argv)
            QTimer.singleShot(500, verify)

    entrypoint._App = CheckedApp
    return entrypoint.main()


if __name__ == "__main__":
    raise SystemExit(main())
