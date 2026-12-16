# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings for optional Codex photorealization in DASketch."""
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QGridLayout, QGroupBox, QLabel, QMessageBox, QPlainTextEdit,
    QSlider, QToolButton, QVBoxLayout)

from core.dasketch_render_prompt import (COMPLETION_PHOTO_PROMPT, COMPLETION_PRESET, STANDARD_PRESET,
    DEFAULT_PHOTOREAL_PROMPT, PHOTOREAL_PROMPT_VERSION)

WIDTHS = (1024, 1600, 2048, 3072, 3840)
MODELS = {"": "Codex 기본 모델", "gpt-6.1-terra": "GPT-6.1 Terra", "gpt-6.2-sol": "GPT-6.2 Sol"}
EFFORTS = {"": "모델 기본값", "low": "LOW · 낮음", "medium": "MEDIUM · 보통", "high": "HIGH · 높음",
           "xhigh": "XHIGH · 아주 높음", "max": "MAX · 최대", "ultra": "ULTRA · 최고"}
LOCKS = {"Materials": "재질·색상·텍스처", "Structure": "원본 구조", "Camera": "카메라 구도",
         "Walls": "벽체·천장 구조", "Openings": "창호 위치·크기", "Furniture": "가구 배치"}
PRESETS = {COMPLETION_PRESET: "재질 보존형 준공사진", STANDARD_PRESET: "기존 실사화"}
DEFAULTS = dict(Width=1600, SizeResult=False, Model="", Effort="", Strength=80, Prompt="",
                Preset=COMPLETION_PRESET, AddPeople=False, AddProps=False,
                **dict.fromkeys(LOCKS, True))

def local_levels():
    try:
        p = Path.home()/".codex"/"models_cache.json"
        if p.stat().st_size > 8_388_608:
            return {}
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return {m["slug"]: {k["effort"] for k in m["supported_reasoning_levels"]}
                for m in data.get("models", []) if m.get("slug") in MODELS and m.get("supported_reasoning_levels")}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}

def offered(model, catalog):
    base = ("", "low", "medium", "high")
    return tuple(e for e in EFFORTS if e in base or (model and e in catalog.get(model, set())))

def read_settings(store):
    raw = store.value("render", "")
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    result = {k: data[k] if k in data and type(data[k]) is type(v) else v for k,v in DEFAULTS.items()}
    if result["Width"] not in WIDTHS:
        result["Width"] = DEFAULTS["Width"]
    if result["Model"] not in MODELS:
        result["Model"] = ""
    if result["Effort"] not in EFFORTS:
        result["Effort"] = ""
    result["Strength"] = max(0, min(100, result["Strength"]))
    # Existing v1.2.5 profiles may already contain the identical text as
    # their optional guidance. Do not send it twice or change the stored key.
    if result["Prompt"].strip() == DEFAULT_PHOTOREAL_PROMPT:
        result["Prompt"] = ""
    if len(result["Prompt"]) > 4000:
        result["Prompt"] = result["Prompt"][:4000]
    if "Preset" not in data and data:
        result["Preset"] = STANDARD_PRESET
    elif result["Preset"] not in PRESETS:
        result["Preset"] = COMPLETION_PRESET
    if result["Preset"] == COMPLETION_PRESET:
        result.update(Strength=100, **dict.fromkeys(LOCKS, True))
    return result

def store_settings(store, settings):
    previous = store.value("render", None)
    store.setValue("render", json.dumps(settings, ensure_ascii=False))
    store.sync()
    if store.status() != store.Status.NoError:
        if previous is None:
            store.remove("render")
        else:
            store.setValue("render", previous)
        raise OSError("실사화 설정을 저장하지 못했습니다.")

def confirm_text(settings):
    locks = ", ".join(label for k,label in LOCKS.items() if settings[k]) or "선택 없음"
    output = f"가로 {settings['Width']:,} px로 저장" if settings["SizeResult"] else "생성된 크기 그대로 저장"
    prompt = "기본 프롬프트와 입력한 추가 요청을 함께 보냅니다." if settings["Prompt"].strip() else "기본 프롬프트만 보냅니다 (추가 요청 없음)."
    people = "켜짐" if settings.get("AddPeople") else "꺼짐"
    props = "켜짐" if settings.get("AddProps") else "꺼짐"
    preset = PRESETS.get(settings.get("Preset"), PRESETS[COMPLETION_PRESET])
    return (f"현재 화면 PNG 한 장을 기존 ChatGPT 계정의 Codex 이미지 도구에 보냅니다.\n"
            f"프리셋: {preset} / 인물 추가: {people} / 소품 추가: {props}\n"
            f"전송: 가로 {settings['Width']:,} px / 결과: {output}\n"
            f"추론: {MODELS[settings['Model']]} / {EFFORTS[settings['Effort']]}\n"
            f"유지 지시: {locks}\n{prompt}\n\n실사화를 시작할까요?")

class RenderSettingsDialog(QDialog):
    def __init__(self, parent, settings, catalog):
        super().__init__(parent)
        self.setObjectName("daimageRenderSettingsDialog")
        self.setWindowTitle("실사화 설정 · DAImage Studio")
        self.resize(635, 685)
        self.catalog, self.saved = catalog, None
        layout = QVBoxLayout(self)
        note = QLabel("다음 실사화부터 적용됩니다. 기존 모델과 DAImage Studio 설정은 변경하지 않습니다.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        layout.addLayout(form)
        self.preset = QComboBox()
        self.preset.setObjectName("photorealPreset")
        for key, label in PRESETS.items():
            self.preset.addItem(label, key)
        preset = settings.get("Preset", COMPLETION_PRESET)
        self.preset.setCurrentIndex(max(0, self.preset.findData(preset)))
        form.addRow("실사화 프리셋", self.preset)
        self.people = QCheckBox("인물 추가 허용")
        self.people.setObjectName("photorealAddPeople")
        self.people.setChecked(settings.get("AddPeople", False))
        form.addRow("인물 배치", self.people)
        self.props = QCheckBox("소품 추가 허용")
        self.props.setObjectName("photorealAddProps")
        self.props.setChecked(settings.get("AddProps", False))
        form.addRow("소품 배치", self.props)
        self.staging_hint = QLabel()
        self.staging_hint.setWordWrap(True)
        form.addRow(self.staging_hint)
        self.people.toggled.connect(self.update_staging)
        self.props.toggled.connect(self.update_staging)
        self.update_staging()
        self.width_choice = QComboBox()
        for px in WIDTHS:
            self.width_choice.addItem(f"{px:,} px", px)
        self.width_choice.setCurrentIndex(self.width_choice.findData(settings["Width"]))
        form.addRow("전송 이미지 가로 크기", self.width_choice)
        self.resize_result = QCheckBox("결과도 지정한 가로 크기로 저장 (비율 유지)")
        self.resize_result.setChecked(settings["SizeResult"])
        form.addRow("결과 이미지 크기", self.resize_result)
        self.model = QComboBox()
        for key,label in MODELS.items():
            self.model.addItem(label, key)
        self.model.setCurrentIndex(self.model.findData(settings["Model"]))
        form.addRow("Codex 모델", self.model)
        self.effort = QComboBox()
        form.addRow("추론 수준", self.effort)
        self.refresh_effort(settings["Effort"])
        self.model.currentIndexChanged.connect(lambda _idx: self.refresh_effort(self.effort.currentData() or ""))
        group = QGroupBox("원본 유지 설정")
        g = QGridLayout(group)
        self.locks = {}
        for n,(key,label) in enumerate(LOCKS.items()):
            box = self.locks[key] = QCheckBox(label)
            box.setChecked(settings[key])
            g.addWidget(box, n//2, n%2)
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(0,100)
        self.strength.setValue(settings["Strength"])
        self.strength_label = QLabel()
        self.strength.valueChanged.connect(self.update_strength)
        self.update_strength(self.strength.value())
        g.addWidget(self.strength_label,3,0)
        g.addWidget(self.strength,3,1)
        hint = QLabel("유지 강도는 AI에 보내는 지시이며, 픽셀 단위 잠금은 아닙니다.")
        hint.setWordWrap(True)
        g.addWidget(hint,4,0,1,2)
        layout.addWidget(group)
        self.default_prompt_button = QToolButton(self)
        self.default_prompt_button.setText(f"기본 프롬프트 보기 · 실사화 v{PHOTOREAL_PROMPT_VERSION}")
        self.default_prompt_button.setCheckable(True)
        self.default_prompt_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.default_prompt_button.setArrowType(Qt.ArrowType.RightArrow)
        layout.addWidget(self.default_prompt_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.default_prompt_view = QPlainTextEdit(DEFAULT_PHOTOREAL_PROMPT, self)
        self.default_prompt_view.setReadOnly(True)
        self.default_prompt_view.setAccessibleName("실사화 기본 프롬프트")
        self.default_prompt_view.setFixedHeight(115)
        self.default_prompt_view.setHidden(True)
        layout.addWidget(self.default_prompt_view)

        def show_default_prompt(visible):
            self.default_prompt_view.setVisible(visible)
            self.default_prompt_button.setArrowType(
                Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)

        self.default_prompt_button.toggled.connect(show_default_prompt)
        layout.addWidget(QLabel("추가 프롬프트 (기본 지시에 더할 요청)"))
        self.prompt = QPlainTextEdit(settings["Prompt"])
        self.prompt.setPlaceholderText("예: 오른쪽 창에서 들어오는 오후 햇빛과 부드러운 그림자를 표현해 주세요.")
        self.prompt.setMinimumHeight(100)
        layout.addWidget(self.prompt,1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("저장")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        reset = self.buttons.addButton("기본값", QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.preset.currentIndexChanged.connect(self.update_preset)
        self.update_preset()

    def update_preset(self, *_):
        completion = self.preset.currentData() == COMPLETION_PRESET
        for box in self.locks.values():
            if completion:
                box.setChecked(True)
            box.setEnabled(not completion)
        if completion:
            self.strength.setValue(100)
        self.strength.setEnabled(not completion)
        self.default_prompt_view.setPlainText(COMPLETION_PHOTO_PROMPT if completion else DEFAULT_PHOTOREAL_PROMPT)
        title = "준공사진" if completion else f"실사화 v{PHOTOREAL_PROMPT_VERSION}"
        self.default_prompt_button.setText(f"기본 프롬프트 보기 · {title}")

    def update_staging(self, *_):
        if not self.people.isChecked() and not self.props.isChecked():
            text = "원본 인물·소품은 그대로 두고 새로 추가하지 않습니다."
        else:
            text = "켜진 항목만 추가합니다. 위치·수량이나 종류는 아래 추가 프롬프트에 적을 수 있습니다."
        self.staging_hint.setText(text)

    def refresh_effort(self, previous):
        self.effort.clear()
        for key in offered(self.model.currentData(), self.catalog):
            self.effort.addItem(EFFORTS[key], key)
        i = self.effort.findData(previous)
        if i < 0 and previous in EFFORTS:
            self.effort.setToolTip("이 모델에서 기존 추론 수준을 확인할 수 없어 기본값을 표시합니다. 저장할 때만 변경됩니다.")
        else:
            self.effort.setToolTip("이 실사화의 Codex 작업에만 적용됩니다.")
        self.effort.setCurrentIndex(max(0,i))

    def update_strength(self, value):
        self.strength_label.setText(f"유지 강도  {value}%")

    def reset(self):
        self.width_choice.setCurrentIndex(self.width_choice.findData(DEFAULTS["Width"]))
        self.resize_result.setChecked(False)
        self.model.setCurrentIndex(0)
        self.refresh_effort("")
        self.preset.setCurrentIndex(self.preset.findData(DEFAULTS["Preset"]))
        self.people.setChecked(False)
        self.props.setChecked(False)
        self.strength.setValue(DEFAULTS["Strength"])
        self.update_preset()
        for box in self.locks.values():
            box.setChecked(True)
        self.prompt.clear()

    def save(self):
        body = self.prompt.toPlainText().strip()
        if len(body.encode("utf-16-le"))//2 > 4000:
            QMessageBox.warning(self, "프롬프트 길이", "프롬프트를 4,000자 이하로 입력해 주세요.")
            return
        effort = self.effort.currentData()
        if effort in ("xhigh", "max", "ultra") and QMessageBox.question(
                self, "추론 수준 확인", "선택한 높은 추론 수준은 사용량을 더 쓸 수 있습니다. 저장할까요？",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.saved = dict(Width=self.width_choice.currentData(), SizeResult=self.resize_result.isChecked(),
                          Model=self.model.currentData(), Effort=effort, Strength=self.strength.value(), Prompt=body,
                          Preset=self.preset.currentData(), AddPeople=self.people.isChecked(), AddProps=self.props.isChecked(),
                          **{k:b.isChecked() for k,b in self.locks.items()})
        self.accept()