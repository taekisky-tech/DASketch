import numpy as np
from core.mesh import DeferredMesh, Mesh, face_attrs
from views.viewport import _support


def test_packed_face_attrs_keep_order_without_building_mesh():
    ids = np.full(131_079, 1, dtype=np.int32)
    ids[12] = -1
    ids[65_536] = 2
    ids[-1] = 0
    def build(_):
        raise AssertionError("face attribute lookup built the mesh")
    mesh = Mesh()
    data = {"meta": {"face_attrs": [{"mat": "Last"}, {"mat": "First"}, {"mat": "Next"}]},
            "face_attr": ids}
    assert DeferredMesh.defer(mesh, build, len(ids), data)
    assert [attr.get("mat") for attr in face_attrs(mesh)] == ["First", None, "Next", "Last"]
    assert type(mesh) is DeferredMesh


def test_viewport_zeros_do_not_retain_oversize_buffers(monkeypatch):
    monkeypatch.setattr(_support, "_ZEROS", {})
    monkeypatch.setattr(_support, "_ZEROS_MAX_BYTES", 128)
    first = _support._zeros(64)
    assert first is _support._zeros(64)
    assert _support._zeros(72) == bytes(72)
    assert sum(_support._ZEROS) <= 128
    assert _support._zeros(129) == bytes(129)
    assert 129 not in _support._ZEROS
