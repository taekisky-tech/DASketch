# SPDX-License-Identifier: GPL-3.0-or-later
import json

import pytest
from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QColor, QImage

from core.dasketch_render_prompt import COMPLETION_PHOTO_PROMPT, DEFAULT_PHOTOREAL_PROMPT
from core.dasketch_render_runner import build_prompt
from core.i18n import set_language, tr
from views.dasketch_partial_patch import prepare_marked_patch, composite_patch
from views.dasketch_render_settings import LOCKS, confirm_text, read_settings, store_settings


def test_new_preset_and_legacy_preferences(tmp_path):
    store=QSettings(str(tmp_path/"options.ini"), QSettings.Format.IniFormat)
    fresh=read_settings(store)
    assert fresh["Preset"]=="completion" and all(fresh[k] for k in LOCKS)
    assert not fresh["AddPeople"] and not fresh["AddProps"]
    assert COMPLETION_PHOTO_PROMPT in build_prompt(fresh)
    old=json.dumps({"Strength":63,"Materials":False,"Prompt":"Existing note","Width":2048})
    store.setValue("render",old)
    saved=read_settings(store)
    assert saved["Preset"]=="standard" and not saved["Materials"]
    assert saved["Strength"]==63 and saved["Width"]==2048 and saved["Prompt"]=="Existing note"
    assert store.value("render")==old and DEFAULT_PHOTOREAL_PROMPT in build_prompt(saved)


@pytest.mark.parametrize("people,props",[(False,False),(True,False),(False,True),(True,True)])
def test_staging_switches_are_independent_and_keep_materials(tmp_path,people,props):
    store=QSettings(str(tmp_path/"four.ini"), QSettings.Format.IniFormat)
    st=dict(read_settings(store),AddPeople=people,AddProps=props,Materials=False)
    store_settings(store,st)
    reopened=read_settings(store)
    prompt=build_prompt(reopened)
    assert "original materials, base colors" in prompt
    assert f"인물 추가 {'켜짐' if people else '꺼짐'}" in prompt
    assert f"소품 추가 {'켜짐' if props else '꺼짐'}" in prompt
    assert f"소품 추가: {'켜짐' if props else '꺼짐'}" in confirm_text(reopened)


def test_two_regions_merge_only_within_their_union_of_rectangles():
    base=QImage(360,220,QImage.Format.Format_RGB32);base.fill(QColor("#112233"))
    a,b=QRect(10,20,88,56),QRect(210,125,75,65)
    frame,enclosing,mapping,masks,instructions=prepare_marked_patch(base,(("빨강",a,"Add a book"),("파랑",b,"Add a chair")))
    assert frame.width()==frame.height()
    clean=build_prompt({"Prompt":"","Partial":mapping.getRect(),"MarkedRegions":instructions})
    assert "Add a book" in clean and "Add a chair" in clean
    frame.fill(QColor("#aabbcc"))
    actual=composite_patch(base,frame,enclosing,mapping,frame.width(),masks)
    for y in range(base.height()):
        for x in range(base.width()):
            assert actual.pixelColor(x,y).name()==("#aabbcc" if a.contains(x,y) or b.contains(x,y) else "#112233")
    with pytest.raises(ValueError,match="겹치지"):
        prepare_marked_patch(base,(("빨강",a,"One"),("파랑",a,"Two")))


def test_rollover_brand_keeps_upstream_credit():
    set_language("ko")
    try:
        assert tr("Quit IngeTrazo?")=="DASketch를 종료할까요?"
        assert "IngeTrazo" in tr("Based on IngeTrazo {version}",version="0.6")
    finally:
        set_language("en")


def test_brush_retrace_and_ellipse_do_not_fill_unmarked_pixels():
    from PySide6.QtCore import QPoint, QPointF
    from views.dasketch_brush_mask import brush_segment, ellipse_region, painted_outline
    bounds=QRect(0,0,400,250)
    a,b=QPointF(45,90),QPointF(245,90)
    stroke=brush_segment(a,b,36,bounds)
    cross=brush_segment(QPointF(140,35),QPointF(140,165),36,bounds)
    result=stroke.united(brush_segment(b,a,36,bounds)).united(cross)
    preview=painted_outline(result)
    for x in range(55,238):
        assert result.contains(QPoint(x,90))
        assert preview.contains(QPointF(x+.5,90.5))
    oval=ellipse_region(QRect(250,50,120,58))
    assert oval.contains(QPoint(310,79))
    assert not oval.contains(QPoint(252,52))


def test_marked_blend_preserves_outside_and_passes_reasoning_guide(tmp_path):
    from PySide6.QtCore import QPoint
    from views.dasketch_brush_mask import ellipse_region
    from views.dasketch_partial_patch import marked_guide
    base=QImage(300,200,QImage.Format.Format_RGB32)
    base.fill(QColor(110,118,125))
    mask=ellipse_region(QRect(65,35,153,105))
    frame,area,inner,masks,mapped=prepare_marked_patch(base,(("빨강",mask,"Match local paving"),),blend=True)
    guide=marked_guide(frame,inner,area,masks,["빨강"])
    point=QPoint(142,88)
    check_at=QPoint(round(inner.x()+(point.x()-area.x())*inner.width()/area.width()),round(inner.y()+(point.y()-area.y())*inner.height()/area.height()))
    assert guide.pixelColor(check_at)==QColor("#f25f62")
    options={"Partial":inner.getRect(),"MarkedRegions":mapped,"MarkGuide":tmp_path/"mask-guide.png","Effort":"high"}
    assert "separate aligned color mask" in build_prompt(options)
    if __import__("sys").platform=="win32":
        from core.dasketch_render_runner import cli_args
        source=tmp_path/"source.png"
        assert frame.save(str(source),"PNG") and guide.save(str(options["MarkGuide"]),"PNG")
        argv=cli_args(source,options)
        assert "model_reasoning_effort=high" in argv and argv.count("--image")==2
    frame.fill(QColor(135,143,147))
    result=composite_patch(base,frame,area,inner,frame.width(),masks)
    assert result.pixelColor(point)==QColor(135,143,147)
    for y in range(base.height()):
        for x in range(base.width()):
            if not mask.contains(QPoint(x,y)):
                assert result.pixelColor(x,y)==base.pixelColor(x,y)
