"""Invoicing suppliers, and offsetting.

A supplier we also do work for is linked to a customer record, made from the
supplier's details the first time we invoice them. The invoice, its payments
and statements are then the usual customer ones (accounts receivable).

An offset settles what the supplier owes us against what we owe them, without
money changing hands:

    Dr Accounts Payable (supplier)    amount
        Cr Accounts Receivable (customer)   amount
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Bill, Customer, Invoice, JournalEntry, Offset, OffsetLine, Vendor
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry


def customer_for(db: Session, vendor: Vendor, create: bool = True) -> Optional[Customer]:
    """The supplier's customer record, linking a customer of the same name or making one."""
    if vendor.customer_id:
        return db.get(Customer, vendor.customer_id)
    if not create:
        return None
    taken = select(Vendor.customer_id).where(Vendor.customer_id.is_not(None))
    c = db.scalar(select(Customer).where(func.lower(Customer.name) == vendor.name.lower(), Customer.id.not_in(taken)))
    if c is None:
        c = Customer(name=vendor.name, contact_name=vendor.contact_name, email=vendor.email, phone=vendor.phone,
                     address=vendor.address, trn=vendor.trn, terms_days=vendor.terms_days, currency=vendor.currency,
                     notes=f"Also a supplier ({vendor.name}).", is_active=True, custom={})
        db.add(c)
        db.flush()
    elif (c.currency or None) != (vendor.currency or None):
        raise BusinessError(f"The customer {c.name} is in {c.currency or 'the home currency'} but the supplier is in "
                            f"{vendor.currency or 'the home currency'}")
    vendor.customer_id = c.id
    db.flush()
    return c


def owed_by(db: Session) -> dict[int, Decimal]:
    """What each supplier owes us as a customer, by supplier id (home currency)."""
    from server.services.statements import balances

    bal = balances(db)
    return {v.id: bal.get(v.customer_id, ZERO) for v in db.scalars(select(Vendor).where(Vendor.customer_id.is_not(None)))}


def open_documents(db: Session, vendor: Vendor) -> dict:
    invoices = [] if not vendor.customer_id else list(db.scalars(
        select(Invoice).where(Invoice.customer_id == vendor.customer_id, Invoice.status == "open")
        .order_by(Invoice.due_date, Invoice.id)))
    bills = list(db.scalars(select(Bill).where(Bill.vendor_id == vendor.id, Bill.status == "open")
                            .order_by(Bill.due_date, Bill.id)))
    return {"invoices": invoices, "bills": bills}


def create_offset(db: Session, vendor: Vendor, on: date, invoices: list, bills: list, memo: Optional[str],
                  user_id: Optional[int]) -> Offset:
    if vendor.customer_id is None:
        raise BusinessError(f"{vendor.name} has no invoices from us to offset")
    from server.services import currency

    if currency.foreign(db, vendor.currency):
        raise BusinessError("Offsetting is available for suppliers in the home currency; record a payment and a "
                            "bill payment instead")
    customer = db.get(Customer, vendor.customer_id)
    lines, inv_total, bill_total, seen = [], ZERO, ZERO, set()
    for a in invoices:
        inv = db.scalar(select(Invoice).where(Invoice.id == a["invoice_id"]).with_for_update())
        amt = money(a["amount"])
        if inv is None or inv.customer_id != customer.id:
            raise BusinessError("That invoice isn't for this supplier")
        if ("i", inv.id) in seen:
            raise BusinessError(f"Invoice {inv.number} is listed twice")
        seen.add(("i", inv.id))
        if inv.status != "open":
            raise BusinessError(f"Invoice {inv.number} is {inv.status}")
        if amt <= 0 or amt > inv.balance:
            raise BusinessError(f"Invoice {inv.number} has {inv.balance:,.2f} owing")
        if on < inv.invoice_date:
            raise BusinessError(f"The offset can't be dated before invoice {inv.number}")
        lines.append(("i", inv, amt))
        inv_total += amt
    for a in bills:
        bill = db.scalar(select(Bill).where(Bill.id == a["bill_id"]).with_for_update())
        amt = money(a["amount"])
        if bill is None or bill.vendor_id != vendor.id:
            raise BusinessError("That bill is from another supplier")
        if ("b", bill.id) in seen:
            raise BusinessError(f"Bill {bill.number} is listed twice")
        seen.add(("b", bill.id))
        if bill.status != "open":
            raise BusinessError(f"Bill {bill.number} is {bill.status}")
        if amt <= 0 or amt > bill.balance:
            raise BusinessError(f"Bill {bill.number} has {bill.balance:,.2f} left to pay")
        if on < bill.bill_date:
            raise BusinessError(f"The offset can't be dated before bill {bill.number}")
        lines.append(("b", bill, amt))
        bill_total += amt
    if not inv_total or not bill_total:
        raise BusinessError("Choose at least one invoice and one bill to offset")
    if inv_total != bill_total:
        raise BusinessError(f"The invoices ({inv_total:,.2f}) and bills ({bill_total:,.2f}) must offset the same "
                            "amount")
    o = Offset(number=next_number(db, "offset"), vendor_id=vendor.id, customer_id=customer.id, offset_date=on,
               amount=inv_total, memo=(memo or "").strip() or None, created_by=user_id)
    for kind, doc, amt in lines:
        o.lines.append(OffsetLine(invoice_id=doc.id if kind == "i" else None, bill_id=doc.id if kind == "b" else None,
                                  amount=amt))
        doc.amount_paid += amt
        doc.home_paid = (doc.home_paid or ZERO) + amt
        if doc.amount_paid == doc.total:
            doc.status = "paid"
    db.add(o)
    db.flush()
    nums = ", ".join(d.number for _, d, _ in lines)
    label = f"Offset {o.number}: {nums}"
    o.journal_entry_id = post_entry(db, on, [
        LineIn(account_by_key(db, "accounts_payable").id, debit=inv_total, description=label, vendor_id=vendor.id),
        LineIn(account_by_key(db, "accounts_receivable").id, credit=inv_total, description=label,
               customer_id=customer.id),
    ], memo=f"{label} - {vendor.name}", source_type="offset", source_id=o.id, user_id=user_id).id
    db.flush()
    return o


def void_offset(db: Session, o: Offset, reason: str) -> None:
    if o.status == "void":
        raise BusinessError(f"{o.number} is already void")
    void_entry(db, db.get(JournalEntry, o.journal_entry_id), reason or f"{o.number} voided", allow_source=True)
    for l in o.lines:
        doc = db.get(Invoice, l.invoice_id) if l.invoice_id else db.get(Bill, l.bill_id)
        doc.amount_paid -= l.amount
        doc.home_paid = (doc.home_paid or ZERO) - l.amount
        if doc.status == "paid":
            doc.status = "open"
    o.status = "void"
    db.flush()


def offset_count(db: Session, invoice_id: Optional[int] = None, bill_id: Optional[int] = None) -> int:
    q = select(func.count(OffsetLine.id)).join(Offset).where(Offset.status == "posted")
    q = q.where(OffsetLine.invoice_id == invoice_id) if invoice_id else q.where(OffsetLine.bill_id == bill_id)
    return db.scalar(q) or 0
