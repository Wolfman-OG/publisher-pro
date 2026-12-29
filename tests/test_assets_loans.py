"""Stage 14b-1: fixed assets (depreciation, undo, disposal) and loans (schedule, payments)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from tests.conftest import account_id, login


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def asset(api, **kw):
    body = {"name": "Toyota Hiace van", "category": "Motor vehicles", "asset_account_id": account_id(api, "1510"),
            "depreciation_account_id": account_id(api, "1590"), "expense_account_id": account_id(api, "6900"),
            "purchase_date": "2026-01-15", "cost": "1200000", "method": "straight_line", "life_months": 60, **kw}
    r = api.post("/api/fixed-assets", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_straight_line_and_reducing_balance(api):
    van = asset(api)
    assert van["number"] == "FA-00001" and van["book_value"] == "1200000.00"
    sched = van["schedule"]
    assert len(sched) == 60 and sched[0]["period_end"] == "2026-01-31" and sched[0]["amount"] == "20000.00"
    assert sched[-1]["book_value"] == "0.00"
    pc = asset(api, name="Office computer", category="Office equipment", asset_account_id=account_id(api, "1500"),
               cost="400000", method="reducing_balance", life_months=None, rate_percent="25",
               purchase_date="2026-03-01")
    assert [r["amount"] for r in pc["schedule"][:2]] == ["8333.33", "8159.72"]   # 25%/12 of what's left
    # Bad input
    r = api.post("/api/fixed-assets", json={**{k: van[k] for k in ("asset_account_id", "depreciation_account_id",
                                                                     "expense_account_id")},
                                           "name": "x", "purchase_date": "2026-01-01", "cost": "100", "salvage_value": "100",
                                           "life_months": 12})
    assert r.status_code == 400 and "salvage" in r.json()["detail"]


def test_depreciation_runs_undo_and_disposal(api):
    # The purchase is entered as usual (here a journal: the owner put the van into the business).
    api.post("/api/journal", json={"entry_date": "2026-01-15", "memo": "Van", "lines": [
        {"account_id": account_id(api, "1510"), "debit": "1200000"},
        {"account_id": account_id(api, "3000"), "credit": "1200000"}]})
    van = asset(api)
    due = api.get("/api/depreciation/due", params={"through": "2026-06-15"}).json()
    assert due["through"] == "2026-06-30" and due["total"] == "120000.00" and due["months"] == 6
    r = api.post("/api/depreciation/run", json={"through": "2026-06-15"})
    assert r.status_code == 200 and r.json() == {"runs": 6, "total": "120000.00"}
    books = tb(api)
    assert books["6900"] == D("120000") and books["1590"] == D("-120000")
    assert api.post("/api/depreciation/run", json={"through": "2026-06-30"}).status_code == 400  # nothing left
    # Undo the last month and post it again.
    assert api.post("/api/depreciation/undo").json()["period_end"] == "2026-06-30"
    assert tb(api)["6900"] == D("100000")
    api.post("/api/depreciation/run", json={"through": "2026-06-30"})
    # Cost can't change once depreciated; the name can.
    r = api.put(f"/api/fixed-assets/{van['id']}", json={**{k: van[k] for k in (
        "name", "category", "asset_account_id", "depreciation_account_id", "expense_account_id", "purchase_date",
        "method", "life_months")}, "cost": "1300000"})
    assert r.status_code == 400 and "can't change" in r.json()["detail"]
    r = api.put(f"/api/fixed-assets/{van['id']}", json={**{k: van[k] for k in (
        "category", "asset_account_id", "depreciation_account_id", "expense_account_id", "purchase_date", "method",
        "life_months", "cost")}, "name": "Toyota Hiace van (white)"})
    assert r.status_code == 200, r.text
    # Disposal in August needs July's depreciation first.
    bank = account_id(api, "1010")
    r = api.post(f"/api/fixed-assets/{van['id']}/dispose", json={"disposal_date": "2026-08-10", "proceeds": "1000000",
                                                                 "account_id": bank})
    assert r.status_code == 400 and "31 Jul 2026" in r.json()["detail"]
    api.post("/api/depreciation/run", json={"through": "2026-07-31"})
    r = api.post(f"/api/fixed-assets/{van['id']}/dispose", json={"disposal_date": "2026-08-10", "proceeds": "1000000",
                                                                 "account_id": bank})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disposed"
    books = tb(api)
    # Cost 1,200,000 out; depreciation 140,000 out; 1,000,000 in the bank; loss 60,000.
    assert books.get("1510", D(0)) == 0 and books.get("1590", D(0)) == 0
    assert books["1010"] == D("1000000") and books["4950"] == D("60000")
    assert api.get("/api/depreciation/due", params={"through": "2026-12-31"}).json()["total"] == "0"
    # Reports
    reg = api.get("/api/reports/run/fixed_asset_register", params={"as_of": "2026-07-31"}).json()
    tot = next(r["cells"] for r in reg["rows"] if r["cells"].get("number") == "Total")
    assert D(tot["cost"]) == D("1200000") and D(tot["depreciation"]) == D("140000")
    after = api.get("/api/reports/run/fixed_asset_register", params={"as_of": "2026-09-30"}).json()
    assert D(next(r["cells"] for r in after["rows"] if r["cells"].get("number") == "Total")["cost"]) == 0
    dep = api.get("/api/reports/run/depreciation_by_asset", params={"date_from": "2026-01-01", "date_to": "2026-12-31"}).json()
    assert D(next(r["cells"] for r in dep["rows"] if r["cells"].get("number") == "Total")["amount"]) == D("140000")


def test_asset_bought_before_the_app(api):
    old = asset(api, name="Delivery truck", purchase_date="2022-01-01", depreciation_start="2026-01-01",
                cost="3000000", life_months=120, opening_depreciation="1200000")
    assert old["accumulated"] == "1200000.00" and old["book_value"] == "1800000.00"
    assert old["schedule"][0]["amount"] == "25000.00"   # (3,000,000) / 120 a month
    assert len(old["schedule"]) == 72                    # 1,800,000 left at 25,000 a month


def level(p, rate, n):
    r = D(rate) / 100 / 12
    return (D(p) * r / (1 - (1 + r) ** -n)).quantize(D("0.01"))


def test_loan_received_paid_and_schedule(api):
    bank = account_id(api, "1010")
    body = {"name": "NCB business loan", "lender": "NCB", "liability_account_id": account_id(api, "2700"),
            "interest_account_id": account_id(api, "6950"), "principal": "2000000", "annual_rate": "12",
            "start_date": "2026-01-01", "first_payment_date": "2026-02-01", "term_months": 24,
            "received_into_account_id": bank}
    r = api.post("/api/loans", json=body)
    assert r.status_code == 201, r.text
    loan = r.json()
    assert loan["number"] == "LN-00001" and D(loan["payment_amount"]) == level(2000000, 12, 24)
    sched = loan["schedule"]
    assert len(sched) == 24 and sched[0]["interest"] == "20000.00" and sched[-1]["balance"] == "0.00"
    books = tb(api)
    assert books["1010"] == D("2000000") and books["2700"] == D("-2000000")
    # The first payment, worked out from the schedule.
    r = api.post(f"/api/loans/{loan['id']}/payments", json={"payment_date": "2026-02-01", "account_id": bank})
    assert r.status_code == 201, r.text
    loan = r.json()
    pmt = level(2000000, 12, 24)
    assert D(loan["balance"]) == D("2000000") - (pmt - D("20000")) and loan["next_payment"] == "2026-03-01"
    books = tb(api)
    assert books["6950"] == D("20000") and books["1010"] == D("2000000") - pmt
    # An extra 500,000 shortens the schedule.
    r = api.post(f"/api/loans/{loan['id']}/payments", json={"payment_date": "2026-02-15", "account_id": bank,
                                                            "amount": "500000", "interest": "0"})
    loan = r.json()
    assert len(loan["schedule"]) < 24 and loan["schedule"][-1]["balance"] == "0.00"
    # Voiding it puts it back.
    extra = loan["payments"][-1]["id"]
    loan = api.post(f"/api/loan-payments/{extra}/void", json={"reason": "entered twice"}).json()
    assert len(loan["schedule"]) == 24
    # Paying more than is owed.
    r = api.post(f"/api/loans/{loan['id']}/payments", json={"payment_date": "2026-03-01", "account_id": bank,
                                                            "amount": "9000000"})
    assert r.status_code == 400 and "more than is owed" in r.json()["detail"]
    # Reports and the cash-flow forecast.
    s = api.get("/api/reports/run/loans_summary", params={"as_of": "2026-03-31"}).json()
    row = next(r["cells"] for r in s["rows"] if r["cells"].get("number") == "LN-00001")
    assert D(row["owed"]) == D(loan["balance"]) and D(row["interest"]) == D("20000")
    ls = api.get("/api/reports/run/loan_schedule", params={"loan_id": loan["id"]}).json()
    assert ls["rows"][0]["cells"]["status"] == "Paid" and len(ls["rows"]) == 25


def test_existing_loan_and_forecast(api):
    today = date.today()
    body = {"name": "Vehicle loan", "lender": "JN Bank", "liability_account_id": account_id(api, "2700"),
            "interest_account_id": account_id(api, "6950"), "principal": "3000000", "opening_balance": "1200000",
            "annual_rate": "9", "start_date": "2024-01-01", "first_payment_date": (today + timedelta(days=10)).isoformat(),
            "term_months": 18}
    loan = api.post("/api/loans", json=body).json()
    assert loan["balance"] == "1200000.00" and len(loan["schedule"]) == 18
    assert "2700" not in tb(api)   # already in the books: nothing posted
    f = api.get("/api/reports/run/cash_flow_forecast", params={"as_of": today.isoformat()}).json()
    row = next(r["cells"] for r in f["rows"] if r["cells"].get("line") == "Loan payments")
    assert D(row["total"]) == -D(loan["payment_amount"]) * 3


def test_permissions(api):
    api.post("/api/users", json={"username": "clerk", "full_name": "Clerk", "password": "Secret123", "role": "sales",
                                 "must_change_password": False})
    h = {"Authorization": f"Bearer {login(api, 'clerk', 'Secret123').json()['token']}"}
    assert api.post("/api/depreciation/run", json={"through": "2026-01-31"}, headers=h).status_code == 403
    assert api.get("/api/loans", headers=h).status_code == 403
