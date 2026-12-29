"""Stage 6b through the screens: create a company, pick it at login, delete it."""

from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QInputDialog, QMessageBox  # noqa: E402

from client.api_client import ApiClient  # noqa: E402
from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_company_screens(qapp, ui_api, live_server, quiet_messages, monkeypatch, settings):  # noqa: F811
    from client.ui.companies import NewCompanyDialog, delete_current_company
    from client.ui.login import LoginDialog
    from client.ui.main_window import MainWindow

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    dlg = NewCompanyDialog(ui_api)
    dlg.name.setText("Port Antonio Rentals")
    dlg.trn.setText("444555666")
    shot(dlg, "40_new_company")
    dlg.create()
    new_id = dlg.created["id"]

    # The login screen now offers both companies.
    fresh = ApiClient(live_server)
    login = LoginDialog(fresh, "", "admin")
    assert login.company.count() == 2
    login.company.setCurrentIndex(login.company.findData(new_id))
    assert login.subtitle_label.text() == "Port Antonio Rentals"
    login.password.setText("Dominique8488")
    shot(login, "41_login_with_company")
    login.try_login()
    assert login.result() == LoginDialog.Accepted
    assert fresh.company["name"] == "Port Antonio Rentals" and fresh.company_id == new_id

    win = MainWindow(fresh)
    assert win.windowTitle().startswith("Port Antonio Rentals")
    file_menu = [a.text().replace("&", "") for a in win.menuBar().actions()[0].menu().actions()]
    assert "New Company…" in file_menu and "Switch Company…" in file_menu
    company_menu = next(a.menu() for a in win.menuBar().actions() if a.text().replace("&", "") == "Company")
    assert "Delete This Company…" in [a.text().replace("&", "") for a in company_menu.actions()]
    shot(win, "42_second_company")

    if shutil.which("pg_dump"):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Port Antonio Rentals", True))
        assert delete_current_company(win, fresh)
        assert [c["id"] for c in ui_api.companies()] == ["main"]
    win.close()
    fresh.close()
    assert not [m for m in quiet_messages if m[0] in ("warning", "critical")], quiet_messages
