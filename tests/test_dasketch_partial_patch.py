# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor,QImage

from core.dasketch_render_runner import build_prompt
from views.dasketch_partial_patch import prepare_patch,composite_patch


def test_composite_keeps_outside_pixels():
    base=QImage(80,50,QImage.Format.Format_RGBA8888)
    base.fill(QColor(11,22,33,77))
    region=QRect(17,10,33,17)
    base.setPixelColor(18,12,QColor(211,6,9,255))
    tile,region_in_tile=prepare_patch(base,region)
    assert tile.width()==tile.height()
    assert tile.pixelColor(region_in_tile.x()+1,region_in_tile.y()+2)==QColor(211,6,9,255)
    rendered=QImage(tile.size(),QImage.Format.Format_RGBA8888)
    rendered.fill(QColor(200,100,50))
    result=composite_patch(base,rendered,region,region_in_tile,tile.width())
    for y in range(base.height()):
        for x in range(base.width()):
            desired=QColor(200,100,50) if region.contains(x,y) else base.pixelColor(x,y)
            assert result.pixelColor(x,y)==desired


def test_wrong_geometry_is_not_applied():
    base=QImage(80,50,QImage.Format.Format_RGBA8888)
    region=QRect(1,1,20,18)
    with pytest.raises(ValueError):
        prepare_patch(base,QRect(70,40,20,18))
    tile,selected=prepare_patch(base,region)
    with pytest.raises(ValueError):
        composite_patch(base,QImage(256,128,QImage.Format.Format_RGB32),region,selected,tile.width())


def test_partial_prompt_is_separate_from_global_restyle():
    p=build_prompt({"Partial":(1,2,40,30),"Prompt":"Only repaint the cushion"})
    assert "Only repaint the cushion" in p
    assert "Keep the square canvas" in p and "Built-in photoreal baseline" not in p
