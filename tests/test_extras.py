"""Stage 14c: mileage, intercompany transactions and the accountant's copy."""

from __future__ import annotations

import base64
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from tests.conftest import account_id, tax_code_id
from tests.test_companies import headers_for


def tb(api, as_of="2027-12-31", headers=None):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}, headers=headers or {}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


@pytest.fixture()
def registry(api):
    reg = api.app.state.companies
    yield reg
    for cf in reg.all()[1:]:
        reg.delete(cf.id)


# -- mileage ------------------------------------------------------------------------------------

def test_mileage_trips_rates_and_billing(api):
    van = api.post("/api/vehicles", json={"name": "Toyota Hiace", "plate": "pd 1234"}).json()
    assert van["plate"] == "PD 1234"
    assert api.post("/api/vehicles", json={"name": "toyota hiace"}).status_code == 400
    api.post("/api/mileage/rates", json={"effective_from": "2026-01-01", "cost_rate": "65", "billing_rate": "90"})
    api.post("/api/mileage/rates", json={"effective_from": "2026-12-01", "cost_rate": "70", "billing_rate": "100"})
    cust = api.post("/api/customers", json={"name": "Half Moon Hotel", "tax_code_id": tax_code_id(api, "E")}).json()
    t1 = api.post("/api/mileage/trips", json={"trip_date": "2026-11-20", "vehicle_id": van["id"], "driver": "Andre",
                                              "start_odometer": "45210", "end_odometer": "45298.5",
                                              "purpose": "Site visit, Rose Hall", "customer_id": cust["id"],
                                              "billable": True})
    assert t1.status_code == 201, t1.text
    assert t1.json()["distance"] == "88.5" and t1.json()["cost"] == "5752.50" and t1.json()["billing"] == "7965.00"
    t2 = api.post("/api/mileage/trips", json={"trip_date": "2026-12-03", "vehicle_id": van["id"], "distance": "40",
                                              "purpose": "Deliver tiles", "customer_id": cust["id"],
                                              "billable": True}).json()
    api.post("/api/mileage/trips", json={"trip_date": "2026-12-04", "vehicle_id": van["id"], "distance": "12",
                                         "purpose": "Bank and post office"})
    bad = api.post("/api/mileage/trips", json={"trip_date": "2026-12-04", "vehicle_id": van["id"],
                                               "start_odometer": "100", "end_odometer": "90", "purpose": "x"})
    assert bad.status_code == 400 and "more than at the start" in bad.json()["detail"]
    bad = api.post("/api/mileage/trips", json={"trip_date": "2026-12-04", "vehicle_id": van["id"], "distance": "5",
                                               "purpose": "x", "billable": True})
    assert bad.status_code == 400 and "customer to bill" in bad.json()["detail"]
    assert len(api.get("/api/mileage/trips", params={"unbilled": True}).json()) == 2
    # Invoice both billable trips: 88.5 km at 90 and 40 km at 100.
    r = api.post("/api/mileage/invoice", json={"customer_id": cust["id"], "trip_ids": [t1.json()["id"], t2["id"]],
                                                "invoice_date": "2026-12-10"})
    assert r.status_code == 201, r.text
    assert r.json()["total"] == "11965.00"
    inv = api.get(f"/api/invoices/{r.json()['id']}").json()
    assert inv["lines"][0]["description"].startswith("Mileage 20 Nov 2026: Site visit, Rose Hall (Toyota Hiace, 88.5 km)")
    assert api.get("/api/mileage/trips", params={"unbilled": True}).json() == []
    again = api.post("/api/mileage/invoice", json={"customer_id": cust["id"], "trip_ids": [t2["id"]],
                                                    "invoice_date": "2026-12-10"})
    assert again.status_code == 400 and "already been invoiced" in again.json()["detail"]
    assert api.delete(f"/api/mileage/trips/{t2['id']}").status_code == 400
    # Voiding the invoice frees the trips to bill again.
    api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "redo"})
    assert len(api.get("/api/mileage/trips", params={"unbilled": True}).json()) == 2
    rep = api.get("/api/reports/run/mileage_by_vehicle", params={"date_from": "2026-11-01",
                                                                 "date_to": "2026-12-31"}).json()
    total = next(r for r in rep["rows"] if r["style"] == "total")["cells"]
    assert D(total["distance"]) == D("140.5") and total["cost"] == "9392.50"  # 88.5x65 + 40x70 + 12x70
    rep = api.get("/api/reports/run/mileage_by_customer", params={"date_from": "2026-11-01",
                                                                  "date_to": "2026-12-31"}).json()
    assert next(r for r in rep["rows"] if r["style"] == "total")["cells"]["billable"] == "11965.00"
    assert api.get("/api/vehicles").json()[0]["trips"] == 3


# -- intercompany ------------------------------------------------------------------------------

def test_intercompany_both_sides(api, registry):
    other = api.post("/api/companies", json={"name": "Negril Property Holdings"}).json()
    h = headers_for(api, other["id"])
    cos = api.get("/api/intercompany/companies").json()
    assert cos == [{"id": other["id"], "name": "Negril Property Holdings", "can_post": True}]
    theirs = {a["code"]: a["id"] for a in api.get(f"/api/intercompany/companies/{other['id']}/accounts").json()}
    # We charge them a management fee; they record the expense.
    r = api.post("/api/intercompany", json={"company_id": other["id"], "kind": "charge", "entry_date": "2026-12-05",
                                             "amount": "150000", "my_account_id": account_id(api, "4100"),
                                             "their_account_id": theirs["6100"], "memo": "Management fee, December"})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["number"] == "IC-00001" and e["their_number"] == "IC-00001" and e["effect"] == "150000.00"
    # We lend them money from the bank.
    api.post("/api/intercompany", json={"company_id": other["id"], "kind": "send", "entry_date": "2026-12-06",
                                        "amount": "500000", "my_account_id": account_id(api, "1010"),
                                        "their_account_id": theirs["1010"]})
    bad = api.post("/api/intercompany", json={"company_id": other["id"], "kind": "send", "entry_date": "2026-12-06",
                                              "amount": "1", "my_account_id": account_id(api, "6100"),
                                              "their_account_id": theirs["1010"]})
    assert bad.status_code == 400 and "bank or cash" in bad.json()["detail"]
    mine, them = tb(api), tb(api, headers=h)
    assert mine["1450"] == D("650000") and mine["4100"] == D("-150000") and mine["1010"] == D("-500000")
    assert them["1450"] == D("-650000") and them["6100"] == D("150000") and them["1010"] == D("500000")
    bal = api.get("/api/intercompany/balances").json()
    assert bal == [{"company_id": other["id"], "name": "Negril Property Holdings", "ours": "650000.00",
                    "theirs": "650000.00", "matches": True, "entries": 2}]
    their_view = api.get("/api/intercompany", headers=h).json()
    assert {x["kind"] for x in their_view} == {"charged", "receive"} and not their_view[0]["started_here"]
    rep = api.get("/api/reports/run/intercompany_balances", params={"as_of": "2026-12-31"}, headers=h).json()
    assert next(r for r in rep["rows"] if r["style"] == "total")["cells"]["we_owe"] == "650000.00"
    # Voiding from either side voids both.
    v = api.post(f"/api/intercompany/{their_view[0]['id']}/void", json={"reason": "wrong amount"}, headers=h)
    assert v.status_code == 200
    assert tb(api)["1450"] == D("150000") and tb(api, headers=h)["1450"] == D("-150000")
    # Someone without a login in the other company can't post there.
    api.post("/api/users", json={"username": "kay", "full_name": "Kay", "role": "accountant",
                                 "password": "Temp1234x"})
    hk = headers_for(api, "main", "kay", "Temp1234x")
    r = api.post("/api/intercompany", headers=hk, json={
        "company_id": other["id"], "kind": "charge", "entry_date": "2026-12-05", "amount": "1",
        "my_account_id": account_id(api, "4100"), "their_account_id": theirs["6100"]})
    assert r.status_code == 400 and "same username" in r.json()["detail"]


# -- accountant's copy -------------------------------------------------------------------------

def _je(api, on, amount, dr="6100", cr="1010", headers=None, memo="x"):
    return api.post("/api/journal", headers=headers or {}, json={"entry_date": on, "memo": memo, "lines": [
        {"account_id": account_id_h(api, dr, headers), "debit": amount},
        {"account_id": account_id_h(api, cr, headers), "credit": amount}]})


def account_id_h(api, code, headers=None):
    return next(a["id"] for a in api.get("/api/accounts", headers=headers or {}).json() if a["code"] == code)


def test_accountant_copy_round_trip(api, registry):
    if not __import__("shutil").which("pg_dump"):
        pytest.skip("pg_dump not installed")
    old = _je(api, "2026-11-10", "5000", memo="Misposted rent").json()
    dividing = (date.today() - timedelta(days=1)).isoformat()
    r = api.post("/api/accountant-copy", json={"dividing_date": dividing})
    assert r.status_code == 201, r.text
    st = api.get("/api/accountant-copy").json()["status"]
    assert st["mode"] == "client" and st["dividing_date"] == dividing
    again = api.post("/api/accountant-copy", json={"dividing_date": dividing})
    assert again.status_code == 400 and "already out" in again.json()["detail"]
    # Locked on or before the dividing date; after it, work carries on.
    locked = _je(api, "2026-11-30", "100")
    assert locked.status_code == 400 and "accountant has a copy" in locked.json()["detail"]
    assert api.post(f"/api/journal/{old['id']}/void", json={"reason": "x"}).status_code == 400
    assert _je(api, date.today().isoformat(), "100").status_code == 201
    copy = api.get("/api/accountant-copy/file")
    assert copy.status_code == 200 and copy.content[:2] == b"PK"

    # The accountant opens it as a company of its own.
    opened = api.post("/api/companies/accountant-copy",
                      json={"filename": "copy.acopy", "content_base64": base64.b64encode(copy.content).decode()})
    assert opened.status_code == 201, opened.text
    acc = opened.json()
    assert acc["name"].startswith("Blue Mountain Hardware Ltd - accountant's copy")
    h = headers_for(api, acc["id"])
    assert api.get("/api/accountant-copy", headers=h).json()["status"]["mode"] == "accountant"
    cust = api.post("/api/customers", json={"name": "Walk-in"}, headers=h).json()
    inv = api.post("/api/invoices", headers=h, json={"customer_id": cust["id"], "invoice_date": "2026-11-15",
                                                     "lines": [{"description": "x", "quantity": "1",
                                                                "unit_price": "1"}]})
    assert inv.status_code == 400 and "accountant's copy" in inv.json()["detail"]
    after = _je(api, date.today().isoformat(), "10", headers=h)
    assert after.status_code == 400 and "dividing date" in after.json()["detail"]
    # Adjustments: a new account, a renamed account, a corrected entry and a void.
    new = api.post("/api/accounts", headers=h, json={"code": "6960", "name": "Audit Fees", "type": "expense",
                                                     "subtype": "expense"})
    assert new.status_code == 201, new.text
    rent = next(a for a in api.get("/api/accounts", headers=h).json() if a["code"] == "6100")
    api.put(f"/api/accounts/{rent['id']}", headers=h, json={"code": "6100", "name": "Office Supplies and Postage",
                                                            "type": rent["type"], "subtype": rent["subtype"]})
    assert _je(api, "2026-11-30", "25000", dr="6960", cr="2300", headers=h, memo="Audit fee accrual").status_code == 201
    old_there = next(e for e in api.get("/api/journal", headers=h).json() if e["number"] == old["number"])
    assert api.post(f"/api/journal/{old_there['id']}/void", json={"reason": "Misposted"}, headers=h).status_code == 200
    changes = api.get("/api/accountant-copy/changes", headers=h).json()
    assert [a["code"] for a in changes["accounts_new"]] == ["6960"]
    assert changes["accounts_changed"][0]["name"] == "Office Supplies and Postage"
    assert len(changes["entries"]) == 1 and changes["voids"][0]["number"] == old["number"]
    f = api.get("/api/accountant-copy/changes/file", headers=h)
    assert f.status_code == 200 and "attachment" in f.headers["content-disposition"]
    body = {"filename": "changes.achanges", "content_base64": base64.b64encode(f.content).decode()}

    # Back at the business: preview, then import.
    p = api.post("/api/accountant-copy/changes/preview", json=body).json()
    assert len(p["entries"]) == 1 and len(p["voids"]) == 1
    done = api.post("/api/accountant-copy/changes/import", json=body)
    assert done.status_code == 200, done.text
    assert done.json()["applied"] == {"accounts_new": 1, "accounts_changed": 1, "entries": 1, "voids": 1}
    books = tb(api)
    assert books["6960"] == D("25000") and books["2300"] == D("-25000")
    assert books["6100"] == D("100")  # the 5,000 was voided; today's 100 stays
    accounts = {a["code"]: a["name"] for a in api.get("/api/accounts").json()}
    assert accounts["6100"] == "Office Supplies and Postage" and accounts["6960"] == "Audit Fees"
    assert api.get("/api/accountant-copy").json()["status"] is None
    assert _je(api, "2026-11-30", "100").status_code == 201  # unlocked
    # The same changes can't be imported twice.
    assert api.post("/api/accountant-copy/changes/import", json=body).status_code == 400


def test_accountant_copy_remove_and_wrong_file(api):
    if not __import__("shutil").which("pg_dump"):
        pytest.skip("pg_dump not installed")
    api.post("/api/accountant-copy", json={"dividing_date": (date.today() - timedelta(days=1)).isoformat()})
    bad = api.post("/api/accountant-copy/changes/preview",
                   json={"content_base64": base64.b64encode(b'{"format": "something else"}').decode()})
    assert bad.status_code == 400 and "isn't an accountant's changes file" in bad.json()["detail"]
    wrong = {"format": "publisher-pro-accountant-changes", "copy_id": "nope", "copy_created_at": "2026-01-01"}
    bad = api.post("/api/accountant-copy/changes/preview",
                   json={"content_base64": base64.b64encode(__import__("json").dumps(wrong).encode()).decode()})
    assert bad.status_code == 400 and "different accountant's copy" in bad.json()["detail"]
    assert api.delete("/api/accountant-copy").status_code == 200
    assert api.get("/api/accountant-copy").json()["status"] is None
    assert api.delete("/api/accountant-copy").status_code == 400
