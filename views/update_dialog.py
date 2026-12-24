# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Marco Sumari Tellez and IngeTrazo contributors.
"""Help ▸ Update…, and the same look at start.

The look at start never interrupts: it runs off the GUI thread, says nothing
when up to date or offline, and its window neither blocks the model nor takes
the keyboard from a tool in use.
"""
from __future__ import annotations

import threading
import sys

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from core import update_check, windows_update
from core.i18n import tr
from core.version import __version__

#: While a modal question is up (units at start, a save prompt), wait.
_RETRY_MS = 5000


class _ReleaseNotes(QTextBrowser):
    def loadResource(self, resource_type, name):  # noqa: N802, Qt API
        # Release notes may contain images or other externally hosted resources.
        return None


class UpdateDialog(QDialog):
    """A newer version: its notes, and what to do about it."""

    progress_changed = Signal(int)
    download_finished = Signal(object, str)

    def __init__(self, release, parent=None, current: str = __version__):
        super().__init__(parent)
        self.release = release
        self.setWindowTitle(tr("Updates"))
        self.setModal(False)
        self.resize(560, 460)
        col = QVBoxLayout(self)

        title = QLabel(tr("DASketch {version} is available",
                          version=release.version))
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.3)
        font.setBold(True)
        title.setFont(font)
        col.addWidget(title)
        col.addWidget(QLabel(tr("You have version {current}. Published on {date}.",
                                current=current, date=release.date)))

        col.addWidget(QLabel(tr("What's new:")))
        self.notes = _ReleaseNotes()
        self.notes.setOpenLinks(False)
        self.notes.setMarkdown(release.notes)
        col.addWidget(self.notes, 1)
        self.progress = QProgressBar()
        self.progress.hide()
        col.addWidget(self.progress)
        self.signers = ()
        self.can_install = False
        self.manual_setup = False
        unavailable = ""
        installed = windows_update.installed_executable() if release.setup else None
        if not release.setup:
            unavailable = tr("This release does not include a verified Windows installer.")
        elif not installed and sys.platform != "win32":
            unavailable = tr("Install DASketch with Windows Setup to use in-app updates.")
        else:
            try:
                self.signers = windows_update.trusted_signers()
            except windows_update.UpdateInstallError:
                unavailable = tr("The update publisher configuration is invalid.")
            else:
                self.can_install = installed is not None
                self.manual_setup = not self.can_install
                if self.manual_setup:
                    unavailable = tr("The installation record does not match the running DASketch. Download the verified Windows Setup and run it once after saving and closing DASketch.")
        self.can_download = self.can_install or self.manual_setup
        if unavailable:
            hint = QLabel(unavailable)
            hint.setWordWrap(True)
            col.addWidget(hint)
        self.downloading = False
        self.verified_setup = None
        self.progress_changed.connect(self.progress.setValue)
        self.download_finished.connect(self._download_finished, Qt.QueuedConnection)

        row = QHBoxLayout()
        self.skip_button = QPushButton(tr("Skip This Version"))
        self.skip_button.clicked.connect(self._skip)
        row.addWidget(self.skip_button)
        row.addStretch(1)
        self.later_button = QPushButton(tr("Remind Me Later"))
        self.later_button.clicked.connect(self.reject)
        row.addWidget(self.later_button)
        action = (tr("Download and Install") if self.can_install else
                  tr("Download Windows Setup") if self.manual_setup else tr("View Release"))
        self.download_button = QPushButton(action)
        self.download_button.setDefault(True)
        self.download_button.clicked.connect(self._download)
        row.addWidget(self.download_button)
        col.addLayout(row)

    def _skip(self) -> None:
        update_check.skip_version(QSettings(), self.release.version)
        self.reject()

    def _download(self) -> None:
        if not self.can_download:
            from core.desktop_open import open_url
            open_url(self.release.url)
            return
        if self.verified_setup:
            if self.manual_setup:
                from core.desktop_open import reveal_in_folder
                reveal_in_folder(self.verified_setup)
            else:
                self._confirm_install()
            return
        self.downloading = True
        for button in (self.skip_button, self.later_button, self.download_button):
            button.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()

        def download():
            try:
                path = windows_update.download_setup(self.release.setup, self.signers, self.progress_changed.emit)
            except windows_update.UpdateInstallError as exc:
                path, error = None, str(exc)
            else:
                error = ""
            try:
                self.download_finished.emit(path, error)
            except RuntimeError:
                pass

        threading.Thread(target=download, daemon=True).start()

    def reject(self) -> None:
        if not self.downloading:
            super().reject()

    @Slot(object, str)
    def _download_finished(self, path, error: str) -> None:
        self.downloading = False
        for button in (self.skip_button, self.later_button, self.download_button):
            button.setEnabled(True)
        if error:
            self.progress.hide()
            QMessageBox.warning(self, tr("Updates"), tr("The update download could not be verified.") + "\n" + error)
            return
        self.verified_setup = path
        if self.manual_setup:
            self.download_button.setText(tr("Show Downloaded Setup"))
            QMessageBox.information(self, tr("Updates"), tr(
                "Windows Setup is downloaded and verified. Save all models, close DASketch, and run the setup from the displayed folder. Your installer is never run automatically when the installation record is missing or mismatched."))
        else:
            self.download_button.setText(tr("Install now"))
            self._confirm_install()

    def _confirm_install(self) -> None:
        answer = QMessageBox.question(
            self, tr("Updates"), tr("Close DASketch and install the verified update now?"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            worker = windows_update.prepare_install(self.verified_setup, self.release.setup, self.signers)
        except windows_update.UpdateInstallError as exc:
            QMessageBox.warning(self, tr("Updates"), str(exc))
            return
        self.hide()
        if not self.parentWidget().close():
            worker.terminate()
            self.show()
            return
        (self.verified_setup.parent / "install.ready").touch()


class _Check(QObject):
    """Carries the answer from the worker thread back to the GUI thread."""

    answered = Signal(object, str)

    def __init__(self, window, quiet: bool, current: str):
        super().__init__(window)
        self.window = window
        self.quiet = quiet
        self.current = current
        # A bound method of this QObject, so Qt queues it onto the GUI thread.
        self.answered.connect(self._on_answer, Qt.QueuedConnection)

    def show_progress(self) -> None:
        self.quiet = False
        self.window.statusBar().showMessage(tr("Checking for DASketch updates…"), 15_000)

    def run(self, fetch) -> None:
        def work():
            try:
                result, error = fetch(), ""
            except update_check.UpdateCheckError as exc:
                result, error = None, str(exc) or "error"
            try:
                self.answered.emit(result, error)
            except RuntimeError:  # the window closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object, str)
    def _on_answer(self, release, error: str) -> None:
        if getattr(self.window, "_release_check", None) is self:
            self.window._release_check = None
        if not self.quiet:
            bar = self.window.statusBar()
            if bar.currentMessage() == tr("Checking for DASketch updates…"):
                bar.clearMessage()
        self.deleteLater()
        settings = QSettings()
        badges=getattr(self.window,"_help_update_badges",None)
        if badges:badges.apply("sketch",self.current,None if error or not release else release.version)
        if error:
            if not self.quiet:
                QMessageBox.warning(self.window, tr("Updates"), tr(
                    "Could not check for updates. Check your internet "
                    "connection and try again."))
            return
        update_check.mark_checked(settings)
        if not release.version:
            if not self.quiet:
                QMessageBox.information(self.window, tr("Updates"),
                                        tr("No stable DASketch release is published yet."))
            return
        if not update_check.is_newer(release.version, self.current):
            if not self.quiet:
                QMessageBox.information(self.window, tr("Updates"), tr(
                    "You have the latest version ({version}).",
                    version=self.current))
            return
        if self.quiet and update_check.is_skipped(settings, release.version):
            return
        show_release(self.window, release, self.quiet, self.current)


def show_release(window, release, quiet: bool, current: str = __version__) -> None:
    if quiet and QApplication.activeModalWidget() is not None:
        QTimer.singleShot(_RETRY_MS, window, lambda: show_release(
            window, release, quiet, current))
        return
    old = getattr(window, "_update_dialog", None)
    if old is not None:
        if old.downloading:
            return
        old.close()
        old.deleteLater()
    dialog = UpdateDialog(release, window, current)
    if quiet:
        dialog.setAttribute(Qt.WA_ShowWithoutActivating)
    window._update_dialog = dialog
    dialog.show()


def start_check(window, quiet: bool, fetch=None, current: str = __version__) -> None:
    """``quiet``: the look at start, subject to Preferences."""
    import os
    if os.environ.get("DASTUDIO_ISOLATED_PAIR")=="1":
        if not quiet:QMessageBox.information(window,"DA Studio","격리 시험판에서는 정식 업데이트를 실행하지 않습니다.")
        return
    if quiet and not update_check.should_check_at_start(QSettings()):
        return
    dialog = getattr(window, "_update_dialog", None)
    if dialog is not None and (dialog.isVisible() or dialog.verified_setup):
        if not quiet:
            dialog.setAttribute(Qt.WA_ShowWithoutActivating, False)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        return
    check = getattr(window, "_release_check", None)
    if check is not None:
        if not quiet:
            check.show_progress()
        return
    check = window._release_check = _Check(window, quiet, current)
    if not quiet:
        check.show_progress()
    check.run(fetch or update_check.fetch_latest)
