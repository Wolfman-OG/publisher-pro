"""Stage 14a: job costing, budgets (with the year-end forecast) and the cash-flow forecast."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from tests.conftest import account_id, login


def rows(rep, col="job"):
    return {r["cells"].get(col): r["cells"] for r in rep["rows"]}


@pytest.fixture()
def shop(api):
    cust = api.post("/api/customers", json={"name": "Errol Flynn Marina"}).json()
    other = api.post("/api/customers", json={"name": "Rio Grande Rafting"}).json()
    vend = api.post("/api/vendors", json={"name": "Kingston Hardware Supply"}).json()
    item = api.post("/api/items", json={"code": "LAB", "name": "Labour", "kind": "service", "price": "5000"}).json()
    dock = api.post("/api/jobs", json={"customer_id": cust["id"], "name": "Dock Repairs", "estimated_income": "500000",
                                       "estimated_cost": "300000", "start_date": "2026-11-01"}).json()
    deck = api.post("/api/jobs", json={"customer_id": other["id"], "name": "Raft Deck"}).json()
    return {"cust": cust, "other": other, "vend": vend, "item": item, "dock": dock, "deck": deck}


def test_job_costing(api, shop):
    dock = shop["dock"]
    assert D(dock["estimated_income"]) == D("500000") and dock["start_date"] == "2026-11-01"
    # Income: an invoice for the job (GCT isn't income), less a credit note against it.
    inv = api.post("/api/invoices", json={"customer_id": shop["cust"]["id"], "job_id": dock["id"],
                                          "invoice_date": "2026-11-10",
                                          "lines": [{"item_id": shop["item"]["id"], "description": "Labour",
                                                     "quantity": "40", "unit_price": "5000"}]})
    assert inv.status_code == 201, inv.text
    cn = api.post("/api/credit-notes", json={"customer_id": shop["cust"]["id"], "invoice_id": inv.json()["id"],
                                             "credit_date": "2026-11-20",
                                             "lines": [{"item_id": shop["item"]["id"], "description": "Discount",
                                                        "quantity": "2", "unit_price": "5000"}]})
    assert cn.status_code == 201, cn.text
    # Costs: a bill with one line for the job and one not; a cheque for the job; a journal line.
    repairs = account_id(api, "6500")
    bill = api.post("/api/bills", json={"vendor_id": shop["vend"]["id"], "vendor_ref": "K1", "bill_date": "2026-11-12",
                                        "lines": [{"account_id": repairs, "description": "Decking", "unit_price": "80000",
                                                   "job_id": dock["id"]},
                                                  {"account_id": repairs, "description": "Shop", "unit_price": "5000"}]})
    assert bill.status_code == 201, bill.text
    assert [l["job_id"] for l in bill.json()["lines"]] == [dock["id"], None]
    chq = api.post("/api/expenses", json={"payee_name": "Hardware cash", "expense_date": "2026-11-13", "method": "cash",
                                          "lines": [{"account_id": repairs, "description": "Screws", "unit_price": "2000",
                                                     "job_id": dock["id"]}]})
    assert chq.status_code == 201, chq.text
    je = api.post("/api/journal", json={"entry_date": "2026-11-30", "memo": "Equipment use",
                                        "lines": [{"account_id": account_id(api, "6900"), "debit": "3000", "job_id": dock["id"]},
                                                  {"account_id": account_id(api, "3000"), "credit": "3000"}]})
    assert je.status_code == 201, je.text
    # Labour: 10 hours at 600, 2 overtime hours at 1.5.
    emp = api.post("/api/payroll/employees", json={"first_name": "Devon", "last_name": "Clarke", "pay_type": "hourly",
                                                   "hourly_rate": "600"}).json()
    t = api.post("/api/payroll/timesheets", json={"employee_id": emp["id"], "work_date": "2026-11-14", "hours": "10",
                                                  "overtime_hours": "2", "job_id": dock["id"]})
    assert t.status_code == 201, t.text
    sheets = api.get("/api/payroll/timesheets", params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    assert sheets[0]["job_name"] == "Dock Repairs"

    rep = api.get("/api/reports/run/job_profitability", params={"as_of": "2026-12-31"}).json()
    r = rows(rep)["Dock Repairs"]
    assert D(r["income"]) == D("190000.00")              # 200,000 less the 10,000 credit
    assert D(r["costs"]) == D("85000.00")                 # 80,000 + 2,000 + 3,000 (not the shop line)
    assert D(r["labour"]) == D("7800.00")                 # 10 x 600 + 2 x 600 x 1.5
    assert D(r["profit"]) == D("97200.00") and D(r["margin"]) == D("51.2")
    assert D(r["est_profit"]) == D("200000.00")
    assert D(rows(rep)["Raft Deck"]["income"]) == 0
    # Before the work, nothing.
    early = api.get("/api/reports/run/job_profitability", params={"as_of": "2026-11-01"}).json()
    assert D(rows(early)["Dock Repairs"]["income"]) == 0

    d = api.get("/api/reports/run/job_detail", params={"as_of": "2026-12-31", "job_id": dock["id"]}).json()
    docs = rows(d, "document")
    assert D(docs["Total income"]["amount"]) == D("190000.00") and D(docs["Total costs"]["amount"]) == D("85000.00")
    assert D(docs["Total labour"]["amount"]) == D("7800.00") and docs["Total labour"]["detail"] == "12 hours"
    assert D(docs["Profit"]["amount"]) == D("97200.00")
    assert docs["Cost so far, as a share of the estimate"]["detail"] == "30.9%"
    # Voiding the bill takes its cost off the job.
    api.post(f"/api/bills/{bill.json()['id']}/void", json={"reason": "wrong"})
    rep = api.get("/api/reports/run/job_profitability", params={"as_of": "2026-12-31"}).json()
    assert D(rows(rep)["Dock Repairs"]["costs"]) == D("5000.00")
    # A job that doesn't exist.
    bad = api.post("/api/bills", json={"vendor_id": shop["vend"]["id"], "bill_date": "2026-11-12",
                                       "lines": [{"account_id": repairs, "description": "x", "unit_price": "1",
                                                  "job_id": 9999}]})
    assert bad.status_code == 400 and "job" in bad.json()["detail"]


def test_budgets_and_year_end_forecast(api):
    sales, rent = account_id(api, "4000"), account_id(api, "6100")
    b = api.post("/api/budgets", json={"name": "2026 plan", "fiscal_year": 2026}).json()
    assert b["start"] == "2026-01-01" and b["end"] == "2026-12-31" and len(b["months"]) == 12
    r = api.put(f"/api/budgets/{b['id']}", json={"rows": [{"account_id": sales, "months": ["100000"] * 12},
                                                         {"account_id": rent, "months": ["30000"] * 12}]})
    assert r.status_code == 200, r.text
    assert r.json()["income"] == "1200000.00" and r.json()["profit"] == "840000.00"
    bad = api.put(f"/api/budgets/{b['id']}", json={"rows": [{"account_id": account_id(api, "1010"), "months": ["1"] * 12}]})
    assert bad.status_code == 400
    # Actuals: 250,000 of sales and 90,000 of rent in the first quarter.
    cash, equity = account_id(api, "1000"), account_id(api, "3000")
    api.post("/api/journal", json={"entry_date": "2026-02-15", "lines": [
        {"account_id": cash, "debit": "250000"}, {"account_id": sales, "credit": "250000"}]})
    api.post("/api/journal", json={"entry_date": "2026-03-01", "lines": [
        {"account_id": rent, "debit": "90000"}, {"account_id": cash, "credit": "90000"}]})
    rep = api.get("/api/reports/run/budget_vs_actual", params={"date_from": "2026-01-01", "date_to": "2026-03-31",
                                                               "budget_id": b["id"]}).json()
    acc = rows(rep, "account")
    s = acc["4000 Sales"]
    assert D(s["actual"]) == D("250000.00") and D(s["budget"]) == D("300000.00")
    assert D(s["difference"]) == D("-50000.00") and D(s["pct"]) == D("83.3")
    assert D(s["year_budget"]) == D("1200000.00") and D(s["forecast"]) == D("1150000.00")  # 250,000 + 9 x 100,000
    assert D(acc["Net profit"]["actual"]) == D("160000.00") and D(acc["Net profit"]["forecast"]) == D("790000.00")  # 1,150,000 - (90,000 + 9 x 30,000)
    # Part of a month gets its share of that month's budget (15 of 31 days of January).
    rep = api.get("/api/reports/run/budget_vs_actual", params={"date_from": "2026-01-01", "date_to": "2026-01-15"}).json()
    assert D(rows(rep, "account")["4000 Sales"]["budget"]) == D("48387.10")
    # Next year's budget from this year's actuals plus 10%.
    nb = api.post("/api/budgets", json={"name": "2027 plan", "fiscal_year": 2027, "copy_from": "last_year",
                                        "increase_percent": "10"}).json()
    g = {r["code"]: r for r in nb["rows"]}
    assert g["4000"]["months"][1] == "275000.00" and g["6100"]["months"][2] == "99000.00"
    assert g["4000"]["last_year"] == "250000.00"
    assert len(api.get("/api/budgets").json()) == 2
    assert api.delete(f"/api/budgets/{nb['id']}").status_code == 200


def test_budget_financial_year_not_january(api, database):
    from server.models import Company

    with database.session_factory() as db:
        db.query(Company).first().fiscal_year_start_month = 4
        db.commit()
    b = api.post("/api/budgets", json={"name": "FY 2026/27", "fiscal_year": 2026}).json()
    assert b["start"] == "2026-04-01" and b["end"] == "2027-03-31" and b["months"][0] == "Apr 2026"


def test_cash_flow_forecast(api, shop):
    today = date.today()
    item = shop["item"]
    lines = [{"item_id": item["id"], "description": "Labour", "quantity": "1", "unit_price": "10000"}]
    # Overdue (first week) and due in about three weeks.
    api.post("/api/invoices", json={"customer_id": shop["cust"]["id"], "invoice_date": (today - timedelta(days=60)).isoformat(),
                                    "due_date": (today - timedelta(days=30)).isoformat(), "lines": lines})
    api.post("/api/invoices", json={"customer_id": shop["other"]["id"], "invoice_date": today.isoformat(),
                                    "due_date": (today + timedelta(days=20)).isoformat(), "lines": lines})
    api.post("/api/bills", json={"vendor_id": shop["vend"]["id"], "bill_date": today.isoformat(),
                                 "due_date": (today + timedelta(days=10)).isoformat(),
                                 "lines": [{"account_id": account_id(api, "6500"), "description": "Parts",
                                            "unit_price": "4000"}]})
    r = api.post("/api/recurring", json={"name": "Monthly service", "customer_id": shop["cust"]["id"],
                                         "frequency": "monthly", "next_date": (today + timedelta(days=5)).isoformat(),
                                         "lines": lines})
    assert r.status_code == 201, r.text
    rep = api.get("/api/reports/run/cash_flow_forecast", params={"as_of": today.isoformat()}).json()
    assert len(rep["columns"]) == 15
    lines_by = rows(rep, "line")
    inv = lines_by["Customers' invoices"]
    assert D(inv["w0"]) == D("11500.00") and D(inv["total"]) == D("23000.00")
    rec = lines_by["Recurring invoices"]
    assert D(rec["w0"]) == D("11500.00") and D(rec["total"]) == D("11500.00") * 3
    bills = lines_by["Suppliers' bills"]
    assert D(bills["w1"]) == D("-4600.00")
    net = lines_by["Net cash flow"]
    assert D(net["total"]) == D("23000.00") + D("34500.00") - D("4600.00")
    end = lines_by["Cash at the end of the week"]
    assert D(end["w12"]) == D(net["total"])          # no cash at the start


def test_permissions_and_report_centre(api):
    r = api.post("/api/users", json={"username": "clerk", "full_name": "Clerk", "password": "Secret123",
                                     "role": "sales", "must_change_password": False})
    token = login(api, "clerk", "Secret123").json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert api.post("/api/budgets", json={"name": "x", "fiscal_year": 2026}, headers=h).status_code == 403
    keys = {r["key"]: r for r in api.get("/api/reports").json()}
    assert {"job_profitability", "job_detail", "budget_vs_actual", "cash_flow_forecast"} <= set(keys)
    assert keys["job_detail"]["params"] == ["as_of", "job"] and keys["budget_vs_actual"]["category"] == "Planning"
    assert api.get("/api/reports/run/budget_vs_actual").status_code == 400   # no budget yet
