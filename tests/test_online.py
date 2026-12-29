"""Stage 15a: emailing documents, bank feeds, and tax filing packs."""

from __future__ import annotations

import base64
import io
from datetime import date
from decimal import Decimal as D

import pytest

from server.integrations import efiling
from server.integrations import email as mail
from tests.conftest import account_id, tax_code_id


class FakeSMTP:
    sent: list = []
    fail_login = False

    def __init__(self, host, port, timeout=30, **kw):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        import smtplib

        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad")
        FakeSMTP.login_as = (user, password)

    def send_message(self, msg, from_addr=None, to_addrs=None):
        FakeSMTP.sent.append((msg, to_addrs))


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(mail, "_smtp_factory", FakeSMTP)
    return FakeSMTP


def setup_email(api, **kw):
    r = api.put("/api/email/settings", json={"host": "smtp.gmail.com", "port": 587, "security": "starttls",
                                             "username": "accounts@mbsupplies.com", "password": "app-pass-123",
                                             "from_name": "Montego Bay Supplies", "from_address": "accounts@mbsupplies.com",
                                             "reply_to": "", "bcc_me": True, "signature": "Accounts team", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def customer_with_invoice(api, email="pat@halfmoon.com", inv_date="2026-10-01", due_days=30):
    cust = api.post("/api/customers", json={"name": "Half Moon Hotel", "contact_name": "Pat Lee", "email": email,
                                            "terms_days": due_days}).json()
    inv = api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": inv_date, "lines": [
        {"description": "Floor tiles", "quantity": "10", "unit_price": "2000",
         "tax_code_id": tax_code_id(api, "S")}]})
    assert inv.status_code == 201, inv.text
    return cust, inv.json()


def test_email_settings_password_kept_secret(api, smtp):
    s = api.get("/api/email/settings").json()
    assert s["configured"] is False and s["password_saved"] is False
    out = setup_email(api)
    assert out["configured"] and out["password_saved"] and "password" not in out
    from server.models import AppSetting

    gen = api.app.state.db.session()
    db = next(gen)
    stored = db.get(AppSetting, "email_settings").value["password"]
    gen.close()
    assert stored and "app-pass-123" not in stored
    # Saving without a password keeps the saved one.
    setup_email(api, password=None, from_name="MB Supplies")
    r = api.post("/api/email/test", json={"to": "me@example.com"})
    assert r.status_code == 200, r.text
    assert smtp.login_as == ("accounts@mbsupplies.com", "app-pass-123")
    msg, rcpt = smtp.sent[-1]
    assert msg["From"] == "MB Supplies <accounts@mbsupplies.com>" and "accounts@mbsupplies.com" in rcpt
    assert api.put("/api/email/settings", json={"security": "weird"}).status_code == 400
    smtp.fail_login = True
    bad = api.post("/api/email/test", json={"to": "me@example.com"})
    assert bad.status_code == 400 and "refused the username" in bad.json()["detail"]
    log = api.get("/api/email/log").json()
    assert [e["status"] for e in log] == ["failed", "sent"]


def test_email_invoice_and_templates(api, smtp):
    cust, inv = customer_with_invoice(api)
    c = api.get(f"/api/email/compose/invoice/{inv['id']}").json()
    assert c["configured"] is False and c["to"] == "pat@halfmoon.com"
    r = api.post(f"/api/email/send/invoice/{inv['id']}", json={"to": c["to"], "subject": c["subject"],
                                                              "body": c["body"]})
    assert r.status_code == 400 and "Set up email first" in r.json()["detail"]
    setup_email(api)
    c = api.get(f"/api/email/compose/invoice/{inv['id']}").json()
    assert c["subject"].startswith(f"Invoice {inv['number']} from") and "Dear Pat Lee" in c["body"]
    assert "JMD 23,000.00" in c["body"] and c["attachment"] == f"Invoice {inv['number']}.pdf"
    assert c["body"].rstrip().endswith("Accounts team") and c["last_sent"] is None
    r = api.post(f"/api/email/send/invoice/{inv['id']}", json={"to": "pat@halfmoon.com; ap@halfmoon.com",
                                                              "cc": "boss@mbsupplies.com", "subject": c["subject"],
                                                              "body": c["body"] + "\nThanks!"})
    assert r.status_code == 200, r.text
    msg, rcpt = smtp.sent[-1]
    assert msg["To"] == "pat@halfmoon.com, ap@halfmoon.com" and msg["Cc"] == "boss@mbsupplies.com"
    att = [p for p in msg.iter_attachments()]
    assert att[0].get_filename() == f"Invoice {inv['number']}.pdf"
    assert att[0].get_content()[:5] == b"%PDF-"
    assert api.get(f"/api/email/compose/invoice/{inv['id']}").json()["last_sent"]["to"].startswith("pat@")
    bad = api.post(f"/api/email/send/invoice/{inv['id']}", json={"to": "not an address", "subject": "x", "body": "y"})
    assert bad.status_code == 400 and "isn't an email address" in bad.json()["detail"]
    # Change the invoice template.
    t = api.put("/api/email/templates", json={"invoice": {"subject": "{company} invoice {number}",
                                                          "body": "Hi {name}, total {total}. {unknown}"}})
    assert t.status_code == 200 and t.json()["invoice"]["subject"] == "{company} invoice {number}"
    c = api.get(f"/api/email/compose/invoice/{inv['id']}").json()
    assert c["subject"].endswith(f"invoice {inv['number']}") and c["body"].endswith("{unknown}")
    # Statement and estimate.
    st = api.get(f"/api/email/compose/statement/{cust['id']}").json()
    assert st["subject"].startswith("Statement of account") and st["attachment"].startswith("Statement")
    assert api.post(f"/api/email/send/statement/{cust['id']}", json={"to": st["to"], "subject": st["subject"],
                                                                    "body": st["body"]}).status_code == 200
    assert [p.get_filename() for p in smtp.sent[-1][0].iter_attachments()][0].startswith("Statement")
    log = api.get("/api/email/log", params={"doc_type": "invoice"}).json()
    assert [e["status"] for e in log] == ["failed", "sent", "failed"]  # the bad address, sent, not set up
    assert log[1]["doc_number"] == inv["number"] and "isn't an email address" in log[0]["error"]


def test_overdue_reminders(api, smtp):
    setup_email(api)
    cust, inv = customer_with_invoice(api)
    nomail, inv2 = customer_with_invoice(api, email=None)
    api.put(f"/api/customers/{nomail['id']}", json={**nomail, "name": "No Email Ltd", "email": None})
    over = api.get("/api/email/overdue").json()
    assert {c["name"] for c in over} == {"Half Moon Hotel", "No Email Ltd"}
    r = api.post("/api/email/reminders", json={"ids": [c["id"] for c in over]}).json()
    assert len(r["sent"]) == 1 and r["skipped"][0]["reason"] == "no email address"
    msg = smtp.sent[-1][0]
    body = msg.get_body(("plain",)).get_content()
    assert inv["number"] in body and "days overdue" in body and msg["Subject"].startswith("Payment reminder")
    assert api.get("/api/email/overdue").json()[0]["last_reminder"] is not None


def test_email_payslips(api, smtp):
    setup_email(api)
    a = api.post("/api/payroll/employees", json={"first_name": "Marcia", "last_name": "Reid", "trn": "123456789",
                                                 "nis_number": "A123456", "email": "marcia@example.com",
                                                 "pay_frequency": "monthly", "pay_type": "salary",
                                                 "annual_salary": "2400000"}).json()
    api.post("/api/payroll/employees", json={"first_name": "Devon", "last_name": "Clarke", "pay_frequency": "monthly",
                                             "pay_type": "salary", "annual_salary": "1200000"})
    run = api.post("/api/payroll/runs", json={"frequency": "monthly", "period_start": "2026-11-01",
                                              "period_end": "2026-11-30", "pay_date": "2026-11-27"}).json()
    early = api.post(f"/api/email/payslips/{run['id']}")
    assert early.status_code == 400 and "Post the pay run" in early.json()["detail"]
    assert api.post(f"/api/payroll/runs/{run['id']}/approve", json={"reviewed_by": "J. Brown"}).status_code == 200
    r = api.post(f"/api/email/payslips/{run['id']}").json()
    assert [s["to"] for s in r["sent"]] == ["marcia@example.com"] and len(r["skipped"]) == 1
    msg = smtp.sent[-1][0]
    assert msg["Subject"] == "Your payslip for 01 Nov to 30 Nov 2026"
    assert next(msg.iter_attachments()).get_filename().startswith("Payslip PR-")
    assert a["id"]


CSV1 = """Date,Description,Reference,Debit,Credit
01/12/2026,OPENING DEPOSIT,,,"500,000.00"
05/12/2026,DIGICEL BUSINESS,,"5,750.00",
"""
CSV2 = CSV1 + "09/12/2026,SERVICE CHARGE,,350.00,\n"


def _b64(text):
    return base64.b64encode(text.encode()).decode()


def test_bank_feed(api):
    bank = account_id(api, "1010")
    bad = api.post("/api/bank-feeds", json={"account_id": account_id(api, "4000"), "folder": "/home/pat/NCB"})
    assert bad.status_code == 400 and "bank, cash or credit card" in bad.json()["detail"]
    f = api.post("/api/bank-feeds", json={"account_id": bank, "computer": "office-pc", "folder": "/home/pat/NCB"})
    assert f.status_code == 201, f.text
    f = f.json()
    assert f["name"].endswith("Bank") or f["name"]
    r = api.post(f"/api/bank-feeds/{f['id']}/files", json={"filename": "dec.csv", "content_base64": _b64(CSV1)}).json()
    assert r["status"] == "imported" and r["added"] == 2
    again = api.post(f"/api/bank-feeds/{f['id']}/files", json={"filename": "copy.csv",
                                                               "content_base64": _b64(CSV1)}).json()
    assert again["status"] == "already imported"
    # A longer download of the same month: only the new line is added.
    r = api.post(f"/api/bank-feeds/{f['id']}/files", json={"filename": "dec2.csv", "content_base64": _b64(CSV2)}).json()
    assert r["status"] == "imported" and r["added"] == 1
    junk = api.post(f"/api/bank-feeds/{f['id']}/files", json={"filename": "notes.csv",
                                                              "content_base64": _b64("hello")}).json()
    assert junk["status"] == "failed"
    assert len(api.get(f"/api/bank-feeds/{f['id']}/seen").json()) == 3
    files = api.get(f"/api/bank-feeds/{f['id']}/files").json()
    assert len(files) == 3 and files[0]["result"].startswith("Not imported")
    lines = api.get(f"/api/banking/statements/{bank}/lines").json()
    assert len(lines) == 3
    listed = api.get("/api/bank-feeds", params={"computer": "office-pc"}).json()
    assert listed[0]["added"] == 3 and listed[0]["files"] == 3
    assert api.get("/api/bank-feeds", params={"computer": "laptop"}).json() == []
    off = api.put(f"/api/bank-feeds/{f['id']}", json={**f, "enabled": False})
    assert off.status_code == 200
    assert api.post(f"/api/bank-feeds/{f['id']}/files", json={"filename": "x.csv",
                                                              "content_base64": _b64(CSV1)}).status_code == 400
    assert api.delete(f"/api/bank-feeds/{f['id']}").status_code == 204
    assert len(api.get(f"/api/banking/statements/{bank}/lines").json()) == 3  # lines are kept


def test_due_dates():
    assert efiling.due_date("gct", "2026-11") == date(2026, 12, 31)   # Thursday
    assert efiling.due_date("gct", "2027-01") == date(2027, 2, 26)    # 28 Feb 2027 is a Sunday
    assert efiling.due_date("s01", "2026-11") == date(2026, 12, 14)   # Monday
    assert efiling.due_date("s01", "2027-01") == date(2027, 2, 15)    # 14 Feb 2027 is a Sunday
    assert efiling.due_date("s02", "2026") == date(2027, 3, 31)
    assert efiling.due_date("s02", "2025") == date(2026, 3, 31)


def test_gct_and_payroll_returns(api):
    cust, inv = customer_with_invoice(api, inv_date="2026-11-10")
    v = api.post("/api/vendors", json={"name": "Kingston Hardware"}).json()
    b = api.post("/api/bills", json={"vendor_id": v["id"], "bill_date": "2026-11-12", "lines": [
        {"description": "Stock", "quantity": "1", "unit_price": "8000", "tax_code_id": tax_code_id(api, "S"),
         "account_id": account_id(api, "5000")}]})
    assert b.status_code == 201, b.text
    g = api.get("/api/tax-filing/gct/2026-11").json()
    rows = {r["label"]: r for r in g["summary"]}
    assert D(rows["Total supplies (sales) before GCT"]["amount"]) == D("20000.00")
    assert D(rows["Output tax on taxable supplies"]["tax"]) == D("3000.00")
    assert D(rows["Input tax claimed"]["tax"]) == D("1200.00")
    assert D(rows["GCT payable"]["tax"]) == D("1800.00") and D(g["amount"]) == D("1800.00")
    assert g["due_date"] == "2026-12-31" and g["filed"] is None
    x = api.get("/api/tax-filing/gct/2026-11/xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws["A1"].value == "GCT return (Form 4A)"
    p = api.get("/api/tax-filing/gct/2026-11/pdf")
    assert p.status_code == 200 and p.content[:5] == b"%PDF-"
    assert api.get("/api/tax-filing/gct/2026-13").status_code == 400
    assert api.get("/api/tax-filing/vat/2026-11").status_code == 400
    # Payroll: S01 for November and S02 for the year.
    api.post("/api/payroll/employees", json={"first_name": "Marcia", "last_name": "Reid", "trn": "123456789",
                                             "nis_number": "A123456", "pay_frequency": "monthly",
                                             "pay_type": "salary", "annual_salary": "2400000"})
    run = api.post("/api/payroll/runs", json={"frequency": "monthly", "period_start": "2026-11-01",
                                              "period_end": "2026-11-30", "pay_date": "2026-11-27"}).json()
    api.post(f"/api/payroll/runs/{run['id']}/approve", json={"reviewed_by": "J. Brown"})
    s = api.get("/api/tax-filing/s01/2026-11").json()
    assert len(s["detail"]) == 1 and s["detail"][0]["trn"]
    e = s["detail"][0]
    assert D(e["gross"]) == D("200000.00") and D(e["nis_ee"]) == D("6000.00") and D(e["nis_er"]) == D("6000.00")
    total = sum(D(e[k]) for k in e if k.endswith(("_ee", "_er")))
    assert D(s["amount"]) == total
    s2 = api.get("/api/tax-filing/s02/2026").json()
    assert s2["detail"][0]["periods"] == 1 and D(s2["amount"]) == total
    wb = load_workbook(io.BytesIO(api.get("/api/tax-filing/s02/2026/xlsx").content))
    assert wb.sheetnames == ["Return", "Employees"] and wb["Employees"]["A2"].value == "Marcia Reid"
    assert api.get("/api/tax-filing/s01/2026-11/pdf").content[:5] == b"%PDF-"
    # Mark filed, the calendar, and undo.
    m = api.post("/api/tax-filing/gct/2026-11/filed", json={"filed_on": "2026-12-20", "reference": "RAIS-55421"})
    assert m.status_code == 200 and m.json()["filed"]["reference"] == "RAIS-55421"
    assert D(m.json()["filed"]["amount"]) == D("1800.00")
    cal = api.get("/api/tax-filing/calendar", params={"year": 2026}).json()
    by = {(r["kind"], r["period"]): r for r in cal}
    assert by[("gct", "2026-11")]["status"] == "filed" and by[("gct", "2026-11")]["reference"] == "RAIS-55421"
    # Only months since the books started: GCT and S01 for November and December 2026.
    assert set(by) == {("gct", "2026-11"), ("gct", "2026-12"), ("s01", "2026-11"), ("s01", "2026-12")}
    assert cal[0]["due_date"] >= cal[-1]["due_date"]  # newest first
    assert api.delete("/api/tax-filing/gct/2026-11/filed").json()["filed"] is None
    assert api.delete("/api/tax-filing/gct/2026-11/filed").status_code == 400


def test_calendar_status():
    class Db:
        def scalars(self, q):
            return []

    rows = efiling.calendar_for(Db(), 2026, ("s01",), today=date(2026, 12, 10))
    st = {r["period"]: r["status"] for r in rows}
    assert st["2026-10"] == "overdue" and st["2026-11"] == "due soon" and st["2026-12"] == "not yet due"
    rows = efiling.calendar_for(Db(), 2026, ("gct",), today=date(2026, 12, 10))
    assert {r["period"]: r["status"] for r in rows}["2026-11"] == "to file"
