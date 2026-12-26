"""DA-specific product contracts: mm drawing values and reassigned Shift+P."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QVector3D
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from core import units
from core.scene import Scene
from views.viewport import Viewport
from tests.test_views_each_their_own import win, _cell, _click

@pytest.fixture
def mm():
    sc=Scene();sc.units={"length":"mm","precision":2}
    units.bind_scene(sc)
    yield sc
    units.bind_scene(None)

def test_mm_comma_lists_and_decimal_values(mm):
    parse=Viewport._parse_value_buffer
    assert parse("200,100",comma_lists=True)==pytest.approx((.2,.1))
    assert parse("3,2,1",comma_lists=True)==pytest.approx((.003,.002,.001))
    assert parse("2,5;1,2",comma_lists=True)==pytest.approx((.0025,.0012))
    assert parse("2,5")==pytest.approx(.0025)
    assert parse("200,100")==pytest.approx(.2001)
    assert parse("1220, 2440",comma_lists=True)==pytest.approx((1.22,2.44))
    assert parse('1 3/8", 1 3/16"',comma_lists=True)==pytest.approx((1.375*.0254,1.1875*.0254))

def test_mm_expression_values(mm):
    parse=Viewport._parse_value_buffer
    assert parse("=1.25*2+2.45/2")==pytest.approx(.003725)
    assert parse("=1.20m + 35cm")==pytest.approx(1.55)
    assert parse("=3/2;=1+0,5")==pytest.approx((.0015,.0015))
    assert parse("=2*2;1+1;3")==pytest.approx((.004,.002,.003))
    assert parse("=200,100",comma_lists=True)==pytest.approx(.2001)
    assert parse("=2+")==None

@pytest.mark.parametrize("typed,size",[("200,100",(.2,.1)),("=1.25*2;=3-0.5",(.0025,.0025)),("=1000+200;=2000/2",(1.2,1.0))])
def test_typed_mm_draws_actual_rectangle(typed,size):
    from views.main_window import MainWindow
    app=QApplication.instance() or QApplication([])
    w=MainWindow()
    try:
        vp=w.viewport;units.bind_scene(vp.scene)
        vp.scene.units={"length":"mm","precision":2}
        w._activate_tool("rectangle");tool=vp.active_tool
        tool.start_point=QVector3D(0,0,0);tool.hover_point=QVector3D(1,1,0)
        vp.setFocus();QTest.keyClicks(vp,typed);QTest.keyClick(vp,Qt.Key_Return)
        assert len(vp.scene.mesh.faces)==1 and not vp._value_buffer
        points=vp.scene.mesh.faces[0].vertices
        assert (max(v.x() for v in points)-min(v.x() for v in points),max(v.y() for v in points)-min(v.y() for v in points))==pytest.approx(size,abs=1e-6)
    finally:
        w._saved_version=w.viewport.scene.version;w.close();units.bind_scene(None)

def test_projection_targets_clicked_view_without_reclaiming_purge_shortcut(win):
    top,persp=_cell(win,"top"),_cell(win,"perspective")
    _click(top)
    assert win._act_purge.shortcut().toString()=="Shift+P"
    action=win._projection_actions["perspective"]
    assert action.shortcut().toString()!="Shift+P"
    action.trigger()
    QApplication.processEvents()
    assert top.viewport.camera.perspective and persp.viewport.camera.perspective
    assert action.isChecked()
