# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication,QMainWindow

from core import dasketch_render_runner as runner
from views.dasketch_render_tools import RenderTools
from views.dasketch_render_settings import DEFAULTS

def test_preservation_precedes_visual_guidance():
    settings=dict(DEFAULTS, Preset="standard", Furniture=False, Prompt="빛을 부드럽게")
    text=runner.build_prompt(settings)
    assert "grout spacing" in text and "original furniture" not in text
    assert "빛을 부드럽게" in text
    assert "only the built-in" in text and "API keys" in text
    with pytest.raises(ValueError):
        runner.build_prompt(dict(settings, Strength=-1))

def test_requires_exactly_one_completed_thread_and_no_errors():
    thread=uuid4()
    start=json.dumps({"type":"thread.started","thread_id":str(thread)})
    done=json.dumps({"type":"turn.completed"})
    assert runner.parse_events(start+"\n"+done)==thread
    with pytest.raises(RuntimeError):
        runner.parse_events(start+"\n"+start+"\n"+done)
    with pytest.raises(RuntimeError):
        runner.parse_events(start+"\n"+done+'\n{"type":"error"}')

def test_no_codex_disables_only_render(monkeypatch):
    q=QApplication.instance() or QApplication([])
    w=QMainWindow()
    monkeypatch.setattr(runner,"find_cli",lambda:None)
    panel=RenderTools(w)
    assert not panel.render.isEnabled()
    assert panel.settings_action.isEnabled() and panel.toolbar.isMovable()
    assert panel.history_action.isEnabled()
    assert panel.toolbar.actions()==[panel.render,panel.settings_action,panel.history_action]
    panel.t.stop()
    w.deleteLater()
    q.processEvents()