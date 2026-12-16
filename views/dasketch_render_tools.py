# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional Windows photorealization, without bundling DAImage Studio."""
from __future__ import annotations

from pathlib import Path
import os
import json
import shutil
import tempfile
from threading import Event

from PySide6.QtCore import QObject,QThread,QSettings,QStandardPaths,Qt,QTimer,Signal,Slot,QSize,QUrl,QRect
from PySide6.QtGui import QAction,QImage,QImageReader,QPixmap,QDesktopServices,QRegion
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QHBoxLayout,QLabel,QLineEdit,
    QMessageBox,QPushButton,QToolBar,QVBoxLayout,QPlainTextEdit,QWidget,QComboBox,QSlider)

from core import dasketch_render_runner as runner
from views.dasketch_render_settings import (RenderSettingsDialog,confirm_text,local_levels,offered,
    read_settings,store_settings, MODELS, EFFORTS)
from views.dasketch_image_adjust import ImageAdjustPanel,process,allowed_scale
from views.dasketch_render_history import HistoryPanel,ZoomImageView,read_image

from views.dasketch_partial_patch import prepare_patch,composite_patch,prepare_marked_patch,marked_guide
from views.dasketch_brush_mask import as_region

MARKS={"빨강":"#f25f62","파랑":"#518ef5","초록":"#43bf83","노랑":"#f6c448"}

class MarkNote(QPlainTextEdit):
    text=QPlainTextEdit.toPlainText
    setText=QPlainTextEdit.setPlainText

def is_windows():
    import sys
    return sys.platform=="win32"

def save_png(image, filename):
    from PySide6.QtCore import QIODevice,QSaveFile
    output=QSaveFile(str(filename))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(output,"PNG") or not output.commit():
        output.cancelWriting()
        raise OSError("PNG를 저장하지 못했습니다.")

class JobWorker(QObject):
    result=Signal(object)
    failed=Signal(str)
    finished=Signal()
    def __init__(self, source, work, settings, cancel, partial=None):
        super().__init__()
        self.source,self.work,self.settings,self.cancel=source,work,settings,cancel
        self.partial=partial
    @Slot()
    def run(self):
        try:
            p=runner.render(self.source,self.work,self.settings,self.cancel)
            q=QImageReader(str(p))
            size=q.size()
            if not size.isValid() or size.width()*size.height()>40_000_000:
                raise ValueError("생성 결과가 이미지 크기 제한을 벗어났습니다.")
            img=q.read()
            if img.isNull():
                raise ValueError("결과 이미지를 열 수 없습니다.")
            if self.partial is not None and not self.cancel.is_set():
                img=composite_patch(self.partial[0],img,*self.partial[1:])
            self.result.emit(img)
        except runner.Cancelled:
            self.failed.emit("실사화를 취소했습니다. 원본은 변경되지 않았습니다.")
        except (OSError,RuntimeError,ValueError,MemoryError) as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()

class EditSaveWorker(QObject):
    finished=Signal(str)
    def __init__(self, image, values, scale, detail, target):
        super().__init__()
        self.image,self.values,self.scale,self.detail,self.target=image,values,scale,detail,target

    @Slot()
    def run(self):
        error=""
        try:
            save_png(process(self.image,self.values,self.scale,self.detail),self.target)
        except (OSError,ValueError,RuntimeError,MemoryError) as ex:
            error=str(ex) or "메모리가 부족합니다. 확대 배율을 낮춰 주세요."
        finally:
            self.finished.emit(error)

class ResultWindow(QDialog):
    ended=Signal()
    def __init__(self, owner, original, source, working, target, settings, *, demo_image=None,
                 history_roots=(), history_settings=None, on_start=None, on_partial=None, on_marked=None, on_settings=None):
        super().__init__(owner)
        self.setWindowTitle("DASketch 실사화 결과")
        self.resize(1250,740)
        self.setMinimumSize(720,425)
        self.original,self.shown,self.result=original,original,None
        self.saved_folder,self.working,self.settings=target,working,settings
        self.cancel,self.running=Event(),False
        self._history_settings=history_settings
        self._active_result_path=None
        self._loading_history=False
        self._start_callback=on_start
        self._can_start=False
        self._partial_callback=on_partial
        self._marked_callback=on_marked
        self._settings_callback=on_settings
        self._mark_color="빨강"
        self._marks={}
        self._mark_notes={}
        self._loading_mark_note=False
        self._partial_target=None
        self._controls_busy=False
        self.close_after=False
        self._save_thread=None
        self._save_worker=None
        self._save_target=None
        self._preview_source=None
        self._edit_limited=False
        box=QVBoxLayout(self)
        row=QHBoxLayout()
        box.addLayout(row)
        self.begin_button=QPushButton("실사화 시작")
        self.begin_button.setVisible(on_start is not None)
        self.begin_button.setEnabled(False)
        self.begin_button.clicked.connect(self._begin_clicked)
        row.addWidget(self.begin_button)
        self.render_settings_button=QPushButton("실사화 설정")
        self.render_settings_button.setVisible(on_settings is not None)
        if on_settings is not None:
            self.render_settings_button.clicked.connect(on_settings)
        row.addWidget(self.render_settings_button)
        self.fit_button=QPushButton("화면 맞춤")
        row.addWidget(self.fit_button)
        self.zoom_info=QLabel("맞춤")
        row.addWidget(self.zoom_info)
        self.show_original=QPushButton("원본")
        self.show_original.clicked.connect(lambda: self._show(self.original))
        row.addWidget(self.show_original)
        self.show_result=QPushButton("결과")
        self.show_result.setToolTip("생성 결과와 현재 보정을 표시합니다. 보정 전 결과는 아래 버튼으로 비교합니다.")
        self.show_result.clicked.connect(self._show_adjusted)
        row.addWidget(self.show_result)
        self.show_raw=QPushButton("보정 전")
        self.show_raw.clicked.connect(lambda: self._show(self.result))
        self.show_raw.setEnabled(False)
        row.addWidget(self.show_raw)
        self.save=QPushButton("다른 이름으로 저장")
        self.save.clicked.connect(self._save_copy)
        row.addWidget(self.save)
        self.show_result.setEnabled(False);self.save.setEnabled(False)
        row.addStretch(1)
        self.close_button=QPushButton("취소")
        self.close_button.clicked.connect(self.close)
        row.addWidget(self.close_button)
        self.preview=ZoomImageView(self)
        self.fit_button.clicked.connect(self.preview.fit_image)
        self.preview.zoom_text.connect(self.zoom_info.setText)
        from PySide6.QtWidgets import QSizePolicy
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        contents=QHBoxLayout()
        self.history=HistoryPanel(history_roots,self)
        self.history.chosen.connect(self._load_history)
        self.history.delete_requested.connect(self._delete_history)
        self.left_column=QWidget()
        left=QVBoxLayout(self.left_column)
        left.setContentsMargins(0,0,0,0)
        self.mark_panel=QWidget()
        self.mark_panel.setMaximumWidth(270)
        panel=QVBoxLayout(self.mark_panel)
        panel.setContentsMargins(0,0,0,0)
        self.mark_title=QLabel("선택 영역에 추가할 내용")
        self.mark_mode=QComboBox()
        self.mark_mode.setAccessibleName("영역 선택 도구")
        if self._marked_callback is not None:
            self.mark_mode.addItem("붓으로 선택","brush")
        self.mark_mode.addItem("사각형 선택","rect")
        if self._marked_callback is not None:
            self.mark_mode.addItem("원형 / 타원 선택","ellipse")
        self.brush_controls=QWidget()
        brush_layout=QVBoxLayout(self.brush_controls)
        brush_layout.setContentsMargins(0,0,0,0)
        brush_labels=QHBoxLayout()
        self.brush_label=QLabel("붓 크기")
        self.brush_readout=QLabel("48 px")
        brush_labels.addWidget(self.brush_label)
        brush_labels.addStretch(1)
        brush_labels.addWidget(self.brush_readout)
        brush_layout.addLayout(brush_labels)
        self.brush_width=QSlider(Qt.Orientation.Horizontal)
        self.brush_width.setObjectName("brushSizeSlider")
        self.brush_width.setRange(12,256)
        self.brush_width.setValue(48)
        self.brush_width.setSingleStep(1)
        self.brush_width.setPageStep(16)
        self.brush_width.setTracking(True)
        self.brush_width.setAccessibleName("붓 크기")
        self.brush_label.setBuddy(self.brush_width)
        self.brush_width.setToolTip("좌우로 움직이면 이미지에 실제 붓 크기가 표시됩니다.")
        brush_layout.addWidget(self.brush_width)
        self.mark_mode.currentIndexChanged.connect(self._mark_tool_changed)
        self.brush_width.valueChanged.connect(self._brush_size_changed)
        self.brush_width.sliderPressed.connect(lambda:self._brush_size_changed(self.brush_width.value()))
        self.mark_count=QLabel()
        self.mark_count.setWordWrap(True)
        self.mark_profile=QLabel()
        self.mark_profile.setWordWrap(True)
        self.set_render_profile(settings)
        self.partial_prompt=MarkNote()
        self.partial_prompt.setObjectName("markedRegionPrompt")
        self.partial_prompt.setAccessibleName("색상별 수정 내용")
        self.partial_prompt.setPlaceholderText("예: 빨강으로 표시한 소파에 앉은 인물 한 명 추가")
        self.partial_prompt.setMinimumHeight(95)
        self.partial_prompt.setMaximumHeight(155)
        self.partial_prompt.textChanged.connect(self._note_changed)
        for widget in (self.mark_mode,self.brush_controls,self.mark_title,self.partial_prompt,self.mark_count,self.mark_profile):
            panel.addWidget(widget)
        self.mark_panel.hide()
        left.addWidget(self.mark_panel)
        left.addWidget(self.history,1)
        contents.addWidget(self.left_column,0)
        contents.addWidget(self.preview,1)
        self.adjustments=ImageAdjustPanel(self)
        contents.addWidget(self.adjustments,0)
        controls=QHBoxLayout()
        controls.addStretch(1)
        self.partial_toggle=QPushButton("영역 표시")
        self.partial_toggle.setObjectName("markedRegionToggle")
        self.partial_toggle.setCheckable(True)
        self.partial_toggle.toggled.connect(self._select_region)
        controls.addWidget(self.partial_toggle)
        self.mark_buttons={}
        for label,color in MARKS.items():
            button=QPushButton(label)
            button.setAccessibleName(f"{label} 영역 선택")
            button.setObjectName(f"markedColor{label}")
            button.clicked.connect(lambda _checked=False,key=label:self._choose_mark(key))
            self.mark_buttons[label]=button
            controls.addWidget(button)
        self.mark_clear=QPushButton("이 색 지우기")
        self.mark_clear.clicked.connect(self._clear_current_mark)
        controls.addWidget(self.mark_clear)
        self.partial_button=QPushButton("표시 영역 적용")
        self.partial_button.setObjectName("applyMarkedRegions")
        self.partial_button.clicked.connect(self._start_partial)
        controls.addWidget(self.partial_button)
        box.addLayout(controls)
        box.addLayout(contents,1)
        self.preview.region_changed.connect(self._region_marked)
        self.preview.stroke_committed.connect(self._stroke_marked)
        self._mark_tool_changed()
        self._update_partial()
        self.adjustments.save.clicked.connect(self._save_copy)
        self.adjustments.folder.clicked.connect(self._open_result_folder)
        self._preview_timer=QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(60)
        self._preview_timer.timeout.connect(self._show_adjusted)
        for slider in self.adjustments.sliders.values():
            slider.valueChanged.connect(self._preview_changed)
        self.adjustments.detail.toggled.connect(self._preview_changed)
        self.adjustments.scales.idClicked.connect(self._preview_changed)
        self.status=QLabel("실사화 시작을 누르거나, 왼쪽에서 이전 결과를 선택하세요.")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.show_original.setEnabled(original is not None and not original.isNull())
        self._show(original)
        self.history.refresh()
        if demo_image is not None:
            self.setWindowTitle("DASketch 이미지 보정 · 공개 샘플 (Codex 미사용)")
            self._done(demo_image)
            self.running=False
            self.close_button.setText("닫기")
            self.status.setText("공개 샘플입니다. 오른쪽 보정값을 움직여 보세요. Codex는 사용하지 않았습니다.")
            return
        if source is not None:
            self.launch_job(original,source,working,target,settings)
        else:
            self.close_button.setText("닫기")

    def set_render_profile(self,settings):
        profile=f"{MODELS.get(settings.get('Model',''),MODELS[''])} / {EFFORTS.get(settings.get('Effort',''),EFFORTS[''])}"
        self.mark_profile.setText("부분 수정 추론: "+profile)

    def set_start_available(self,available):
        self._can_start=available
        self.render_settings_button.setEnabled(bool(self._settings_callback and not self.running and self._save_thread is None))
        self.begin_button.setEnabled(bool(self._start_callback and available and not self.running and self._save_thread is None))
        self._update_partial()
        self.begin_button.setToolTip("현재 모델 화면을 Codex로 실사화" if available else "Codex CLI를 찾지 못했습니다.")

    def _choose_mark(self, color):
        self._mark_color=color
        self._loading_mark_note=True
        try:
            self.partial_prompt.setPlainText(self._mark_notes.get(color,""))
        finally:
            self._loading_mark_note=False
        if self.partial_toggle.isChecked():
            self.preview.set_selection(True)
        self._update_partial()

    def _note_changed(self):
        if not self._loading_mark_note:
            self._mark_notes[self._mark_color]=self.partial_prompt.toPlainText()
        self._update_partial()

    def _mark_tool_changed(self,*_):
        mode=self.mark_mode.currentData()
        self.brush_controls.setVisible(mode=="brush")
        self.preview.set_paint_tool(mode,self.brush_width.value())
        if mode=="brush":
            self._brush_size_changed(self.brush_width.value())

    def _brush_size_changed(self,diameter):
        self.brush_readout.setText(f"{diameter} px")
        self.preview.set_brush_diameter(diameter,show=self.mark_mode.currentData()=="brush")

    def _stroke_marked(self,pixels):
        current=self._marks.get(self._mark_color)
        self._marks[self._mark_color]=as_region(current).united(pixels) if current is not None else QRegion(pixels)
        self._update_partial()

    def _region_marked(self, shape):
        rect=shape.boundingRect() if isinstance(shape,QRegion) else shape
        if rect.width()>=12 and rect.height()>=12:
            self._marks[self._mark_color]=QRegion(shape) if isinstance(shape,QRegion) else QRect(shape)
        self._update_partial()

    def _clear_current_mark(self):
        self._marks.pop(self._mark_color,None)
        self._mark_notes.pop(self._mark_color,None)
        self._choose_mark(self._mark_color)

    def _clear_marks(self):
        self._marks.clear()
        self._mark_notes.clear()
        self._choose_mark("빨강")

    def _update_partial(self,*args):
        free=(self._marked_callback is not None or self._partial_callback is not None) and self._can_start and self.result is not None and not self.running and self._save_thread is None
        self.partial_toggle.setEnabled(bool(free))
        self.partial_toggle.setToolTip("보정 전 결과에서 색상을 고른 후 영역을 드래그합니다." if self._can_start else "Codex CLI를 찾지 못했습니다.")
        selecting=self.partial_toggle.isChecked()
        self.mark_panel.setVisible(selecting)
        self.mark_title.setText(f"{self._mark_color} 영역 · 추가할 내용")
        self.partial_prompt.setEnabled(bool(free and selecting))
        for label,button in self.mark_buttons.items():
            button.setEnabled(bool(free and selecting))
            button.setStyleSheet(f"border: 2px solid {MARKS[label]}; padding: 4px;" if label==self._mark_color else "")
            button.setText(("● " if label in self._marks else "")+label)
        self.mark_clear.setEnabled(bool(free and selecting and (self._mark_color in self._marks or self._mark_notes.get(self._mark_color))))
        text=self.partial_prompt.toPlainText().strip()
        size=len(text.encode("utf-16-le"))//2
        waiting=[key for key in MARKS if key in self._marks and not 1<=len(self._mark_notes.get(key,"").strip().encode("utf-16-le"))//2<=700]
        rects=[as_region(shape) for shape in self._marks.values()]
        self.mark_mode.setEnabled(bool(free and selecting))
        self.brush_controls.setEnabled(bool(free and selecting))
        overlap=any(a.intersects(b) for i,a in enumerate(rects) for b in rects[i+1:])
        suffix=" · 영역이 겹칩니다" if overlap else (" · 내용 필요: "+", ".join(waiting) if waiting else "")
        self.mark_count.setText(f"표시 {len(rects)}개 · 현재 글자 {size}/700"+suffix)
        self.preview.set_marked_rectangles(((MARKS[k],v) for k,v in self._marks.items()),MARKS[self._mark_color])
        self.partial_button.setEnabled(bool(free and selecting and rects and not waiting and not overlap
                                            and (self._marked_callback is not None or len(rects)==1)))

    def _select_region(self,enabled):
        self._preview_timer.stop()
        self.preview.set_selection(enabled)
        if enabled:
            self._show(self.result)
            self.status.setText("색과 선택 도구를 고른 뒤 이미지에 표시하세요. 붓으로 여러 번 칠해 영역을 더할 수 있어요.")
        elif not self._controls_busy:
            self._show_adjusted()
        ready=self.result is not None and not enabled and not self.running
        self.adjustments.setEnabled(ready);self.save.setEnabled(ready)
        self.show_raw.setEnabled(ready);self.show_result.setEnabled(ready)
        self.show_original.setEnabled(not enabled and self.original is not None)
        self._update_partial()

    def _start_partial(self):
        if not self.partial_button.isEnabled():
            return
        marks=tuple((k,as_region(self._marks[k]) if isinstance(self._marks[k],QRegion) else QRect(self._marks[k]),self._mark_notes[k].strip()) for k in MARKS if k in self._marks)
        if self._marked_callback is not None:
            self._marked_callback(self.result,marks)
        else:
            _,rect,note=marks[0]
            self._partial_callback(self.result,rect,note)

    def _delete_history(self,entry):
        if self.running or self._save_thread is not None:
            return
        if QMessageBox.question(self,"작업 기록 삭제",
            f"선택한 '{entry.result.name}'을 휴지통 또는 복구 폴더로 이동할까요? 원본과 다른 결과는 그대로 둡니다.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        try:
            destination=self.history.trash(entry)
        except OSError as error:
            self.status.setText(str(error));return
        if self._history_settings is not None:
            key=str(entry.result)
            drafts=self._read_drafts()
            drafts.pop(key,None)
            self._history_settings.setValue("adjustment_drafts",json.dumps(drafts,ensure_ascii=False))
            if self._history_settings.value("last_result","")==key:
                self._history_settings.remove("last_result")
            self._history_settings.sync()
        if entry.result==self._active_result_path:
            self._preview_timer.stop()
            self._active_result_path=None
            self.result=self.original=self.shown=self.saved_folder=self._preview_source=None
            self.partial_toggle.setChecked(False)
            self._clear_marks()
            self.preview.set_image(None)
            self.adjustments.reset();self.adjustments.setEnabled(False)
            for button in (self.show_original,self.show_raw,self.show_result,self.save):
                button.setEnabled(False)
        self.history.refresh(self._active_result_path)
        self._update_partial()
        self.status.setText(f"선택한 결과를 {destination}로 이동했습니다. 원본과 다른 결과는 그대로입니다.")

    def _begin_clicked(self):
        if self._start_callback and self._can_start and not self.running and self._save_thread is None:
            self._start_callback()

    def launch_job(self,original,source,working,target,settings):
        self._persist_adjustment()
        self.partial_toggle.setChecked(False)
        self._clear_marks()
        self._loading_history=True
        try:
            self._preview_timer.stop()
            self._active_result_path=None;self._preview_source=None
            self.result=None
            self.adjustments.reset();self.adjustments.setEnabled(False)
            self.adjustments.output.setText("출력: 결과 없음")
            self.saved_folder,self.working,self.settings=target,working,settings
            self.original=original
            self.preview.fit_image();self._show(original)
            self.show_original.setEnabled(True)
            self.show_result.setEnabled(False);self.show_raw.setEnabled(False);self.save.setEnabled(False)
            self.running=True
            self.cancel=Event()
            self.history.setEnabled(False)
            self.close_button.setText("취소")
            self.set_start_available(self._can_start)
            self.status.setText("Codex 실사화 중…")
        finally:
            self._loading_history=False
        self._start_worker(source,working,settings)

    def launch_partial(self, base, source, working, target, settings, region, stored_rect, side, masks=None):
        self._persist_adjustment()
        self._controls_busy=True
        self._partial_target=target
        self.working=working
        self.cancel=Event()
        self.running=True
        self.partial_toggle.setChecked(False)
        self.adjustments.setEnabled(False);self.save.setEnabled(False)
        self.history.setEnabled(False)
        self.close_button.setText("취소")
        self.set_start_available(self._can_start)
        self.status.setText("선택 영역만 Codex 부분 렌더링 중…")
        args=(base,region,stored_rect,side)
        self._start_worker(source,working,settings,args if masks is None else (*args,masks))

    def _start_worker(self,source,working,settings,partial=None):
        self.thread=QThread(self)
        self.worker=JobWorker(source,working,settings,self.cancel,partial)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.result.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._idle)
        self.thread.start()

    def _read_drafts(self):
        if self._history_settings is None:
            return {}
        raw=self._history_settings.value("adjustment_drafts","")
        try:
            d=json.loads(raw or "{}")
            return d if isinstance(d,dict) else {}
        except (TypeError,ValueError):
            return {}

    def _persist_adjustment(self):
        if self.result is None or self._history_settings is None or self._active_result_path is None:
            return
        drafts=self._read_drafts()
        key=str(self._active_result_path)
        drafts.pop(key,None)
        if self.adjustments.altered():
            drafts[key]={"values":self.adjustments.values(), "scale":self.adjustments.scale_factor(),
                         "detail":self.adjustments.detail.isChecked()}
        self._history_settings.setValue("adjustment_drafts",json.dumps(dict(list(drafts.items())[-80:]),ensure_ascii=False))
        self._history_settings.setValue("last_result",key)
        self._history_settings.sync()

    def select_latest(self):
        last=self._history_settings.value("last_result","") if self._history_settings is not None else ""
        entries=self.history.refresh()
        entry=next((x for x in entries if str(x.result)==last),entries[0] if entries else None)
        if entry is not None:
            self._load_history(entry)

    def _load_history(self,entry):
        if self.running or self._save_thread is not None:
            return
        try:
            result=read_image(entry.result)
            original=read_image(entry.original) if entry.original else None
        except (OSError,RuntimeError,ValueError,MemoryError) as e:
            self.status.setText(str(e) or "이 이미지를 열 수 없습니다.")
            return
        self.partial_toggle.setChecked(False)
        self._clear_marks()
        self._preview_timer.stop()
        self._persist_adjustment()
        self._loading_history=True
        try:
            self.original,self.result=original,result
            self.saved_folder=entry.result.parent
            self._active_result_path=entry.result
            self._preview_source=None
            self.adjustments.reset()
            draft=self._read_drafts().get(str(entry.result),{})
            if isinstance(draft,dict):
                values=draft.get("values",{})
                if isinstance(values,dict):
                    for k,control in self.adjustments.sliders.items():
                        v=values.get(k,0)
                        if type(v) is int:control.setValue(v)
                factor=draft.get("scale",1)
                if type(factor) is int and allowed_scale(result,factor):
                    self.adjustments.scale_buttons[factor].setChecked(True)
                self.adjustments.detail.setChecked(draft.get("detail") is True)
            self.adjustments.set_image(result)
            self.show_original.setEnabled(original is not None)
            self.show_raw.setEnabled(True);self.show_result.setEnabled(True);self.save.setEnabled(True)
            self.preview.fit_image()
            self._show_adjusted()
            found=next((i for i,h in enumerate(self.history.entries) if h.result==entry.result),-1)
            if found>=0:self.history.items.setCurrentRow(found)
            self.status.setText("작업 기록에서 열었습니다 · "+entry.result.name)
        finally:
            self._loading_history=False
            self._update_partial()

    def _preview_changed(self,*args):
        if self.result is not None and not self._loading_history and not self.partial_toggle.isChecked():
            self.adjustments.set_image(self.result)
            self._preview_timer.start()

    def _show_adjusted(self):
        if self.result is None:
            return
        try:
            if not self.adjustments.altered():
                self._show(self.result)
                return
            if self._preview_source is None:
                self._preview_source=self.result.scaled(QSize(1120,1120),
                    Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                if self.result.width()<=1120 and self.result.height()<=1120:
                    self._preview_source=self.result
            img=process(self._preview_source,self.adjustments.values(),1,self.adjustments.detail.isChecked())
            self._show(img, logical=self.result.size())
        except (RuntimeError,ValueError,MemoryError) as e:
            self.status.setText(str(e) or "보정 미리보기를 만들 메모리가 부족합니다.")

    def _open_result_folder(self):
        if self.saved_folder is not None and self.saved_folder.is_dir() and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.saved_folder))):
            self.status.setText("결과 폴더를 열 수 없습니다.")

    def _show(self, image, logical=None):
        if image is not None:
            self.shown=image
            self.preview.set_image(image, logical=logical)

    @Slot(object)
    def _done(self,img):
        if self.cancel.is_set():
            self._failed("실사화를 취소했습니다. 원본은 변경되지 않았습니다.")
            return
        if self._partial_target is not None:
            target=self._partial_target
            try:
                save_png(img,target/"결과.png")
                self.original,self.result=self.result,img
                self._active_result_path=(target/"결과.png").resolve()
                self.saved_folder=target
                self._preview_source=None
                self.adjustments.reset()
                self.adjustments.set_image(img)
                self._clear_marks()
                self.history.refresh(self._active_result_path)
                self._show(img)
                self.status.setText("부분 수정 완료 · 사각형 밖은 그대로 유지됐으며, 새 결과를 저장했습니다.")
            except (OSError,ValueError,MemoryError) as error:
                self._failed(str(error))
            return
        mismatch=abs(self.original.width()/self.original.height()-img.width()/img.height())>.005
        try:
            if self.settings["SizeResult"] and self.settings["Width"]!=img.width():
                if self.settings["Width"]**2*img.height()/img.width()>40_000_000:
                    raise ValueError("이 결과는 지정한 가로 크기로 저장하기에 너무 큽니다.")
                img=img.scaledToWidth(self.settings["Width"],Qt.TransformationMode.SmoothTransformation)
            save_png(img,self.saved_folder/"결과.png")
            self.result=img
            self._active_result_path=(self.saved_folder/"결과.png").resolve()
            self.history.refresh(self._active_result_path)
            self.adjustments.set_image(img)
            self.show_raw.setEnabled(True)
            self.show_result.setEnabled(True);self.save.setEnabled(True);self._show(img)
            self.status.setText("완료 · "+("화면 비율이 달라 원본과 비교해 주세요." if mismatch else "결과 PNG를 별도 저장했습니다. 원본과 재질을 비교해 주세요."))
        except (OSError,ValueError) as e:
            self._failed(str(e))

    @Slot(str)
    def _failed(self,text):
        self.status.setText(text)

    @Slot()
    def _idle(self):
        self.running=False
        if self.working is not None:
            shutil.rmtree(self.working,ignore_errors=True)
        self.working=None
        if self._partial_target is not None:
            if not (self._partial_target/"결과.png").is_file():
                for name in ("원본.png",):
                    try:(self._partial_target/name).unlink(missing_ok=True)
                    except OSError:pass
                try:self._partial_target.rmdir()
                except OSError:pass
                self._show_adjusted()
            self._partial_target=None
            self._controls_busy=False
            self.adjustments.setEnabled(self.result is not None)
            self.save.setEnabled(self.result is not None)
            self.show_raw.setEnabled(self.result is not None)
            self.show_result.setEnabled(self.result is not None)
            self.show_original.setEnabled(self.original is not None)
        self.history.setEnabled(True)
        self.set_start_available(self._can_start)
        self.close_button.setText("닫기")
        self.close_button.setEnabled(True)
        if self.close_after:
            self.close()

    def _save_copy(self):
        if self.result is None or self._save_thread is not None:
            return
        name="결과-보정.png" if self.adjustments.altered() else "결과 복사본.png"
        suggested=self.saved_folder/name
        idx=2
        while suggested.exists():
            suggested=self.saved_folder/f"{Path(name).stem}-{idx}.png"
            idx+=1
        p,_=QFileDialog.getSaveFileName(self,"결과 저장",str(suggested),"PNG (*.png)")
        if not p:
            return
        try:
            target=Path(p)
            if target.suffix.lower()!=".png":
                target=target.with_suffix(".png")
                if target.exists():
                    raise ValueError("같은 PNG 이름이 있습니다. 다른 이름을 선택해 주세요.")
            protected={(self.saved_folder/name).resolve() for name in ("원본.png","결과.png")}
            protected.add(self._active_result_path)
            if target.resolve() in protected:
                raise ValueError("원본이나 기존 결과와 다른 이름을 선택해 주세요.")
            self._save_target=target
            self._save_thread=QThread(self)
            self._save_worker=EditSaveWorker(self.result,self.adjustments.values(),self.adjustments.scale_factor(),
                                            self.adjustments.detail.isChecked(),target)
            self._save_worker.moveToThread(self._save_thread)
            self._save_thread.started.connect(self._save_worker.run)
            self._save_worker.finished.connect(self._save_report)
            self._save_worker.finished.connect(self._save_thread.quit)
            self._save_thread.finished.connect(self._save_worker.deleteLater)
            self._save_thread.finished.connect(self._save_idle)
            self.save.setEnabled(False);self.adjustments.save.setEnabled(False)
            self.history.setEnabled(False)
            self.set_start_available(self._can_start)
            self.status.setText("보정본 저장 중…")
            self._save_thread.start()
        except (OSError,ValueError) as err:
            self._failed(str(err))

    @Slot(str)
    def _save_report(self,error):
        self.status.setText(error or ("저장했습니다: "+self._save_target.name))

    @Slot()
    def _save_idle(self):
        t,self._save_thread=self._save_thread,None
        self._save_worker=None
        self._save_target=None
        if t is not None:
            t.deleteLater()
        self.save.setEnabled(True);self.adjustments.save.setEnabled(True)
        self.history.setEnabled(True);self.history.refresh(self._active_result_path)
        self.set_start_available(self._can_start)

    def reject(self):
        self.close()

    def closeEvent(self,event):
        if self._save_thread is not None:
            event.ignore()
            self.status.setText("보정본을 저장 중입니다. 완료 후 닫아 주세요.")
            return
        if self.running:
            event.ignore()
            self.close_after=True;self.cancel.set()
            self.close_button.setEnabled(False)
            self.status.setText("취소 중…")
            return
        self._persist_adjustment()
        event.accept()
        self.ended.emit()

class RenderTools(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window,self.dialog=window,None
        self.settings=QSettings("DASketch","실사화")
        self.toolbar=QToolBar("실사화",window)
        self.toolbar.setObjectName("daimageOneClickToolbar")
        self.toolbar.setMovable(True);self.toolbar.setFloatable(True)
        self.toolbar.setAllowedAreas(Qt.ToolBarArea.AllToolBarAreas)
        self.render=QAction("실사화",self)
        self.settings_action=QAction("설정",self)
        self.history_action=QAction("결과 기록",self)
        self.history_action.setToolTip("이전 실사화 결과를 전송 없이 다시 엽니다.")
        self.history_action.triggered.connect(self.open_history)

        self.render.triggered.connect(self.start)
        self.settings_action.triggered.connect(self.configure)
        self.settings_action.setToolTip("실사화 설정")
        for a in (self.render,self.settings_action):
            self.toolbar.addAction(a)
            button=self.toolbar.widgetForAction(a)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setAccessibleName(a.toolTip() or a.text())
            text=button.fontMetrics().horizontalAdvance(a.text())
            button.setFixedSize(max(text+10,66 if a is self.render else 34),
                                max(button.fontMetrics().height()+4,22))
        self.toolbar.addAction(self.history_action)
        self.toolbar.widgetForAction(self.history_action).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        window.addToolBar(Qt.ToolBarArea.TopToolBarArea,self.toolbar)
        self.t=QTimer(self);self.t.setInterval(4000);self.t.timeout.connect(self.refresh);self.t.start()
        self.refresh()

    def refresh(self):
        cli=runner.find_cli()
        self.render.setEnabled(cli is not None)
        self.render.setToolTip("실사화 결과 창을 엽니다. 작업은 창 안에서 시작합니다." if cli else "Codex CLI를 찾지 못했습니다.")
        if self.dialog is not None:
            self.dialog.set_start_available(cli is not None)
        return cli is not None

    def configure(self):
        d=RenderSettingsDialog(self.window,read_settings(self.settings),local_levels())
        if d.exec()==QDialog.DialogCode.Accepted:
            try:
                store_settings(self.settings,d.saved)
                if self.dialog is not None:
                    self.dialog.set_render_profile(read_settings(self.settings))
            except OSError as err:
                QMessageBox.warning(self.window,"실사화 설정",str(err))

    def history_roots(self):
        documents=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))
        return (documents/"DASketch 실사화",)

    def _open_workspace(self,*,select_latest):
        if self.dialog is not None:
            self.dialog.show();self.dialog.raise_();self.dialog.activateWindow()
            return
        self.dialog=ResultWindow(self.window,None,None,None,None,read_settings(self.settings),
            history_roots=self.history_roots(),history_settings=self.settings,on_start=self._start_job,on_partial=self._start_partial_job,on_marked=self._start_marked_job,on_settings=self.configure)
        self.dialog.ended.connect(self.clear)
        self.dialog.show()
        self.refresh()
        if select_latest:
            self.dialog.select_latest()

    def start(self):
        if self.refresh():
            self._open_workspace(select_latest=False)

    def open_history(self):
        self._open_workspace(select_latest=True)

    def _start_job(self):
        if self.dialog is None or self.dialog.running or self.dialog._save_thread is not None or not self.refresh():
            return
        st=read_settings(self.settings)
        if st["Effort"] not in offered(st["Model"],local_levels()):
            QMessageBox.warning(self.window,"실사화","현재 모델의 추론 수준을 확인하지 못했습니다.")
            return
        if QMessageBox.question(self.window,"Codex 실사화 전송 확인",confirm_text(st),
             QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
             QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        work=None
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                img=self.window._active_view().render_image(st["Width"],sharp_shadows=True,transparent=False,
                                                             crop_to_frame=True,defined_shadows=False)
            finally:
                QApplication.restoreOverrideCursor()
            if img is None or img.isNull() or img.width()*img.height()>40_000_000:
                raise ValueError("현재 화면을 저장하지 못했습니다. 이미지 크기를 낮춰 주세요.")
            output=self.history_roots()[0]
            output.mkdir(parents=True,exist_ok=True)
            target=Path(tempfile.mkdtemp(prefix="DASketch-",dir=output))
            source=target/"원본.png"
            save_png(img,source)
            if source.stat().st_size>runner.MAX_INPUT:
                raise ValueError("현재 이미지가 28MB를 넘습니다. 이미지 크기를 낮춰 주세요.")
            work=Path(tempfile.mkdtemp(prefix="DASketch-Codex-"))
            temp_source=work/"source.png";shutil.copyfile(source,temp_source)
            self.dialog.launch_job(img,temp_source,work,target,st)
            self.refresh()
        except (OSError,ValueError,RuntimeError) as err:
            if work is not None:
                shutil.rmtree(work,ignore_errors=True)
            QMessageBox.warning(self.window,"실사화",str(err))

    def _start_marked_job(self,base,marks):
        d=self.dialog
        if d is None or d.running or d._save_thread is not None or d.result is not base or not self.refresh():
            return
        st=read_settings(self.settings)
        if st["Effort"] not in offered(st["Model"],local_levels()):
            QMessageBox.warning(d,"표시 영역 수정","현재 모델의 추론 수준을 확인하지 못했습니다.")
            return
        try:
            frame,region,inner,masks,mapped=prepare_marked_patch(base,marks,blend=True)
        except (ValueError,RuntimeError,MemoryError) as error:
            QMessageBox.warning(d,"표시 영역 수정",str(error))
            return
        summary="\n".join(f"{label}: {note}" for label,_,note in marks)
        if QMessageBox.question(d,"Codex 표시 영역 전송 확인",
            "표시 주변이 포함된 원본 이미지와 색상 영역표, 아래 수정 지시를 Codex로 전송합니다. "
            "표시 주변은 배경의 색·빛·그림자를 맞추기 위한 참고 이미지에 포함됩니다. 합성은 표시한 영역 안쪽에만 적용합니다.\n"
            f"추론: {MODELS[st['Model']]} / {EFFORTS[st['Effort']]}\n\n"+summary,
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        work=target=None
        try:
            st.update(Prompt="",Partial=inner.getRect(),MarkedRegions=mapped)
            output=self.history_roots()[0]
            output.mkdir(parents=True,exist_ok=True)
            target=Path(tempfile.mkdtemp(prefix="DASketch-표시영역-",dir=output))
            save_png(base,target/"원본.png")
            work=Path(tempfile.mkdtemp(prefix="DASketch-Marks-"))
            source=work/"source.png"
            save_png(frame,source)
            guide=work/"mask-guide.png"
            save_png(marked_guide(frame,inner,region,masks,(item[0] for item in marks)),guide)
            st["MarkGuide"]=guide
            d.launch_partial(base,source,work,target,st,region,inner,frame.width(),masks)
        except (OSError,ValueError,RuntimeError,MemoryError) as error:
            for folder,name in ((target,"원본.png"),(work,"source.png"),(work,"mask-guide.png")):
                if folder is not None:
                    try:
                        (folder/name).unlink(missing_ok=True);folder.rmdir()
                    except OSError:pass
            QMessageBox.warning(d,"표시 영역 수정",str(error))

    def _start_partial_job(self,base,region,prompt):
        d=self.dialog
        if d is None or d.running or d._save_thread is not None or d.result is not base or not self.refresh():
            return
        st=read_settings(self.settings)
        if st["Effort"] not in offered(st["Model"],local_levels()):
            QMessageBox.warning(d,"부분 수정","현재 모델의 추론 수준을 확인하지 못했습니다.")
            return
        if QMessageBox.question(d,"Codex 부분 수정 전송 확인",
            "선택한 사각형의 이미지와 아래 수정 지시만 Codex로 전송합니다. 원본은 바뀌지 않습니다.\n\n"+prompt,
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        work=target=None
        try:
            frame,rect=prepare_patch(base,region)
            st.update(Prompt=prompt,Partial=rect.getRect())
            output=self.history_roots()[0]
            output.mkdir(parents=True,exist_ok=True)
            target=Path(tempfile.mkdtemp(prefix="DASketch-부분-",dir=output))
            save_png(base,target/"원본.png")
            work=Path(tempfile.mkdtemp(prefix="DASketch-Partial-"))
            source=work/"source.png"
            save_png(frame,source)
            d.launch_partial(base,source,work,target,st,region,rect,frame.width())
        except (OSError,ValueError,RuntimeError,MemoryError) as error:
            for folder,name in ((target,"원본.png"),(work,"source.png"),(work,"mask-guide.png")):
                if folder is not None:
                    try:
                        (folder/name).unlink(missing_ok=True);folder.rmdir()
                    except OSError:pass
            QMessageBox.warning(d,"부분 수정",str(error))

    def clear(self):
        d,self.dialog=self.dialog,None
        if d is not None:
            d.deleteLater()
        self.refresh()
