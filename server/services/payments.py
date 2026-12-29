"""Customer payments.

    Dr Bank or Cash (deposit account)   amount
        Cr Accounts Receivable          amount (with the customer on the line)

Any part not applied to invoices stays with the customer as a credit (a
deposit), to apply to a later invoice or refund.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, Customer, Invoice, Payment, PaymentAllocation
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry

DEPOSIT_SUBTYPES = ("bank", "cash")


def receive_payment(db: Session, payload, user_id: Optional[int]) -> Payment:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    amount = money(payload.amount)
    if amount <= 0:
        raise BusinessError("The payment amount must be more than zero")

    if payload.deposit_account_id is None:
        deposit = account_by_key(db, "cash" if payload.method == "cash" else "bank")
    else:
        deposit = get_or_404(db, Account, payload.deposit_account_id, "Deposit account")
    if deposit.subtype not in DEPOSIT_SUBTYPES or not deposit.is_active:
        raise BusinessError("Deposit the payment into an active bank or cash account")
    from server.services import currency

    cur = currency.foreign(db, customer.currency)
    acc_cur = currency.check_bank(db, deposit, cur)
    rate = currency.resolve_rate(db, cur, payload.payment_date, getattr(payload, "exchange_rate", None))

    applied = ZERO
    seen = set()
    allocations = []
    # Lock the invoices so two people can't apply payments to the same balance at once.
    for a in payload.allocations:
        if a.invoice_id in seen:
            raise BusinessError("An invoice is listed twice")
        seen.add(a.invoice_id)
        invoice = db.scalar(select(Invoice).where(Invoice.id == a.invoice_id).with_for_update())
        if invoice is None:
            raise BusinessError("Invoice not found")
        if invoice.customer_id != customer.id:
            raise BusinessError(f"Invoice {invoice.number} belongs to another customer")
        if invoice.status != "open":
            raise BusinessError(f"Invoice {invoice.number} is {invoice.status}")
        part = money(a.amount)
        if part > invoice.balance:
            raise BusinessError(
                f"{part:,.2f} is more than the {invoice.balance:,.2f} still owing on invoice {invoice.number}"
            )
        allocations.append((invoice, part))
        applied += part
    if applied > amount:
        raise BusinessError(f"{applied:,.2f} is applied to invoices but only {amount:,.2f} was received")

    payment = Payment(
        number=next_number(db, "payment"),
        customer_id=customer.id,
        payment_date=payload.payment_date,
        amount=amount,
        method=payload.method,
        reference=(payload.reference or "").strip() or None,
        memo=(payload.memo or "").strip() or None,
        deposit_account_id=deposit.id,
        currency=cur,
        exchange_rate=rate,
        status="posted",
        created_by=user_id,
    )
    home_cleared = ZERO
    for invoice, part in allocations:
        home = currency.cleared(invoice, part)
        home_cleared += home
        payment.allocations.append(PaymentAllocation(invoice_id=invoice.id, amount=part, home_amount=home))
        invoice.home_paid = (invoice.home_paid or ZERO) + home
        invoice.amount_paid = invoice.amount_paid + part
        if invoice.amount_paid == invoice.total:
            invoice.status = "paid"
    db.add(payment)
    db.flush()

    ar = account_by_key(db, "accounts_receivable")
    numbers = ", ".join(inv.number for inv, _ in allocations) or "customer credit"
    # In the home currency: the bank gets the amount at today's rate; receivables lose what
    # each invoice was booked at; the difference is an exchange gain or loss.
    received = currency.to_home(amount, rate)
    ar_credit = home_cleared + currency.to_home(amount - applied, rate)
    ar_line = LineIn(ar.id, credit=ar_credit, description=f"Payment {payment.number} for {numbers}",
                     customer_id=customer.id)
    if cur:
        ar_line.currency, ar_line.foreign_amount = cur, -amount
    lines = [currency.bank_line(deposit.id, acc_cur, amount, debit=received, description=f"Payment {payment.number}"),
             ar_line]
    gl = currency.gain_loss_line(db, received - ar_credit, f"Exchange difference on payment {payment.number}")
    if gl:
        lines.append(gl)
    entry = post_entry(
        db, payment.payment_date, lines,
        memo=f"Payment {payment.number} - {customer.name}",
        source_type="payment", source_id=payment.id, user_id=user_id,
    )
    payment.journal_entry_id = entry.id
    db.flush()
    return payment


def void_payment(db: Session, payment: Payment, reason: str = "") -> None:
    if payment.status == "void":
        raise BusinessError(f"Payment {payment.number} is already void")
    from server.services.credits import _refunded

    if _refunded(db, "payment", payment.id) > 0:
        raise BusinessError(f"Part of payment {payment.number} was refunded. Void the refund first.")
    for alloc in payment.allocations:
        invoice = db.scalar(select(Invoice).where(Invoice.id == alloc.invoice_id).with_for_update())
        invoice.amount_paid = invoice.amount_paid - alloc.amount
        invoice.home_paid = (invoice.home_paid or ZERO) - (alloc.home_amount if alloc.home_amount is not None
                                                          else alloc.amount)
        if invoice.status == "paid":
            invoice.status = "open"
    if payment.journal_entry_id:
        from server.models import JournalEntry

        entry = db.get(JournalEntry, payment.journal_entry_id)
        void_entry(db, entry, reason or f"Payment {payment.number} voided", allow_source=True)
    payment.status = "void"
    db.flush()


def open_invoices(db: Session, customer_id: Optional[int] = None) -> list[Invoice]:
    q = select(Invoice).where(Invoice.status == "open").order_by(Invoice.due_date, Invoice.id)
    if customer_id is not None:
        q = q.where(Invoice.customer_id == customer_id)
    return list(db.scalars(q))


def total_open(db: Session) -> Decimal:
    return sum((i.balance for i in open_invoices(db)), ZERO)
