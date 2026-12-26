import math
import pytest
from PySide6.QtGui import QVector3D as V
from core import units
from core.scene import Scene
from views.viewport.value_input import ValueInputMixin
from tests.test_rotated_rectangle_plane import _tool_con_base
from tests.test_rotated_rectangle_protractors import _started, _VP, _ctx
from tests.test_unitless_typed_values import _enter, _Recorder

@pytest.fixture
def mm_scene():
    scene=Scene()
    scene.units={"length":"mm","precision":2}
    units.bind_scene(scene)
    yield scene
    units.bind_scene(None)

def test_mm_rotated_rectangle_typed_width_and_angle(mm_scene):
    tool,vp=_tool_con_base(mm_scene)
    tool.hover_point=V(9,1,0)
    parsed=ValueInputMixin._parse_value_buffer("3000;90")
    assert parsed==pytest.approx((3,.09))
    assert tool.on_value(vp,parsed)
    assert sorted({round(v.z(),3) for v in mm_scene.mesh.faces[0].vertices})==[0.,3.]

def test_mm_rotated_rectangle_typed_base_edge(mm_scene):
    vp=_VP()
    tool=_started(vp)
    tool.on_hover(_ctx(vp,V(1,0,0)))
    assert tool.on_value(vp,ValueInputMixin._parse_value_buffer("2000;90"))
    assert (tool.base_point-V(0,2,0)).length()<1e-6

def test_mm_move_guide_slope_inputs(mm_scene):
    parse=ValueInputMixin._parse_value_buffer
    assert parse("3")==pytest.approx(.003)
    assert parse("5x10000")==("array",5,"x",10.)
    assert parse("1500;2000;750")==pytest.approx((1.5,2,.75))
    assert parse("3:12")==("ratio",pytest.approx(math.degrees(math.atan2(3,12))))
    assert _enter(_Recorder(True),"2.5")==pytest.approx(2.5)

def test_extreme_preview_falls_back_without_exception():
    from views.main_window import MainWindow
    from core.geometry import Face
    w=MainWindow()
    try:
        vp=w.viewport
        good=Face([V(0,0,0),V(1,0,0),V(1,1,0)])
        extreme=Face([V(1e30,0,0),V(1e30,1e30,0),V(0,1e30,0)])
        out=vp._bake_preview_faces([good,extreme])
        assert out[1][0][2] == 3
        assert all(math.isfinite(v) for v in out[0])
        assert all(all(math.isfinite(c) for c in run[0]) for run in out[1])
    finally:
        w._saved_version=w.viewport.scene.version
        w.close()

def test_straighten_live_dimension_anchors_and_frozen_coords():
    from tests.test_north_angle import _placed_scene
    from core.history import StraightenModelCommand, History
    from core.dimension import Dimension
    scene,plaza,classic=_placed_scene()
    d=Dimension(V(1,1,0),V(36,0,0),V(0,-2,0))
    d.bind(scene);scene.dimensions[:] = [d]
    assert d.anchor_a is not None and d.anchor_b is None
    a,b=d.end_points()
    old_geo=[scene.georef.local_to_geodetic(v) for v in (a,b)]
    h=History(scene)
    assert h.execute(StraightenModelCommand(plaza)),h.last_error
    for expected,actual in zip(old_geo,[scene.georef.local_to_geodetic(v) for v in d.end_points()]):
        assert expected[:2]==pytest.approx(actual[:2],abs=1e-9)
    assert d.anchor_a is not None
    assert d._a.toTuple()==pytest.approx(d.a.toTuple())
    assert h.undo()
    assert d.a.toTuple()==pytest.approx(a.toTuple(),abs=1e-5)
    assert d.b.toTuple()==pytest.approx(b.toTuple(),abs=1e-5)
    assert h.redo()
    for expected,actual in zip(old_geo,[scene.georef.local_to_geodetic(v) for v in d.end_points()]):
        assert expected[:2]==pytest.approx(actual[:2],abs=1e-9)
