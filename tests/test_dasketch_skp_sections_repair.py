from PySide6.QtGui import QVector3D
from core.history import History, SnapshotImport
from core.scene import Scene
from core.section import SectionPlane
from formats.skp import apply_payload


def payload():
    return {
        "groups": [], "protos": [],
        "sections": {
            "planes": [
                {"id": 11, "point": [0,0,1], "normal": [0,0,1], "name": "A"},
                {"id": 22, "point": [2,0,0], "normal": [1,0,0], "name": "B"}
            ],
            "active": 11,
            "scenes": {"A": [11], "B": [22], "No Cut": []},
        },
        "scenes": [
            {"name": name, "eye": [3,4,5], "target": [0,0,0]}
            for name in ("A", "B", "No Cut", "Keep Cut")
        ],
    }


def test_import_empty_scene_undo_redo_and_scene_recall():
    scene = Scene()
    h = History(scene)
    cmd = SnapshotImport(lambda s: apply_payload(s, payload()))
    h.execute(cmd)
    assert len(scene.section_planes) == 2
    assert scene.active_section().name == "A"
    for view, name in zip(scene.saved_views, ("A", "B", None, None)):
        view.apply_state(scene)
        p = scene.active_section()
        assert (p.name if p else None) == name
    assert h.undo()
    assert not scene.section_planes and not scene.saved_views
    assert h.redo()
    assert len(scene.section_planes) == 2 and len(scene.saved_views) == 4
    assert scene.active_section().name == "A"


def test_import_existing_preserves_active_and_undo_removes_only_new():
    scene = Scene()
    old = SectionPlane(QVector3D(), QVector3D(1, 0, 0), name="Original", active=True)
    scene.section_planes.append(old)
    h = History(scene)
    h.execute(SnapshotImport(lambda s: apply_payload(s, payload())))
    assert len(scene.section_planes) == 3 and scene.active_section() is old
    assert h.undo()
    assert scene.section_planes == [old] and scene.active_section() is old
    assert h.redo()
    assert len(scene.section_planes) == 3 and scene.active_section() is old


def test_failed_import_restores_prior_plane():
    import pytest
    scene = Scene()
    old = SectionPlane(QVector3D(), QVector3D(1, 0, 0), name="Original", active=True)
    scene.section_planes.append(old)
    def fail(s):
        apply_payload(s, payload(), activate_sections=True)
        raise ValueError("intentional failure")
    cmd = SnapshotImport(fail)
    with pytest.raises(ValueError):
        cmd.do(scene)
    assert scene.section_planes == [old] and scene.active_section() is old
    assert not scene.saved_views
