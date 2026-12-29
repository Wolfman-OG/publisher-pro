"""Expenses: money paid out with no bill first (a cheque written on the spot,
a card purchase, petty cash).

    Dr expense / asset accounts
    Dr GCT Recoverable
        Cr Bank, Cash or the card account
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from server.models import Expense, ExpenseLine, JournalEntry, Vendor
from server.services import BusinessError, get_or_404
from server.services.numbering import next_number
from server.services.posting import LineIn, post_entry, void_entry
from server.services.purchasing import (calculate_purchase, cheque_number_for, cost_postings, line_fields,
                                        pay_from_account)


def create_expense(db: Session, payload, user_id: Optional[int]) -> Expense:
    vendor = get_or_404(db, Vendor, payload.vendor_id, "Supplier") if payload.vendor_id else None
    payee = (payload.payee_name or "").strip() or None
    if vendor is None and payee is None:
        raise BusinessError("Choose a supplier or type who was paid")
    account = pay_from_account(db, payload.method, payload.account_id)
    calc = calculate_purchase(db, vendor, payload.expense_date, payload.lines)
    if calc.total <= 0:
        raise BusinessError("The total must be more than zero")
    from server.services import currency

    # In the paying account's currency; a foreign supplier paid from a home account is converted.
    acc_cur = currency.account_currency(db, account)
    cur = acc_cur or (currency.foreign(db, vendor.currency) if vendor else None)
    if acc_cur and vendor and currency.foreign(db, vendor.currency) not in (None, acc_cur):
        raise BusinessError(f"{vendor.name} is billed in {vendor.currency}, but {account.name} is in {acc_cur}")
    rate = currency.resolve_rate(db, cur, payload.expense_date, getattr(payload, "exchange_rate", None))
    cheque = cheque_number_for(db, payload.method, account.id, payload.cheque_number)
    e = Expense(number=next_number(db, "expense"), vendor_id=vendor.id if vendor else None,
                payee_name=None if vendor else payee, expense_date=payload.expense_date, method=payload.method,
                account_id=account.id, cheque_number=cheque, reference=(payload.reference or "").strip() or None,
                memo=(payload.memo or "").strip() or None, subtotal=calc.subtotal, tax_total=calc.tax_total,
                total=calc.total, currency=cur, exchange_rate=rate, created_by=user_id)
    e.lines = [ExpenseLine(**line_fields(l)) for l in calc.lines]
    from server.services.documents import attach_lots
    from server.services.warehouses import resolve

    e.warehouse_id = resolve(db, getattr(payload, "warehouse_id", None)).id
    db.add(e)
    db.flush()
    attach_lots(e.lines, calc.lines)
    e.vendor = vendor
    label = (f"Cheque {cheque}" if payload.method == "cheque" else f"Expense {e.number}") + f" - {e.payee}"
    from server.services.bills import home_lines

    home_total, lines_h, tax_h = home_lines(e, rate)
    lines = cost_postings(db, lines_h, tax_h, label)
    lines.append(currency.bank_line(account.id, acc_cur, -e.total, credit=home_total, description=label))
    e.journal_entry_id = post_entry(db, e.expense_date, lines, memo=label, source_type="expense",
                                    source_id=e.id, user_id=user_id).id
    from server.services import stock_moves

    stock_moves.purchase(db, "expense", e.id, e.expense_date, lines_h, label, e.warehouse_id)
    stock_moves.link(db, "expense", e.id, e.journal_entry_id)
    return e


def void_expense(db: Session, e: Expense, reason: str) -> None:
    if e.status == "void":
        raise BusinessError(f"{e.number} is already void")
    void_entry(db, db.get(JournalEntry, e.journal_entry_id), reason or f"{e.number} voided", allow_source=True)
    from server.services import stock_moves

    stock_moves.void(db, "expense", e.id)
    e.status = "void"
    db.flush()
