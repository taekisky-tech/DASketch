# SPDX-License-Identifier: GPL-3.0-or-later
"""Document-level PURGE: preview first, then one undoable edit."""
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QListWidget,
    QMessageBox, QVBoxLayout,
)

from core.history import PurgeUnusedCommand
from core.i18n import tr
from views.icons import tool_icon


class PurgeDialog(QDialog):
    def __init__(self, parent, layers, materials):
        super().__init__(parent)
        self.setObjectName("purge_preview")
        self.setWindowTitle(tr("PURGE — Clean model…"))
        self.setWindowIcon(tool_icon("purge"))
        self.resize(480, 460)
        layout = QVBoxLayout(self)
        intro = QLabel(tr(
            "Only the checked categories will be removed. Objects, kept "
            "components and library files are not deleted. You can undo this action."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.layer_box = self._category(
            layout, tr("Unused layers ({n})", n=len(layers)), layers)
        self.material_box = self._category(
            layout, tr("Unused materials ({n})", n=len(materials)), materials)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, parent=self)
        self.clean_button = buttons.addButton(
            tr("Clean selected categories"), QDialogButtonBox.AcceptRole)
        self.clean_button.setAutoDefault(False)
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setDefault(True)
        cancel.setFocus()
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.layer_box.toggled.connect(self._update_button)
        self.material_box.toggled.connect(self._update_button)
        self._update_button()

    @staticmethod
    def _category(layout, text, names):
        box = QCheckBox(text)
        box.setChecked(bool(names))
        box.setEnabled(bool(names))
        layout.addWidget(box)
        if names:
            listing = QListWidget()
            listing.setAccessibleName(text)
            listing.addItems(names)
            listing.setAlternatingRowColors(True)
            listing.setMinimumHeight(70)
            box.toggled.connect(listing.setEnabled)
            layout.addWidget(listing, 1)
        return box

    def _update_button(self):
        self.clean_button.setEnabled(self.layer_box.isChecked()
                                     or self.material_box.isChecked())


def purge_model(window):
    viewport = window.viewport
    scene = viewport.scene
    version = scene.version
    plan = PurgeUnusedCommand()
    layers, materials = plan.candidates(scene)
    title = tr("PURGE — Clean model…")
    if not layers and not materials:
        QMessageBox.information(window, title,
                                tr("No unused layers or materials to clean."))
        return
    dialog = PurgeDialog(window, layers, materials)
    if dialog.exec() != QDialog.Accepted:
        return
    if viewport.scene is not scene or scene.version != version:
        QMessageBox.information(window, title, tr(
            "The model changed. Open PURGE again to review the updated list."))
        return
    command = plan.selected_categories(
        scene, layers=dialog.layer_box.isChecked(),
        materials=dialog.material_box.isChecked())
    n_layers, n_materials = command.counts(scene)
    if not (n_layers or n_materials):
        return
    viewport.history.execute(command)
    viewport.notify_scene_changed()
    window.statusBar().showMessage(tr(
        "PURGE: removed {layers} unused layers and {materials} unused materials.",
        layers=n_layers, materials=n_materials), 4500)

