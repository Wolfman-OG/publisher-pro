"""Stage 13 screens: Licence, entering a key, the user limit at login, the trial
reminder, Check for Updates, About with the legal texts, and diagnostics.
Saves screenshots for the user guide (PUBLISHER_PRO_HELP_SHOTS) and the stage
delivery (PUBLISHER_PRO_SCREENSHOT_DIR)."""

from __future__ import annotations

import json
import os
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from server.licensing import ed25519, keys, licence  # noqa: E402
from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401

LIC = ed25519.new_secret()
REL = ed25519.new_secret()


@pytest.fixture(autouse=True)
def keys_for_test(monkeypatch, roomy_trial):
    monkeypatch.setitem(keys.LICENCE_KEYS, "test", ed25519.public_key(LIC).hex())
    monkeypatch.setitem(keys.RELEASE_KEYS, "test", ed25519.public_key(REL).hex())
    monkeypatch.setattr(licence, "TRIAL_USERS", 3)


def test_licence_screens(qapp, ui_api, settings, tmp_path):  # noqa: F811
    from client.api_client import ApiClient, ApiError
    from client.ui.licence import EnterLicenceDialog, LicenceDialog
    from client.ui.login import LoginDialog
    from client.ui.main_window import MainWindow

    api = ui_api
    # The trial, nearly over: the reminder bar shows.
    licence.trial_path(settings).write_text((datetime.now(timezone.utc).date() - timedelta(days=26)).isoformat())  # the server counts in UTC
    win = MainWindow(api)
    win.resize(1180, 700)
    win.show()
    qapp.processEvents()
    assert win.reminder_bar.isVisible() and "trial ends in 4 days" in win.reminder_bar.label.text()
    snap(qapp, win, "licence_reminder")
    dlg = LicenceDialog(api)
    assert "Trial" in dlg.summary.text() and not dlg.enter.isHidden()
    snap(qapp, dlg, "licence_trial")

    # Entering a key.
    text = licence.make({"product": "publisher-pro", "id": "AL-20261226-MONTEGOB", "licensee": "Montego Bay Supplies Ltd",
                         "email": "accounts@mbs.com.jm", "users": 2, "issued": "2026-12-26", "kind": "perpetual",
                         "updates": "lifetime", "key": "test"}, LIC)
    key_file = tmp_path / "Montego Bay Supplies Ltd.licence"
    key_file.write_text(text)
    enter = EnterLicenceDialog(api)
    enter.text.setPlainText("not a key")
    enter.save()
    assert "a licence key" in enter.message.text()
    enter.open_file(str(key_file))
    snap(qapp, enter, "licence_enter")
    enter.save()
    assert enter.result_status["state"] == "licensed"
    win.check_licence()
    assert not win.reminder_bar.isVisible()

    # Two people signed in: a third is told why they can't.
    api.post("/api/users", {"username": "marcia", "full_name": "Marcia Brown", "password": "Secret123",
                            "role": "sales", "must_change_password": False})
    api.post("/api/users", {"username": "devon", "full_name": "Devon Allen", "password": "Secret123",
                            "role": "sales", "must_change_password": False})
    other = ApiClient(api.base_url)
    other.login("marcia", "Secret123")
    third = ApiClient(api.base_url)
    login = LoginDialog(third, "Montego Bay Supplies Ltd", "devon")
    login.password.setText("Secret123")
    login.try_login()
    assert "All 2 users this licence allows are signed in" in login.error.text()
    snap(qapp, login, "licence_users_full")
    dlg = LicenceDialog(api)
    assert "Licensed" in dlg.summary.text() and dlg.table.rowCount() == 2
    snap(qapp, dlg, "licence_licensed")
    # Sign Marcia out from the Licence window; Devon can then log in.
    row = next(r for r in range(dlg.table.rowCount()) if dlg.table.item(r, 0).text() == "marcia")
    dlg.table.selectRow(row)
    dlg.sign_out_selected()
    assert dlg.table.rowCount() == 1
    login.password.setText("Secret123")
    login.try_login()
    assert login.result() == 1  # accepted
    other.close()
    third.close()
    win.close()


def test_updates_about_and_diagnostics(qapp, ui_api, tmp_path, monkeypatch):  # noqa: F811
    from client import updates
    from client.ui.updates import AboutDialog, TextDialog, UpdateDialog, legal_text, save_diagnostics
    from scripts import sign_release
    from tests.test_updates import github

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "publisher-pro_0.15.0_amd64.deb").write_bytes(b"deb " * 50000)
    sign_release.sign(dist, f"key_id = test\nsecret = {REL.hex()}\n")
    import client.ui.updates as ui_updates

    monkeypatch.setattr(updates, "__version__", "0.14.0")
    monkeypatch.setattr(updates, "installer_asset",
                        lambda assets, pick=updates.installer_asset: pick(assets, windows=False))
    monkeypatch.setattr(ui_updates, "__version__", "0.14.0")

    # Up to date
    same = tmp_path / "same"
    same.mkdir()
    (same / "publisher-pro_0.14.0_amd64.deb").write_bytes(b"deb")
    sign_release.sign(same, f"key_id = test\nsecret = {REL.hex()}\n")
    dlg = UpdateDialog(http=github(same, version="0.14.0"))
    assert "latest version" in dlg.heading.text()
    snap(qapp, dlg, "update_latest", guide=False)
    # A newer, signed version
    http = github(dist, version="0.15.0")
    dlg = UpdateDialog(http=http)
    assert "Version 0.15.0 is available" in dlg.heading.text() and not dlg.install.isHidden()
    snap(qapp, dlg, "update_available")
    opened = []
    dlg.download_and_install(tmp_path / "Downloads", open_installer=opened.append)
    assert opened and opened[0].name == "publisher-pro_0.15.0_amd64.deb"
    assert "Downloaded and checked" in dlg.message.text()
    snap(qapp, dlg, "update_downloaded")

    # About and the legal texts
    about = AboutDialog(ui_api, "Publisher Pro")
    snap(qapp, about, "about")
    assert "LICENCE AGREEMENT" in legal_text("LICENSE_AGREEMENT.txt")
    notices = legal_text("THIRD_PARTY_NOTICES.txt")
    assert "PySide6" in notices and "LGPL" in notices
    snap(qapp, TextDialog("Third-party notices", notices), "third_party_notices", (760, 520), guide=False)

    # Diagnostics: versions and counts, no names or amounts.
    ui_api.post("/api/customers", {"name": "Secret Customer Name Ltd"})
    path = save_diagnostics(ui_api, tmp_path / "diag.zip")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        server = json.loads(z.read("server.json"))
        blob = b"".join(z.read(n) for n in names)
    assert names == {"README.txt", "client.json", "server.json", "licence.json"}
    assert server["companies"][0]["counts"]["customers"] == 1 and server["version"]
    assert b"Secret Customer Name" not in blob and b"Dominique8488" not in blob
