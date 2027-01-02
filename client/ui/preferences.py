"""File > Preferences: how the app looks on this computer."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from client.ui import appearance


class PreferencesDialog(QDialog):
    """Changes show straight away; Cancel puts things back."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(420)
        self.before = appearance.load()

        self.theme = self._combo(appearance.THEMES, self.before.theme)
        self.text_size = self._combo(appearance.TEXT_SIZES, self.before.text_size)
        self.spacing = self._combo(appearance.SPACINGS, self.before.spacing)
        self.stripes = QCheckBox("Shade every other row in lists")
        self.grid = QCheckBox("Show grid lines in lists")
        self.maximised = QCheckBox("Open the main window maximised")
        for box, on in ((self.stripes, self.before.stripes), (self.grid, self.before.grid),
                        (self.maximised, self.before.maximised)):
            box.setChecked(on)
            box.toggled.connect(self.preview)

        form = QFormLayout()
        form.addRow("Theme", self.theme)
        form.addRow("Text size", self.text_size)
        form.addRow("Row spacing in lists", self.spacing)
        form.addRow("", self.stripes)
        form.addRow("", self.grid)
        form.addRow("", self.maximised)

        note = QLabel("These are your own settings on this computer. After changing the theme, close and reopen "
                      "Publisher Pro so that coloured text matches it too.")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.defaults)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _combo(self, options: list, current: str) -> QComboBox:
        box = QComboBox()
        for value, label in options:
            box.addItem(label, value)
        box.setCurrentIndex(box.findData(current))
        box.currentIndexChanged.connect(self.preview)
        return box

    def chosen(self) -> appearance.Appearance:
        return appearance.Appearance(self.theme.currentData(), self.text_size.currentData(),
                                     self.spacing.currentData(), self.stripes.isChecked(),
                                     self.grid.isChecked(), self.maximised.isChecked())

    def preview(self, *_):
        appearance.apply(QApplication.instance(), self.chosen())

    def defaults(self):
        d = appearance.Appearance()
        for box, value in ((self.theme, d.theme), (self.text_size, d.text_size), (self.spacing, d.spacing)):
            box.setCurrentIndex(box.findData(value))
        for box, on in ((self.stripes, d.stripes), (self.grid, d.grid), (self.maximised, d.maximised)):
            box.setChecked(on)

    def accept(self):
        appearance.save(self.chosen())
        super().accept()

    def reject(self):
        appearance.apply(QApplication.instance(), self.before)
        super().reject()
