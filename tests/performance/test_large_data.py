"""Stage 13: how the app copes with a lot of data.

Two years of a busy shop: 1,000 customers, 300 items, 6,000 invoices, 4,000
payments and 1,500 bills (about 30,000 ledger lines), then the screens and
reports people use every day are timed. Also imports a large QuickBooks company.

Slow, so it only runs when asked:
    PUBLISHER_PRO_PERF=1 pytest tests/performance -s
The timings are written to docs/performance.md.
"""

from __future__ import annotations

import os
import random
import time
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("PUBLISHER_PRO_PERF"), reason="set PUBLISHER_PRO_PERF=1 to run")

RESULTS: list[tuple[str, float, float]] = []   # (what, seconds, limit)
START = date(2025, 1, 1)


def timed(what: str, limit: float, fn):
    t = time.perf_counter()
    out = fn()
    secs = time.perf_counter() - t
    RESULTS.append((what, secs, limit))
    assert secs < limit, f"{what} took {secs:.2f}s (limit {limit}s)"
    return out


def fill(database, n_customers=1000, n_items=300, n_invoices=6000, n_payments=4000, n_bills=1500):
    from sqlalchemy import select

    from server.models import Account, User
    from server.services.bills import create_bill
    from server.services.invoicing import create_invoice
    from server.services.payments import receive_payment
    from shared.schemas import BillIn, InvoiceIn, PaymentIn
    from server.models import Customer, Item, Vendor

    rnd = random.Random(7)
    with database.session_factory() as db:
        admin = db.scalar(select(User)).id
        bank = db.scalar(select(Account).where(Account.system_key == "bank")).id
        rent = db.scalar(select(Account).where(Account.code == "6100")).id
        from server.models import TaxCode

        std = db.scalar(select(TaxCode).where(TaxCode.code == "S")).id
        sales = db.scalar(select(Account).where(Account.system_key == "sales")).id
        custs = [Customer(name=f"Customer {i:04d} {rnd.choice(['Brown', 'Smith', 'Campbell', 'Williams', 'Reid'])} Ltd",
                          terms_days=30, is_active=True, custom={}) for i in range(n_customers)]
        db.add_all(custs)
        items = [Item(code=f"ITM-{i:04d}", name=f"Product {i}", kind="product", unit="each",
                      price=D(rnd.randint(500, 20000)), cost=D(0), income_account_id=sales, tax_code_id=std,
                      track_stock=False, is_active=True, custom={}) for i in range(n_items)]
        db.add_all(items)
        vends = [Vendor(name=f"Supplier {i:03d}", terms_days=30, is_active=True, custom={}) for i in range(60)]
        db.add_all(vends)
        db.commit()
        days = 730
        invoices = []
        t = time.perf_counter()
        for n in range(n_invoices):
            c = rnd.choice(custs)
            lines = [{"item_id": it.id, "description": it.name, "quantity": str(rnd.randint(1, 10)),
                      "unit_price": str(it.price)} for it in rnd.sample(items, 3)]
            inv = create_invoice(db, InvoiceIn(customer_id=c.id, invoice_date=START + timedelta(days=n * days // n_invoices),
                                               lines=lines), admin)
            invoices.append(inv)
            if n % 500 == 499:
                db.commit()
        db.commit()
        RESULTS.append((f"Posting {n_invoices:,} invoices (each)", (time.perf_counter() - t) / n_invoices, 0.25))
        for inv in rnd.sample(invoices, n_payments):
            receive_payment(db, PaymentIn(customer_id=inv.customer_id, payment_date=inv.invoice_date + timedelta(days=20),
                                          amount=inv.total, method="bank_transfer", deposit_account_id=bank,
                                          allocations=[{"invoice_id": inv.id, "amount": str(inv.total)}]), admin)
        db.commit()
        for n in range(n_bills):
            v = rnd.choice(vends)
            create_bill(db, BillIn(vendor_id=v.id, vendor_ref=f"V{n}", bill_date=START + timedelta(days=n * days // n_bills),
                                   lines=[{"account_id": rent, "description": "Supplies", "unit_price": str(rnd.randint(1000, 90000))}]),
                        admin)
            if n % 500 == 499:
                db.commit()
        db.commit()
        from server.models import JournalLine
        from sqlalchemy import func

        return db.scalar(select(func.count()).select_from(JournalLine)), custs[0].id


def test_a_busy_company(api, database):
    lines, cust = fill(database)
    assert lines > 30000
    end = START + timedelta(days=729)
    get = lambda url, **p: api.get(url, params=p)  # noqa: E731

    def ok(r):
        assert r.status_code == 200, r.text[:200]
        return r

    timed("Trial balance", 3, lambda: ok(get("/api/reports/run/trial_balance", as_of=end.isoformat())))
    timed("Profit and loss, one year", 3, lambda: ok(get("/api/reports/run/profit_and_loss", date_from="2026-01-01",
                                                         date_to=end.isoformat())))
    timed("Balance sheet", 3, lambda: ok(get("/api/reports/run/balance_sheet", as_of=end.isoformat())))
    timed("Customer balances by age", 4, lambda: ok(get("/api/reports/run/ar_ageing", as_of=end.isoformat())))
    timed("Sales by customer, two years", 4, lambda: ok(get("/api/reports/run/sales_by_customer",
                                                            date_from=START.isoformat(), date_to=end.isoformat())))
    sales = next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == "4000")
    timed("General ledger, sales account, one year", 5,
          lambda: ok(get("/api/reports/run/general_ledger", date_from="2026-01-01", date_to=end.isoformat(),
                         account_id=sales)))
    timed("GCT summary, one quarter", 3, lambda: ok(get("/api/reports/run/gct_summary", date_from="2026-10-01",
                                                        date_to="2026-12-31")))
    timed("Customer list (1,000)", 2, lambda: ok(get("/api/customers")))
    timed("Invoice list (6,000)", 3, lambda: ok(get("/api/invoices")))
    timed("Search 'Campbell'", 2, lambda: ok(get("/api/search", q="Campbell")))
    timed("Customer statement", 2, lambda: ok(get(f"/api/customers/{cust}/statement", date_from=START.isoformat(),
                                                  date_to=end.isoformat())))
    timed("Profit and loss as Excel", 4, lambda: ok(get("/api/reports/export/profit_and_loss.xlsx",
                                                        date_from="2026-01-01", date_to=end.isoformat())))
    item = api.get("/api/items").json()[0]
    timed("Saving a new invoice", 1, lambda: api.post("/api/invoices", json={
        "customer_id": cust, "invoice_date": end.isoformat(),
        "lines": [{"item_id": item["id"], "description": "x", "quantity": "1", "unit_price": "100"}]}))
    RESULTS.append((f"Ledger lines in the test company: {lines:,}", 0, 0))


def test_a_large_quickbooks_import(api):
    import base64

    from tests.samples import qb2024

    files = timed("Making a QuickBooks company with 9,000+ transactions", 120,
                  lambda: qb2024.files(csv_journal=True, extra_sales=3000))
    s = api.post("/api/migration").json()
    for name, data in files.items():
        r = api.post(f"/api/migration/{s['id']}/files", json={"filename": name,
                                                             "content_base64": base64.b64encode(data).decode()})
        assert r.status_code == 201, r.text
        s = r.json()["session"]
    assert s["check"]["ok"], s["check"]["problems"]
    api.post(f"/api/migration/{s['id']}/start")

    def run():
        while not api.post(f"/api/migration/{s['id']}/run", params={"seconds": 10}).json()["finished"]:
            pass

    timed("Importing it (lists, balances, open items, archive, comparison)", 180, run)
    res = api.get(f"/api/migration/{s['id']}").json()["result"]
    assert res["ok"]
    timed("Searching the archive", 2, lambda: api.get("/api/migration/archive/entries", params={"q": "Cash"}))


def teardown_module(module):
    if not RESULTS:
        return
    out = ["# Performance", "", "Measured by `PUBLISHER_PRO_PERF=1 pytest tests/performance -s` on the build machine",
           f"(2 CPU cores, PostgreSQL 16) on {date.today():%d %B %Y}. A shop PC is usually faster.", "",
           "| What | Time | Limit |", "| --- | --- | --- |"]
    for what, secs, limit in RESULTS:
        if limit:
            t = f"{secs * 1000:.0f} ms" if secs < 1 else f"{secs:.1f} s"
            out.append(f"| {what} | {t} | {limit:g} s |")
        else:
            out.append(f"| {what} | | |")
    Path(__file__).resolve().parents[2].joinpath("docs", "performance.md").write_text("\n".join(out) + "\n")
