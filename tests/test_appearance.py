"""File > Preferences, and the hours shown on a payslip."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QTableWidget

from client.ui import appearance
from client.ui.preferences import PreferencesDialog
from tests.test_ui import qapp  # noqa: F401


def test_preferences_are_saved_previewed_and_undone(qapp, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QSettings

    store = str(tmp_path / "prefs.ini")
    monkeypatch.setattr(appearance, "_settings", lambda: QSettings(store, QSettings.IniFormat))
    appearance.apply(qapp)
    size = qapp.font().pointSizeF()
    table = QTableWidget(2, 2)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    table.show()
    try:
        box = PreferencesDialog()
        box.theme.setCurrentIndex(box.theme.findData("dark"))
        box.text_size.setCurrentIndex(box.text_size.findData("large"))
        box.grid.setChecked(False)
        assert appearance.is_dark() and qapp.font().pointSizeF() == size + 2 and not table.showGrid()
        box.reject()                                    # Cancel puts it all back
        assert not appearance.is_dark() and qapp.font().pointSizeF() == size and table.showGrid()
        box = PreferencesDialog()
        box.theme.setCurrentIndex(box.theme.findData("dark"))
        box.accept()
        assert appearance.load().theme == "dark"
    finally:
        table.close()
        appearance.apply(qapp, appearance.Appearance())
