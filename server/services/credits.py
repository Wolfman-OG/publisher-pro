"""Customer credits: credit notes, unused payments (deposits), applying them to
invoices, and refunds.

Credit note:   Dr income (before GCT), Dr GCT Payable  /  Cr Accounts Receivable
Refund:        Dr Accounts Receivable  /  Cr Bank or Cash
Applying a credit to an invoice moves no money: Accounts Receivable already
holds the credit, so only the link between credit and invoice is recorded.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import (
    CreditApplication,
    CreditNote,
    CreditNoteLine,
    Customer,
    Invoice,
    JournalEntry,
    Payment,
    PaymentAllocation,
    Refund,
)
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.documents import calculate, income_postings, line_fields
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry
from server.services.sales_receipts import deposit_account


def _refunded(db: Session, source_type: str, source_id: int) -> Decimal:
    return money(db.scalar(select(func.coalesce(func.sum(Refund.amount), 0)).where(
        Refund.source_type == source_type, Refund.source_id == source_id, Refund.status == "posted")))


def credit_note_unused(db: Session, cn: CreditNote) -> Decimal:
    if cn.status != "posted":
        return ZERO
    used = db.scalar(select(func.coalesce(func.sum(CreditApplication.amount), 0))
                     .where(CreditApplication.credit_note_id == cn.id))
    return money(cn.total - money(used) - _refunded(db, "credit_note", cn.id))


def payment_unused(db: Session, p: Payment) -> Decimal:
    if p.status != "posted":
        return ZERO
    used = db.scalar(select(func.coalesce(func.sum(PaymentAllocation.amount), 0))
                     .where(PaymentAllocation.payment_id == p.id))
    return money(p.amount - money(used) - _refunded(db, "payment", p.id))


def available_credits(db: Session, customer_id: int) -> list[dict]:
    out = []
    for p in db.scalars(select(Payment).where(Payment.customer_id == customer_id, Payment.status == "posted")
                        .order_by(Payment.payment_date)):
        left = payment_unused(db, p)
        if left > 0:
            out.append({"source_type": "payment", "source_id": p.id, "number": p.number,
                        "date": p.payment_date, "amount": left, "label": f"Unused payment {p.number}"})
    for cn in db.scalars(select(CreditNote).where(CreditNote.customer_id == customer_id,
                                                  CreditNote.status == "posted").order_by(CreditNote.credit_date)):
        left = credit_note_unused(db, cn)
        if left > 0:
            out.append({"source_type": "credit_note", "source_id": cn.id, "number": cn.number,
                        "date": cn.credit_date, "amount": left, "label": f"Credit note {cn.number}"})
    return out


def create_credit_note(db: Session, payload, user_id: Optional[int]) -> CreditNote:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    from server.services.currency import guard_no_foreign

    guard_no_foreign(db, customer, "Credit notes")
    invoice = None
    if payload.invoice_id:
        invoice = get_or_404(db, Invoice, payload.invoice_id, "Invoice")
        if invoice.customer_id != customer.id:
            raise BusinessError(f"Invoice {invoice.number} belongs to another customer")
    calc = calculate(db, customer, payload.credit_date, payload.lines)
    if calc.total <= 0:
        raise BusinessError("The credit must be more than zero")
    sales = account_by_key(db, "sales")
    ar = account_by_key(db, "accounts_receivable")
    cn = CreditNote(number=next_number(db, "credit_note"), customer_id=customer.id,
                    invoice_id=invoice.id if invoice else None, credit_date=payload.credit_date,
                    memo=(payload.memo or "").strip() or None, subtotal=calc.subtotal, tax_total=calc.tax_total,
                    total=calc.total, created_by=user_id)
    for l in calc.lines:
        data = line_fields(l, with_account=True)
        data["income_account_id"] = data["income_account_id"] or sales.id
        cn.lines.append(CreditNoteLine(**data))
    from server.services.documents import attach_lots
    from server.services.warehouses import resolve

    cn.warehouse_id = resolve(db, getattr(payload, "warehouse_id", None)).id
    db.add(cn)
    db.flush()
    attach_lots(cn.lines, calc.lines)
    lines = income_postings(db, cn.lines, cn.tax_total, f"Credit note {cn.number}", credit=False)
    lines.append(LineIn(ar.id, credit=cn.total, description=f"Credit note {cn.number}", customer_id=customer.id))
    from server.services import stock_moves

    if getattr(payload, "restock", True):
        lines += stock_moves.returned(db, "credit_note", cn.id, cn.credit_date, cn.lines, f"Credit note {cn.number}",
                                      original=("invoice", invoice.id) if invoice else None,
                                      warehouse_id=cn.warehouse_id)
    cn.journal_entry_id = post_entry(db, cn.credit_date, lines, memo=f"Credit note {cn.number} - {customer.name}",
                                     source_type="credit_note", source_id=cn.id, user_id=user_id,
                                     job_id=invoice.job_id if invoice else None).id
    stock_moves.link(db, "credit_note", cn.id, cn.journal_entry_id)
    db.flush()
    if invoice is not None and invoice.status == "open" and payload.apply_to_invoice:
        apply_credit(db, customer.id, "credit_note", cn.id, invoice.id, min(cn.total, invoice.balance),
                     payload.credit_date)
    return cn


def apply_credit(db: Session, customer_id: int, source_type: str, source_id: int, invoice_id: int,
                 amount, on: date) -> None:
    amount = money(amount)
    if amount <= 0:
        raise BusinessError("Enter an amount to apply")
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None or invoice.customer_id != customer_id:
        raise BusinessError("That invoice belongs to another customer")
    if invoice.status != "open":
        raise BusinessError(f"Invoice {invoice.number} is {invoice.status}")
    if amount > invoice.balance:
        raise BusinessError(f"{amount:,.2f} is more than the {invoice.balance:,.2f} owing on {invoice.number}")
    if source_type == "credit_note":
        cn = get_or_404(db, CreditNote, source_id, "Credit note")
        if cn.customer_id != customer_id:
            raise BusinessError("That credit belongs to another customer")
        if amount > credit_note_unused(db, cn):
            raise BusinessError(f"Only {credit_note_unused(db, cn):,.2f} of {cn.number} is unused")
        db.add(CreditApplication(credit_note_id=cn.id, invoice_id=invoice.id, amount=amount, applied_date=on))
    elif source_type == "payment":
        p = get_or_404(db, Payment, source_id, "Payment")
        if p.customer_id != customer_id:
            raise BusinessError("That payment belongs to another customer")
        if amount > payment_unused(db, p):
            raise BusinessError(f"Only {payment_unused(db, p):,.2f} of {p.number} is unused")
        from server.services import currency

        home = currency.cleared(invoice, amount)
        if p.currency:  # an unused foreign payment was held at its own rate; settle the difference
            released = currency.to_home(amount, p.exchange_rate)
            diff = released - home
            if diff:
                ar = account_by_key(db, "accounts_receivable").id
                label = f"Exchange difference applying {p.number} to {invoice.number}"
                post_entry(db, on, [LineIn(ar, debit=diff, description=label, customer_id=customer_id) if diff > 0
                                    else LineIn(ar, credit=-diff, description=label, customer_id=customer_id),
                                    currency.gain_loss_line(db, diff, label)],
                           memo=label, source_type="payment", source_id=p.id)
        db.add(PaymentAllocation(payment_id=p.id, invoice_id=invoice.id, amount=amount, home_amount=home))
        invoice.home_paid = (invoice.home_paid or ZERO) + home
    else:
        raise BusinessError("Unknown credit")
    if source_type == "credit_note":
        invoice.home_paid = (invoice.home_paid or ZERO) + amount
    invoice.amount_paid = invoice.amount_paid + amount
    if invoice.amount_paid == invoice.total:
        invoice.status = "paid"
    db.flush()


def void_credit_note(db: Session, cn: CreditNote, reason: str) -> None:
    if cn.status == "void":
        raise BusinessError(f"{cn.number} is already void")
    if credit_note_unused(db, cn) != cn.total:
        raise BusinessError(f"{cn.number} has been used or refunded, so it can't be voided")
    void_entry(db, db.get(JournalEntry, cn.journal_entry_id), reason or f"{cn.number} voided", allow_source=True)
    from server.services import stock_moves

    stock_moves.void(db, "credit_note", cn.id)
    cn.status = "void"
    db.flush()


def refund(db: Session, payload, user_id: Optional[int]) -> Refund:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    from server.services.currency import guard_no_foreign

    guard_no_foreign(db, customer, "Refunds")
    amount = money(payload.amount)
    if payload.source_type == "payment":
        src = get_or_404(db, Payment, payload.source_id, "Payment")
        left = payment_unused(db, src)
    elif payload.source_type == "credit_note":
        src = get_or_404(db, CreditNote, payload.source_id, "Credit note")
        left = credit_note_unused(db, src)
    else:
        raise BusinessError("Unknown credit")
    if src.customer_id != customer.id:
        raise BusinessError("That credit belongs to another customer")
    if amount <= 0 or amount > left:
        raise BusinessError(f"You can refund up to {left:,.2f} from {src.number}")
    account = deposit_account(db, payload.method, payload.account_id)
    ar = account_by_key(db, "accounts_receivable")
    r = Refund(number=next_number(db, "refund"), customer_id=customer.id, refund_date=payload.refund_date,
               amount=amount, method=payload.method, account_id=account.id, source_type=payload.source_type,
               source_id=src.id, reference=(payload.reference or "").strip() or None, created_by=user_id)
    db.add(r)
    db.flush()
    r.journal_entry_id = post_entry(
        db, r.refund_date,
        [LineIn(ar.id, debit=amount, description=f"Refund {r.number} from {src.number}", customer_id=customer.id),
         LineIn(account.id, credit=amount, description=f"Refund {r.number}")],
        memo=f"Refund {r.number} - {customer.name}", source_type="refund", source_id=r.id, user_id=user_id).id
    db.flush()
    return r
