"""Bank transfers, other deposits and the account register."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import (Account, BankDeposit, BankDepositLine, BankTransfer, JournalEntry, JournalLine,
                           Reconciliation)
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.numbering import next_number
from server.services.posting import LineIn, post_entry, void_entry

MONEY_SUBTYPES = ("bank", "cash")


def money_account(db: Session, account_id: int, allow_card: bool = False) -> Account:
    acc = get_or_404(db, Account, account_id, "Account")
    ok = acc.subtype in MONEY_SUBTYPES or (allow_card and acc.subtype == "current_liability")
    if not ok:
        raise BusinessError(f"{acc.name} is not a bank or cash account")
    if not acc.is_active:
        raise BusinessError(f"{acc.name} is inactive")
    return acc


def create_transfer(db: Session, payload, user_id: Optional[int]) -> BankTransfer:
    src = money_account(db, payload.from_account_id, allow_card=True)
    dst = money_account(db, payload.to_account_id, allow_card=True)
    if src.id == dst.id:
        raise BusinessError("Choose two different accounts")
    amount = money(payload.amount)
    from server.services import currency

    fc, tc = currency.account_currency(db, src), currency.account_currency(db, dst)
    to_amount = money(payload.to_amount) if getattr(payload, "to_amount", None) else None
    if fc == tc:
        to_amount = None if fc is None else amount
    t = BankTransfer(number=next_number(db, "transfer"), transfer_date=payload.transfer_date, from_account_id=src.id,
                     to_account_id=dst.id, amount=amount, memo=(payload.memo or "").strip() or None, created_by=user_id)
    db.add(t)
    db.flush()
    label = f"Transfer {t.number}: {src.name} to {dst.name}"
    if fc is None and tc is None:
        lines = [LineIn(dst.id, debit=amount, description=label), LineIn(src.id, credit=amount, description=label)]
    else:
        given = getattr(payload, "exchange_rate", None)
        if fc:  # out of a foreign account: its amount at the day's rate
            out_home = currency.to_home(amount, currency.resolve_rate(db, fc, t.transfer_date, given))
        else:
            out_home = amount
        if tc is None:  # into a home account: what arrived is its home value
            to_amount = to_amount or out_home
            in_home = to_amount
        else:
            if to_amount is None:
                r = currency.resolve_rate(db, tc, t.transfer_date, None if fc else given)
                to_amount = money(out_home / r)
            in_home = out_home
        lines = [currency.bank_line(dst.id, tc, to_amount, debit=in_home, description=label),
                 currency.bank_line(src.id, fc, -amount, credit=out_home, description=label)]
        gl = currency.gain_loss_line(db, in_home - out_home, f"Exchange difference on transfer {t.number}")
        if gl:
            lines.append(gl)
        t.to_amount = to_amount
    t.journal_entry_id = post_entry(db, t.transfer_date, lines,
                                    memo=label, source_type="transfer", source_id=t.id, user_id=user_id).id
    db.flush()
    return t


def create_deposit(db: Session, payload, user_id: Optional[int]) -> BankDeposit:
    acc = money_account(db, payload.account_id)
    from server.services.currency import account_currency

    if account_currency(db, acc):
        raise BusinessError(f"{acc.name} is in {acc.currency}. Record money coming into it as a customer payment "
                            "or a transfer.")
    if not payload.lines:
        raise BusinessError("Add at least one line")
    d = BankDeposit(number=next_number(db, "deposit"), deposit_date=payload.deposit_date, account_id=acc.id,
                    received_from=(payload.received_from or "").strip() or None,
                    memo=(payload.memo or "").strip() or None, created_by=user_id)
    total = ZERO
    for n, l in enumerate(payload.lines, start=1):
        src = get_or_404(db, Account, l.account_id, "Account")
        if src.id == acc.id:
            raise BusinessError(f"Line {n}: choose where the money came from, not the account it goes into")
        if src.subtype in ("accounts_receivable", "accounts_payable"):
            raise BusinessError(f"Line {n}: use Receive Payment for customer payments")
        d.lines.append(BankDepositLine(line_no=n, account_id=src.id, description=(l.description or "").strip() or None,
                                       amount=money(l.amount)))
        total += money(l.amount)
    d.total = total
    db.add(d)
    db.flush()
    label = f"Deposit {d.number}" + (f" from {d.received_from}" if d.received_from else "")
    lines = [LineIn(acc.id, debit=total, description=label)]
    lines += [LineIn(l.account_id, credit=l.amount, description=l.description or label) for l in d.lines]
    d.journal_entry_id = post_entry(db, d.deposit_date, lines, memo=label, source_type="deposit", source_id=d.id,
                                    user_id=user_id).id
    db.flush()
    return d


def void_document(db: Session, doc, reason: str) -> None:
    if doc.status == "void":
        raise BusinessError(f"{doc.number} is already void")
    void_entry(db, db.get(JournalEntry, doc.journal_entry_id), reason or f"{doc.number} voided", allow_source=True)
    doc.status = "void"
    db.flush()


# -- register ---------------------------------------------------------------------------------

def _labels(db: Session) -> dict:
    from server import models as m

    return {"invoice": (m.Invoice, "Invoice"), "payment": (m.Payment, "Payment received"),
            "sales_receipt": (m.SalesReceipt, "Sales receipt"), "refund": (m.Refund, "Refund"),
            "bill_payment": (m.BillPayment, "Bill payment"), "expense": (m.Expense, "Expense"),
            "transfer": (m.BankTransfer, "Transfer"), "deposit": (m.BankDeposit, "Deposit"),
            "bill": (m.Bill, "Bill"), "credit_note": (m.CreditNote, "Credit note")}


def prefetch(db: Session, entries, cache: dict) -> None:
    """Load the documents (and their customers and suppliers) behind many entries at once,
    so describe() doesn't need a query for each one."""
    from server.models import Customer, Vendor

    labels = cache.setdefault("_labels", _labels(db))
    by_model: dict = {}
    for e in entries:
        model = labels.get(e.source_type, (None, None))[0]
        if model is not None and e.source_id:
            by_model.setdefault(model, set()).add(e.source_id)
    docs = []
    for model, ids in by_model.items():
        ids = list(ids)
        for i in range(0, len(ids), 1000):
            docs += list(db.scalars(select(model).where(model.id.in_(ids[i:i + 1000]))))
    people = []
    for model, attr in ((Customer, "customer_id"), (Vendor, "vendor_id")):
        ids = list({getattr(d, attr) for d in docs if getattr(d, attr, None)})
        for i in range(0, len(ids), 1000):
            people += list(db.scalars(select(model).where(model.id.in_(ids[i:i + 1000]))))
    # The session only remembers loaded rows while something refers to them, so keep them.
    cache.setdefault("_loaded", []).extend(docs + people)


def describe(db: Session, entry: JournalEntry, cache: dict) -> dict:
    """Document type, number, payee and cheque number for a ledger entry."""
    labels = cache.setdefault("_labels", _labels(db))
    model, label = labels.get(entry.source_type, (None, "Journal entry"))
    out = {"type": label, "number": entry.number, "payee": "", "cheque_number": None}
    if model is not None and entry.source_id:
        doc = db.get(model, entry.source_id)
        if doc is not None:
            out["number"] = doc.number
            if getattr(doc, "cheque_number", None) and getattr(doc, "method", None) == "cheque":
                out["cheque_number"] = doc.cheque_number
                out["type"] = "Cheque"
            for attr in ("payee",):
                if hasattr(doc, attr):
                    out["payee"] = getattr(doc, attr)
            if not out["payee"]:
                who = getattr(doc, "vendor", None) or getattr(doc, "customer", None)
                out["payee"] = who.name if who is not None else (getattr(doc, "received_from", None) or "")
    return out


def register(db: Session, account: Account, date_from: Optional[date], date_to: Optional[date]) -> dict:
    """Every posted line on a bank or cash account, oldest first, with a running balance."""
    base = (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == account.id, JournalEntry.status == "posted"))
    opening = ZERO
    if date_from:
        opening = Decimal(db.scalar(
            select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == account.id, JournalEntry.status == "posted",
                   JournalEntry.entry_date < date_from)))
        base = base.where(JournalEntry.entry_date >= date_from)
    if date_to:
        base = base.where(JournalEntry.entry_date <= date_to)
    finished = set(db.scalars(select(Reconciliation.id).where(Reconciliation.account_id == account.id,
                                                              Reconciliation.status == "finished")))
    running, rows, cache = opening, [], {}
    found = db.execute(base.order_by(JournalEntry.entry_date, JournalEntry.id, JournalLine.line_no)).all()
    prefetch(db, [e for _, e in found], cache)
    for line, entry in found:
        running += line.debit - line.credit
        info = describe(db, entry, cache)
        rows.append({"line_id": line.id, "date": entry.entry_date, **info,
                     "memo": line.description or entry.memo, "money_in": line.debit, "money_out": line.credit,
                     "balance": running, "reconciled": line.reconciliation_id in finished})
    return {"account_id": account.id, "account_name": account.name, "opening_balance": opening, "rows": rows,
            "closing_balance": running}
