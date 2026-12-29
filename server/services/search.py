"""Search everything: names, document numbers, references, cheque numbers and
amounts, in one box."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import cast, or_, select, String
from sqlalchemy.orm import Session

from server import models as m


def _amount(q: str) -> Optional[Decimal]:
    t = q.replace(",", "").replace("$", "").strip()
    try:
        return Decimal(t).quantize(Decimal("0.01")) if t and any(ch.isdigit() for ch in t) else None
    except InvalidOperation:
        return None


def search(db: Session, q: str, limit: int = 60) -> list[dict]:
    q = q.strip()
    if len(q) < 2:
        return []
    like = f"%{q}%"
    amount = _amount(q)
    out: list[dict] = []

    def add(kind, label, obj, title, detail="", when=None, total=None):
        out.append({"type": kind, "label": label, "id": obj.id, "title": title, "detail": detail,
                    "date": when.isoformat() if when else None, "amount": str(total) if total is not None else None})

    for c in db.scalars(select(m.Customer).where(or_(m.Customer.name.ilike(like), m.Customer.contact_name.ilike(like),
                                                     m.Customer.phone.ilike(like), m.Customer.email.ilike(like),
                                                     m.Customer.trn.ilike(like), cast(m.Customer.custom, String).ilike(like)))
                        .limit(15)):
        add("customer", "Customer", c, c.name, " · ".join(x for x in (c.contact_name, c.phone, c.email) if x))
    for v in db.scalars(select(m.Vendor).where(or_(m.Vendor.name.ilike(like), m.Vendor.contact_name.ilike(like),
                                                   m.Vendor.phone.ilike(like), m.Vendor.email.ilike(like),
                                                   m.Vendor.trn.ilike(like), cast(m.Vendor.custom, String).ilike(like)))
                        .limit(15)):
        add("vendor", "Supplier", v, v.name, " · ".join(x for x in (v.contact_name, v.phone, v.email) if x))
    for i in db.scalars(select(m.Item).where(or_(m.Item.code.ilike(like), m.Item.name.ilike(like),
                                                 cast(m.Item.custom, String).ilike(like))).limit(15)):
        add("item", "Item", i, f"{i.code}  {i.name}", f"price {i.price:,.2f}")

    docs = [
        ("invoice", "Invoice", m.Invoice, "invoice_date", [m.Invoice.number, m.Invoice.reference], "customer"),
        ("estimate", "Estimate", m.Estimate, "estimate_date", [m.Estimate.number, m.Estimate.reference], "customer"),
        ("sales_order", "Sales order", m.SalesOrder, "order_date", [m.SalesOrder.number, m.SalesOrder.reference], "customer"),
        ("sales_receipt", "Sales receipt", m.SalesReceipt, "receipt_date",
         [m.SalesReceipt.number, m.SalesReceipt.reference], "customer"),
        ("credit_note", "Credit note", m.CreditNote, "credit_date", [m.CreditNote.number], "customer"),
        ("payment", "Payment received", m.Payment, "payment_date", [m.Payment.number, m.Payment.reference], "customer"),
        ("purchase_order", "Purchase order", m.PurchaseOrder, "order_date",
         [m.PurchaseOrder.number, m.PurchaseOrder.reference], "vendor"),
        ("bill", "Bill", m.Bill, "bill_date", [m.Bill.number, m.Bill.vendor_ref], "vendor"),
        ("bill_payment", "Bill payment", m.BillPayment, "payment_date",
         [m.BillPayment.number, m.BillPayment.cheque_number, m.BillPayment.reference], "vendor"),
        ("expense", "Expense", m.Expense, "expense_date",
         [m.Expense.number, m.Expense.cheque_number, m.Expense.payee_name, m.Expense.reference], "vendor"),
    ]
    for kind, label, model, date_attr, cols, who in docs:
        total_col = getattr(model, "total", None) or getattr(model, "amount")
        cond = [c.ilike(like) for c in cols]
        if hasattr(model, "memo"):
            cond.append(model.memo.ilike(like))
        if amount is not None:
            cond.append(total_col == amount)
        for d in db.scalars(select(model).where(or_(*cond)).order_by(getattr(model, date_attr).desc()).limit(15)):
            party = getattr(d, who, None)
            name = party.name if party is not None else getattr(d, "payee_name", "") or ""
            extra = []
            if getattr(d, "cheque_number", None) and getattr(d, "method", None) == "cheque":
                extra.append(f"cheque {d.cheque_number}")
            for attr in ("vendor_ref", "reference"):
                if getattr(d, attr, None):
                    extra.append(getattr(d, attr))
            status = getattr(d, "status", "")
            add(kind, label, d, f"{label} {d.number}", " · ".join([name] + extra + ([status] if status else [])),
                getattr(d, date_attr), getattr(d, "total", None) if hasattr(d, "total") else d.amount)
    for e in db.scalars(select(m.JournalEntry).where(m.JournalEntry.source_type.in_(("journal", "reversal")),
                                                     or_(m.JournalEntry.number.ilike(like), m.JournalEntry.memo.ilike(like)))
                        .order_by(m.JournalEntry.entry_date.desc()).limit(10)):
        add("journal", "Journal entry", e, f"Journal entry {e.number}", e.memo or "", e.entry_date)
    return out[:limit]
