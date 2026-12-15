# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows/Qt properties height controls, with isolated settings."""
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from views.tray import _Section, _scrolled


class SizeTestPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        for i in range(12):
            layout.addWidget(QLabel(f"Property {i}"))
        self.setMinimumHeight(250)


class OtherSizeTestPanel(SizeTestPanel):
    pass


def mouse(grip, kind, point, button, buttons):
    ev = QMouseEvent(kind, QPointF(grip.rect().center()), QPointF(point),
                     button, buttons, Qt.NoModifier)
    QApplication.sendEvent(grip, ev)


def test_bottom_drag_is_independent_and_persisted():
    settings = QSettings()
    for name in ("SizeTestPanel", "OtherSizeTestPanel"):
        settings.remove("tray/properties_height/" + name)
        settings.remove("tray/collapsed/" + name)
    scroll = _scrolled([("One", SizeTestPanel()), ("Two", OtherSizeTestPanel())],
                       resize_sections=True)
    scroll.resize(360, 520)
    scroll.show()
    QApplication.processEvents()
    lay = scroll.widget()._layout
    one, two = (lay.itemAt(i).widget() for i in range(2))
    grip = one._height_grip
    before_one, before_two = one.body_height(), two.body_height()
    point = grip.mapToGlobal(grip.rect().center())
    down = point + grip.rect().center()
    down.setX(point.x())
    down.setY(point.y()+54)
    mouse(grip, QEvent.MouseButtonPress, point, Qt.LeftButton, Qt.LeftButton)
    mouse(grip, QEvent.MouseMove, down, Qt.NoButton, Qt.LeftButton)
    mouse(grip, QEvent.MouseButtonRelease, down, Qt.LeftButton, Qt.NoButton)
    QApplication.processEvents()
    assert one.body_height() == before_one + 54
    assert two.body_height() == before_two and two._height_scroll is None
    assert lay.itemAt(0).widget() is one and lay.itemAt(1).widget() is two
    assert settings.value(one._height_key, type=int) == before_one + 54
    fresh = _Section("Translated name", SizeTestPanel(), resizable=True)
    assert fresh._height_scroll.minimumHeight() == before_one + 54
    one.reset_height()
    scroll.close()
    fresh.close()


def test_short_body_scrolls_and_fold_or_double_click_is_safe():
    settings = QSettings()
    settings.remove("tray/collapsed/SizeTestPanel")
    settings.remove("tray/properties_height/SizeTestPanel")
    panel = SizeTestPanel()
    section = _Section("Example", panel, resizable=True)
    section.resize(300, 460)
    section.show()
    section.set_body_height(72)
    section.save_height()
    QApplication.processEvents()
    assert section._height_scroll.verticalScrollBar().maximum() > 0
    section._height_scroll.verticalScrollBar().setValue(180)
    assert section._height_scroll.verticalScrollBar().value() > 0
    section._btn.setChecked(False)
    assert section._height_grip.isHidden() and section._height_scroll.isHidden()
    section._btn.setChecked(True)
    assert not section._height_grip.isHidden() and section.body_height() == 72
    QTest.keyClick(section._height_grip, Qt.Key_Down)
    QApplication.processEvents()
    assert section.body_height() == 92
    QTest.mouseDClick(section._height_grip, Qt.LeftButton)
    QApplication.processEvents()
    assert not settings.contains(section._height_key)
    assert section._height_scroll is None and panel.parentWidget() is section
    assert section.body_height() >= 250
    section.close()


def test_other_docks_keep_existing_sections():
    outer = _scrolled([("Unchanged", SizeTestPanel())])
    section = outer.widget()._layout.itemAt(0).widget()
    assert section._height_grip is None and section._height_scroll is None
