"""Stages 3 and 4, end to end: a quote PDF becomes a paid invoice.

Done-when checks from the build guide:
- stage 3: totals are verified and nothing posts to the ledger;
- stage 4: a quote reaches a paid invoice on a fresh install.
"""

import base64
import shutil
from decimal import Decimal

import pytest

from tests.conftest import account_id, tax_code_id
from tests.samples.make_quotes import code_first_quote, description_first_quote


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def tb(api, as_of="2026-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"]
    return {r["code"]: (Decimal(r["debit"]), Decimal(r["credit"])) for r in data["rows"]}


@pytest.fixture()
def stocked(api):
    """A customer and the items from the sample quote."""
    cust = api.post("/api/customers", json={"name": "Blue Mountain Hardware Ltd", "terms_days": 30}).json()
    for code, name, price in (("CEM-42", "Cement 42.5kg bag", "1850"), ("RB-12", "Rebar 12mm x 6m", "1420"),
                              ("BLK-6", "Concrete block 6in", "185")):
        assert api.post("/api/items", json={"code": code, "name": name, "price": price}).status_code == 201
    return cust


def extract(api, pdf):
    r = api.post("/api/pdf/extract", json={"filename": "quote.pdf", "content_base64": b64(pdf)})
    assert r.status_code == 200, r.text
    return r.json()


def test_extract_matches_customer_and_items(api, stocked):
    data = extract(api, code_first_quote())
    assert data["customer_match"]["id"] == stocked["id"]
    reasons = [l["match"]["reason"] for l in data["lines"]]
    assert reasons == ["code", "code", "code", "none"]  # SAND-T is not an item yet
    assert data["lines_total"] == data["subtotal"] == "242000.00"
    assert api.get("/api/journal").json() == []


def test_extract_rejects_non_pdf(api):
    r = api.post("/api/pdf/extract", json={"filename": "x.pdf", "content_base64": b64(b"hello")})
    assert r.status_code == 400 and "not a PDF" in r.json()["detail"]


def estimate_from_pdf(api, data, customer_id):
    lines = [{"item_id": l["match"]["id"], "description": l["description"], "quantity": l["quantity"],
              "unit_price": l["unit_price"]} for l in data["lines"]]
    return api.post("/api/estimates", json={
        "customer_id": customer_id, "estimate_date": data["quote_date"], "reference": data["quote_number"],
        "source_filename": data["filename"], "lines": lines, "expected_subtotal": data["subtotal"]})


def test_estimate_totals_verified_and_nothing_posted(api, stocked):
    data = extract(api, code_first_quote())
    r = estimate_from_pdf(api, data, stocked["id"])
    assert r.status_code == 201, r.text
    est = r.json()
    assert est["number"] == "EST-00001" and est["status"] == "draft"
    assert est["subtotal"] == data["subtotal"]
    assert est["tax_total"] == data["tax"] and est["total"] == data["total"]  # 15% GCT agrees with the PDF
    assert api.get("/api/journal").json() == []  # estimates never post
    assert tb(api) == {}

    # A wrong quantity is caught against the PDF subtotal.
    data["lines"][0]["quantity"] = "41"
    bad = estimate_from_pdf(api, data, stocked["id"])
    assert bad.status_code == 400 and "PDF subtotal" in bad.json()["detail"]


def test_quote_to_paid_invoice(api, stocked):
    data = extract(api, code_first_quote())
    est = estimate_from_pdf(api, data, stocked["id"]).json()
    assert api.post(f"/api/estimates/{est['id']}/status", json={"status": "accepted"}).json()["status"] == "accepted"

    pdf = api.get(f"/api/estimates/{est['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    inv = api.post(f"/api/estimates/{est['id']}/invoice", json={"invoice_date": "2026-12-14"}).json()
    assert inv["number"] == "INV-00001" and inv["status"] == "open"
    assert inv["total"] == "278300.00" and inv["due_date"] == "2027-01-13"
    assert api.get(f"/api/estimates/{est['id']}").json()["status"] == "converted"
    again = api.post(f"/api/estimates/{est['id']}/invoice", json={})
    assert again.status_code == 400

    books = tb(api)
    assert books["1100"] == (Decimal("278300.00"), 0)  # receivable
    assert books["4000"] == (0, Decimal("242000.00"))  # sales
    assert books["2100"] == (0, Decimal("36300.00"))   # GCT payable

    # Part payment, then the rest.
    bank = account_id(api, "1010")
    p1 = api.post("/api/payments", json={"customer_id": stocked["id"], "payment_date": "2026-12-20",
                                         "amount": "100000", "method": "cheque", "reference": "CHQ 1001",
                                         "deposit_account_id": bank,
                                         "allocations": [{"invoice_id": inv["id"], "amount": "100000"}]})
    assert p1.status_code == 201, p1.text
    assert api.get(f"/api/invoices/{inv['id']}").json()["balance"] == "178300.00"
    over = api.post("/api/payments", json={"customer_id": stocked["id"], "payment_date": "2026-12-21",
                                           "amount": "200000", "method": "cash",
                                           "allocations": [{"invoice_id": inv["id"], "amount": "200000"}]})
    assert over.status_code == 400 and "still owing" in over.json()["detail"]
    p2 = api.post("/api/payments", json={"customer_id": stocked["id"], "payment_date": "2026-12-28",
                                         "amount": "178300.00", "method": "bank_transfer",
                                         "allocations": [{"invoice_id": inv["id"], "amount": "178300.00"}]})
    assert p2.status_code == 201
    paid = api.get(f"/api/invoices/{inv['id']}").json()
    assert paid["status"] == "paid" and paid["balance"] == "0.00" and len(paid["payments"]) == 2

    books = tb(api)
    assert "1100" not in books                       # nothing owing
    assert books["1010"] == (Decimal("278300.00"), 0)
    assert api.get("/api/invoices", params={"status": "open"}).json() == []

    printed = api.get(f"/api/invoices/{inv['id']}/pdf")
    assert printed.status_code == 200 and printed.content.startswith(b"%PDF")

    # Voiding a payment re-opens the invoice; an invoice with payments can't be voided.
    assert api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "x"}).status_code == 400
    assert api.post(f"/api/payments/{p2.json()['id']}/void", json={"reason": "bounced"}).json()["status"] == "void"
    reopened = api.get(f"/api/invoices/{inv['id']}").json()
    assert reopened["status"] == "open" and reopened["balance"] == "178300.00"
    assert tb(api)["1100"] == (Decimal("178300.00"), 0)


def test_direct_invoice_with_mixed_gct(api, stocked):
    exempt = tax_code_id(api, "E")
    inv = api.post("/api/invoices", json={"customer_id": stocked["id"], "invoice_date": "2026-12-01", "lines": [
        {"description": "Delivery", "quantity": "1", "unit_price": "3500", "tax_code_id": exempt},
        {"item_id": 1, "description": "Cement", "quantity": "3", "unit_price": "1850"},
    ]})
    assert inv.status_code == 201, inv.text
    body = inv.json()
    assert body["subtotal"] == "9050.00" and body["tax_total"] == "832.50" and body["total"] == "9882.50"
    assert api.post(f"/api/invoices/{body['id']}/void", json={"reason": "wrong customer"}).json()["status"] == "void"
    assert tb(api) == {}


def test_gct_uses_rate_on_invoice_date(api, stocked):
    old = api.post("/api/invoices", json={"customer_id": stocked["id"], "invoice_date": "2020-03-15", "lines": [
        {"description": "Old sale", "quantity": "1", "unit_price": "1000"}]}).json()
    assert old["tax_total"] == "165.00"  # 16.5% before 1 April 2020


def test_unapplied_payment_becomes_customer_credit(api, stocked):
    inv = api.post("/api/invoices", json={"customer_id": stocked["id"], "invoice_date": "2026-12-01", "lines": [
        {"description": "Sale", "quantity": "1", "unit_price": "1000"}]}).json()
    r = api.post("/api/payments", json={"customer_id": stocked["id"], "payment_date": "2026-12-02",
                                        "amount": "1500", "method": "cash",
                                        "allocations": [{"invoice_id": inv["id"], "amount": "1150"}]})
    assert r.status_code == 201, r.text
    credits = api.get(f"/api/customers/{stocked['id']}/credits").json()
    assert [(c["source_type"], c["amount"]) for c in credits] == [("payment", "350.00")]
    over = api.post("/api/payments", json={"customer_id": stocked["id"], "payment_date": "2026-12-02",
                                           "amount": "10", "method": "cash",
                                           "allocations": [{"invoice_id": inv["id"], "amount": "20"}]})
    assert over.status_code == 400


def test_description_first_pdf_to_estimate(api):
    cust = api.post("/api/customers", json={"name": "Mandeville Roofing Company"}).json()
    data = extract(api, description_first_quote())
    assert data["customer_match"]["id"] == cust["id"]
    r = estimate_from_pdf(api, data, cust["id"])
    assert r.status_code == 201 and r.json()["total"] == data["total"]


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="PostgreSQL client tools not installed")
def test_backup_and_restore(api, stocked, tmp_path):
    api.app.state.settings.backup_dir = tmp_path
    made = api.post("/api/backups")
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    assert (tmp_path / name).read_bytes().startswith(b"PGDMP")

    api.post("/api/customers", json={"name": "Added after the backup"})
    assert len(api.get("/api/customers").json()) == 2

    downloaded = api.get(f"/api/backups/{name}")
    assert downloaded.content.startswith(b"PGDMP")
    assert api.get("/api/backups/..%2Fetc%2Fpasswd").status_code in (400, 404)

    r = api.post(f"/api/backups/{name}/restore")
    assert r.status_code == 200, r.text
    assert r.json()["safety_backup"].startswith("before-restore-")
    assert [c["name"] for c in api.get("/api/customers").json()] == ["Blue Mountain Hardware Ltd"]

    # The safety copy undoes the restore.
    api.post(f"/api/backups/{r.json()['safety_backup']}/restore")
    assert len(api.get("/api/customers").json()) == 2

    up = api.post("/api/backups/upload", json={"filename": "copy.dump", "content_base64": b64(downloaded.content)})
    assert up.status_code == 201 and up.json()["name"].startswith("uploaded-")
    junk = api.post("/api/backups/upload", json={"filename": "x.dump", "content_base64": b64(b"nope")})
    assert junk.status_code == 400
