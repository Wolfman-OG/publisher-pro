"""Printed sales order, sales receipt and credit note (same layout as the invoice)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from server.forms.common import form_words, FormData, FormLine, render, tax_summary
from server.forms.estimate_pdf import _party
from server.models import Company, TaxCode

METHODS = {"cash": "Cash", "cheque": "Cheque", "bank_transfer": "Bank transfer", "card": "Card", "other": "Other"}


def _render(db: Session, doc, title: str, details: list, footer: str, stamp=None, after=None) -> bytes:
    company = db.query(Company).order_by(Company.id).first()
    codes = {t.id: t for t in db.query(TaxCode)}
    return render(FormData(**form_words(db),
        title=title, number=doc.number, company=_party(company), customer=_party(doc.customer), details=details,
        lines=[FormLine(l.description, l.quantity, l.unit_price, codes[l.tax_code_id].code, l.amount,
                        l.item.code if l.item else "") for l in doc.lines],
        subtotal=doc.subtotal, tax_lines=tax_summary(doc.lines, codes, form_words(db)['tax_word']), total=doc.total,
        after_total=after or [], notes=doc.memo, footer=footer, stamp=stamp,
        currency=company.currency if company else "JMD",
        settings=__import__("server.forms.templates", fromlist=["x"]).form_settings(db)))


def sales_order_pdf(db: Session, o) -> bytes:
    details = [("Order no.", o.number), ("Date", o.order_date.strftime("%d %b %Y"))]
    if o.reference:
        details.append(("Reference", o.reference))
    return _render(db, o, "SALES ORDER", details, "This is an order confirmation, not a bill.",
                   stamp={"cancelled": "CANCELLED", "closed": "INVOICED"}.get(o.status))


def sales_receipt_pdf(db: Session, r) -> bytes:
    details = [("Receipt no.", r.number), ("Date", r.receipt_date.strftime("%d %b %Y")),
               ("Paid by", METHODS.get(r.method, r.method))]
    if r.reference:
        details.append(("Reference", r.reference))
    return _render(db, r, "SALES RECEIPT", details, "Paid in full. Thank you for your business.",
                   stamp="VOID" if r.status == "void" else "PAID")


def credit_note_pdf(db: Session, cn, unused) -> bytes:
    details = [("Credit note no.", cn.number), ("Date", cn.credit_date.strftime("%d %b %Y"))]
    if cn.invoice is not None:
        details.append(("For invoice", cn.invoice.number))
    after = [("Credit still available", unused)] if unused and cn.status != "void" else []
    return _render(db, cn, "CREDIT NOTE", details, "This credit can be used against future invoices.",
                   stamp="VOID" if cn.status == "void" else None, after=after)
