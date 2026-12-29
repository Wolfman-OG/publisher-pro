"""Forgotten passwords: the reset command and the Forgot password? screen."""

import io
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from server.main import main  # noqa: E402
from tests.conftest import login  # noqa: E402


@pytest.fixture()
def cli_env(db_url, monkeypatch):
    monkeypatch.setenv("PUBLISHER_PRO_DB_URL", db_url)
    monkeypatch.setenv("PUBLISHER_PRO_CONFIG", "/nonexistent")
    monkeypatch.setenv("PUBLISHER_PRO_LOG_DIR", "")


def run_reset(monkeypatch, username, password):
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    return main(["reset-password", username])


def test_reset_password_command(set_up_client, cli_env, monkeypatch, capsys):
    token = login(set_up_client).json()["token"]
    for _ in range(3):  # lock the account first
        login(set_up_client, password="Wrong1234")
    assert login(set_up_client).status_code == 429

    assert run_reset(monkeypatch, "ADMIN", "BrandNew789") == 0
    assert "Password reset for admin" in capsys.readouterr().out
    assert login(set_up_client, password="Secret123").status_code == 401
    assert login(set_up_client, password="BrandNew789").status_code == 200  # unlocked too
    # Old sessions were signed out.
    assert set_up_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_reset_password_rejects_weak_and_unknown(set_up_client, cli_env, monkeypatch, capsys):
    assert run_reset(monkeypatch, "admin", "short") == 3
    assert "at least 8" in capsys.readouterr().err
    assert run_reset(monkeypatch, "nobody", "BrandNew789") == 4
    assert "Users: admin" in capsys.readouterr().err
    assert login(set_up_client).status_code == 200  # unchanged


def test_forgot_password_screen():
    from PySide6.QtWidgets import QApplication

    from client.api_client import ApiClient
    from client.ui.login import ForgotPasswordDialog, LoginDialog

    QApplication.instance() or QApplication([])
    calls = []

    def fake_runner(username, password, company_id="main"):
        calls.append((username, password))
        return (False, "The computer's administrator password was not entered, so nothing was changed.") \
            if len(calls) == 1 else (True, "Password reset for admin")

    api = ApiClient("http://127.0.0.1:1")
    dlg = ForgotPasswordDialog(api, "admin", runner=fake_runner)
    assert not dlg.reset_button.isEnabled()
    dlg.new.setText("Dominique8488")
    assert "do not match" in dlg.status.text() and not dlg.reset_button.isEnabled()
    dlg.confirm.setText("Dominique8488")
    assert dlg.reset_button.isEnabled() and "Ready" in dlg.status.text()
    dlg.reset_button.click()  # first try: the user cancels Mint's prompt
    assert "nothing was changed" in dlg.status.text() and dlg.result() == 0
    dlg.reset_button.click()
    assert dlg.result() == ForgotPasswordDialog.Accepted
    assert calls[-1] == ("admin", "Dominique8488")

    # A client connected to another computer can't reset locally.
    remote = ForgotPasswordDialog(ApiClient("http://192.168.1.20:8765"), "admin", runner=fake_runner)
    assert not remote.reset_button.isEnabled() and "another computer" in remote.status.text()

    login_dlg = LoginDialog(api, "Test Co", "admin")
    assert login_dlg.forgot.text() == "Forgot password?"
