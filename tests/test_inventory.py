"""Stage 9: stock tracking, average cost, cost of goods sold, returns, voids,
adjustments and counts, reorder alerts."""

from decimal import Decimal

import pytest

from tests.conftest import login


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"], "ledger out of balance"
    return {r["code"]: Decimal(r["debit"]) - Decimal(r["credit"]) for r in data["rows"]}


def acct(api, code):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == code)


def stock(api, item_id):
    """Item's stock, after checking stock value = Inventory account."""
    data = api.get("/api/inventory/stock").json()
    assert data["total_value"] == data["ledger_balance"], (data["total_value"], data["ledger_balance"])
    return next(r for r in data["rows"] if r["item_id"] == item_id)


@pytest.fixture()
def shop(api):
    vendor = api.post("/api/vendors", json={"name": "Carib Cement"}).json()
    cust = api.post("/api/customers", json={"name": "Builder Bob"}).json()
    item = api.post("/api/items", json={"code": "CEM", "name": "Cement bag", "price": "1500", "cost": "800",
                                        "track_stock": True, "reorder_point": "20", "reorder_qty": "100",
                                        "preferred_vendor_id": vendor["id"]}).json()
    return {"vendor": vendor, "cust": cust, "item": item}


def opening(api, item_id, qty, cost, date="2026-11-30"):
    r = api.post("/api/inventory/adjustments", json={"adjustment_date": date, "account_id": acct(api, "3000"),
                                                     "reason": "Opening stock",
                                                     "lines": [{"item_id": item_id, "change": qty, "unit_cost": cost}]})
    assert r.status_code == 201, r.text
    return r.json()


def sell(api, cust_id, item_id, qty, date="2026-12-10", price="1500"):
    r = api.post("/api/invoices", json={"customer_id": cust_id, "invoice_date": date, "lines": [
        {"item_id": item_id, "description": "Cement", "quantity": qty, "unit_price": price}]})
    assert r.status_code == 201, r.text
    return r.json()


def buy(api, vendor_id, item_id, qty, cost, date="2026-12-05", **kw):
    r = api.post("/api/bills", json={"vendor_id": vendor_id, "bill_date": date, "lines": [
        {"item_id": item_id, "description": "Cement", "quantity": qty, "unit_price": cost, **kw}]})
    assert r.status_code == 201, r.text
    return r.json()


def test_tracking_rules(api, shop):
    svc = api.post("/api/items", json={"code": "LAB", "name": "Labour", "kind": "service", "price": "1",
                                       "track_stock": True})
    assert svc.status_code == 400 and "Only products" in svc.json()["detail"]
    item = shop["item"]
    assert item["track_stock"] is True and Decimal(item["quantity_on_hand"]) == 0
    opening(api, item["id"], "10", "500")
    off = api.put(f"/api/items/{item['id']}", json={**item, "track_stock": False})
    assert off.status_code == 400 and "Adjust the stock to zero" in off.json()["detail"]
    bad = api.put(f"/api/items/{item['id']}", json={**item, "expense_account_id": acct(api, "1200")})
    assert bad.status_code == 400 and "cost of sales" in bad.json()["detail"]


def test_average_cost_through_buying_and_selling(api, shop):
    item, v, c = shop["item"], shop["vendor"], shop["cust"]
    opening(api, item["id"], "100", "500")
    s = stock(api, item["id"])
    assert s["on_hand"] == "100.0000" and s["value"] == "50000.00" and s["average_cost"] == "500.0000"
    books = tb(api)
    assert books["1200"] == Decimal("50000.00") and books["3000"] == Decimal("-50000.00")

    # Buying 50 at 800 moves the average to 600; the bill goes to Inventory even if another account is chosen.
    expense = next(a["id"] for a in api.get("/api/accounts").json() if a["subtype"] == "expense")
    buy(api, v["id"], item["id"], "50", "800", account_id=expense)
    s = stock(api, item["id"])
    assert s["on_hand"] == "150.0000" and s["value"] == "90000.00" and s["average_cost"] == "600.0000"
    assert tb(api)["1200"] == Decimal("90000.00")

    # Selling 30 posts 18,000 cost of goods inside the invoice's own entry.
    inv = sell(api, c["id"], item["id"], "30")
    books = tb(api)
    assert books["5000"] == Decimal("18000.00") and books["1200"] == Decimal("72000.00")
    assert books["4000"] == Decimal("-45000.00")
    s = stock(api, item["id"])
    assert s["on_hand"] == "120.0000" and s["average_cost"] == "600.0000"

    # Voiding the invoice puts the stock back exactly.
    api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "wrong"})
    s = stock(api, item["id"])
    assert s["on_hand"] == "150.0000" and s["value"] == "90000.00"
    assert tb(api).get("5000") is None

    hist = api.get(f"/api/inventory/items/{item['id']}/moves").json()
    assert [(m["type"], m["quantity"], m["value"]) for m in hist["moves"]] == [
        ("Adjustment", "100.0000", "50000.00"), ("Bill", "50.0000", "40000.00")]


def test_selling_everything_leaves_no_cents(api, shop):
    item, v, c = shop["item"], shop["vendor"], shop["cust"]
    api.post("/api/bills", json={"vendor_id": v["id"], "bill_date": "2026-12-01", "lines": [
        {"item_id": item["id"], "description": "x", "quantity": "3", "unit_price": "33.3333"}]})
    s = stock(api, item["id"])
    assert s["value"] == "100.00"
    sell(api, c["id"], item["id"], "1")
    assert stock(api, item["id"])["value"] == "66.67"
    sell(api, c["id"], item["id"], "2")
    s = stock(api, item["id"])
    assert s["on_hand"] == "0.0000" and s["value"] == "0.00"
    assert tb(api)["5000"] == Decimal("100.00")


def test_negative_stock_and_sales_receipt(api, shop):
    item, v, c = shop["item"], shop["vendor"], shop["cust"]
    opening(api, item["id"], "5", "500")
    r = api.post("/api/sales-receipts", json={"customer_id": c["id"], "receipt_date": "2026-12-03", "method": "cash",
                                              "lines": [{"item_id": item["id"], "description": "x", "quantity": "8",
                                                         "unit_price": "1500"}]})
    assert r.status_code == 201
    s = stock(api, item["id"])
    assert s["on_hand"] == "-3.0000" and s["value"] == "-1500.00"   # 3 short, costed at the last average
    assert tb(api)["5000"] == Decimal("4000.00")
    buy(api, v["id"], item["id"], "10", "600")
    s = stock(api, item["id"])
    assert s["on_hand"] == "7.0000" and s["value"] == "4500.00"
    api.post(f"/api/sales-receipts/{r.json()['id']}/void", json={"reason": "x"})
    assert stock(api, item["id"])["on_hand"] == "15.0000"


def test_credit_note_returns_at_original_cost(api, shop):
    item, v, c = shop["item"], shop["vendor"], shop["cust"]
    opening(api, item["id"], "10", "500")
    inv = sell(api, c["id"], item["id"], "4")          # out at 500
    buy(api, v["id"], item["id"], "6", "1000")         # average now (3000 + 6000) / 12 = 750
    cn = api.post("/api/credit-notes", json={"customer_id": c["id"], "credit_date": "2026-12-12",
                                             "invoice_id": inv["id"], "lines": [
            {"item_id": item["id"], "description": "Returned", "quantity": "2", "unit_price": "1500"}]})
    assert cn.status_code == 201, cn.text
    s = stock(api, item["id"])
    assert s["on_hand"] == "14.0000" and s["value"] == "10000.00"   # back in at 500 each, not 750
    assert tb(api)["5000"] == Decimal("1000.00")                    # 2,000 out, 1,000 back
    # A discount credit that isn't a return leaves stock alone.
    api.post("/api/credit-notes", json={"customer_id": c["id"], "credit_date": "2026-12-12", "restock": False,
                                        "lines": [{"item_id": item["id"], "description": "Discount", "quantity": "1",
                                                   "unit_price": "100"}]})
    assert stock(api, item["id"])["on_hand"] == "14.0000"
    # A return with no invoice comes back at the average; voiding it takes it out again.
    loose = api.post("/api/credit-notes", json={"customer_id": c["id"], "credit_date": "2026-12-13", "lines": [
        {"item_id": item["id"], "description": "Returned", "quantity": "1", "unit_price": "1500"}]}).json()
    s = stock(api, item["id"])
    assert s["on_hand"] == "15.0000" and s["value"] == "10714.29"   # 10,000 + 1 x (10,000 / 14)
    api.post(f"/api/credit-notes/{loose['id']}/void", json={"reason": "x"})
    s = stock(api, item["id"])
    assert s["on_hand"] == "14.0000" and s["value"] == "10000.00"


def test_stock_count_and_void(api, shop):
    item = shop["item"]
    opening(api, item["id"], "120", "600")
    r = api.post("/api/inventory/adjustments", json={"adjustment_date": "2026-12-31", "reason": "Year-end count",
                                                     "lines": [{"item_id": item["id"], "counted": "110"}]})
    assert r.status_code == 201, r.text
    adj = r.json()
    assert adj["lines"][0]["qty_change"] == "-10.0000" and adj["total_value"] == "-6000.00"
    books = tb(api)
    assert books["5100"] == Decimal("6000.00") and books["1200"] == Decimal("66000.00")
    same = api.post("/api/inventory/adjustments", json={"adjustment_date": "2026-12-31",
                                                        "lines": [{"item_id": item["id"], "counted": "110"}]})
    assert same.status_code == 400 and "every count matches" in same.json()["detail"]
    both = api.post("/api/inventory/adjustments", json={"adjustment_date": "2026-12-31", "lines": [
        {"item_id": item["id"], "counted": "1", "change": "1"}]})
    assert both.status_code == 400
    api.post(f"/api/inventory/adjustments/{adj['id']}/void", json={"reason": "recount"})
    s = stock(api, item["id"])
    assert s["on_hand"] == "120.0000" and tb(api).get("5100") is None


def test_reorder(api, shop):
    item, c = shop["item"], shop["cust"]
    opening(api, item["id"], "30", "500")
    assert api.get("/api/inventory/reorder").json() == []
    sell(api, c["id"], item["id"], "15")
    low = api.get("/api/inventory/reorder").json()
    assert [(r["code"], r["on_hand"], r["suggested"], r["vendor_name"]) for r in low] == [
        ("CEM", "15.0000", "100.0000", "Carib Cement")]
    assert stock(api, item["id"])["low"] is True
    pos = api.post("/api/inventory/reorder", json={"order_date": "2026-12-15", "lines": [
        {"item_id": item["id"], "vendor_id": shop["vendor"]["id"], "quantity": "100"}]}).json()
    assert len(pos) == 1 and pos[0]["vendor_name"] == "Carib Cement"
    po = api.get(f"/api/purchase-orders/{pos[0]['id']}").json()
    assert po["lines"][0]["unit_price"] == "800.0000"     # the item's usual cost
    assert api.get("/api/inventory/reorder").json() == []  # 100 on order now
    assert stock(api, item["id"])["on_order"] == "100.0000"
    # Receiving it through a bill from the order brings the stock in.
    api.post("/api/bills/from-order", json={"purchase_order_id": po["id"], "bill_date": "2026-12-20"})
    s = stock(api, item["id"])
    assert s["on_hand"] == "115.0000" and Decimal(s["on_order"]) == 0


def test_expense_purchase_and_permissions(api, shop):
    item = shop["item"]
    api.post("/api/expenses", json={"payee_name": "Hardware store", "expense_date": "2026-12-02", "method": "cash",
                                    "lines": [{"item_id": item["id"], "description": "x", "quantity": "4",
                                               "unit_price": "700"}]})
    assert stock(api, item["id"])["value"] == "2800.00"
    for name, role in (("sam", "sales"), ("vic", "viewer")):
        api.post("/api/users", json={"username": name, "full_name": name, "role": role, "password": "Temp1234x"})
        h = {"Authorization": f"Bearer {login(api, name, 'Temp1234x').json()['token']}"}
        r = api.post("/api/inventory/adjustments", headers=h, json={
            "adjustment_date": "2026-12-31", "lines": [{"item_id": item["id"], "counted": "0"}]})
        assert r.status_code == 403
        assert api.get("/api/inventory/stock", headers=h).status_code == 200
