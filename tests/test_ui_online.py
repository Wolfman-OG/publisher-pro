"""Stage 15a screens: email, bank feeds and tax filing, with screenshots."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_online import CSV2, FakeSMTP  # noqa: E402
from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_online_screens(qapp, ui_api, monkeypatch, tmp_path, quiet_messages):  # noqa: F811
    from PySide6.QtWidgets import QPushButton

    from client.ui import online
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.main_window import MainWindow
    from client.ui.payroll import PayRunDialog
    from server.integrations import email as mail

    FakeSMTP.sent, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(mail, "_smtp_factory", FakeSMTP)
    api = ui_api
    today = date.today()
    acc = {a["code"]: a["id"] for a in api.get("/api/accounts")}
    std = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "S")

    # --- email settings ---
    dlg = online.EmailSettingsDialog(api)
    dlg.preset.setCurrentIndex(dlg.preset.findData("Gmail / Google Workspace"))
    dlg.username.setText("accounts@mbsupplies.com")
    dlg.password.setText("abcd efgh ijkl mnop")
    dlg.from_name.setText("Montego Bay Supplies Ltd")
    dlg.from_address.setText("accounts@mbsupplies.com")
    dlg.signature.setPlainText("Accounts Department\nMontego Bay Supplies Ltd\n876-952-0000")
    dlg.bcc_me.setChecked(True)
    dlg.test_to.setText("owner@mbsupplies.com")
    assert dlg.host.text() == "smtp.gmail.com" and dlg.port.value() == 587
    snap(qapp, dlg, "email_settings", (720, 600))
    dlg.tabs.setCurrentIndex(1)
    dlg.kind.setCurrentIndex(dlg.kind.findData("reminder"))
    snap(qapp, dlg, "email_templates", (720, 600))
    dlg.test_to.setText("owner@mbsupplies.com")
    dlg.send_test()
    assert FakeSMTP.sent[-1][0]["Subject"] == "Test message from Publisher Pro"
    dlg.save()
    assert api.get("/api/email/settings")["password_saved"]

    # --- email an invoice ---
    cust = api.post("/api/customers", {"name": "Half Moon Resort", "contact_name": "Patricia Lee",
                                       "email": "accounts@halfmoon.com", "terms_days": 30})
    sandals = api.post("/api/customers", {"name": "Sandals Montego Bay", "contact_name": "Kevin Brown",
                                          "email": "payables@sandals.com", "terms_days": 30})
    api.post("/api/customers", {"name": "Rose Hall Villas", "terms_days": 15})
    for c, days, qty in ((cust, 75, "40"), (sandals, 45, "25"), (cust, 10, "12")):
        api.post("/api/invoices", {"customer_id": c["id"], "invoice_date": (today - timedelta(days=days)).isoformat(),
                                   "lines": [{"description": "Porcelain floor tiles 600x600", "quantity": qty,
                                              "unit_price": "2850", "tax_code_id": std}]})
    villas = next(c for c in api.get("/api/customers") if c["name"] == "Rose Hall Villas")
    api.post("/api/invoices", {"customer_id": villas["id"], "invoice_date": (today - timedelta(days=40)).isoformat(),
                               "lines": [{"description": "Grout and adhesive", "quantity": "10", "unit_price": "1450",
                                          "tax_code_id": std}]})
    inv = next(i for i in api.get("/api/invoices") if i["customer_name"] == "Half Moon Resort")
    inv = api.get(f"/api/invoices/{inv['id']}")
    form = InvoiceDialog(api, inv)
    assert any(b.objectName() == "email_button" for b in form.findChildren(QPushButton))
    form.close()
    e = online.EmailDialog(api, "invoice", inv["id"])
    assert e.to.text() == "accounts@halfmoon.com" and "Dear Patricia Lee" in e.body.toPlainText()
    snap(qapp, e, "email_invoice", (660, 540))
    e.send()
    msg = FakeSMTP.sent[-1][0]
    assert msg["To"] == "accounts@halfmoon.com" and next(msg.iter_attachments()).get_filename().startswith("Invoice")

    # --- overdue reminders ---
    rem = online.RemindersDialog(api)
    assert len(rem.rows) == 3
    snap(qapp, rem, "overdue_reminders", (860, 420))
    rem.send()
    assert sum(1 for m, _ in FakeSMTP.sent if m["Subject"].startswith("Payment reminder")) == 2

    # --- payslips by email ---
    api.post("/api/payroll/employees", {"first_name": "Marcia", "last_name": "Reid", "trn": "123456789",
                                        "nis_number": "A123456", "email": "marcia.reid@gmail.com",
                                        "pay_frequency": "monthly", "pay_type": "salary", "annual_salary": "2400000"})
    api.post("/api/payroll/employees", {"first_name": "Devon", "last_name": "Clarke", "trn": "234567891",
                                        "nis_number": "B234567", "email": "devonc@yahoo.com",
                                        "pay_frequency": "monthly", "pay_type": "salary", "annual_salary": "1560000"})
    last = today.replace(day=1) - timedelta(days=1)
    run = api.post("/api/payroll/runs", {"frequency": "monthly", "period_start": last.replace(day=1).isoformat(),
                                         "period_end": last.isoformat(), "pay_date": last.isoformat()})
    api.post(f"/api/payroll/runs/{run['id']}/approve", {"reviewed_by": "J. Brown, CPA"})
    run = api.get(f"/api/payroll/runs/{run['id']}")
    pr = PayRunDialog(api, run)
    assert pr.buttons["email"].isEnabled()
    pr.email_slips()
    assert sum(1 for m, _ in FakeSMTP.sent if m["Subject"].startswith("Your payslip")) == 2
    pr.close()

    log = online.EmailLogPanel(api)
    snap(qapp, log, "email_log", (1100, 420))

    # --- bank feeds ---
    folder = tmp_path / "NCB downloads"
    folder.mkdir()
    (folder / "ncb_dec.csv").write_text(CSV2)
    (folder / "readme.txt").write_text("not a statement")
    fd = online.BankFeedDialog(api, None)
    fd.account.setCurrentIndex(fd.account.findData(acc["1010"]))
    fd.name.setText("NCB business current account")
    fd.folder.setText("/home/marcia/Downloads/NCB statements")
    snap(qapp, fd, "bank_feed", (640, 360))
    fd.folder.setText(str(folder))
    fd.save()
    panel = online.BankFeedsPanel(api)
    panel.check_now()
    assert "3 new line(s)" in quiet_messages[-1][1]
    panel.check_now()
    assert "0 new file(s)" in quiet_messages[-1][1]
    f = panel.rows[0]
    api.put(f"/api/bank-feeds/{f['id']}", {**f, "folder": "/home/marcia/Downloads/NCB statements"})
    panel.refresh()
    snap(qapp, panel, "bank_feeds", (1200, 360))
    panel.table.selectRow(0)
    files = online.FeedFilesDialog(api, panel.selected())
    assert files.findChild(type(panel.table)).rowCount() == 1

    # --- tax filing ---
    v = api.post("/api/vendors", {"name": "Kingston Hardware Ltd"})
    api.post("/api/bills", {"vendor_id": v["id"], "bill_date": (today - timedelta(days=40)).isoformat(), "lines": [
        {"description": "Tile stock", "quantity": "1", "unit_price": "180000", "tax_code_id": std,
         "account_id": acc["5000"]}]})
    tp = online.TaxFilingPanel(api)
    assert tp.rows and any(r["status"] in ("overdue", "due soon", "to file") for r in tp.rows)
    snap(qapp, tp, "tax_filing", (1000, 520))
    gct_period = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    fg = online.FilingDialog(api, "gct", gct_period)
    assert fg.summary.rowCount() > 8
    snap(qapp, fg, "tax_filing_gct", (900, 620))
    monkeypatch.setattr(online.FiledDialog, "exec", lambda self: (self.reference.setText("RAIS-0012345"), 1)[1])
    fg.toggle_filed()
    assert fg.data["filed"]["reference"] == "RAIS-0012345"
    s01 = online.FilingDialog(api, "s01", last.strftime("%Y-%m"))
    s01.tabs.setCurrentIndex(1)
    assert s01.detail.rowCount() == 2
    snap(qapp, s01, "tax_filing_s01", (1100, 560))
    xlsx = api.get_bytes(f"/api/tax-filing/s01/{last.strftime('%Y-%m')}/xlsx")
    assert xlsx[:2] == b"PK"

    # --- menus ---
    win = MainWindow(api)
    labels = {a.text() for m in win.menuBar().actions() if m.menu() for a in m.menu().actions()}
    for want in ("&Email Settings…", "Email &Log", "Send Overdue Re&minders…", "Bank &Feeds",
                 "&Tax Filing (GCT, S01, S02)"):
        assert want in labels
    win.show_panel("tax_filing")
    win.close()
