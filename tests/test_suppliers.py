"""Supplier types, invoicing a supplier (linked customer record) and offsets."""

from __future__ import annotations

from decimal import Decimal as D

from tests.conftest import account_id, tax_code_id


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def bill(api, vid, amount, on="2026-12-01"):
    r = api.post("/api/bills", json={"vendor_id": vid, "bill_date": on, "lines": [
        {"description": "Materials", "quantity": "1", "unit_price": amount, "account_id": account_id(api, "6100"),
         "tax_code_id": tax_code_id(api, "E")}]})
    assert r.status_code == 201, r.text
    return r.json()


def test_supplier_types_and_filtering(api):
    types = {t["name"]: t for t in api.get("/api/vendor-types").json()}
    assert "Subcontractor" in types and "Utilities" in types
    mine = api.post("/api/vendor-types", json={"name": "Tile importers"}).json()
    assert api.post("/api/vendor-types", json={"name": "tile importers"}).status_code == 400
    a = api.post("/api/vendors", json={"name": "Carib Tiles", "vendor_type_id": mine["id"]}).json()
    api.post("/api/vendors", json={"name": "JPS", "vendor_type_id": types["Utilities"]["id"]})
    api.post("/api/vendors", json={"name": "No Type Ltd"})
    assert a["vendor_type"] == "Tile importers"
    assert [v["name"] for v in api.get("/api/vendors", params={"vendor_type_id": mine["id"]}).json()] == ["Carib Tiles"]
    assert [v["name"] for v in api.get("/api/vendors", params={"vendor_type_id": 0}).json()] == ["No Type Ltd"]
    assert api.post("/api/vendors", json={"name": "Bad", "vendor_type_id": 9999}).status_code == 400
    # A type in use can't be deleted, but can be renamed or made inactive.
    assert api.delete(f"/api/vendor-types/{mine['id']}").status_code == 400
    assert api.put(f"/api/vendor-types/{mine['id']}", json={"name": "Tile suppliers"}).json()["suppliers"] == 1
    empty = api.post("/api/vendor-types", json={"name": "Spare"}).json()
    assert api.delete(f"/api/vendor-types/{empty['id']}").status_code == 200
    # Reports group and filter by type.
    bill(api, a["id"], "1000")
    rep = api.get("/api/reports/run/purchases_by_vendor",
                  params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert any(r["style"] == "section" and r["cells"]["name"] == "Tile suppliers" for r in rep["rows"])
    rep = api.get("/api/reports/run/purchases_by_vendor", params={"date_from": "2026-12-01", "date_to": "2026-12-31",
                                                                 "vendor_type_id": types["Utilities"]["id"]}).json()
    assert next(r for r in rep["rows"] if r["style"] == "total")["cells"]["total"] == "0.00"
    ap = api.get("/api/reports/run/ap_ageing", params={"as_of": "2026-12-31", "vendor_type_id": mine["id"]}).json()
    assert next(r for r in ap["rows"] if r["style"] == "total")["cells"]["total"] == "1000.00"


def test_invoice_a_supplier_and_offset(api):
    v = api.post("/api/vendors", json={"name": "Montego Builders", "phone": "876-555-0100", "terms_days": 15}).json()
    c = api.post(f"/api/vendors/{v['id']}/customer")
    assert c.status_code == 200
    cid = c.json()["customer_id"]
    assert api.post(f"/api/vendors/{v['id']}/customer").json()["customer_id"] == cid  # same one next time
    cust = api.get(f"/api/customers/{cid}").json()
    assert cust["name"] == "Montego Builders" and cust["phone"] == "876-555-0100" and cust["terms_days"] == 15
    inv = api.post("/api/invoices", json={"customer_id": cid, "invoice_date": "2026-12-02", "lines": [
        {"description": "Tiling labour", "quantity": "1", "unit_price": "30000", "tax_code_id": tax_code_id(api, "E")}]
    }).json()
    b1 = bill(api, v["id"], "20000")
    b2 = bill(api, v["id"], "15000", on="2026-12-03")
    sup = api.get(f"/api/vendors/{v['id']}").json()
    assert sup["owes_us"] == "30000.00" and sup["balance"] == "35000.00" and sup["customer_id"] == cid
    docs = api.get(f"/api/vendors/{v['id']}/offset-documents").json()
    assert [d["number"] for d in docs["invoices"]] == [inv["number"]] and len(docs["bills"]) == 2
    # Must balance.
    bad = api.post(f"/api/vendors/{v['id']}/offsets", json={"offset_date": "2026-12-10",
                                                            "invoices": [{"invoice_id": inv["id"], "amount": "30000"}],
                                                            "bills": [{"bill_id": b1["id"], "amount": "20000"}]})
    assert bad.status_code == 400 and "same amount" in bad.json()["detail"]
    o = api.post(f"/api/vendors/{v['id']}/offsets", json={
        "offset_date": "2026-12-10", "memo": "Contra",
        "invoices": [{"invoice_id": inv["id"], "amount": "30000"}],
        "bills": [{"bill_id": b1["id"], "amount": "20000"}, {"bill_id": b2["id"], "amount": "10000"}]})
    assert o.status_code == 201, o.text
    off = o.json()
    assert off["number"] == "OFS-00001" and off["amount"] == "30000.00"
    books = tb(api)
    assert "1100" not in books and books["2000"] == D("-5000")  # 5,000 still owed on bill 2
    assert api.get(f"/api/invoices/{inv['id']}").json()["status"] == "paid"
    assert api.get(f"/api/bills/{b1['id']}").json()["status"] == "paid"
    assert api.get(f"/api/bills/{b2['id']}").json()["balance"] == "5000.00"
    st = api.get(f"/api/customers/{cid}/statement", params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert st["rows"][-1]["type"] == "Offset against our bill" and st["rows"][-1]["number"] == "OFS-00001"
    # An offset invoice can't be voided until the offset is.
    assert api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "x"}).status_code == 400
    assert api.post(f"/api/offsets/{off['id']}/void", json={"reason": "wrong"}).json()["status"] == "void"
    books = tb(api)
    assert books["1100"] == D("30000") and books["2000"] == D("-35000")
    assert api.get(f"/api/bills/{b2['id']}").json()["balance"] == "15000.00"
    assert len(api.get("/api/offsets", params={"vendor_id": v["id"]}).json()) == 1


def test_offset_guards_and_existing_customer(api):
    existing = api.post("/api/customers", json={"name": "Ocho Rios Hardware"}).json()
    v = api.post("/api/vendors", json={"name": "Ocho Rios Hardware"}).json()
    r = api.post(f"/api/vendors/{v['id']}/offsets", json={"offset_date": "2026-12-10",
                                                          "invoices": [{"invoice_id": 1, "amount": "1"}],
                                                          "bills": [{"bill_id": 1, "amount": "1"}]})
    assert r.status_code == 400 and "no invoices" in r.json()["detail"]
    # A customer with the same name is linked rather than duplicated.
    assert api.post(f"/api/vendors/{v['id']}/customer").json()["customer_id"] == existing["id"]
    other = api.post("/api/vendors", json={"name": "Someone Else"}).json()
    b = bill(api, other["id"], "100")
    inv = api.post("/api/invoices", json={"customer_id": existing["id"], "invoice_date": "2026-12-02", "lines": [
        {"description": "x", "quantity": "1", "unit_price": "100", "tax_code_id": tax_code_id(api, "E")}]}).json()
    r = api.post(f"/api/vendors/{v['id']}/offsets", json={"offset_date": "2026-12-10",
                                                          "invoices": [{"invoice_id": inv["id"], "amount": "100"}],
                                                          "bills": [{"bill_id": b["id"], "amount": "100"}]})
    assert r.status_code == 400 and "another supplier" in r.json()["detail"]
