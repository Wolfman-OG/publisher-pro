"""Stage 10: reports agree with the ledger and with each other, and export."""

import io
from decimal import Decimal

import pytest


def acct(api, code):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == code)


def run(api, key, **params):
    r = api.get(f"/api/reports/run/{key}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def row(rep, name):
    return next(r["cells"] for r in rep["rows"] if r["cells"].get("name") == name)


def D(v):
    return Decimal(v) if v not in (None, "") else Decimal("0")


@pytest.fixture()
def books(api):
    """A small year of trading."""
    bank, cash, capital = acct(api, "1010"), acct(api, "1000"), acct(api, "3000")
    expense = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "expense")
    api.post("/api/banking/deposits", json={"account_id": bank, "deposit_date": "2025-06-01", "lines": [
        {"account_id": capital, "amount": "100000"}]})
    cust = api.post("/api/customers", json={"name": "Negril Builders"}).json()
    other = api.post("/api/customers", json={"name": "Cash Sales"}).json()
    vendor = api.post("/api/vendors", json={"name": "Carib Cement"}).json()
    item = api.post("/api/items", json={"code": "CEM", "name": "Cement", "price": "1500", "cost": "800",
                                        "track_stock": True}).json()
    # Last year: one sale of a service (profit 20,000 carried into retained earnings).
    api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": "2025-11-10", "lines": [
        {"description": "Consulting", "quantity": "1", "unit_price": "20000"}]})
    # This year.
    api.post("/api/bills", json={"vendor_id": vendor["id"], "bill_date": "2026-11-02", "lines": [
        {"item_id": item["id"], "description": "Cement", "quantity": "100", "unit_price": "800"}]})  # 80,000 + 12,000 GCT
    inv = api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": "2026-11-15", "lines": [
        {"item_id": item["id"], "description": "Cement", "quantity": "40", "unit_price": "1500"}]}).json()  # 60,000
    api.post("/api/sales-receipts", json={"customer_id": other["id"], "receipt_date": "2026-12-03", "method": "cash",
                                          "lines": [{"item_id": item["id"], "description": "Cement", "quantity": "10",
                                                     "unit_price": "1500"}]})  # 15,000
    api.post("/api/credit-notes", json={"customer_id": cust["id"], "credit_date": "2026-12-05", "invoice_id": inv["id"],
                                        "lines": [{"item_id": item["id"], "description": "Returned", "quantity": "2",
                                                   "unit_price": "1500"}]})  # -3,000, 2 back in stock
    api.post("/api/expenses", json={"payee_name": "JPS", "expense_date": "2026-12-10", "method": "bank_transfer",
                                    "lines": [{"account_id": expense["id"], "description": "Electricity",
                                               "quantity": "1", "unit_price": "10000"}]})  # 10,000 + 1,500 GCT
    return {"bank": bank, "cash": cash, "expense": expense, "item": item, "cust": cust}


def test_report_list(api):
    reps = api.get("/api/reports").json()
    cats = [r["category"] for r in reps]
    assert cats == sorted(cats, key=["Financial", "Sales", "Purchases", "Inventory", "Tax", "Payroll", "Planning", "Assets and loans", "Mileage"].index)
    assert {"profit_and_loss", "balance_sheet", "gct_summary", "sales_by_item", "stock_valuation"} <= {r["key"] for r in reps}


def test_profit_and_loss(api, books):
    pl = run(api, "profit_and_loss", date_from="2026-01-01", date_to="2026-12-31", compare="previous_year")
    # Sales 60,000 + 15,000 - 3,000 = 72,000; cost 48 sold x 800 - 2 returned = 38,400; electricity 10,000.
    assert D(row(pl, "4000  Sales")["amount"]) == Decimal("72000.00")
    assert D(row(pl, "Total cost of sales")["amount"]) == Decimal("38400.00")
    assert D(row(pl, "Gross profit")["amount"]) == Decimal("33600.00")
    net = row(pl, "Net profit")
    assert D(net["amount"]) == Decimal("23600.00") and D(net["compare"]) == Decimal("20000.00")
    assert Decimal(net["change"]).quantize(Decimal("0.1")) == Decimal("18.0")
    assert [c["label"] for c in pl["columns"]][1:3] == ["01 Jan 2026 to 31 Dec 2026", "01 Jan 2025 to 31 Dec 2025"]


def test_balance_sheet_balances(api, books):
    bs = run(api, "balance_sheet", as_of="2026-12-31")
    assets = D(row(bs, "Total assets")["amount"])
    assert assets == D(row(bs, "Total liabilities and equity")["amount"])
    assert not bs["notes"]
    assert D(row(bs, "Retained earnings")["amount"]) == Decimal("20000.00")       # last year's profit
    assert D(row(bs, "Net income since 01 Jan 2026")["amount"]) == Decimal("23600.00")
    assert D(row(bs, "1200  Inventory")["amount"]) == Decimal("41600.00")         # 52 left x 800


def test_cash_flow_and_trial_balance(api, books):
    cf = run(api, "cash_flow", date_from="2026-01-01", date_to="2026-12-31")
    reg_bank = api.get(f"/api/banking/register/{books['bank']}").json()["closing_balance"]
    reg_cash = api.get(f"/api/banking/register/{books['cash']}").json()["closing_balance"]
    assert D(row(cf, "Cash at the end")["amount"]) == D(reg_bank) + D(reg_cash)
    assert not cf["notes"]
    tb = run(api, "trial_balance", as_of="2026-12-31")
    total = tb["rows"][-1]["cells"]
    assert total["debit"] == total["credit"]


def test_general_ledger(api, books):
    gl = run(api, "general_ledger", date_from="2026-01-01", date_to="2026-12-31", account_id=books["bank"])
    assert gl["rows"][0]["cells"]["document"] == "1010  Bank - Chequing Account"
    assert gl["rows"][1]["cells"]["balance"] == "100000.00"                          # opening
    reg = api.get(f"/api/banking/register/{books['bank']}").json()["closing_balance"]
    assert gl["rows"][-1]["cells"]["balance"] == reg
    whole = run(api, "general_ledger", date_from="2026-01-01", date_to="2026-12-31")
    assert sum(1 for r in whole["rows"] if r["style"] == "section") >= 6


def test_sales_reports(api, books):
    by_c = run(api, "sales_by_customer", date_from="2026-01-01", date_to="2026-12-31")
    assert D(by_c["rows"][-1]["cells"]["net"]) == Decimal("72000.00")
    assert D(row(by_c, "Negril Builders")["net"]) == Decimal("57000.00")
    by_i = run(api, "sales_by_item", date_from="2026-01-01", date_to="2026-12-31")
    cem = row(by_i, "Cement")
    assert D(cem["qty"]) == Decimal("48") and D(cem["cost"]) == Decimal("38400.00")
    assert D(cem["margin"]) == Decimal("33600.00")
    age = run(api, "ar_ageing", as_of="2026-12-31")
    assert D(age["rows"][-1]["cells"]["total"]) > 0


def test_purchase_inventory_and_gct_reports(api, books):
    pv = run(api, "purchases_by_vendor", date_from="2026-01-01", date_to="2026-12-31")
    assert D(row(pv, "Carib Cement")["net"]) == Decimal("80000.00") and D(row(pv, "JPS")["gct"]) == Decimal("1500.00")
    ap = run(api, "ap_ageing", as_of="2026-12-31")
    assert D(ap["rows"][-1]["cells"]["total"]) == Decimal("92000.00")
    sv = run(api, "stock_valuation", as_of="2026-12-31")
    stock = api.get("/api/inventory/stock").json()
    assert sv["rows"][-1]["cells"]["value"] == stock["ledger_balance"] == "41600.00"
    assert D(run(api, "stock_valuation", as_of="2026-11-10")["rows"][-1]["cells"]["value"]) == Decimal("80000.00")
    mv = run(api, "stock_movement", date_from="2026-12-01", date_to="2026-12-31")
    c = mv["rows"][0]["cells"]
    assert (D(c["opening"]), D(c["in"]), D(c["out"]), D(c["closing"])) == (Decimal(60), Decimal(2), Decimal(10), Decimal(52))
    g = run(api, "gct_summary", date_from="2026-01-01", date_to="2026-12-31")
    out_tax = D(row(g, "Total sales (output tax)")["gct"])
    in_tax = D(row(g, "Total purchases (input tax)")["gct"])
    assert out_tax == Decimal("10800.00") and in_tax == Decimal("13500.00")
    assert D(row(g, "GCT refund due from TAJ")["gct"]) == Decimal("2700.00")
    assert len(g["notes"]) == 1   # only the reminder to check against TAJ's form; the ledger agrees
    detail = run(api, "gct_detail", date_from="2026-01-01", date_to="2026-12-31")
    assert sum(1 for r in detail["rows"] if r["style"] == "normal") == 5


def test_exports(api, books):
    params = {"date_from": "2026-01-01", "date_to": "2026-12-31"}
    pdf = api.get("/api/reports/export/profit_and_loss.pdf", params=params)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xl = api.get("/api/reports/export/profit_and_loss.xlsx", params=params)
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(xl.content)).active
    assert ws["A2"].value == "Profit and Loss"
    values = [ws.cell(r, 1).value for r in range(1, ws.max_row + 1)]
    net_row = values.index("Net profit") + 1
    assert ws.cell(net_row, 2).value == 23600.0 and ws.cell(net_row, 2).number_format.startswith("#,##0.00")
    csv = api.get("/api/reports/export/gct_summary.csv", params=params).content.decode("utf-8-sig")
    assert "GCT refund due from TAJ" in csv
    wide = api.get("/api/reports/export/ar_ageing.pdf", params={"as_of": "2026-12-31"})
    assert wide.content.startswith(b"%PDF")
    assert api.get("/api/reports/export/profit_and_loss.doc").status_code == 404
    assert api.get("/api/reports/run/nope").status_code == 404
