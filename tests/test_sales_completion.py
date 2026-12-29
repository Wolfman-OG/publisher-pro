"""Stage 7: jobs, sales orders, part-invoicing, sales receipts, credit notes,
customer credits and refunds, statements, price levels, recurring invoices."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.conftest import account_id, tax_code_id


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"], "ledger out of balance"
    return {r["code"]: Decimal(r["debit"]) - Decimal(r["credit"]) for r in data["rows"]}


@pytest.fixture()
def shop(api):
    cust = api.post("/api/customers", json={"name": "Treasure Beach Villas", "terms_days": 30}).json()
    other = api.post("/api/customers", json={"name": "Port Royal Cafe"}).json()
    cement = api.post("/api/items", json={"code": "CEM", "name": "Cement bag", "price": "1000"}).json()
    labour = api.post("/api/items", json={"code": "LAB", "name": "Labour per day", "price": "8000",
                                          "kind": "service"}).json()
    return {"cust": cust, "other": other, "cement": cement, "labour": labour}


def balance(api, customer_id):
    return Decimal(api.get(f"/api/customers/{customer_id}").json()["balance"])


def test_jobs(api, shop):
    c = shop["cust"]
    job = api.post("/api/jobs", json={"customer_id": c["id"], "name": "Villa 3 roof"}).json()
    inv = api.post("/api/invoices", json={"customer_id": c["id"], "job_id": job["id"], "invoice_date": "2026-12-01",
                                          "lines": [{"item_id": shop["labour"]["id"], "description": "Labour",
                                                     "quantity": "2", "unit_price": "8000"}]})
    assert inv.status_code == 201 and inv.json()["job_id"] == job["id"]
    jobs = api.get("/api/jobs", params={"customer_id": c["id"]}).json()
    assert jobs[0]["invoiced"] == "18400.00"  # 16,000 + 15% GCT
    wrong = api.post("/api/invoices", json={"customer_id": shop["other"]["id"], "job_id": job["id"],
                                            "invoice_date": "2026-12-01",
                                            "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]})
    assert wrong.status_code == 400 and "another customer" in wrong.json()["detail"]


def test_sales_order_invoiced_in_parts(api, shop):
    c = shop["cust"]
    so = api.post("/api/sales-orders", json={"customer_id": c["id"], "order_date": "2026-12-01", "lines": [
        {"item_id": shop["cement"]["id"], "description": "Cement", "quantity": "100", "unit_price": "1000"},
        {"item_id": shop["labour"]["id"], "description": "Labour", "quantity": "5", "unit_price": "8000"}]}).json()
    assert so["number"] == "SO-00001" and so["status"] == "open"
    assert tb(api) == {}  # orders don't post
    line_ids = [l["line_id"] for l in api.get(f"/api/sources/sales_order/{so['id']}/lines").json()]

    first = api.post("/api/invoices/from-source", json={"source_type": "sales_order", "source_id": so["id"],
                                                        "invoice_date": "2026-12-05",
                                                        "lines": [{"line_id": line_ids[0], "quantity": "40"}]})
    assert first.status_code == 201, first.text
    assert first.json()["subtotal"] == "40000.00" and first.json()["sales_order_id"] == so["id"]
    assert api.get(f"/api/sales-orders/{so['id']}").json()["status"] == "partial"
    left = api.get(f"/api/sources/sales_order/{so['id']}/lines").json()
    assert left[0]["remaining"] == "60.0000"
    too_many = api.post("/api/invoices/from-source", json={"source_type": "sales_order", "source_id": so["id"],
                                                           "lines": [{"line_id": line_ids[0], "quantity": "61"}]})
    assert too_many.status_code == 400 and "only 60 left" in too_many.json()["detail"]

    rest = api.post("/api/invoices/from-source", json={"source_type": "sales_order", "source_id": so["id"]})
    assert rest.json()["subtotal"] == "100000.00"  # 60 x 1,000 + 5 x 8,000
    assert api.get(f"/api/sales-orders/{so['id']}").json()["status"] == "closed"

    # Voiding an invoice gives its quantities back.
    api.post(f"/api/invoices/{rest.json()['id']}/void", json={"reason": "redo"})
    assert api.get(f"/api/sales-orders/{so['id']}").json()["status"] == "partial"
    assert api.get(f"/api/sources/sales_order/{so['id']}/lines").json()[0]["remaining"] == "60.0000"
    assert api.post(f"/api/sales-orders/{so['id']}/cancel").json()["status"] == "cancelled"
    tb(api)


def test_progress_billing_from_estimate(api, shop):
    c = shop["cust"]
    est = api.post("/api/estimates", json={"customer_id": c["id"], "estimate_date": "2026-12-01", "lines": [
        {"item_id": shop["labour"]["id"], "description": "Build wall", "quantity": "10", "unit_price": "8000"}]}).json()
    deposit = api.post("/api/invoices/from-source", json={"source_type": "estimate", "source_id": est["id"],
                                                          "percent": "30"}).json()
    assert deposit["subtotal"] == "24000.00"
    assert api.get(f"/api/estimates/{est['id']}").json()["status"] == "accepted"
    final = api.post(f"/api/estimates/{est['id']}/invoice", json={}).json()  # the remaining 70%
    assert final["subtotal"] == "56000.00"
    assert api.get(f"/api/estimates/{est['id']}").json()["status"] == "converted"


def test_estimate_to_sales_order(api, shop):
    est = api.post("/api/estimates", json={"customer_id": shop["cust"]["id"], "estimate_date": "2026-12-01",
                                           "lines": [{"description": "Gate", "quantity": "1", "unit_price": "50000"}]}).json()
    so = api.post(f"/api/estimates/{est['id']}/sales-order").json()
    assert so["estimate_id"] == est["id"] and so["total"] == est["total"]
    assert api.get(f"/api/estimates/{est['id']}").json()["status"] == "converted"


def test_sales_receipt(api, shop):
    r = api.post("/api/sales-receipts", json={"customer_id": shop["other"]["id"], "receipt_date": "2026-12-03",
                                              "method": "cash", "lines": [
            {"item_id": shop["cement"]["id"], "description": "Cement", "quantity": "3", "unit_price": "1000"}]})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["number"] == "SR-00001" and body["total"] == "3450.00"
    books = tb(api)
    assert books["1000"] == Decimal("3450.00") and books["4000"] == Decimal("-3000.00")
    assert books["2100"] == Decimal("-450.00") and "1100" not in books  # never in receivables
    api.post(f"/api/sales-receipts/{body['id']}/void", json={"reason": "wrong"})
    assert tb(api) == {}


def test_credit_notes_credits_and_refunds(api, shop):
    c = shop["cust"]
    inv = api.post("/api/invoices", json={"customer_id": c["id"], "invoice_date": "2026-12-01", "lines": [
        {"item_id": shop["cement"]["id"], "description": "Cement", "quantity": "10", "unit_price": "1000"}]}).json()
    assert balance(api, c["id"]) == Decimal("11500.00")

    # Two bags returned: credit note against the invoice, applied to it at once.
    cn = api.post("/api/credit-notes", json={"customer_id": c["id"], "credit_date": "2026-12-04",
                                             "invoice_id": inv["id"], "memo": "2 bags returned", "lines": [
            {"item_id": shop["cement"]["id"], "description": "Cement returned", "quantity": "2",
             "unit_price": "1000"}]}).json()
    assert cn["number"] == "CN-00001" and cn["total"] == "2300.00" and cn["unused"] == "0.00"
    assert api.get(f"/api/invoices/{inv['id']}").json()["balance"] == "9200.00"
    assert balance(api, c["id"]) == Decimal("9200.00")
    books = tb(api)
    assert books["4000"] == Decimal("-8000.00") and books["2100"] == Decimal("-1200.00")
    assert api.post(f"/api/credit-notes/{cn['id']}/void", json={"reason": "x"}).status_code == 400  # used

    # Overpayment: the extra stays as a credit, which can pay a later invoice or be refunded.
    api.post("/api/payments", json={"customer_id": c["id"], "payment_date": "2026-12-10", "amount": "12000",
                                    "method": "cheque", "allocations": [{"invoice_id": inv["id"], "amount": "9200"}]})
    assert balance(api, c["id"]) == Decimal("-2800.00")  # in credit
    credits = api.get(f"/api/customers/{c['id']}/credits").json()
    assert [(x["source_type"], x["amount"]) for x in credits] == [("payment", "2800.00")]
    inv2 = api.post("/api/invoices", json={"customer_id": c["id"], "invoice_date": "2026-12-12", "lines": [
        {"description": "Delivery", "quantity": "1", "unit_price": "2000"}]}).json()
    api.post(f"/api/customers/{c['id']}/apply-credit", json={"source_type": "payment", "source_id": credits[0]["source_id"],
                                                             "invoice_id": inv2["id"], "amount": "2300"})
    assert api.get(f"/api/invoices/{inv2['id']}").json()["status"] == "paid"
    left = api.get(f"/api/customers/{c['id']}/credits").json()
    assert left[0]["amount"] == "500.00"
    bad = api.post("/api/refunds", json={"customer_id": c["id"], "source_type": "payment",
                                         "source_id": left[0]["source_id"], "amount": "600",
                                         "refund_date": "2026-12-15", "method": "cash"})
    assert bad.status_code == 400 and "up to 500.00" in bad.json()["detail"]
    ok = api.post("/api/refunds", json={"customer_id": c["id"], "source_type": "payment",
                                        "source_id": left[0]["source_id"], "amount": "500",
                                        "refund_date": "2026-12-15", "method": "cash"})
    assert ok.status_code == 201 and ok.json()["number"] == "RF-00001"
    assert balance(api, c["id"]) == Decimal("0.00")
    assert api.get(f"/api/customers/{c['id']}/credits").json() == []
    books = tb(api)
    assert "1100" not in books  # receivables fully cleared
    assert books["1010"] + books.get("1000", 0) == Decimal("11500.00")  # 12,000 in, 500 refunded

    # Statement for the month.
    st = api.get(f"/api/customers/{c['id']}/statement", params={"date_from": "2026-12-01",
                                                               "date_to": "2026-12-31"}).json()
    assert st["opening_balance"] == "0.00" and st["closing_balance"] == "0.00"
    kinds = [(r["type"], r["number"]) for r in st["rows"]]
    assert kinds[:3] == [("Invoice", inv["number"]), ("Credit note", "CN-00001"), ("Payment", "PMT-00001")]
    assert ("Refund", "RF-00001") in kinds
    pdf = api.get(f"/api/customers/{c['id']}/statement/pdf", params={"date_from": "2026-12-01", "date_to": "2026-12-31"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_statement_opening_balance_and_ageing(api, shop):
    c = shop["cust"]
    for d in ("2026-08-01", "2026-11-20"):
        api.post("/api/invoices", json={"customer_id": c["id"], "invoice_date": d, "lines": [
            {"description": "Work", "quantity": "1", "unit_price": "1000"}]})
    st = api.get(f"/api/customers/{c['id']}/statement", params={"date_from": "2026-11-01",
                                                               "date_to": "2026-12-31"}).json()
    assert st["opening_balance"] == "1150.00" and st["closing_balance"] == "2300.00"
    assert st["ageing"]["over 90"] == "1150.00" and st["ageing"]["1-30"] == "1150.00"


def test_price_levels(api, shop):
    lv = api.post("/api/price-levels", json={"name": "Wholesale", "percent": "-10",
                                             "items": [{"item_id": shop["labour"]["id"], "price": "7000"}]}).json()
    c = shop["cust"]
    api.put(f"/api/customers/{c['id']}", json={**c, "price_level_id": lv["id"]})
    prices = api.get(f"/api/customers/{c['id']}/prices").json()
    assert prices[str(shop["cement"]["id"])] == "900.00"   # 10% off
    assert prices[str(shop["labour"]["id"])] == "7000.0000"  # fixed price
    assert api.get(f"/api/customers/{shop['other']['id']}/prices").json()[str(shop["cement"]["id"])] == "1000.0000"
    assert api.post("/api/price-levels", json={"name": "wholesale"}).status_code == 400


def test_recurring_invoices(api, shop):
    c = shop["cust"]
    start = date.today() - timedelta(days=65)
    t = api.post("/api/recurring", json={"name": "Monthly maintenance", "customer_id": c["id"],
                                         "frequency": "monthly", "next_date": start.isoformat(),
                                         "lines": [{"description": "Pool maintenance", "quantity": "1",
                                                    "unit_price": "10000"}]}).json()
    posted = api.post("/api/recurring/run").json()["posted"]
    assert len(posted) == 3  # each missed month, oldest first
    assert api.post("/api/recurring/run").json()["posted"] == []  # not twice
    after = api.get("/api/recurring").json()[0]
    assert date.fromisoformat(after["next_date"]) > date.today()
    assert balance(api, c["id"]) == Decimal("34500.00")
    auto = [e for e in api.get("/api/audit", params={"search": "Recurring invoice"}).json()
            if e["username"] == "(automatic)"]
    assert len(auto) == 3

    # An end date stops it.
    t2 = api.post("/api/recurring", json={"name": "Two weeks only", "customer_id": c["id"], "frequency": "weekly",
                                          "next_date": (date.today() - timedelta(days=20)).isoformat(),
                                          "end_date": (date.today() - timedelta(days=10)).isoformat(),
                                          "lines": [{"description": "x", "quantity": "1", "unit_price": "100"}]}).json()
    assert len(api.post("/api/recurring/run").json()["posted"]) == 2
    assert next(r for r in api.get("/api/recurring").json() if r["id"] == t2["id"])["is_active"] is False
    tb(api)


def test_sales_clerk_permissions(api, shop):
    api.post("/api/users", json={"username": "sam", "full_name": "Sam", "role": "sales", "password": "Temp1234x"})
    viewer = api.post("/api/users", json={"username": "vic", "full_name": "Vic", "role": "viewer",
                                          "password": "Temp1234x"})
    from tests.conftest import login

    h = {"Authorization": f"Bearer {login(api, 'vic', 'Temp1234x').json()['token']}"}
    r = api.post("/api/sales-receipts", headers=h, json={"customer_id": shop["cust"]["id"], "receipt_date": "2026-12-03",
                                                         "method": "cash", "lines": [{"description": "x",
                                                                                      "quantity": "1", "unit_price": "1"}]})
    assert r.status_code == 403
    assert api.get("/api/credit-notes", headers=h).status_code == 200


def test_printed_copies(api, shop):
    c = shop["cust"]
    line = [{"description": "Cement", "quantity": "1", "unit_price": "1000"}]
    so = api.post("/api/sales-orders", json={"customer_id": c["id"], "order_date": "2026-12-01", "lines": line}).json()
    sr = api.post("/api/sales-receipts", json={"customer_id": c["id"], "receipt_date": "2026-12-01", "method": "card",
                                               "lines": line}).json()
    cn = api.post("/api/credit-notes", json={"customer_id": c["id"], "credit_date": "2026-12-01", "lines": line}).json()
    for path in (f"sales-orders/{so['id']}", f"sales-receipts/{sr['id']}", f"credit-notes/{cn['id']}"):
        r = api.get(f"/api/{path}/pdf")
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), path
    assert api.get("/api/jobs/1/pdf").status_code in (404, 422)
