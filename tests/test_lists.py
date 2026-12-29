"""Stage 2: chart of accounts, GCT codes, customers and items."""

from tests.conftest import account_id, tax_code_id


def test_default_chart_is_loaded(api):
    accounts = api.get("/api/accounts").json()
    keys = {a["system_key"] for a in accounts if a["system_key"]}
    assert {"cash", "bank", "accounts_receivable", "gct_payable", "sales", "retained_earnings"} <= keys
    codes = {a["code"]: a["name"] for a in accounts}
    assert codes["2100"].startswith("GCT Payable")
    assert len(accounts) >= 40


def test_gct_rate_depends_on_date(api):
    s = tax_code_id(api, "S")
    rate = lambda on: api.get(f"/api/tax-codes/{s}/rate", params={"on": on}).json()["rate"]  # noqa: E731
    assert rate("2020-03-31") == "16.5000"
    assert rate("2020-04-01") == "15.0000"
    tr = tax_code_id(api, "TR")
    assert api.get(f"/api/tax-codes/{tr}/rate", params={"on": "2027-03-31"}).json()["rate"] == "10.0000"
    assert api.get(f"/api/tax-codes/{tr}/rate", params={"on": "2027-04-01"}).json()["rate"] == "15.0000"
    codes = {t["code"]: t for t in api.get("/api/tax-codes").json()}
    assert codes["T"]["current_rate"] == "25.0000"
    assert codes["E"]["kind"] == "exempt"


def test_add_tax_rate(api):
    s = tax_code_id(api, "S")
    r = api.post(f"/api/tax-codes/{s}/rates", json={"effective_from": "2030-01-01", "rate": "16"})
    assert r.status_code == 201
    assert r.json()["rates"][-1]["rate"] == "16.0000"
    dup = api.post(f"/api/tax-codes/{s}/rates", json={"effective_from": "2030-01-01", "rate": "17"})
    assert dup.status_code == 400
    z = tax_code_id(api, "Z")
    assert api.post(f"/api/tax-codes/{z}/rates", json={"effective_from": "2030-01-01", "rate": "5"}).status_code == 400


def test_account_create_and_rules(api):
    r = api.post("/api/accounts", json={"code": "1030", "name": "NCB Savings", "type": "asset", "subtype": "bank"})
    assert r.status_code == 201
    assert api.post("/api/accounts", json={"code": "1030", "name": "X", "type": "asset", "subtype": "bank"}).status_code == 400
    assert api.post("/api/accounts", json={"code": "1031", "name": "X", "type": "asset", "subtype": "income"}).status_code == 400
    ar = next(a for a in api.get("/api/accounts").json() if a["system_key"] == "accounts_receivable")
    body = {**{k: ar[k] for k in ("code", "name", "type", "subtype")}, "is_active": False}
    r = api.put(f"/api/accounts/{ar['id']}", json=body)
    assert r.status_code == 400 and "automatically" in r.json()["detail"]


def test_account_type_locked_once_used(api):
    bank, misc = account_id(api, "1010"), account_id(api, "6990")
    api.post("/api/journal", json={"entry_date": "2026-02-01", "lines": [
        {"account_id": misc, "debit": "5"}, {"account_id": bank, "credit": "5"}]})
    r = api.put(f"/api/accounts/{misc}", json={"code": "6990", "name": "Misc", "type": "asset", "subtype": "current_asset"})
    assert r.status_code == 400 and "transactions" in r.json()["detail"]
    r = api.put(f"/api/accounts/{misc}", json={"code": "6990", "name": "Sundry Expenses", "type": "expense", "subtype": "other_expense"})
    assert r.status_code == 200 and r.json()["name"] == "Sundry Expenses"


def test_customers(api):
    r = api.post("/api/customers", json={"name": "  Island Grill Ltd ", "trn": "111222333", "terms_days": 15})
    assert r.status_code == 201
    c = r.json()
    assert c["name"] == "Island Grill Ltd" and c["trn"] == "111-222-333"
    api.post("/api/customers", json={"name": "Kingston Bakery"})
    assert [x["name"] for x in api.get("/api/customers", params={"search": "grill"}).json()] == ["Island Grill Ltd"]
    upd = api.put(f"/api/customers/{c['id']}", json={**c, "phone": "876-555-0199", "is_active": False})
    assert upd.status_code == 200
    assert "Island Grill Ltd" not in [x["name"] for x in api.get("/api/customers").json()]
    assert "Island Grill Ltd" in [x["name"] for x in api.get("/api/customers", params={"include_inactive": True}).json()]
    assert api.post("/api/customers", json={"name": "X", "trn": "12"}).status_code == 422


def test_items_default_account_and_tax(api):
    r = api.post("/api/items", json={"code": "CEM-42", "name": "Cement 42.5kg bag", "price": "1850"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["income_account_id"] == account_id(api, "4000")
    assert item["tax_code_id"] == tax_code_id(api, "S")
    assert api.post("/api/items", json={"code": "cem-42", "name": "dup"}).status_code == 400
    bad = api.post("/api/items", json={"code": "X1", "name": "X", "income_account_id": account_id(api, "1010")})
    assert bad.status_code == 400 and "income account" in bad.json()["detail"]
    assert [i["code"] for i in api.get("/api/items", params={"search": "cement"}).json()] == ["CEM-42"]
