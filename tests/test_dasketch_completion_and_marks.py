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
