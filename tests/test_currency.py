"""Stage 14b-2: foreign currency: rates, foreign invoices, payments, bills, bank
accounts and transfers, realised gains and losses, revaluation, and the guards."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from tests.conftest import account_id, tax_code_id


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"], "ledger out of balance"
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def line(desc="Consulting", qty="1", price="1000", **kw):
    return {"description": desc, "quantity": qty, "unit_price": price, **kw}


@pytest.fixture()
def usd(api):
    assert api.put("/api/currencies/USD", json={"is_active": True}).status_code == 200
    for d, r in (("2026-12-01", "155"), ("2026-12-15", "157"), ("2026-12-20", "158.50")):
        assert api.post("/api/exchange-rates", json={"currency": "USD", "rate_date": d, "rate": r}).status_code == 201
    cust = api.post("/api/customers", json={"name": "Miami Imports LLC", "currency": "USD", "terms_days": 30}).json()
    vend = api.post("/api/vendors", json={"name": "Florida Supply Co", "currency": "USD"}).json()
    bank = api.post("/api/accounts", json={"code": "1015", "name": "NCB US$ Account", "type": "asset",
                                           "subtype": "bank", "currency": "USD"}).json()
    return {"cust": cust, "vend": vend, "bank": bank["id"], "E": tax_code_id(api, "E")}


def invoice(api, usd, price="1000", on="2026-12-01", **kw):
    r = api.post("/api/invoices", json={"customer_id": usd["cust"]["id"], "invoice_date": on,
                                        "lines": [line(price=price, tax_code_id=usd["E"])], **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_currencies_and_rates(api):
    cur = {c["code"]: c for c in api.get("/api/currencies").json()}
    assert cur["JMD"]["home"] and cur["JMD"]["is_active"] and not cur["USD"]["is_active"]
    r = api.post("/api/customers", json={"name": "Off", "currency": "USD"})
    assert r.status_code == 400 and "not turned on" in r.json()["detail"]
    api.put("/api/currencies/USD", json={"is_active": True})
    assert api.put("/api/currencies/JMD", json={"is_active": False}).status_code == 400
    api.post("/api/exchange-rates", json={"currency": "USD", "rate_date": "2026-12-01", "rate": "155.25"})
    api.post("/api/exchange-rates", json={"currency": "USD", "rate_date": "2026-12-01", "rate": "155.5"})  # replaces
    assert api.get("/api/exchange-rate", params={"currency_code": "USD", "on": "2026-12-09"}).json()["rate"] == \
        "155.500000"
    assert api.get("/api/exchange-rate", params={"currency_code": "USD", "on": "2026-11-30"}).json()["rate"] is None
    assert len(api.get("/api/currencies/USD/rates").json()) == 1
    # Only bank and cash accounts can be foreign.
    r = api.post("/api/accounts", json={"code": "6999", "name": "x", "type": "expense", "subtype": "expense",
                                        "currency": "USD"})
    assert r.status_code == 400 and "bank and cash" in r.json()["detail"]
    c = api.post("/api/customers", json={"name": "US buyer", "currency": "usd"}).json()
    assert c["currency"] == "USD" and c["foreign_balance"] == "0.00"
    assert api.put("/api/currencies/USD", json={"is_active": False}).status_code == 400  # in use
    # Home currency chosen: stored as none.
    assert api.post("/api/customers", json={"name": "Local", "currency": "JMD"}).json()["currency"] is None


def test_invoice_and_payment_with_gain(api, usd):
    inv = invoice(api, usd)
    assert inv["currency"] == "USD" and inv["exchange_rate"] == "155.000000" and inv["home_total"] == "155000.00"
    assert inv["balance"] == "1000.00" and inv["home_balance"] == "155000.00"
    books = tb(api)
    assert books["1100"] == D("155000") and books["4000"] == D("-155000")
    c = api.get(f"/api/customers/{usd['cust']['id']}").json()
    assert c["balance"] == "155000.00" and c["foreign_balance"] == "1000.00"
    # Paid in US$ into the J$ bank at 157: a gain of 2,000.
    p = api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": "2026-12-15",
                                        "amount": "1000", "method": "bank_transfer",
                                        "deposit_account_id": account_id(api, "1010"),
                                        "allocations": [{"invoice_id": inv["id"], "amount": "1000"}]})
    assert p.status_code == 201, p.text
    assert p.json()["currency"] == "USD" and p.json()["exchange_rate"] == "157.000000"
    books = tb(api)
    assert books["1010"] == D("157000") and "1100" not in books and books["4960"] == D("-2000")
    assert api.get(f"/api/customers/{usd['cust']['id']}").json()["foreign_balance"] == "0.00"
    # Void: all back.
    api.post(f"/api/payments/{p.json()['id']}/void", json={"reason": "x"})
    books = tb(api)
    assert books["1100"] == D("155000") and "4960" not in books
    assert api.get(f"/api/invoices/{inv['id']}").json()["home_balance"] == "155000.00"


def test_part_payments_clear_exactly(api, usd):
    inv = invoice(api, usd, price="333.33", exchange_rate="155.123")
    assert inv["home_total"] == "51707.15"  # 333.33 x 155.123
    for on, amt in (("2026-12-15", "100"), ("2026-12-20", "233.33")):
        r = api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": on, "amount": amt,
                                            "method": "bank_transfer", "deposit_account_id": usd["bank"],
                                            "allocations": [{"invoice_id": inv["id"], "amount": amt}]})
        assert r.status_code == 201, r.text
    books = tb(api)
    assert "1100" not in books  # nothing left in receivables, not even a cent
    received = D("15700.00") + D("36982.81")  # 100 x 157 + 233.33 x 158.50
    assert books["1015"] == received and books["4960"] == -(received - D("51707.15"))
    accounts = {a["code"]: a for a in api.get("/api/accounts").json()}
    assert accounts["1015"]["currency"] == "USD"


def test_bill_paid_from_usd_account_and_transfer(api, usd):
    # Money into the US$ account from a customer, then pay a supplier's bill from it.
    inv = invoice(api, usd, price="2000")
    api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": "2026-12-01", "amount": "2000",
                                    "method": "bank_transfer", "deposit_account_id": usd["bank"],
                                    "allocations": [{"invoice_id": inv["id"], "amount": "2000"}]})
    bill = api.post("/api/bills", json={"vendor_id": usd["vend"]["id"], "bill_date": "2026-12-01",
                                        "lines": [line("Parts", price="500", account_id=account_id(api, "5000"),
                                                       tax_code_id=usd["E"])]}).json()
    assert bill["currency"] == "USD" and bill["home_total"] == "77500.00"
    jmd_bank = api.post("/api/bill-payments", json={"vendor_id": usd["vend"]["id"], "payment_date": "2026-12-15",
                                                    "method": "bank_transfer", "account_id": account_id(api, "1010"),
                                                    "allocations": [{"bill_id": bill["id"], "amount": "100"}]})
    assert jmd_bank.status_code == 201  # a US$ bill can be paid from a J$ account, converted
    api.post(f"/api/bill-payments/{jmd_bank.json()['id']}/void", json={"reason": "x"})
    bp = api.post("/api/bill-payments", json={"vendor_id": usd["vend"]["id"], "payment_date": "2026-12-15",
                                              "method": "bank_transfer", "account_id": usd["bank"],
                                              "allocations": [{"bill_id": bill["id"], "amount": "500"}]})
    assert bp.status_code == 201, bp.text
    books = tb(api)
    assert "2000" not in books and books["4960"] == D("1000")  # paid 78,500 for a 77,500 bill: a loss
    assert books["1015"] == D("310000") - D("78500")
    # A J$ customer can't pay into the US$ account.
    local = api.post("/api/customers", json={"name": "Local"}).json()
    r = api.post("/api/payments", json={"customer_id": local["id"], "payment_date": "2026-12-15", "amount": "10",
                                        "method": "bank_transfer", "deposit_account_id": usd["bank"]})
    assert r.status_code == 400 and "USD account" in r.json()["detail"]
    # Move US$1,000 to the J$ account: J$158,000 arrived (the day's rate is 157).
    t = api.post("/api/banking/transfers", json={"transfer_date": "2026-12-16", "from_account_id": usd["bank"],
                                         "to_account_id": account_id(api, "1010"), "amount": "1000",
                                         "to_amount": "158000"})
    assert t.status_code == 201, t.text
    books = tb(api)
    assert books["1010"] == D("158000") and books["1015"] == D("231500") - D("157000")
    assert "4960" not in books  # the 1,000 gain offsets the loss
    fb = {r["name"]: r for r in api.get("/api/foreign-balances", params={"as_of": "2026-12-31"}).json()["rows"]}
    assert D(fb["1015 NCB US$ Account"]["foreign"]) == D("500")
    # An expense paid from the US$ account.
    e = api.post("/api/expenses", json={"payee_name": "Bank charges", "expense_date": "2026-12-20",
                                        "method": "bank_transfer", "account_id": usd["bank"],
                                        "lines": [line("Wire fee", price="25", account_id=account_id(api, "6100"),
                                                       tax_code_id=usd["E"])]})
    assert e.status_code == 201, e.text
    assert e.json()["currency"] == "USD" and tb(api)["6100"] == D("3962.50")


def test_revaluation_and_reversal(api, usd):
    inv = invoice(api, usd)  # US$1,000 at 155
    p = api.post("/api/revaluations/preview", json={"revalue_date": "2026-12-31", "rates": {"USD": "160"}}).json()
    row = next(r for r in p["rows"] if r["kind"] == "receivable")
    assert row["foreign"] == "1000.00" and row["booked"] == "155000.00" and row["change"] == "5000.00"
    assert p["total_gain"] == "5000.00"
    rv = api.post("/api/revaluations", json={"revalue_date": "2026-12-31", "rates": {"USD": "160"}})
    assert rv.status_code == 201, rv.text
    assert tb(api, "2026-12-31")["1100"] == D("160000") and tb(api, "2026-12-31")["4970"] == D("-5000")
    assert tb(api, "2027-01-01")["1100"] == D("155000") and "4970" not in tb(api, "2027-01-01")
    again = api.post("/api/revaluations", json={"revalue_date": "2026-12-31", "rates": {"USD": "161"}})
    assert again.status_code == 400 and "already revalued" in again.json()["detail"]
    # The rate used was saved.
    assert api.get("/api/exchange-rate", params={"currency_code": "USD", "on": "2026-12-31"}).json()["rate"] == \
        "160.000000"
    # Paying in January at 159 is measured against the original 155: realised gain 4,000.
    api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": "2027-01-10", "amount": "1000",
                                    "method": "bank_transfer", "deposit_account_id": account_id(api, "1010"),
                                    "exchange_rate": "159",
                                    "allocations": [{"invoice_id": inv["id"], "amount": "1000"}]})
    books = tb(api)
    assert "1100" not in books and books["4960"] == D("-4000")
    assert api.post(f"/api/revaluations/{rv.json()['id']}/undo").json()["status"] == "void"
    assert "4970" not in tb(api, "2026-12-31")
    assert api.get("/api/revaluations").json()[0]["status"] == "void"


def test_prepayment_applied_later_and_statement(api, usd):
    pay = api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": "2026-12-01",
                                          "amount": "500", "method": "bank_transfer",
                                          "deposit_account_id": usd["bank"]}).json()  # held at 155
    inv = invoice(api, usd, price="500", on="2026-12-15")  # at 157
    r = api.post(f"/api/customers/{usd['cust']['id']}/apply-credit",
                 json={"source_type": "payment", "source_id": pay["id"], "invoice_id": inv["id"], "amount": "500",
                       "applied_date": "2026-12-15"})
    assert r.status_code == 200, r.text
    books = tb(api)
    assert "1100" not in books and books["4960"] == D("1000")  # invoiced at 78,500, received 77,500
    st = api.get(f"/api/customers/{usd['cust']['id']}/statement",
                 params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert st["currency"] == "USD" and st["closing_balance"] == "0.00"
    assert [(r["charges"], r["credits"]) for r in st["rows"]] == [("0.00", "500.00"), ("500.00", "0.00")]
    assert api.get(f"/api/customers/{usd['cust']['id']}/statement/pdf",
                   params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).status_code == 200
    assert api.get(f"/api/invoices/{inv['id']}/pdf").status_code == 200


def test_guards(api, usd):
    cid = usd["cust"]["id"]
    r = api.post("/api/sales-receipts", json={"customer_id": cid, "receipt_date": "2026-12-01", "method": "cash",
                                              "lines": [line(tax_code_id=usd["E"])]})
    assert r.status_code == 400 and "billed in USD" in r.json()["detail"], r.text
    r = api.post("/api/journal", json={"entry_date": "2026-12-01", "lines": [
        {"account_id": usd["bank"], "debit": "100"}, {"account_id": account_id(api, "3000"), "credit": "100"}]})
    assert r.status_code == 400 and "is in USD" in r.json()["detail"]
    r = api.post("/api/banking/deposits", json={"account_id": usd["bank"], "deposit_date": "2026-12-01",
                                        "lines": [{"account_id": account_id(api, "3000"), "amount": "100"}]})
    assert r.status_code == 400 and "is in USD" in r.json()["detail"]
    r = api.post("/api/invoices", json={"customer_id": cid, "invoice_date": "2026-11-01",
                                        "lines": [line(tax_code_id=usd["E"])]})
    assert r.status_code == 400 and "no exchange rate for USD" in r.json()["detail"]
    invoice(api, usd)
    r = api.put(f"/api/customers/{cid}", json={**usd["cust"], "currency": None})
    assert r.status_code == 400 and "can't be changed" in r.json()["detail"]
    r = api.put(f"/api/accounts/{usd['bank']}", json={"code": "1015", "name": "NCB US$ Account", "type": "asset",
                                                      "subtype": "bank", "currency": "USD"})
    assert r.status_code == 200  # same currency: fine
    ageing = api.get("/api/reports/run/ar_ageing", params={"as_of": "2026-12-31"}).json()
    total = next(r for r in ageing["rows"] if r["style"] == "total")["cells"]["total"]
    assert total == "155000.00"


def test_currency_reports(api, usd):
    inv = invoice(api, usd)
    api.post("/api/payments", json={"customer_id": usd["cust"]["id"], "payment_date": "2026-12-15", "amount": "400",
                                    "method": "bank_transfer", "deposit_account_id": usd["bank"],
                                    "allocations": [{"invoice_id": inv["id"], "amount": "400"}]})
    rep = api.get("/api/reports/run/foreign_balances", params={"as_of": "2026-12-20"}).json()
    rows = {r["cells"].get("name"): r["cells"] for r in rep["rows"]}
    assert rows["Miami Imports LLC"]["foreign"] == "600.00" and rows["Miami Imports LLC"]["booked"] == "93000.00"
    assert rows["Miami Imports LLC"]["value"] == "95100.00"  # at 158.50
    assert rows["1015 NCB US$ Account"]["booked"] == "62800.00" and rows["1015 NCB US$ Account"]["value"] == "63400.00"
    assert rows["Total unrealised gain (loss)"]["gain"] == "2700.00"
    g = api.get("/api/reports/run/exchange_gains", params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    total = next(r for r in g["rows"] if r["style"] == "total")["cells"]["gain"]
    assert total == "800.00"  # 400 received at 157 against 155
