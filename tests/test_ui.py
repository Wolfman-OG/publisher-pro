"""Drives the real desktop screens against a real API server, without a display.

Set PUBLISHER_PRO_SCREENSHOT_DIR to save a picture of each screen.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

import uvicorn  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

from client.api_client import ApiClient  # noqa: E402
from client.ui.login import LoginDialog  # noqa: E402
from client.ui.main_window import MainWindow  # noqa: E402
from client.ui.setup_wizard import SetupWizard  # noqa: E402
from server.main import create_app  # noqa: E402

SHOTS = os.environ.get("PUBLISHER_PRO_SCREENSHOT_DIR")


def shot(widget, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(SHOTS) / f"{name}.png"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def live_server(settings, database):
    port = free_port()
    config = uvicorn.Config(create_app(settings, database), host="127.0.0.1", port=port, log_config=None)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_setup_login_and_main_window(qapp, live_server, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: warnings.append(a[2]))

    api = ApiClient(live_server)
    assert api.health()["status"] == "ok"
    assert api.needs_setup()

    # --- first-run wizard ---
    wiz = SetupWizard(api)
    wiz.show()
    assert not wiz.button(SetupWizard.NextButton).isEnabled()  # the licence agreement must be accepted
    wiz.welcome_page.accept_box.setChecked(True)
    shot(wiz, "1_wizard_welcome")
    assert wiz.button(SetupWizard.NextButton).isEnabled()
    wiz.button(SetupWizard.NextButton).click()
    cp = wiz.company_page
    cp.name.setText("Blue Mountain Hardware Ltd")
    cp.trn.setText("123456789")
    cp.phone.setText("876-555-0100")
    shot(wiz, "2_wizard_company")
    assert wiz.button(SetupWizard.NextButton).isEnabled()
    wiz.button(SetupWizard.NextButton).click()
    ap = wiz.admin_page
    finish = wiz.button(SetupWizard.FinishButton)
    assert not finish.isEnabled()
    ap.full_name.setText("Owner Name")
    # Hidden by default; the checkbox shows both boxes.
    assert ap.password.echoMode() == QLineEdit.Password
    ap.show_password.setChecked(True)
    assert ap.password.echoMode() == ap.confirm.echoMode() == QLineEdit.Normal
    ap.password.setText("short")
    ap.confirm.setText("short")
    assert "at least 8" in ap.status.text()
    assert ap.validatePage() is False  # weak password refused in the screen
    ap.password.setText("Dominique")  # e.g. number-pad digits lost with Num Lock off
    assert "letter and one number" in ap.status.text()
    ap.password.setText("Secret123")
    assert "do not match" in ap.status.text()
    assert not finish.isEnabled()
    ap.confirm.setText("Secret123")
    assert "Everything is OK" in ap.status.text()
    # The pre-filled username "admin" is kept: the button must still enable.
    assert ap.username.text() == "admin"
    assert finish.isEnabled()
    shot(wiz, "3_wizard_admin")
    finish.click()  # click it, as a person would
    assert wiz.result() == SetupWizard.Accepted, warnings
    assert not api.needs_setup()

    # --- login ---
    dlg = LoginDialog(api, "Blue Mountain Hardware Ltd", wiz.created_username)
    dlg.show()
    assert dlg.password.echoMode() == QLineEdit.Password
    dlg.show_password.setChecked(True)
    assert dlg.password.echoMode() == QLineEdit.Normal
    dlg.show_password.setChecked(False)
    login_button = dlg.buttons.button(dlg.buttons.StandardButton.Ok)
    dlg.password.setText("Wrong1234")
    login_button.click()
    assert dlg.error.isVisible()
    assert "Incorrect" in dlg.error.text()
    shot(dlg, "4_login_error")
    dlg.password.setText("Secret123")
    login_button.click()
    assert dlg.result() == LoginDialog.Accepted
    assert api.token

    # --- main window ---
    win = MainWindow(api)
    win.show()
    qapp.processEvents()
    assert "Blue Mountain Hardware Ltd" in win.windowTitle()
    assert win.server_label.text() == "Server: connected"
    shot(win, "5_main_window")

    logged_out = []
    win.logged_out.connect(lambda: logged_out.append(True))
    win.log_out()
    assert logged_out == [True]
    assert api.token is None
    api.close()
