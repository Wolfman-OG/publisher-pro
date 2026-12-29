"""GCT reports: the summary for the GCT return (output tax on sales less input
tax on purchases) and the document-by-document detail behind it."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Bill, CreditNote, Expense, Invoice, SalesReceipt, TaxCode
from server.reports.engine import ZERO, Col, Report, balances, company_name, period_label, report
from server.services.posting import account_by_key


def _sales_docs(db, date_from, date_to):
    for inv in db.scalars(select(Invoice).where(Invoice.status != "void", Invoice.invoice_date.between(date_from, date_to))):
        yield 1, inv, inv.invoice_date, "Invoice", inv.customer.name
    for r in db.scalars(select(SalesReceipt).where(SalesReceipt.status != "void",
                                                   SalesReceipt.receipt_date.between(date_from, date_to))):
        yield 1, r, r.receipt_date, "Sales receipt", r.customer.name
    for cn in db.scalars(select(CreditNote).where(CreditNote.status != "void",
                                                  CreditNote.credit_date.between(date_from, date_to))):
        yield -1, cn, cn.credit_date, "Credit note", cn.customer.name


def _purchase_docs(db, date_from, date_to):
    for b in db.scalars(select(Bill).where(Bill.status != "void", Bill.bill_date.between(date_from, date_to))):
        yield 1, b, b.bill_date, "Bill", b.vendor.name
    for e in db.scalars(select(Expense).where(Expense.status != "void", Expense.expense_date.between(date_from, date_to))):
        yield 1, e, e.expense_date, "Expense", e.payee


def _by_code(docs) -> dict:
    out: dict[int, list] = defaultdict(lambda: [ZERO, ZERO])
    for sign, doc, *_ in docs:
        for l in doc.lines:
            out[l.tax_code_id][0] += sign * l.amount
            out[l.tax_code_id][1] += sign * l.tax_amount
    return out


@report("gct_summary", "GCT Summary", "Tax",
        "Output GCT on sales less input GCT on purchases for a period: the figures for the GCT return.",
        ["date_range"])
def gct_summary(db: Session, date_from: date, date_to: date) -> Report:
    codes = {t.id: t for t in db.scalars(select(TaxCode))}
    rep = Report("gct_summary", "GCT Summary", period_label(date_from, date_to),
                 [Col("name", "Item"), Col("net", "Amount before GCT", "money"), Col("gct", "GCT", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))

    def section(title, data):
        rep.add("section", 0, None, name=title)
        tn = tg = ZERO
        for cid in sorted(data, key=lambda c: codes[c].code):
            n, g = data[cid]
            if n == 0 and g == 0:
                continue
            t = codes[cid]
            label = {"taxable": "Taxable", "zero": "Zero-rated", "exempt": "Exempt"}.get(t.kind, t.kind)
            rep.add("normal", 1, None, name=f"{t.code} - {t.name} ({label})", net=n, gct=g)
            tn += n
            tg += g
        rep.add("subtotal", 0, None, name=f"Total {title.lower()}", net=tn, gct=tg)
        return tg

    out_tax = section("Sales (output tax)", _by_code(_sales_docs(db, date_from, date_to)))
    in_tax = section("Purchases (input tax)", _by_code(_purchase_docs(db, date_from, date_to)))
    net = out_tax - in_tax
    rep.add("total", 0, None, name="GCT payable to TAJ" if net >= 0 else "GCT refund due from TAJ", gct=abs(net))
    # Check against the ledger.
    bal = balances(db, date_from, date_to)
    ledger_out = -bal.get(account_by_key(db, "gct_payable").id, ZERO)
    ledger_in = bal.get(account_by_key(db, "gct_recoverable").id, ZERO)
    if ledger_out != out_tax or ledger_in != in_tax:
        rep.notes.append(f"The GCT accounts show output {ledger_out:,.2f} and input {ledger_in:,.2f} for the period; "
                         "the difference is from journal entries made directly to those accounts.")
    rep.notes.append("Check the figures against the boxes on TAJ's current GCT return form before filing.")
    return rep


@report("gct_detail", "GCT Detail", "Tax", "Every document with GCT in the period.", ["date_range"])
def gct_detail(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("gct_detail", "GCT Detail", period_label(date_from, date_to),
                 [Col("date", "Date", "date"), Col("document", "Document"), Col("name", "Customer / supplier"),
                  Col("net", "Before GCT", "money"), Col("gct", "GCT", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    for title, gen in (("Output tax (sales)", _sales_docs), ("Input tax (purchases)", _purchase_docs)):
        rep.add("section", 0, None, document=title)
        rows = sorted(gen(db, date_from, date_to), key=lambda r: (r[2], r[1].number))
        tn = tg = ZERO
        for sign, doc, d, label, name in rows:
            if doc.tax_total == 0 and doc.subtotal == 0:
                continue
            n, g = sign * doc.subtotal, sign * doc.tax_total
            tn += n
            tg += g
            rep.add("normal", 1, {"type": label.lower().replace(" ", "_"), "id": doc.id}, date=d,
                    document=f"{label} {doc.number}", name=name, net=n, gct=g)
        rep.add("subtotal", 0, None, document=f"Total {title.lower()}", net=tn, gct=tg)
    return rep
