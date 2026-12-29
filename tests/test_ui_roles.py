"""Stage 6a through the screens: users, roles, audit log, backup schedule."""

from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QMessageBox  # noqa: E402

from client.api_client import ApiClient  # noqa: E402
from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def menu_titles(win):
    return [a.text().replace("&", "") for a in win.menuBar().actions()]


def menu_items(win, title):
    menu = next(a.menu() for a in win.menuBar().actions() if a.text().replace("&", "") == title)
    return [a.text().replace("&", "") for a in menu.actions() if not a.isSeparator()]


def test_users_roles_and_audit_screens(qapp, ui_api, live_server, quiet_messages, monkeypatch):  # noqa: F811
    from client.ui.audit_log import AuditEntryDialog
    from client.ui.backup import ScheduleDialog
    from client.ui.main_window import ChangePasswordDialog, MainWindow
    from client.ui.users import UserDialog

    admin_win = MainWindow(ui_api)
    assert "Company" in menu_titles(admin_win)
    assert menu_items(admin_win, "Company")[:2] == ["Users", "Audit Log"]

    # Administrator adds a sales clerk.
    users = admin_win.show_panel("users")
    dlg = UserDialog(ui_api)
    dlg.username.setText("Sam")
    dlg.full_name.setText("Sam Brown")
    dlg.role.setCurrentIndex(dlg.role.findData("sales"))
    assert "create or void invoices" in dlg.can.text() and "journal" not in dlg.can.text()
    dlg.password.setText("Temp1234x")
    shot(dlg, "30_new_user")
    dlg.save()
    assert dlg.saved["username"] == "sam" and dlg.saved["must_change_password"]
    users.refresh()
    assert users.table.rowCount() == 2
    shot(admin_win, "31_users")

    # Sam logs in: must choose a password, then sees a sales clerk's menus.
    sam = ApiClient(live_server)
    sam.login("sam", "Temp1234x")
    assert sam.user["must_change_password"]
    change = ChangePasswordDialog(sam, required=True)
    change.current.setText("Temp1234x")
    change.new.setText("Sales2026x")
    change.confirm.setText("Sales2026x")
    shot(change, "32_choose_password")
    change._save()
    assert change.result() == ChangePasswordDialog.Accepted
    sam.logout()
    sam.login("sam", "Sales2026x")
    assert not sam.user["must_change_password"]

    sam_win = MainWindow(sam)
    titles = menu_titles(sam_win)
    assert "Accounting" not in titles and "Company" not in titles
    assert "Trial Balance" not in menu_items(sam_win, "Reports")
    assert "New Invoice…" in menu_items(sam_win, "Sales")
    customers = sam_win.show_panel("customers")
    assert customers.new_button.isEnabled()
    accounts = sam_win.show_panel("accounts")
    assert not accounts.new_button.isEnabled()  # can look, can't change
    shot(sam_win, "33_sales_clerk_view")
    sam_win.close()
    sam.close()

    # The audit log shows what happened, with details.
    audit = admin_win.show_panel("audit")
    audit.refresh()
    summaries = [audit.table.item(r, 3).text() for r in range(audit.table.rowCount())]
    assert "Added user sam (Sales clerk)" in summaries
    assert "sam changed their password" in summaries
    shot(admin_win, "34_audit_log")
    row = audit.rows[0]
    AuditEntryDialog(row).close()

    # Automatic backup schedule.
    sched = ScheduleDialog(ui_api, editable=True)
    sched.keep.setValue(7)
    shot(sched, "35_backup_schedule")
    sched.save()
    assert ui_api.get("/api/backups/schedule")["keep"] == 7
    if shutil.which("pg_dump"):
        backup = admin_win.show_panel("backup")
        backup.refresh()
        assert "keeping the last 7" in backup.schedule_label.text()
        shot(admin_win, "36_backup_panel")

    assert not [m for m in quiet_messages if m[0] in ("warning", "critical")], quiet_messages
    admin_win.close()
