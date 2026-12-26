from tools.area_stretch import AreaStretchTool
from views.status_hints import hint_for, phase_of
from core import i18n
from PySide6.QtCore import QPointF
from PySide6.QtGui import QVector3D

def test_area_stretch_has_persistent_korean_step_hints():
    t=AreaStretchTool()
    # The status text already has Korean translations, so no new strings
    # are needed and transient hints remain unchanged.
    old=i18n.current_language()
    try:
        i18n.set_language("ko")
        assert "첫 번째 모서리" in hint_for("area_stretch",t)
        t.a=QPointF(0,0)
        assert "반대쪽 모서리" in hint_for("area_stretch",t)
        t.chosen=[object(),object()]
        assert "정점 2개" in hint_for("area_stretch",t)
        t.base=QVector3D()
        assert "기준점 지정" in hint_for("area_stretch",t)
        assert phase_of("area_stretch",t)=="move"
    finally:
        i18n.set_language(old)
