# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Marco Sumari Tellez and IngeTrazo contributors.
"""Purge unused (layers / materials) — the sweep an import makes necessary.

Marco imported a surveyed plaza as a reference, kept one flat drawing and
deleted the rest; the document still carried the big drawing's 13 layers and
47 materials. Layers are labels, not owners, so the delete could not take
them — an explicit sweep must, and it must be undoable.
"""
from __future__ import annotations

from PySide6.QtGui import QMatrix4x4, QVector3D

from core.group import Group
from core.history import History, PurgeUnusedCommand
from core.layers import DEFAULT_LAYER, Layer, assign_layer
from core.materials import Material
from core.mesh import Mesh
from core.purge import (unused_layers, unused_materials, used_layers,
                        used_materials)
from core.saved_views import SavedView
from core.scene import Scene


def V(x, y, z=0.0):
    return QVector3D(x, y, z)


def _quad(mesh, x0=0.0):
    return mesh.add_face([V(x0, 0), V(x0 + 2, 0), V(x0 + 2, 2), V(x0, 2)])


def test_empty_layer_is_unused():
    scene = Scene()
    _quad(scene.mesh)
    scene.layers.append(Layer("CVL_PUNTO"))
    assert [ly.name for ly in unused_layers(scene)] == ["CVL_PUNTO"]


def test_layer_worn_by_a_face_survives():
    scene = Scene()
    f = _quad(scene.mesh)
    scene.layers.append(Layer("VEREDA"))
    assign_layer(f, "VEREDA")
    assert "VEREDA" in used_layers(scene)
    assert unused_layers(scene) == []


def test_the_default_layer_is_never_swept():
    scene = Scene()
    assert scene.layers[0].name == DEFAULT_LAYER
    assert unused_layers(scene) == []


def test_a_layer_used_only_inside_a_group_survives():
    """The flat-list walk deleted this one out from under the group."""
    scene = Scene()
    inner = Mesh()
    f = _quad(inner)
    scene.groups.append(Group(inner, name="Banca"))
    scene.layers.append(Layer("Topografía"))
    assign_layer(f, "Topografía")
    assert unused_layers(scene) == []


def test_a_layer_used_only_inside_a_NESTED_placement_survives():
    scene = Scene()
    deep = Mesh()
    f = _quad(deep)
    child = Group(deep, name="Silla")
    child.xform = QMatrix4x4()
    parent = Group(Mesh(), name="Mesa")
    parent.adopt([child])
    scene.groups.append(parent)
    scene.layers.append(Layer("Muebles"))
    assign_layer(f, "Muebles")
    assert "Muebles" in used_layers(scene)
    assert unused_layers(scene) == []


def test_a_layer_a_scene_hides_is_kept():
    scene = Scene()
    scene.layers.append(Layer("Anotaciones"))
    scene.saved_views.append(SavedView("Planta", hidden_layers=["Anotaciones"]))
    assert unused_layers(scene) == []


def test_purge_removes_and_undo_restores_at_the_same_index():
    scene = Scene()
    _quad(scene.mesh)
    for name in ("BUZON", "CANAL", "limite"):
        scene.layers.append(Layer(name))
    history = History(scene)
    history.execute(PurgeUnusedCommand(layers=True, materials=False))
    assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER]
    history.undo()
    assert [ly.name for ly in scene.layers] == [
        DEFAULT_LAYER, "BUZON", "CANAL", "limite"]
    history.redo()
    assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER]


def test_redo_removes_what_the_first_run_chose_not_a_fresh_survey():
    """A layer created after the purge must not vanish on redo."""
    scene = Scene()
    _quad(scene.mesh)
    scene.layers.append(Layer("CVL_CURV_D"))
    history = History(scene)
    history.execute(PurgeUnusedCommand(layers=True, materials=False))
    history.undo()
    scene.layers.append(Layer("Recien creada"))
    history.redo()
    assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER, "Recien creada"]


def test_unused_materials_are_the_ones_no_face_wears():
    scene = Scene()
    f = _quad(scene.mesh)
    scene.materials["Concreto"] = Material("Concreto", color=(0.5, 0.5, 0.5))
    scene.materials["Celtis_australis"] = Material("Celtis_australis",
                                                   color=(0.1, 0.4, 0.1))
    f.attrs["mat"] = "Concreto"
    assert used_materials(scene) == {"Concreto"}
    assert unused_materials(scene) == ["Celtis_australis"]


def test_a_material_worn_inside_a_group_survives():
    scene = Scene()
    inner = Mesh()
    f = _quad(inner)
    scene.groups.append(Group(inner, name="Pileta"))
    scene.materials["Marble_07_1K"] = Material("Marble_07_1K",
                                               color=(0.9, 0.9, 0.9))
    f.attrs["mat"] = "Marble_07_1K"
    assert unused_materials(scene) == []


def test_a_material_only_a_GROUP_wears_survives():
    """A group's own paint lives on the group, not on its faces: Purge used
    to delete a material that only a group wore (issue #133) — nested at
    any depth too."""
    scene = Scene()
    inner = Mesh()
    _quad(inner)
    box = Group(inner, name="Caja")
    box.material = {"color": [0.8, 0.2, 0.2], "mat": "Rojo"}
    child = Group(Mesh(), name="Hijo")
    _quad(child.mesh, 3.0)
    child.material = {"color": [0.2, 0.2, 0.8], "mat": "Azul"}
    outer = Group(Mesh(), name="Fila")
    outer.adopt([child])
    scene.groups.extend([box, outer])
    for name, rgb in (("Rojo", (0.8, 0.2, 0.2)), ("Azul", (0.2, 0.2, 0.8)),
                      ("Suelto", (0.5, 0.5, 0.5))):
        scene.materials[name] = Material(name, color=rgb)
    assert used_materials(scene) == {"Rojo", "Azul"}
    assert unused_materials(scene) == ["Suelto"]


def test_purging_materials_is_undoable_with_the_recipe_intact():
    scene = Scene()
    _quad(scene.mesh)
    mat = Material("Brick_Soldier_Bond_1K", color=(0.7, 0.3, 0.2))
    scene.materials["Brick_Soldier_Bond_1K"] = mat
    history = History(scene)
    history.execute(PurgeUnusedCommand(layers=False, materials=True))
    assert scene.materials == {}
    history.undo()
    assert scene.materials["Brick_Soldier_Bond_1K"] is mat


def test_flags_scope_the_sweep():
    scene = Scene()
    _quad(scene.mesh)
    scene.layers.append(Layer("Trees"))
    scene.materials["grass"] = Material("grass", color=(0.2, 0.6, 0.2))
    history = History(scene)
    history.execute(PurgeUnusedCommand(layers=True, materials=False))
    assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER]
    assert "grass" in scene.materials


def _window():
    import os
    from PySide6.QtWidgets import QApplication
    from views.main_window import MainWindow
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if QApplication.instance() is None:
        QApplication([])
    return MainWindow()


def _row(panel, name):
    return panel.item_for(name)


def test_deleting_a_layer_reassigns_faces_INSIDE_groups(monkeypatch):
    """The − button walked scene.groups as a flat list, so geometry inside a
    group kept a tag pointing at a layer that no longer existed."""
    from PySide6.QtWidgets import QMessageBox
    from core.layers import layer_of
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.Yes))
    win = _window()
    try:
        scene = win.viewport.scene
        panel = win.layers_dock.panel
        inner = Mesh()
        f = _quad(inner)
        deep = Mesh()
        g = _quad(deep)
        child = Group(deep, name="Silla")
        child.xform = QMatrix4x4()
        parent = Group(inner, name="Mesa")
        parent.adopt([child])
        scene.groups.append(parent)
        scene.layers.append(Layer("CANAL"))
        assign_layer(f, "CANAL")
        assign_layer(g, "CANAL")
        panel.refresh()
        panel.tree.setCurrentItem(_row(panel, "CANAL"))
        panel._on_delete()
        assert scene.layer("CANAL") is None
        assert layer_of(f) == DEFAULT_LAYER
        assert layer_of(g) == DEFAULT_LAYER
    finally:
        win._saved_version = win.viewport.scene.version
        win.close()


def test_the_purge_button_sweeps_and_ctrl_z_brings_them_back(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.Yes))
    win = _window()
    try:
        scene = win.viewport.scene
        panel = win.layers_dock.panel
        for name in ("CVL_PUNTO", "BUZON", "Trees"):
            scene.layers.append(Layer(name))
        panel.refresh()
        panel._on_purge()
        assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER]
        assert panel.tree.topLevelItemCount() == 1
        win.viewport.history.undo()
        panel.refresh()
        assert [ly.name for ly in scene.layers] == [
            DEFAULT_LAYER, "CVL_PUNTO", "BUZON", "Trees"]
    finally:
        win._saved_version = win.viewport.scene.version
        win.close()

def test_purge_protects_current_target_and_survey_layer():
    from types import SimpleNamespace
    scene = Scene()
    scene.layers.extend([Layer("Active"), Layer("Survey"), Layer("Empty")])
    scene.active_layer = "Active"
    scene.photo_mesh = SimpleNamespace(layer="Survey")
    assert [ly.name for ly in unused_layers(scene)] == ["Empty"]


def _purge_sample(window):
    scene = window.viewport.scene
    face = _quad(scene.mesh)
    assign_layer(face, "Used layer")
    face.attrs["mat"] = "Used material"
    scene.layers.extend([Layer("Used layer"), Layer("Unused layer")])
    for name in ("Used material", "Unused material"):
        scene.materials[name] = Material(name, color=(0.2, 0.3, 0.4))
    return scene, face


def test_purge_toolbar_has_icon_and_uses_confirmed_category(monkeypatch):
    from PySide6.QtWidgets import QDialog, QListWidget
    from views.purge_dialog import PurgeDialog
    window = _window()
    scene, face = _purge_sample(window)
    action = window._act_purge
    assert action.objectName() == "purge_model"
    assert action in window.toolbars["main"].actions()
    assert not action.icon().pixmap(24, 24).isNull()
    assert any(action in item.menu().actions()
               for item in window.menuBar().actions() if item.menu())
    visited = []

    def accept_from_preview(dialog):
        visited.extend(listing.item(0).text()
                       for listing in dialog.findChildren(QListWidget))
        assert "Unused material" in scene.materials
        dialog.layer_box.setChecked(False)
        dialog.material_box.setChecked(False)
        assert not dialog.clean_button.isEnabled()
        dialog.material_box.setChecked(True)
        assert dialog.clean_button.isEnabled()
        return QDialog.Accepted

    monkeypatch.setattr(PurgeDialog, "exec", accept_from_preview)
    action.trigger()
    assert visited == ["Unused layer", "Unused material"]
    assert [ly.name for ly in scene.layers] == [DEFAULT_LAYER, "Used layer", "Unused layer"]
    assert set(scene.materials) == {"Used material"}
    assert face.attrs["mat"] == "Used material"
    assert face in scene.mesh.faces
    window._on_undo()
    assert set(scene.materials) == {"Used material", "Unused material"}
    window._on_redo()
    assert set(scene.materials) == {"Used material"}
    window.deleteLater()


def test_purge_cancel_is_read_only_then_both_undo_in_one_step(monkeypatch):
    from PySide6.QtWidgets import QDialog
    from views.purge_dialog import PurgeDialog
    window = _window()
    scene, face = _purge_sample(window)
    version = scene.version
    monkeypatch.setattr(PurgeDialog, "exec", lambda self: QDialog.Rejected)
    window._act_purge.trigger()
    assert "Unused material" in scene.materials
    assert len(scene.layers) == 3
    assert scene.version == version
    monkeypatch.setattr(PurgeDialog, "exec", lambda self: QDialog.Accepted)
    window._act_purge.trigger()
    assert set(scene.materials) == {"Used material"}
    assert len(scene.layers) == 2
    assert face in scene.mesh.faces
    window._on_undo()
    assert "Unused material" in scene.materials
    assert len(scene.layers) == 3
    window.deleteLater()


def test_unused_in_file_templates_keep_nested_model_references():
    from core.kept_components import make_template, unused_templates
    from core.scene import Scene
    from core.group import Group
    from core.mesh import Mesh

    scene = Scene()
    inside = Group(Mesh(), name="Nested")
    inside.component = True
    inside.xform = QMatrix4x4()
    outer = Group(Mesh(), name="Placed")
    outer.component = True
    outer.xform = QMatrix4x4()
    outer.children.append(inside)
    spare = Group(Mesh(), name="Spare")
    spare.component = True
    scene.groups.append(outer)
    scene.kept_components.extend(make_template(g) for g in (outer, inside, spare))
    assert [g.name for g in unused_templates(scene)] == ["Spare"]


def test_purge_removes_in_file_definition_only_when_checked(monkeypatch):
    from PySide6.QtWidgets import QDialog
    from views.purge_dialog import PurgeDialog
    from core.group import Group
    from core.mesh import Mesh

    window = _window()
    scene, _face = _purge_sample(window)
    spare = Group(Mesh(), name="Spare")
    spare.component = True
    scene.kept_components.append(spare)
    assert window._act_purge.shortcut().toString() == "Shift+P"
    def accept(dialog):
        assert not dialog.component_box.isChecked()
        dialog.component_box.setChecked(True)
        return QDialog.Accepted
    monkeypatch.setattr(PurgeDialog, "exec", accept)
    window._act_purge.trigger()
    assert scene.kept_components == []
    assert window.viewport.history.undo()
    assert scene.kept_components == [spare]
    assert window.viewport.history.redo()
    assert scene.kept_components == []
    window.deleteLater()
