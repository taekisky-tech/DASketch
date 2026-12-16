# SPDX-License-Identifier: GPL-3.0-or-later
import json

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from core.dasketch_render_prompt import DEFAULT_PHOTOREAL_PROMPT
from core.dasketch_render_runner import build_prompt
from views.dasketch_render_settings import RenderSettingsDialog, confirm_text, read_settings


def test_builtin_applies_also_when_user_field_is_blank():
    output = build_prompt({"Prompt": ""})
    assert output.count(DEFAULT_PHOTOREAL_PROMPT) == 1
    assert "built-in Codex image_gen" in output


def test_existing_custom_prompt_and_locks_are_preserved(tmp_path):
    original = {"Prompt": "오후 자연광을 따뜻하게", "Materials": False, "Furniture": False, "Width": 2048}
    store = QSettings(str(tmp_path / "existing.ini"), QSettings.Format.IniFormat)
    raw = json.dumps(original, ensure_ascii=False)
    store.setValue("render", raw)
    st = read_settings(store)
    assert store.value("render") == raw and st["Prompt"] == original["Prompt"]
    assert not st["Materials"] and not st["Furniture"] and st["Width"] == 2048
    prompt = build_prompt(st)
    assert prompt.index(DEFAULT_PHOTOREAL_PROMPT) < prompt.index(original["Prompt"])
    assert "original materials, base colors" not in prompt
    assert "takes precedence over the built-in visual defaults" in prompt
    assert "기본 프롬프트와 입력한 추가 요청" in confirm_text(st)


def test_settings_exposes_default_without_replacing_custom_text():
    app = QApplication.instance() or QApplication([])
    st = dict(read_settings(QSettings()), Preset="standard", Prompt="기존 한글 프롬프트")
    d = RenderSettingsDialog(None, st, {})
    assert d.default_prompt_view.toPlainText() == DEFAULT_PHOTOREAL_PROMPT
    assert d.default_prompt_view.isHidden()
    d.default_prompt_button.click()
    assert not d.default_prompt_view.isHidden() and d.default_prompt_view.isReadOnly()
    assert d.prompt.toPlainText() == st["Prompt"]
    d.close()
    app.processEvents()


def test_identical_v125_preset_is_not_read_as_additional_guidance(tmp_path):
    store = QSettings(str(tmp_path / "v125.ini"), QSettings.Format.IniFormat)
    snapshot = json.dumps({"Prompt": DEFAULT_PHOTOREAL_PROMPT, "Width": 3072}, ensure_ascii=False)
    store.setValue("render", snapshot)
    st = read_settings(store)
    assert st["Prompt"] == "" and st["Width"] == 3072
    assert build_prompt(st).count(DEFAULT_PHOTOREAL_PROMPT) == 1
    assert store.value("render") == snapshot