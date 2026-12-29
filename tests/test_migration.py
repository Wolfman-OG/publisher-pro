"""Stage 12: importing a company from QuickBooks Desktop 2024 export files.

Uses the sample company in tests/samples/qb2024.py: its IIF lists and reports,
all worked out from the same simulated transactions."""

from __future__ import annotations

import base64
from decimal import Decimal as D

import pytest

from server.migration.readers import read
from server.migration.readers.common import ReadError, amount, clean_name, date_order, to_date
from tests.samples import qb2024


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# -- readers ----------------------------------------------------------------------------------

def test_helpers():
    assert clean_name("6200 · Utilities:6210 · Electricity") == ("Utilities:Electricity", "6210")
    assert clean_name("Accounts Receivable") == ("Accounts Receivable", None)
    assert amount("(1,234.50)") == D("-1234.50") and amount("1,234.5") == D("1234.50") and amount(None) == 0
    assert amount("-6,900.00") == D("-6900.00") and amount(12.5) == D("12.50")
    assert date_order(["05/01/2026", "25/03/2026"]) == "dmy"
    assert date_order(["03/25/2026"]) == "mdy"
    assert to_date("05/01/2026", "dmy").isoformat() == "2026-01-05"
    assert to_date("05/01/2026", "mdy").isoformat() == "2026-05-01"
    assert to_date("Nov 30, 26").isoformat() == "2026-11-30"


def test_read_every_sample_file():
    files = qb2024.files()
    kinds = {read(n, d)[0] for n, d in files.items()}
    assert kinds == {"iif", "trial_balance", "journal", "open_invoices", "unpaid_bills", "inventory_valuation"}
    kind, lists = read("Port Antonio Hardware lists.IIF", files["Port Antonio Hardware lists.IIF"])
    names = {a["name"]: a for a in lists["accounts"]}
    assert names["Utilities:Electricity"]["number"] == "6210" and names["Estimates"]["posting"] is False
    blue = next(c for c in lists["customers"] if c["name"] == "Blue Lagoon Villas")
    assert blue["trn"] == "123-456-789" and blue["terms_days"] == 30
    folly = next(c for c in lists["customers"] if c["name"] == "Folly Point Builders")
    assert folly["trn"] == "234-567-890" and folly["terms_days"] == 15
    assert lists["jobs"][0]["customer"] == "Errol Flynn Marina" and lists["jobs"][0]["job"] == "Dock Repairs"
    assert {s["reason"] for s in lists["items_skipped"]} == {"sales tax item", "subtotal", "discount"}
    assert lists["tax_items"][0]["rate"] == "15"
    paint = next(i for i in lists["items"] if i["name"] == "Paint:Exterior 5 gal")
    assert paint["code"] == "Exterior 5 gal" and paint["track_stock"] and paint["asset_account"] == "Inventory Asset"
    _, tb = read("tb.xlsx", files["Trial Balance Nov 2026.xlsx"])
    assert tb["as_of"].isoformat() == "2026-11-30" and tb["total_debit"] == tb["total_credit"]
    exp = qb2024.expected()
    for a in tb["accounts"]:
        assert a["debit"] - a["credit"] == exp["balances"][a["name"]]


def test_journal_csv_with_day_first_dates():
    files = qb2024.files(csv_journal=True)
    kind, jn = read("Journal 2026.CSV", files["Journal 2026.CSV"])
    assert kind == "journal" and jn["date_order"] == "dmy"
    assert len(jn["transactions"]) == qb2024.expected()["transactions"]
    first = jn["transactions"][0]
    assert first["type"] == "General Journal" and first["date"].isoformat() == "2026-01-01"
    assert sum(l["debit"] for l in first["lines"]) == sum(l["credit"] for l in first["lines"])
    # The same report in Excel gives the same transactions.
    _, jx = read("Journal 2026.xlsx", qb2024.files()["Journal 2026.xlsx"])
    assert [t["date"] for t in jx["transactions"]] == [t["date"] for t in jn["transactions"]]


def test_unreadable_files():
    with pytest.raises(ReadError, match="isn't one of the reports"):
        read("notes.csv", b"Shopping,list\nbread,milk\n")
    with pytest.raises(ReadError, match="old Excel 97-2003"):
        read("old.xls", b"\xd0\xcf\x11\xe0 not really")
    with pytest.raises(ReadError, match="before its !ACCNT heading"):
        read("bad.iif", b"ACCNT\tCash\n")


# -- the import through the API -----------------------------------------------------------------

def new_import(api, files=None):
    s = api.post("/api/migration").json()
    for name, data in (files or qb2024.files()).items():
        r = api.post(f"/api/migration/{s['id']}/files", json={"filename": name, "content_base64": b64(data)})
        assert r.status_code == 201, r.text
        s = r.json()["session"]
    return s


def run_all(api, sid, seconds=5.0):
    for _ in range(200):
        r = api.post(f"/api/migration/{sid}/run", params={"seconds": seconds})
        assert r.status_code == 200, r.text
        if r.json()["finished"]:
            return r.json()
    raise AssertionError("the import didn't finish")


def tb_codes(api, as_of="2026-11-30"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def test_check_before_import(api):
    s = new_import(api, {k: v for k, v in qb2024.files().items() if "Open Invoices" not in k})
    assert s["cutover_date"] == "2026-11-30" and s["date_order"] in (None, "dmy")
    check = s["check"]
    assert not check["ok"]
    assert any("Customers owe" in p["text"] for p in check["problems"] if p["level"] == "error")
    assert check["counts"]["customers"] == 6 and check["counts"]["items"] == 7 and check["counts"]["history"] == 132
    r = api.post(f"/api/migration/{s['id']}/start")
    assert r.status_code == 400 and "Customers owe" in r.json()["detail"]
    # Suggested mapping: special accounts matched, the rest new with QuickBooks' numbers where free.
    accts = {a["code"]: a for a in api.get("/api/accounts").json()}
    m = s["settings"]["accounts"]
    assert m["Accounts Receivable"] == {"action": "map", "account_id": accts["1100"]["id"], "why": "same job"}
    assert m["Sales Tax Payable"]["account_id"] == accts["2100"]["id"]
    assert m["GCT Input Tax"]["account_id"] == accts["1300"]["id"]
    assert m["Inventory Asset"]["account_id"] == accts["1200"]["id"]
    assert m["Retained Earnings"]["account_id"] == accts["3900"]["id"]
    assert m["Cost of Goods Sold"]["account_id"] == accts["5000"]["id"]
    assert m["Undeposited Funds"]["action"] == "create" and m["Undeposited Funds"]["code"] != "1350"
    assert m["Utilities:Electricity"] == {"action": "create", "code": "6210", "name": "Utilities - Electricity",
                                          "type": "expense", "subtype": "expense", "description": None, "why": "new"}
    assert m["Petty Cash"]["subtype"] == "cash" and m["NCB Chequing"]["subtype"] == "bank"
    assert "Estimates" not in m
    tax = {t["code"]: t["id"] for t in api.get("/api/tax-codes").json()}
    assert s["settings"]["tax_codes"] == {"Non": tax["E"], "Tax": tax["S"]}
    # Discarding an import that hasn't started.
    assert api.delete(f"/api/migration/{s['id']}").status_code == 200


def test_full_import_matches_quickbooks(api):
    s = new_import(api)
    assert s["check"]["ok"], s["check"]["problems"]
    sid = s["id"]
    # Map NCB to the app's own chequing account instead of a new one.
    accts = {a["code"]: a for a in api.get("/api/accounts").json()}
    r = api.put(f"/api/migration/{sid}", json={"accounts": {"NCB Chequing": {"action": "map",
                                                                              "account_id": accts["1010"]["id"]}}})
    assert r.status_code == 200, r.text
    assert api.post(f"/api/migration/{sid}/start").status_code == 200
    assert api.post(f"/api/migration/{sid}/files", json={"filename": "x.iif", "content_base64": b64(b"!ACCNT\tNAME\n")}).status_code == 400
    done = run_all(api, sid)
    assert done["status"] == "loaded"
    s = api.get(f"/api/migration/{sid}").json()
    res = s["result"]
    assert res["ok"], [(sec["title"], [r for r in sec["rows"] if D(str(r.get("difference", 0))) != 0])
                       for sec in res["sections"]]
    assert "adds up to the Trial Balance" in res["archive_note"]

    exp = qb2024.expected()
    tb = tb_codes(api)
    assert tb["1010"] == exp["balances"]["NCB Chequing"]
    assert tb["1100"] == sum(exp["customers"].values())
    assert -tb["2000"] == sum(exp["vendors"].values())
    assert tb["1200"] == exp["balances"]["Inventory Asset"]
    assert -tb["2100"] == -exp["balances"]["Sales Tax Payable"]
    assert tb["6210"] == exp["balances"]["Utilities:Electricity"]
    assert tb.get("3999", D("0")) == 0            # the clearing account ends at zero

    # Lists
    custs = {c["name"]: c for c in api.get("/api/customers", params={"include_inactive": True}).json()}
    assert custs["Blue Lagoon Villas"]["trn"] == "123-456-789" and custs["Folly Point Builders"]["terms_days"] == 15
    assert custs["Navy Island Resort"]["is_active"] is False
    tax = {t["code"]: t["id"] for t in api.get("/api/tax-codes").json()}
    assert custs["Rio Grande Rafting"]["tax_code_id"] == tax["E"]
    jobs = api.get("/api/jobs").json()
    assert [j["name"] for j in jobs] == ["Dock Repairs"]
    vends = {v["name"]: v for v in api.get("/api/vendors").json()}
    assert vends["Caribbean Cement Co"]["print_name"] == "Caribbean Cement Company Ltd"
    assert vends["Caribbean Cement Co"]["trn"] == "000-111-222"
    items = {i["code"]: i for i in api.get("/api/items").json()}
    assert set(items) == {"Cement 42.5kg", "Paint", "Exterior 5 gal", "Rebar 1/2in", "Installation", "Delivery",
                          "Special Order"}
    assert items["Installation"]["kind"] == "service" and D(items["Installation"]["price"]) == 3500
    assert items["Exterior 5 gal"]["track_stock"] and D(items["Exterior 5 gal"]["quantity_on_hand"]) == 27
    assert D(items["Cement 42.5kg"]["average_cost"]) == D("1100")
    assert items["Rebar 1/2in"]["preferred_vendor_id"] == vends["Kingston Hardware Supply"]["id"]

    # Open invoices can be paid here; the credit can be used.
    invs = [i for i in api.get("/api/invoices").json() if i["status"] == "open"]
    assert len(invs) == 4
    dock = next(i for i in invs if i["reference"] == "QuickBooks invoice 1023")
    assert D(dock["total"]) == D("122500.00") and dock["invoice_date"] == "2026-11-06"
    bank = accts["1010"]["id"]
    pay = api.post("/api/payments", json={"customer_id": dock["customer_id"], "payment_date": "2026-12-05",
                                          "amount": "122500.00", "method": "bank_transfer", "deposit_account_id": bank,
                                          "allocations": [{"invoice_id": dock["id"], "amount": "122500.00"}]})
    assert pay.status_code == 201, pay.text
    credits = api.get(f"/api/customers/{custs['Blue Lagoon Villas']['id']}/credits").json()
    assert [D(c["amount"]) for c in credits] == [D("6670.00")]
    # Bills can be paid.
    bills = [b for b in api.get("/api/bills").json() if b["status"] == "open"]
    assert sorted(b["vendor_ref"] for b in bills) == ["IP-388", "JPS-1126", "KHS-104"]

    # The archive
    found = api.get("/api/migration/archive/entries", params={"q": "JPS"}).json()
    assert found["total"] >= 11 and "Check" in found["types"]
    entry = api.get(f"/api/migration/archive/entries/{found['entries'][0]['id']}").json()
    assert sum(D(l["debit"]) for l in entry["lines"]) == sum(D(l["credit"]) for l in entry["lines"])
    x = api.get("/api/migration/archive/export.xlsx", params={"q": "Folly"})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    pdf = api.get(f"/api/migration/{sid}/comparison.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    # Finishing tidies the chart of accounts.
    out = api.post(f"/api/migration/{sid}/finish").json()
    assert out["status"] == "finished"
    assert "QuickBooks Migration Clearing" in out["made_inactive"] and "Prepaid Expenses" in out["made_inactive"]
    active = {a["code"] for a in api.get("/api/accounts").json() if a["is_active"]}
    assert "2200" in active and "6000" in active   # payroll accounts stay
    assert api.delete(f"/api/migration/{sid}").status_code == 400
    # A new company starts with a clean slate: the next import must be in an empty company.
    s2 = api.post("/api/migration").json()
    assert any("already has transactions" in p["text"] for p in s2["check"]["problems"])


def test_resume_after_a_failure(api, monkeypatch):
    s = new_import(api)
    sid = s["id"]
    api.post(f"/api/migration/{sid}/start")
    from server.migration import loader

    real = loader.step_bills
    calls = {"n": 0}

    def failing(c, limit):
        calls["n"] += 1
        if calls["n"] == 1:
            real(c, 2)        # does part of the work...
            raise loader.BusinessError("Power cut")  # ...then fails: that part is undone
        return real(c, limit)

    monkeypatch.setitem(loader.RUNNERS, "bills", failing)
    r = None
    for _ in range(50):
        r = api.post(f"/api/migration/{sid}/run", params={"seconds": 5})
        if r.status_code == 400:
            break
    assert r.status_code == 400 and r.json()["detail"] == "Power cut"
    s = api.get(f"/api/migration/{sid}").json()
    steps = {st["key"]: st for st in s["progress"]["steps"]}
    assert steps["invoices"]["finished"] and not steps["bills"]["finished"]
    assert len([b for b in api.get("/api/bills").json()]) == 0   # the failed batch left nothing behind
    done = run_all(api, sid)
    assert done["finished"]
    res = api.get(f"/api/migration/{sid}").json()["result"]
    assert res["ok"]
    assert len(api.get("/api/bills").json()) == 3 and len(api.get("/api/invoices").json()) == 4


def test_small_batches_give_the_same_books(api, monkeypatch):
    from server.migration import loader

    monkeypatch.setattr(loader, "BATCH", 2)
    s = new_import(api, qb2024.files(csv_journal=True))
    api.post(f"/api/migration/{s['id']}/start")
    calls = 0
    while True:
        r = api.post(f"/api/migration/{s['id']}/run", params={"seconds": 0.2}).json()
        calls += 1
        if r["finished"]:
            break
    assert calls >= 3
    assert api.get(f"/api/migration/{s['id']}").json()["result"]["ok"]


def test_differences_are_reported(api):
    """Stock that doesn't add up to the Inventory Asset balance is allowed (with a warning)
    and shows up in the comparison."""
    files = qb2024.files()
    c = qb2024.build()
    c.stock["Rebar 1/2in"][1] += D("1200")          # QuickBooks' valuation says one bar's worth more
    files["Inventory Valuation Summary.xlsx"] = qb2024._xlsx(qb2024.inventory_rows(c))
    s = new_import(api, files)
    assert s["check"]["ok"]
    assert any("Inventory Valuation adds up" in p["text"] for p in s["check"]["problems"])
    api.post(f"/api/migration/{s['id']}/start")
    run_all(api, s["id"])
    res = api.get(f"/api/migration/{s['id']}").json()["result"]
    assert not res["ok"] and res["differences"] == 1
    stock = next(sec for sec in res["sections"] if sec["title"] == "Stock on hand")
    total = stock["rows"][-1]
    assert total["item"] == "Total stock against the inventory account(s)" and D(total["difference"]) == D("1200")


def test_permissions(api):
    from tests.conftest import login

    r = api.post("/api/users", json={"username": "clerk", "full_name": "Clerk", "password": "Secret123",
                                     "role": "sales", "must_change_password": False})
    assert r.status_code == 201, r.text
    token = login(api, "clerk", "Secret123").json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert api.post("/api/migration", headers=headers).status_code == 403
    assert api.get("/api/migration", headers=headers).status_code == 403
