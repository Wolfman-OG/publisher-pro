"""Stage 8: suppliers, purchase orders, bills, bill payments and cheques,
expenses, transfers, deposits, statement import and reconciliation."""

import base64
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.conftest import login


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"], "ledger out of balance"
    return {r["code"]: Decimal(r["debit"]) - Decimal(r["credit"]) for r in data["rows"]}


def acct(api, code):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == code)


def tax(api, code):
    return next(t["id"] for t in api.get("/api/tax-codes").json() if t["code"] == code)


@pytest.fixture()
def supplies(api):
    v = api.post("/api/vendors", json={"name": "Kingston Hardware Ltd", "terms_days": 30, "trn": "123456789"}).json()
    other = api.post("/api/vendors", json={"name": "JPS"}).json()
    item = api.post("/api/items", json={"code": "CEM", "name": "Cement bag", "price": "1500", "cost": "1000"}).json()
    return {"v": v, "other": other, "item": item, "bank": acct(api, "1010"), "cash": acct(api, "1000")}


def line(desc="Cement", qty="10", price="1000", **kw):
    return {"description": desc, "quantity": qty, "unit_price": price, **kw}


def test_vendors(api, supplies):
    assert supplies["v"]["trn"] == "123-456-789" and supplies["v"]["balance"] == "0.00"
    dup = api.post("/api/vendors", json={"name": "kingston hardware ltd"})
    assert dup.status_code == 400 and "already a supplier" in dup.json()["detail"]
    upd = api.put(f"/api/vendors/{supplies['v']['id']}", json={**supplies["v"], "print_name": "Kingston Hardware"})
    assert upd.json()["print_name"] == "Kingston Hardware"
    bad = api.put(f"/api/vendors/{supplies['v']['id']}", json={**supplies["v"], "default_account_id": supplies["bank"]})
    assert bad.status_code == 400


def test_bill_posting_and_duplicates(api, supplies):
    v = supplies["v"]
    r = api.post("/api/bills", json={"vendor_id": v["id"], "vendor_ref": "KH-881", "bill_date": "2026-12-01",
                                     "lines": [line(item_id=supplies["item"]["id"]),
                                               line("Delivery", "1", "2000", account_id=acct(api, "6100") if False
                                                    else None, tax_code_id=tax(api, "E"))]})
    assert r.status_code == 400 and "choose the account" in r.json()["detail"]  # delivery line has no account
    expense = next(a for a in api.get("/api/accounts").json() if a["type"] == "expense" and a["subtype"] == "expense")
    r = api.post("/api/bills", json={"vendor_id": v["id"], "vendor_ref": "KH-881", "bill_date": "2026-12-01",
                                     "lines": [line(item_id=supplies["item"]["id"]),
                                               line("Delivery", "1", "2000", account_id=expense["id"],
                                                    tax_code_id=tax(api, "E"))]})
    assert r.status_code == 201, r.text
    bill = r.json()
    assert bill["number"] == "BILL-00001" and bill["due_date"] == "2026-12-31"
    assert bill["subtotal"] == "12000.00" and bill["tax_total"] == "1500.00" and bill["total"] == "13500.00"
    books = tb(api)
    assert books["5000"] == Decimal("10000.00")          # cement to cost of sales (item has no purchase account)
    assert books[expense["code"]] == Decimal("2000.00")
    assert books["1300"] == Decimal("1500.00")           # GCT to claim back
    assert books["2000"] == Decimal("-13500.00")         # owed
    assert api.get(f"/api/vendors/{v['id']}").json()["balance"] == "13500.00"
    again = api.post("/api/bills", json={"vendor_id": v["id"], "vendor_ref": "kh-881", "bill_date": "2026-12-02",
                                         "lines": [line(item_id=supplies["item"]["id"])]})
    assert again.status_code == 400 and "already entered as BILL-00001" in again.json()["detail"]
    api.post(f"/api/bills/{bill['id']}/void", json={"reason": "wrong"})
    assert tb(api) == {}


def test_purchase_order_billed_in_parts(api, supplies):
    po = api.post("/api/purchase-orders", json={"vendor_id": supplies["v"]["id"], "order_date": "2026-12-01",
                                                "lines": [line(item_id=supplies["item"]["id"], qty="100")]}).json()
    assert po["number"] == "PO-00001" and po["status"] == "open" and po["total"] == "115000.00"
    assert tb(api) == {}  # orders don't post
    pdf = api.get(f"/api/purchase-orders/{po['id']}/pdf")
    assert pdf.content.startswith(b"%PDF")
    lid = po["lines"][0]["id"]
    b1 = api.post("/api/bills/from-order", json={"purchase_order_id": po["id"], "bill_date": "2026-12-05",
                                                 "vendor_ref": "D1", "lines": [{"line_id": lid, "quantity": "40"}]})
    assert b1.status_code == 201, b1.text
    assert b1.json()["subtotal"] == "40000.00" and b1.json()["purchase_order_number"] == "PO-00001"
    assert api.get(f"/api/purchase-orders/{po['id']}").json()["status"] == "partial"
    too_many = api.post("/api/bills/from-order", json={"purchase_order_id": po["id"], "bill_date": "2026-12-06",
                                                       "lines": [{"line_id": lid, "quantity": "61"}]})
    assert too_many.status_code == 400 and "only 60 left" in too_many.json()["detail"]
    changed = api.put(f"/api/purchase-orders/{po['id']}", json={"vendor_id": supplies["v"]["id"],
                                                                "order_date": "2026-12-01", "lines": [line()]})
    assert changed.status_code == 400
    b2 = api.post("/api/bills/from-order", json={"purchase_order_id": po["id"], "bill_date": "2026-12-08"}).json()
    assert b2["subtotal"] == "60000.00"
    assert api.get(f"/api/purchase-orders/{po['id']}").json()["status"] == "closed"
    api.post(f"/api/bills/{b2['id']}/void", json={"reason": "x"})
    assert api.get(f"/api/purchase-orders/{po['id']}/remaining").json()[0]["remaining"] == "60.0000"
    assert api.post(f"/api/purchase-orders/{po['id']}/cancel").json()["status"] == "cancelled"
    tb(api)


def test_pay_bills_by_cheque(api, supplies):
    v = supplies["v"]
    b1 = api.post("/api/bills", json={"vendor_id": v["id"], "bill_date": "2026-11-01",
                                      "lines": [line(item_id=supplies["item"]["id"])]}).json()  # 11,500
    b2 = api.post("/api/bills", json={"vendor_id": v["id"], "bill_date": "2026-11-15",
                                      "lines": [line(item_id=supplies["item"]["id"], qty="2")]}).json()  # 2,300
    jps = api.post("/api/bills", json={"vendor_id": supplies["other"]["id"], "bill_date": "2026-11-15",
                                       "lines": [line(item_id=supplies["item"]["id"], qty="1")]}).json()
    assert api.get("/api/cheques/next-number").json()["next_number"] == "1001"
    over = api.post("/api/bill-payments", json={"vendor_id": v["id"], "payment_date": "2026-12-01",
                                                "allocations": [{"bill_id": b2["id"], "amount": "2400"}]})
    assert over.status_code == 400 and "only has 2,300.00" in over.json()["detail"]
    wrong = api.post("/api/bill-payments", json={"vendor_id": v["id"], "payment_date": "2026-12-01",
                                                 "allocations": [{"bill_id": jps["id"], "amount": "10"}]})
    assert wrong.status_code == 400 and "another supplier" in wrong.json()["detail"]
    p = api.post("/api/bill-payments", json={"vendor_id": v["id"], "payment_date": "2026-12-01", "method": "cheque",
                                             "allocations": [{"bill_id": b1["id"], "amount": "11500"},
                                                             {"bill_id": b2["id"], "amount": "1000"}]})
    assert p.status_code == 201, p.text
    pay = p.json()
    assert pay["cheque_number"] == "1001" and pay["amount"] == "12500.00" and pay["number"] == "BP-00001"
    assert api.get(f"/api/bills/{b1['id']}").json()["status"] == "paid"
    assert api.get(f"/api/bills/{b2['id']}").json()["balance"] == "1300.00"
    assert api.get(f"/api/vendors/{v['id']}").json()["balance"] == "1300.00"
    assert api.get("/api/cheques/next-number").json()["next_number"] == "1002"
    reuse = api.post("/api/bill-payments", json={"vendor_id": v["id"], "payment_date": "2026-12-02",
                                                 "cheque_number": "1001",
                                                 "allocations": [{"bill_id": b2["id"], "amount": "100"}]})
    assert reuse.status_code == 400 and "already been used" in reuse.json()["detail"]
    books = tb(api)
    assert books["1010"] == Decimal("-12500.00")
    cheque = api.get(f"/api/cheques/bill-payment/{pay['id']}/pdf")
    assert cheque.status_code == 200 and cheque.content.startswith(b"%PDF")
    # Bills with payments can't be voided; voiding the payment reopens them.
    assert api.post(f"/api/bills/{b1['id']}/void", json={"reason": "x"}).status_code == 400
    api.post(f"/api/bill-payments/{pay['id']}/void", json={"reason": "cheque lost"})
    assert api.get(f"/api/bills/{b1['id']}").json()["status"] == "open"
    assert tb(api).get("1010") is None
    # A voided cheque's number may be used again.
    assert api.get("/api/cheques/next-number").json()["next_number"] == "1001"
    transfer = api.post("/api/bill-payments", json={"vendor_id": v["id"], "payment_date": "2026-12-03",
                                                    "method": "bank_transfer", "reference": "NCB 7781",
                                                    "allocations": [{"bill_id": b2["id"], "amount": "2300"}]}).json()
    assert transfer["cheque_number"] is None
    assert api.get(f"/api/cheques/bill-payment/{transfer['id']}/pdf").status_code == 400


def test_expenses(api, supplies):
    expense = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "expense")
    r = api.post("/api/expenses", json={"expense_date": "2026-12-03", "method": "cheque", "lines": [
        line("Office chairs", "2", "5000", account_id=expense["id"])]})
    assert r.status_code == 400 and "who was paid" in r.json()["detail"]
    e = api.post("/api/expenses", json={"payee_name": "Courts Jamaica", "expense_date": "2026-12-03",
                                        "method": "cheque", "memo": "Chairs", "lines": [
            line("Office chairs", "2", "5000", account_id=expense["id"])]}).json()
    assert e["cheque_number"] == "1001" and e["total"] == "11500.00" and e["payee"] == "Courts Jamaica"
    cash = api.post("/api/expenses", json={"vendor_id": supplies["other"]["id"], "expense_date": "2026-12-04",
                                           "method": "cash", "lines": [
            line("Light bill", "1", "8000", account_id=expense["id"], tax_code_id=tax(api, "E"))]}).json()
    books = tb(api)
    assert books["1010"] == Decimal("-11500.00") and books["1000"] == Decimal("-8000.00")
    assert books[expense["code"]] == Decimal("18000.00") and books["1300"] == Decimal("1500.00")
    words = api.get("/api/cheques/words", params={"amount": "11500"}).json()["words"]
    assert words == "Eleven thousand five hundred dollars and 00/100"
    assert api.get(f"/api/cheques/expense/{e['id']}/pdf").content.startswith(b"%PDF")
    api.post(f"/api/expenses/{cash['id']}/void", json={"reason": "duplicate"})
    assert tb(api).get("1000") is None


def test_amount_in_words():
    from server.services.purchasing import amount_in_words

    assert amount_in_words(Decimal("1")) == "One dollar and 00/100"
    assert amount_in_words(Decimal("101.5")) == "One hundred and one dollars and 50/100"
    assert amount_in_words(Decimal("1234567.89")) == (
        "One million two hundred and thirty-four thousand five hundred and sixty-seven dollars and 89/100")
    assert amount_in_words(Decimal("2005")) == "Two thousand and five dollars and 00/100"


def test_unpaid_bills_report(api, supplies):
    today = date.today()
    for d in (today - timedelta(days=100), today - timedelta(days=10)):
        api.post("/api/bills", json={"vendor_id": supplies["v"]["id"], "bill_date": d.isoformat(),
                                     "lines": [line(item_id=supplies["item"]["id"], qty="1")]})
    rep = api.get("/api/reports/unpaid-bills").json()
    v = rep["vendors"][0]
    assert v["vendor_name"] == "Kingston Hardware Ltd" and v["total"] == "2300.00"
    assert v["over 90"] == "0.00" and v["61-90"] == "1150.00" and v["current"] == "1150.00"
    assert rep["totals"]["total"] == "2300.00"


def test_transfers_and_deposits(api, supplies):
    loan = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "long_term_liability")
    d = api.post("/api/banking/deposits", json={"account_id": supplies["bank"], "deposit_date": "2026-12-01",
                                                "received_from": "NCB", "lines": [
            {"account_id": loan["id"], "description": "Business loan", "amount": "500000"}]})
    assert d.status_code == 201 and d.json()["number"] == "DEP-00001"
    t = api.post("/api/banking/transfers", json={"transfer_date": "2026-12-02", "from_account_id": supplies["bank"],
                                                 "to_account_id": supplies["cash"], "amount": "20000"})
    assert t.status_code == 201
    same = api.post("/api/banking/transfers", json={"transfer_date": "2026-12-02", "from_account_id": supplies["bank"],
                                                    "to_account_id": supplies["bank"], "amount": "1"})
    assert same.status_code == 400
    books = tb(api)
    assert books["1010"] == Decimal("480000.00") and books["1000"] == Decimal("20000.00")
    reg = api.get(f"/api/banking/register/{supplies['bank']}").json()
    assert [(r["type"], r["money_in"], r["money_out"], r["balance"]) for r in reg["rows"]] == [
        ("Deposit", "500000.00", "0.00", "500000.00"), ("Transfer", "0.00", "20000.00", "480000.00")]
    accounts = {a["code"]: a for a in api.get("/api/banking/accounts").json()}
    assert accounts["1010"]["balance"] == "480000.00"


CSV = """Account,123456789
Statement,December 2026

Date,Description,Reference,Debit,Credit
01/12/2026,OPENING DEPOSIT,,,"500,000.00"
03/12/2026,CHQ 1001,1001,"11,500.00",
05/12/2026,DIGICEL BUSINESS,,"5,750.00",
07/12/2026,INTEREST,,,125.50
09/12/2026,SERVICE CHARGE,,350.00,
"""


def _upload(api, account_id, text, name="dec.csv"):
    return api.post("/api/banking/statements/import", json={
        "account_id": account_id, "filename": name, "content_base64": base64.b64encode(text.encode()).decode()})


def test_statement_import_match_and_reconcile(api, supplies):
    bank = supplies["bank"]
    expense = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "expense")
    equity = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "equity")
    income = next(a for a in api.get("/api/accounts").json() if a["subtype"] == "other_income")
    api.post("/api/banking/deposits", json={"account_id": bank, "deposit_date": "2026-11-30", "lines": [
        {"account_id": equity["id"], "amount": "500000"}]})
    # Two cheques for 11,500: the statement's cheque number picks the right one.
    for payee in ("Courts Jamaica", "Wrong Payee"):
        api.post("/api/expenses", json={"payee_name": payee, "expense_date": "2026-12-02", "method": "cheque",
                                        "lines": [line("Chairs", "2", "5000", account_id=expense["id"])]})
    imp = _upload(api, bank, CSV)
    assert imp.status_code == 201, imp.text
    assert imp.json() == {**imp.json(), "format": "csv", "read": 5, "added": 5, "skipped": 0, "matched": 2}
    lines = {l["description"]: l for l in api.get(f"/api/banking/statements/{bank}/lines").json()}
    assert lines["CHQ 1001"]["matched_to"]["cheque_number"] == "1001"
    assert lines["OPENING DEPOSIT"]["status"] == "matched"
    assert lines["DIGICEL BUSINESS"]["status"] == "new" and lines["DIGICEL BUSINESS"]["amount"] == "-5750.00"
    assert _upload(api, bank, CSV).json()["added"] == 0  # same file again

    # Record the phone bill (GCT included) and the interest from the statement; ignore the fee for now.
    made = api.post(f"/api/banking/statement-lines/{lines['DIGICEL BUSINESS']['id']}/create",
                    json={"account_id": expense["id"], "tax_code_id": tax(api, "S")}).json()
    assert made["status"] == "matched" and made["created"]["type"] == "expense"
    exp = api.get(f"/api/expenses/{made['created']['id']}").json()
    assert exp["subtotal"] == "5000.00" and exp["tax_total"] == "750.00"
    api.post(f"/api/banking/statement-lines/{lines['INTEREST']['id']}/create", json={"account_id": income["id"]})
    api.post(f"/api/banking/statement-lines/{lines['SERVICE CHARGE']['id']}/unmatch", params={"ignore": True})

    # Reconcile: matched lines are ticked already; the fee isn't in the books, so it doesn't balance yet.
    rec = api.post("/api/banking/reconciliations", json={"account_id": bank, "statement_date": "2026-12-31",
                                                         "statement_balance": "482525.50"}).json()
    assert rec["opening_balance"] == "0.00" and rec["difference"] == "-350.00"
    fee = api.post("/api/expenses", json={"payee_name": "NCB", "expense_date": "2026-12-09", "method": "other",
                                          "lines": [line("Service charge", "1", "350", account_id=expense["id"],
                                                         tax_code_id=tax(api, "E"))]}).json()
    rec = api.get(f"/api/banking/reconciliations/{rec['id']}").json()
    fee_line = next(r for r in rec["rows"] if r["number"] == fee["number"])
    other_cheque = next(r for r in rec["rows"] if r["payee"] == "Wrong Payee")
    assert not fee_line["cleared"] and not other_cheque["cleared"]
    assert api.post(f"/api/banking/reconciliations/{rec['id']}/finish").status_code == 400
    rec = api.post(f"/api/banking/reconciliations/{rec['id']}/clear",
                   json={"line_ids": [fee_line["line_id"]], "cleared": True}).json()
    assert rec["difference"] == "0.00"
    done = api.post(f"/api/banking/reconciliations/{rec['id']}/finish").json()
    assert done["status"] == "finished"
    # The outstanding cheque stays for next month; a reconciled entry can't be voided.
    refused = api.post(f"/api/expenses/{exp['id']}/void", json={"reason": "x"})
    assert refused.status_code == 400 and "Undo that reconciliation first" in refused.json()["detail"]
    reg = api.get(f"/api/banking/register/{bank}").json()
    assert sum(1 for r in reg["rows"] if r["reconciled"]) == 5
    early = api.post("/api/banking/reconciliations", json={"account_id": bank, "statement_date": "2026-12-15",
                                                           "statement_balance": "0"})
    assert early.status_code == 400 and "already reconciled" in early.json()["detail"]
    nxt = api.post("/api/banking/reconciliations", json={"account_id": bank, "statement_date": "2027-01-31",
                                                         "statement_balance": "471025.50"}).json()
    assert nxt["opening_balance"] == "482525.50"
    assert [r["payee"] for r in nxt["rows"]] == ["Wrong Payee"]
    api.post(f"/api/banking/reconciliations/{nxt['id']}/cancel")
    assert api.post("/api/banking/reconciliations/undo-last", params={"account_id": bank}).status_code == 200
    assert api.post(f"/api/expenses/{exp['id']}/void", json={"reason": "x"}).status_code == 200
    tb(api)


OFX = """OFXHEADER:100
DATA:OFXSGML
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261205120000<TRNAMT>-2300.00<FITID>A1<NAME>JPS<MEMO>Electricity
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261206<TRNAMT>1000.00<FITID>A2<NAME>CASH DEPOSIT
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


def test_ofx_import_and_csv_variants(api, supplies):
    r = _upload(api, supplies["bank"], OFX, "dec.ofx").json()
    assert r["format"] == "ofx" and r["added"] == 2
    lines = api.get(f"/api/banking/statements/{supplies['bank']}/lines").json()
    assert {(l["description"], l["amount"]) for l in lines} == {("JPS - Electricity", "-2300.00"),
                                                                ("CASH DEPOSIT", "1000.00")}
    assert _upload(api, supplies["bank"], OFX, "dec.ofx").json()["skipped"] == 2
    single = 'Transaction Date,Details,Amount\n2026-12-10,POS PURCHASE,"(1,250.00)"\n2026-12-11,TRANSFER IN,300\n'
    r = _upload(api, supplies["cash"], single).json()
    assert r["added"] == 2
    amounts = sorted(l["amount"] for l in api.get(f"/api/banking/statements/{supplies['cash']}/lines").json())
    assert amounts == ["-1250.00", "300.00"]
    bad = _upload(api, supplies["cash"], "foo,bar\n1,2\n")
    assert bad.status_code == 400 and "column headings" in bad.json()["detail"]


def test_purchase_permissions(api, supplies):
    for name, role in (("sam", "sales"), ("vic", "viewer")):
        api.post("/api/users", json={"username": name, "full_name": name, "role": role, "password": "Temp1234x"})
    for name in ("sam", "vic"):
        h = {"Authorization": f"Bearer {login(api, name, 'Temp1234x').json()['token']}"}
        r = api.post("/api/bills", headers=h, json={"vendor_id": supplies["v"]["id"], "bill_date": "2026-12-01",
                                                    "lines": [line(item_id=supplies["item"]["id"])]})
        assert r.status_code == 403
        assert api.post("/api/banking/transfers", headers=h, json={
            "transfer_date": "2026-12-01", "from_account_id": supplies["bank"], "to_account_id": supplies["cash"],
            "amount": "1"}).status_code == 403
        assert api.get("/api/bills", headers=h).status_code == 200


def test_item_purchase_account(api, supplies):
    inventory = acct(api, "1200")
    item = api.put(f"/api/items/{supplies['item']['id']}", json={**supplies["item"], "expense_account_id": inventory})
    assert item.json()["expense_account_id"] == inventory
    api.post("/api/bills", json={"vendor_id": supplies["v"]["id"], "bill_date": "2026-12-01",
                                 "lines": [line(item_id=supplies["item"]["id"], qty="1")]})
    assert tb(api)["1200"] == Decimal("1000.00")
