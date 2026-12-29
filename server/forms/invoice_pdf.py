"""Printed invoice."""

from __future__ import annotations

from sqlalchemy.orm import Session

from server.forms.common import form_words, FormData, FormLine, render, tax_summary
from server.forms.estimate_pdf import _party
from server.models import Company, Invoice, TaxCode


def invoice_pdf(db: Session, invoice: Invoice) -> bytes:
    company = db.query(Company).order_by(Company.id).first()
    codes = {t.id: t for t in db.query(TaxCode)}
    details = [
        ("Invoice no.", invoice.number),
        ("Date", invoice.invoice_date.strftime("%d %b %Y")),
        ("Due date", invoice.due_date.strftime("%d %b %Y")),
    ]
    if invoice.reference:
        details.append(("Reference", invoice.reference))
    if invoice.currency:
        details.append(("Currency", invoice.currency))
    after = []
    if invoice.amount_paid > 0:
        after = [("Paid", invoice.amount_paid), ("Balance due", invoice.balance)]
    form = FormData(**form_words(db),
        title="INVOICE",
        number=invoice.number,
        company=_party(company),
        customer=_party(invoice.customer),
        details=details,
        lines=[FormLine(l.description, l.quantity, l.unit_price, codes[l.tax_code_id].code, l.amount,
                        l.item.code if l.item else "") for l in invoice.lines],
        subtotal=invoice.subtotal,
        tax_lines=tax_summary(invoice.lines, codes, form_words(db)['tax_word']),
        total=invoice.total,
        after_total=after,
        notes=invoice.memo,
        footer=f"Thank you for your business. Please quote {invoice.number} with your payment.",
        stamp={"void": "VOID", "paid": "PAID"}.get(invoice.status),
        currency=invoice.currency or (company.currency if company else "JMD"),
    )
    from server.forms.templates import form_settings

    form.settings = form_settings(db)
    return render(form)
