"""Invoices: each one posts a balanced journal entry.

    Dr Accounts Receivable      total (with the customer recorded on the line)
        Cr income account(s)    each line's amount before GCT, grouped by account
        Cr GCT Payable          the GCT
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Customer, Estimate, Invoice, InvoiceLine, PaymentAllocation, Payment
from server.services import ZERO, BusinessError, get_or_404
from server.services.documents import calculate, line_fields
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry


def create_invoice(db: Session, payload, user_id: Optional[int],
                   estimate: Optional[Estimate] = None) -> Invoice:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    if not customer.is_active:
        raise BusinessError(f"{customer.name} is inactive")
    due = payload.due_date or payload.invoice_date + timedelta(days=customer.terms_days)
    if due < payload.invoice_date:
        raise BusinessError("The due date is before the invoice date")
    from server.services.jobs import check_job

    check_job(db, getattr(payload, "job_id", None), customer.id)
    calc = calculate(db, customer, payload.invoice_date, payload.lines)
    if calc.total <= 0:
        raise BusinessError("The invoice total must be more than zero")
    from server.services import currency

    cur = currency.foreign(db, customer.currency)
    rate = currency.resolve_rate(db, cur, payload.invoice_date, getattr(payload, "exchange_rate", None))

    sales = account_by_key(db, "sales")
    ar = account_by_key(db, "accounts_receivable")
    gct = account_by_key(db, "gct_payable")

    invoice = Invoice(
        number=next_number(db, "invoice"),
        customer_id=customer.id,
        invoice_date=payload.invoice_date,
        due_date=due,
        status="open",
        estimate_id=estimate.id if estimate else None,
        job_id=getattr(payload, "job_id", None),
        reference=(payload.reference or "").strip() or None,
        memo=(payload.memo or "").strip() or None,
        subtotal=calc.subtotal,
        tax_total=calc.tax_total,
        total=calc.total,
        amount_paid=ZERO,
        currency=cur,
        exchange_rate=rate,
        created_by=user_id,
    )
    for l in calc.lines:
        data = line_fields(l, with_account=True)
        data["income_account_id"] = data["income_account_id"] or sales.id
        invoice.lines.append(InvoiceLine(**data))
    from server.services.documents import attach_lots
    from server.services.warehouses import resolve

    invoice.warehouse_id = resolve(db, getattr(payload, "warehouse_id", None)).id
    db.add(invoice)
    db.flush()
    attach_lots(invoice.lines, calc.lines)

    # In the home currency: each line and the GCT at the invoice's rate, adding up to the total.
    invoice.home_total, parts = currency.split(invoice.total, [l.amount for l in invoice.lines] + [invoice.tax_total],
                                               rate)
    home_tax = parts.pop()
    by_account: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for line, home in zip(invoice.lines, parts):
        by_account[line.income_account_id] += home
    ar_line = LineIn(ar.id, debit=invoice.home_total, description=f"Invoice {invoice.number}", customer_id=customer.id)
    if cur:
        ar_line.currency, ar_line.foreign_amount = cur, invoice.total
    je_lines = [ar_line]
    je_lines += [LineIn(acc, credit=amt, description=f"Invoice {invoice.number}")
                 for acc, amt in by_account.items() if amt > 0]
    neg = [LineIn(acc, debit=-amt, description=f"Invoice {invoice.number}")
           for acc, amt in by_account.items() if amt < 0]
    je_lines += neg
    if home_tax > 0:
        je_lines.append(LineIn(gct.id, credit=home_tax, description=f"GCT on invoice {invoice.number}"))
    from server.services import stock_moves

    je_lines += stock_moves.sale(db, "invoice", invoice.id, invoice.invoice_date, invoice.lines,
                                 f"Invoice {invoice.number}", invoice.warehouse_id)
    entry = post_entry(db, invoice.invoice_date, je_lines,
                       memo=f"Invoice {invoice.number} - {customer.name}",
                       source_type="invoice", source_id=invoice.id, user_id=user_id, job_id=invoice.job_id)
    invoice.journal_entry_id = entry.id
    stock_moves.link(db, "invoice", invoice.id, entry.id)
    db.flush()
    return invoice


def invoice_from_estimate(db: Session, estimate: Estimate, invoice_date: Optional[date],
                          user_id: Optional[int]) -> Invoice:
    """Invoice everything still to invoice on the estimate."""
    from server.services.progress_billing import invoice_from_source

    if estimate.status == "converted":
        raise BusinessError(f"Estimate {estimate.number} has already been turned into an invoice")
    return invoice_from_source(db, "estimate", estimate.id, invoice_date, None, None, user_id)


def void_invoice(db: Session, invoice: Invoice, reason: str = "") -> None:
    if invoice.status == "void":
        raise BusinessError(f"Invoice {invoice.number} is already void")
    paid = db.scalar(
        select(PaymentAllocation.id).join(Payment)
        .where(PaymentAllocation.invoice_id == invoice.id, Payment.status == "posted")
    )
    if paid:
        raise BusinessError(f"Invoice {invoice.number} has payments. Void the payments first.")
    from server.services.supplier_customers import offset_count

    if offset_count(db, invoice_id=invoice.id):
        raise BusinessError(f"Invoice {invoice.number} was offset against bills. Void the offset first.")
    from server.models import CreditApplication

    if db.scalar(select(CreditApplication.id).where(CreditApplication.invoice_id == invoice.id)):
        raise BusinessError(f"Invoice {invoice.number} has credits applied to it, so it can't be voided")
    if invoice.journal_entry is not None:
        void_entry(db, invoice.journal_entry, reason or f"Invoice {invoice.number} voided", allow_source=True)
    from server.services import stock_moves

    stock_moves.void(db, "invoice", invoice.id)
    invoice.status = "void"
    invoice.voided_at = datetime.now(timezone.utc)
    from server.services.progress_billing import give_back

    give_back(db, invoice)  # quantities can be invoiced again
    from server.services.mileage import release_invoice

    release_invoice(db, invoice.id)  # billed mileage can be billed again
    db.flush()
