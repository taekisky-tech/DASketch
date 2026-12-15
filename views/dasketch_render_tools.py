# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional Windows photorealization, without bundling DAImage Studio."""
from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
from threading import Event

from PySide6.QtCore import QObject,QThread,QSettings,QStandardPaths,Qt,QTimer,Signal,Slot
from PySide6.QtGui import QAction,QImage,QImageReader,QPixmap
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QHBoxLayout,QLabel,
    QMessageBox,QPushButton,QToolBar,QVBoxLayout)

from core import dasketch_render_runner as runner
from views.dasketch_render_settings import (RenderSettingsDialog,confirm_text,local_levels,offered,
    read_settings,store_settings)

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
    def __init__(self, source, work, settings, cancel):
        super().__init__()
        self.source,self.work,self.settings,self.cancel=source,work,settings,cancel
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
            self.result.emit(img)
        except runner.Cancelled:
            self.failed.emit("실사화를 취소했습니다. 원본은 변경되지 않았습니다.")
        except (OSError,RuntimeError,ValueError) as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()

class ResultWindow(QDialog):
    ended=Signal()
    def __init__(self, owner, original, source, working, target, settings):
        super().__init__(owner)
        self.setWindowTitle("DASketch 실사화 결과")
        self.resize(950,670)
        self.original,self.shown,self.result=original,original,None
        self.saved_folder,self.working,self.settings=target,working,settings
        self.cancel,self.running=Event(),True
        self.close_after=False
        box=QVBoxLayout(self)
        row=QHBoxLayout()
        box.addLayout(row)
        self.show_original=QPushButton("원본")
        self.show_original.clicked.connect(lambda: self._show(self.original))
        row.addWidget(self.show_original)
        self.show_result=QPushButton("결과")
        self.show_result.clicked.connect(lambda: self._show(self.result))
        row.addWidget(self.show_result)
        self.save=QPushButton("다른 이름으로 저장")
        self.save.clicked.connect(self._save_copy)
        row.addWidget(self.save)
        self.show_result.setEnabled(False);self.save.setEnabled(False)
        row.addStretch(1)
        self.close_button=QPushButton("취소")
        self.close_button.clicked.connect(self.close)
        row.addWidget(self.close_button)
        self.preview=QLabel()
        self.preview.setStyleSheet("QLabel{background:#151922}")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(120,120)
        from PySide6.QtWidgets import QSizePolicy
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        box.addWidget(self.preview,1)
        self.status=QLabel("Codex 실사화 중…")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.thread=QThread(self)
        self.worker=JobWorker(source,working,settings,self.cancel)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.result.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._idle)
        self.thread.start()

    def _show(self, image):
        if image is not None:
            self.shown=image
            self.preview.setPixmap(QPixmap.fromImage(image).scaled(self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._show(self.shown)

    @Slot(object)
    def _done(self,img):
        if self.cancel.is_set():
            self._failed("실사화를 취소했습니다. 원본은 변경되지 않았습니다.")
            return
        mismatch=abs(self.original.width()/self.original.height()-img.width()/img.height())>.005
        try:
            if self.settings["SizeResult"] and self.settings["Width"]!=img.width():
                if self.settings["Width"]**2*img.height()/img.width()>40_000_000:
                    raise ValueError("이 결과는 지정한 가로 크기로 저장하기에 너무 큽니다.")
                img=img.scaledToWidth(self.settings["Width"],Qt.TransformationMode.SmoothTransformation)
            save_png(img,self.saved_folder/"결과.png")
            self.result=img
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
        shutil.rmtree(self.working,ignore_errors=True)
        self.close_button.setText("닫기")
        self.close_button.setEnabled(True)
        if self.close_after:
            self.close()

    def _save_copy(self):
        if self.result is None:
            return
        p,_=QFileDialog.getSaveFileName(self,"결과 저장",str(self.saved_folder/"결과 복사본.png"),"PNG (*.png)")
        if not p:
            return
        try:
            target=Path(p)
            if target.suffix.lower()!=".png":
                target=target.with_suffix(".png")
            if target.resolve() in {(self.saved_folder/name).resolve() for name in ("원본.png","결과.png")}:
                raise ValueError("원본이나 기존 결과와 다른 이름을 선택해 주세요.")
            save_png(self.result,target)
            self.status.setText("복사본을 저장했습니다.")
        except (OSError,ValueError) as err:
            self._failed(str(err))

    def reject(self):
        self.close()

    def closeEvent(self,event):
        if self.running:
            event.ignore()
            self.close_after=True;self.cancel.set()
            self.close_button.setEnabled(False)
            self.status.setText("취소 중…")
            return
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
        window.addToolBar(Qt.ToolBarArea.TopToolBarArea,self.toolbar)
        self.t=QTimer(self);self.t.setInterval(4000);self.t.timeout.connect(self.refresh);self.t.start()
        self.refresh()

    def refresh(self):
        cli=runner.find_cli()
        self.render.setEnabled(cli is not None and self.dialog is None)
        self.render.setToolTip("현재 화면을 Codex로 실사화" if cli else "Codex CLI를 찾지 못했습니다.")
        return cli is not None

    def configure(self):
        d=RenderSettingsDialog(self.window,read_settings(self.settings),local_levels())
        if d.exec()==QDialog.DialogCode.Accepted:
            try:
                store_settings(self.settings,d.saved)
            except OSError as err:
                QMessageBox.warning(self.window,"실사화 설정",str(err))

    def start(self):
        if self.dialog is not None or not self.refresh():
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
            documents=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))
            output=documents/"DASketch 실사화"
            output.mkdir(parents=True,exist_ok=True)
            target=Path(tempfile.mkdtemp(prefix="DASketch-",dir=output))
            source=target/"원본.png"
            save_png(img,source)
            if source.stat().st_size>runner.MAX_INPUT:
                raise ValueError("현재 이미지가 28MB를 넘습니다. 이미지 크기를 낮춰 주세요.")
            work=Path(tempfile.mkdtemp(prefix="DASketch-Codex-"))
            temp_source=work/"source.png";shutil.copyfile(source,temp_source)
            self.dialog=ResultWindow(self.window,img,temp_source,work,target,st)
            self.dialog.ended.connect(self.clear)
            self.dialog.show()
            self.refresh()
        except (OSError,ValueError,RuntimeError) as err:
            if work is not None:
                shutil.rmtree(work,ignore_errors=True)
            QMessageBox.warning(self.window,"실사화",str(err))

    def clear(self):
        d,self.dialog=self.dialog,None
        if d is not None:
            d.deleteLater()
        self.refresh()