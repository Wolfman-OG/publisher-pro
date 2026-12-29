"""Customer statements, balances and ageing, straight from the Accounts
Receivable ledger (every AR line records its customer), so a statement always
agrees with the books."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Customer, Invoice, JournalEntry, JournalLine
from server.services import ZERO, money
from server.services.posting import account_by_key

SOURCE_LABELS = {"invoice": "Invoice", "payment": "Payment", "credit_note": "Credit note", "refund": "Refund",
                 "journal": "Journal entry", "reversal": "Reversal", "offset": "Offset against our bill",
                 "revaluation": "Revaluation"}


def _ar_lines(db: Session, customer_id: int):
    ar = account_by_key(db, "accounts_receivable")
    return (select(JournalLine, JournalEntry)
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == ar.id, JournalLine.customer_id == customer_id,
                   JournalEntry.status == "posted"))


def balances(db: Session) -> dict[int, Decimal]:
    """What each customer owes now (negative = in credit)."""
    ar = account_by_key(db, "accounts_receivable")
    rows = db.execute(
        select(JournalLine.customer_id, func.sum(JournalLine.debit - JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.account_id == ar.id, JournalLine.customer_id.is_not(None),
               JournalEntry.status == "posted")
        .group_by(JournalLine.customer_id)
    ).all()
    return {cid: money(v) for cid, v in rows}


def _document_number(db: Session, entry: JournalEntry) -> str:
    from server.models import CreditNote, Payment, Refund

    from server.models import Offset

    model = {"invoice": Invoice, "payment": Payment, "credit_note": CreditNote, "refund": Refund,
             "offset": Offset}.get(entry.source_type)
    if model is not None and entry.source_id:
        doc = db.get(model, entry.source_id)
        if doc is not None:
            return doc.number
    return entry.number


def ageing(db: Session, customer_id: int, as_of: date) -> dict[str, Decimal]:
    buckets = {"current": ZERO, "1-30": ZERO, "31-60": ZERO, "61-90": ZERO, "over 90": ZERO}
    for inv in db.scalars(select(Invoice).where(Invoice.customer_id == customer_id, Invoice.status == "open",
                                                Invoice.invoice_date <= as_of)):
        days = (as_of - inv.due_date).days
        key = ("current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60
               else "61-90" if days <= 90 else "over 90")
        buckets[key] += inv.balance
    return buckets


def statement(db: Session, customer: Customer, date_from: date, date_to: date) -> dict:
    lines = db.execute(_ar_lines(db, customer.id).order_by(JournalEntry.entry_date, JournalEntry.id)).all()
    if customer.currency:  # in the customer's own currency: the foreign amounts only
        lines = [(l, e) for l, e in lines if l.foreign_amount is not None]

        def net(l):
            return l.foreign_amount
    else:
        def net(l):
            return l.debit - l.credit
    opening = sum((net(l) for l, e in lines if e.entry_date < date_from), ZERO)
    running = opening
    rows = []
    for l, e in lines:
        if not (date_from <= e.entry_date <= date_to):
            continue
        n = net(l)
        running += n
        rows.append({"date": e.entry_date, "type": SOURCE_LABELS.get(e.source_type, e.source_type),
                     "number": _document_number(db, e), "charges": money(max(n, ZERO)), "credits": money(max(-n, ZERO)),
                     "balance": money(running)})
    closing = money(running)
    return {"customer_id": customer.id, "customer_name": customer.name, "date_from": date_from,
            "date_to": date_to, "opening_balance": money(opening), "rows": rows, "closing_balance": closing,
            "currency": customer.currency,
            "ageing": ageing(db, customer.id, date_to)}
