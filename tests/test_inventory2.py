"""Stage 14d: warehouses and transfers, units of measure, lots and serial numbers,
barcodes and labels, FIFO costing, and assemblies."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from tests.conftest import account_id, tax_code_id


def tb(api):
    data = api.get("/api/reports/trial-balance", params={"as_of": "2027-12-31"}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def item(api, code, **kw):
    body = {"code": code, "name": kw.pop("name", code), "kind": "product", "track_stock": True, "price": "1000",
            "cost": "500", **kw}
    r = api.post("/api/items", json=body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def parties(api):
    v = api.post("/api/vendors", json={"name": "Carib Tiles Supply"}).json()
    c = api.post("/api/customers", json={"name": "Half Moon Resort", "tax_code_id": tax_code_id(api, "E")}).json()
    return {"v": v, "c": c, "E": tax_code_id(api, "E")}


def bill(api, parties, lines, on="2026-12-01", **kw):
    r = api.post("/api/bills", json={"vendor_id": parties["v"]["id"], "bill_date": on, "lines": [
        {"description": "x", "tax_code_id": parties["E"], **l} for l in lines], **kw})
    assert r.status_code == 201, r.text
    return r.json()


def invoice(api, parties, lines, on="2026-12-05", expect=201, **kw):
    r = api.post("/api/invoices", json={"customer_id": parties["c"]["id"], "invoice_date": on, "lines": [
        {"description": "x", "tax_code_id": parties["E"], **l} for l in lines], **kw})
    assert r.status_code == expect, r.text
    return r.json()


def test_units_of_measure_and_barcodes(api, parties):
    tile = item(api, "TILE", name="Porcelain tile", unit="tile", barcode="8901234500011",
                units=[{"name": "box", "factor": "12", "barcode": "8901234500028", "price": "11000"}])
    box = tile["units"][0]
    assert box["name"] == "box" and D(box["factor"]) == 12
    dup = api.post("/api/items", json={"code": "X", "name": "x", "barcode": "8901234500028"})
    assert dup.status_code == 400 and "already used by the box of TILE" in dup.json()["detail"]
    found = api.get("/api/items/barcode/8901234500028").json()
    assert found["item"]["code"] == "TILE" and found["unit_id"] == box["id"]
    assert api.get("/api/items/barcode/nope").status_code == 404
    # Buy 10 boxes (120 tiles) at 5,400 a box, sell 3 boxes and 5 single tiles.
    bill(api, parties, [{"item_id": tile["id"], "unit_id": box["id"], "quantity": "10", "unit_price": "5400"}])
    t = next(i for i in api.get("/api/items").json() if i["code"] == "TILE")
    assert D(t["quantity_on_hand"]) == 120 and D(t["average_cost"]) == 450
    inv = invoice(api, parties, [{"item_id": tile["id"], "unit_id": box["id"], "quantity": "3", "unit_price": "11000"},
                                 {"item_id": tile["id"], "quantity": "5", "unit_price": "1000"}])
    assert inv["total"] == "38000.00" and inv["lines"][0]["unit_factor"] == "12.0000"
    t = next(i for i in api.get("/api/items").json() if i["code"] == "TILE")
    assert D(t["quantity_on_hand"]) == 79
    assert tb(api)["5000"] == D("18450")  # 41 tiles at 450
    wrong = invoice(api, parties, [{"item_id": tile["id"], "unit_id": 999, "quantity": "1", "unit_price": "1"}],
                    expect=400)
    labels = api.get("/api/items/labels.pdf", params={"ids": str(tile["id"]), "copies": 3})
    assert labels.status_code == 200 and labels.content.startswith(b"%PDF")


def test_warehouses_and_transfers(api, parties):
    cement = item(api, "CEM", name="Cement bag")
    main = api.get("/api/warehouses").json()[0]
    assert main["is_default"] and main["name"] == "Main warehouse"
    mobay = api.post("/api/warehouses", json={"name": "Montego Bay store", "code": "mby"}).json()
    assert mobay["code"] == "MBY"
    bill(api, parties, [{"item_id": cement["id"], "quantity": "100", "unit_price": "1500"}])
    bill(api, parties, [{"item_id": cement["id"], "quantity": "20", "unit_price": "1500"}], warehouse_id=mobay["id"])
    t = api.post("/api/stock-transfers", json={"transfer_date": "2026-12-03", "from_warehouse_id": main["id"],
                                                "to_warehouse_id": mobay["id"],
                                                "lines": [{"item_id": cement["id"], "quantity": "30"}]})
    assert t.status_code == 201, t.text
    stock = {r["warehouse"]: D(r["quantity"]) for r in api.get("/api/warehouses/stock").json()}
    assert stock == {"Main warehouse": 70, "Montego Bay store": 50}
    too_many = api.post("/api/stock-transfers", json={"transfer_date": "2026-12-03", "from_warehouse_id": main["id"],
                                                       "to_warehouse_id": mobay["id"],
                                                       "lines": [{"item_id": cement["id"], "quantity": "71"}]})
    assert too_many.status_code == 400 and "only 70" in too_many.json()["detail"]
    invoice(api, parties, [{"item_id": cement["id"], "quantity": "45", "unit_price": "2000"}], warehouse_id=mobay["id"])
    stock = {r["warehouse"]: D(r["quantity"]) for r in api.get("/api/warehouses/stock").json()}
    assert stock == {"Main warehouse": 70, "Montego Bay store": 5}
    # A count in one warehouse only changes that warehouse.
    adj = api.post("/api/inventory/adjustments", json={"adjustment_date": "2026-12-06", "warehouse_id": mobay["id"],
                                                        "lines": [{"item_id": cement["id"], "counted": "4"}]})
    assert adj.status_code == 201, adj.text
    stock = {r["warehouse"]: D(r["quantity"]) for r in api.get("/api/warehouses/stock").json()}
    assert stock == {"Main warehouse": 70, "Montego Bay store": 4}
    assert api.post(f"/api/stock-transfers/{t.json()['id']}/void", json={"reason": "x"}).status_code == 400
    rep = api.get("/api/reports/run/stock_by_warehouse").json()
    assert next(r for r in rep["rows"] if r["style"] == "total")["cells"]["value"] == "111000.00"  # 74 x 1,500


def test_lots_and_serial_numbers(api, parties):
    paint = item(api, "PNT", name="Tile adhesive", tracking="lot")
    saw = item(api, "SAW", name="Wet tile saw", tracking="serial", price="85000", cost="60000")
    need = api.post("/api/bills", json={"vendor_id": parties["v"]["id"], "bill_date": "2026-12-01", "lines": [
        {"item_id": paint["id"], "description": "x", "quantity": "10", "unit_price": "800", "tax_code_id": parties["E"]}]})
    assert need.status_code == 400 and "enter the lot number" in need.json()["detail"]
    bill(api, parties, [{"item_id": paint["id"], "quantity": "10", "unit_price": "800",
                         "lots": "A100:6:2027-03-31, A101:4:2027-01-31"},
                        {"item_id": saw["id"], "quantity": "3", "unit_price": "60000", "lots": "SN-1, SN-2, SN-3"}])
    bad = api.post("/api/bills", json={"vendor_id": parties["v"]["id"], "bill_date": "2026-12-01", "lines": [
        {"item_id": saw["id"], "description": "x", "quantity": "1", "unit_price": "1", "tax_code_id": parties["E"],
         "lots": "SN-2"}]})
    assert bad.status_code == 400 and "already in stock" in bad.json()["detail"]
    # Selling without naming lots takes the earliest expiry first (A101), then A100.
    invoice(api, parties, [{"item_id": paint["id"], "quantity": "5", "unit_price": "1500"}])
    lots = {r["lot_number"]: D(r["quantity"]) for r in api.get("/api/lots", params={"item_id": paint["id"]}).json()}
    assert lots == {"A100": 5}
    inv = invoice(api, parties, [{"item_id": saw["id"], "quantity": "1", "unit_price": "85000", "lots": "SN-2"}])
    serials = {r["lot_number"] for r in api.get("/api/lots", params={"item_id": saw["id"]}).json()}
    assert serials == {"SN-1", "SN-3"}
    gone = invoice(api, parties, [{"item_id": saw["id"], "quantity": "1", "unit_price": "1", "lots": "SN-2"}],
                   expect=400)
    assert "isn't in stock" in gone["detail"]
    over = invoice(api, parties, [{"item_id": saw["id"], "quantity": "3", "unit_price": "1"}], expect=400)
    assert "only 2 in stock" in over["detail"]
    # A credit note for the invoice puts the same serial back.
    cn = api.post("/api/credit-notes", json={"customer_id": parties["c"]["id"], "credit_date": "2026-12-08",
                                             "invoice_id": inv["id"], "lines": [
                                                 {"item_id": saw["id"], "description": "Return", "quantity": "1",
                                                  "unit_price": "85000", "tax_code_id": parties["E"]}]})
    assert cn.status_code == 201, cn.text
    assert {r["lot_number"] for r in api.get("/api/lots", params={"item_id": saw["id"]}).json()} == {"SN-1", "SN-2",
                                                                                                       "SN-3"}
    sn2 = next(r for r in api.get("/api/lots", params={"item_id": saw["id"]}).json() if r["lot_number"] == "SN-2")
    hist = api.get(f"/api/lots/{sn2['lot_id']}/history").json()
    assert [m["source_type"] for m in hist["moves"]] == ["bill", "invoice", "credit_note"]
    rep = api.get("/api/reports/run/lots_and_serials").json()
    assert any(r["cells"].get("name") == "A100" for r in rep["rows"])
    # Tracking can't change while there's stock.
    upd = api.put(f"/api/items/{paint['id']}", json={"code": "PNT", "name": "Tile adhesive", "track_stock": True,
                                                     "tracking": "none"})
    assert upd.status_code == 400 and "stock on hand" in upd.json()["detail"]


def test_fifo_costing(api, parties):
    grout = item(api, "GRT", name="Grout")
    bill(api, parties, [{"item_id": grout["id"], "quantity": "10", "unit_price": "100"}], on="2026-12-01")
    assert api.put("/api/inventory/costing", json={"method": "fifo"}).json() == {"method": "fifo", "items": 1}
    bill(api, parties, [{"item_id": grout["id"], "quantity": "10", "unit_price": "160"}], on="2026-12-02")
    # 15 out: 10 at 100 + 5 at 160 = 1,800 (average would be 1,950).
    invoice(api, parties, [{"item_id": grout["id"], "quantity": "15", "unit_price": "300"}], on="2026-12-03")
    assert tb(api)["5000"] == D("1800")
    layers = api.get(f"/api/items/{grout['id']}/cost-layers").json()
    assert [(D(l["qty_remaining"]), D(l["unit_cost"])) for l in layers] == [(5, 160)]
    g = next(i for i in api.get("/api/items").json() if i["code"] == "GRT")
    assert D(g["stock_value"]) == 800 and tb(api)["1200"] == D("800")
    # Voiding the sale gives the layers back.
    inv = api.get("/api/invoices").json()[0]
    api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "x"})
    layers = api.get(f"/api/items/{grout['id']}/cost-layers").json()
    assert sum(D(l["qty_remaining"]) for l in layers) == 20 and sum(D(l["value"]) for l in layers) == 2600
    # Selling more than is on hand, then buying again, keeps the layers equal to what's on hand.
    invoice(api, parties, [{"item_id": grout["id"], "quantity": "25", "unit_price": "300"}], on="2026-12-04")
    bill(api, parties, [{"item_id": grout["id"], "quantity": "10", "unit_price": "200"}], on="2026-12-05")
    g = next(i for i in api.get("/api/items").json() if i["code"] == "GRT")
    layers = api.get(f"/api/items/{grout['id']}/cost-layers").json()
    assert D(g["quantity_on_hand"]) == 5 and sum(D(l["qty_remaining"]) for l in layers) == 5
    assert sum(D(l["value"]) for l in layers) == D(g["stock_value"]) == tb(api)["1200"]
    assert api.put("/api/inventory/costing", json={"method": "average"}).json()["method"] == "average"
    assert api.get(f"/api/items/{grout['id']}/cost-layers").json() == []


def test_assemblies(api, parties):
    tile = item(api, "T1", name="Mosaic tile sheet", cost="300")
    mesh = item(api, "M1", name="Backing mesh", cost="50")
    kit = item(api, "KIT", name="Shower niche kit", kind="assembly", price="9000",
               components=[{"component_id": tile["id"], "quantity": "6"},
                           {"component_id": mesh["id"], "quantity": "2"}])
    assert kit["track_stock"] and len(kit["components"]) == 2
    loop = api.put(f"/api/items/{tile['id']}", json={"code": "T1", "name": "x", "track_stock": True,
                                                     "components": [{"component_id": kit["id"], "quantity": "1"}]})
    assert loop.status_code == 400
    bill(api, parties, [{"item_id": tile["id"], "quantity": "20", "unit_price": "300"},
                        {"item_id": mesh["id"], "quantity": "10", "unit_price": "50"}])
    cb = api.get(f"/api/assemblies/{kit['id']}/can-build").json()
    assert D(cb["can_build"]) == 3 and cb["unit_cost"] == "1900.00"
    short = api.post("/api/builds", json={"item_id": kit["id"], "quantity": "4", "build_date": "2026-12-02"})
    assert short.status_code == 400 and "Not enough" in short.json()["detail"]
    b = api.post("/api/builds", json={"item_id": kit["id"], "quantity": "3", "build_date": "2026-12-02"})
    assert b.status_code == 201, b.text
    assert b.json()["total_cost"] == "5700.00" and b.json()["unit_cost"] == "1900.00"
    items = {i["code"]: i for i in api.get("/api/items").json()}
    assert D(items["KIT"]["quantity_on_hand"]) == 3 and D(items["T1"]["quantity_on_hand"]) == 2
    assert D(items["KIT"]["stock_value"]) == 5700
    assert tb(api)["1200"] == D("6500")  # unchanged by building: all in Inventory
    invoice(api, parties, [{"item_id": kit["id"], "quantity": "1", "unit_price": "9000"}])
    assert tb(api)["5000"] == D("1900")
    assert api.post(f"/api/builds/{b.json()['id']}/void", json={"reason": "x"}).status_code == 400  # one sold
