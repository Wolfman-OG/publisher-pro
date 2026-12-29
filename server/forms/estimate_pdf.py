"""Printed estimate."""

from __future__ import annotations

from sqlalchemy.orm import Session

from server.forms.common import form_words, FormData, FormLine, render, tax_summary
from server.models import Company, Estimate, TaxCode


def _party(obj) -> dict:
    return {k: getattr(obj, k, None) for k in ("name", "address", "phone", "email", "trn")}


def estimate_pdf(db: Session, estimate: Estimate) -> bytes:
    company = db.query(Company).order_by(Company.id).first()
    codes = {t.id: t for t in db.query(TaxCode)}
    details = [("Estimate no.", estimate.number), ("Date", estimate.estimate_date.strftime("%d %b %Y"))]
    if estimate.expiry_date:
        details.append(("Valid until", estimate.expiry_date.strftime("%d %b %Y")))
    if estimate.reference:
        details.append(("Reference", estimate.reference))
    form = FormData(**form_words(db),
        title="ESTIMATE",
        number=estimate.number,
        company=_party(company),
        customer=_party(estimate.customer),
        details=details,
        lines=[FormLine(l.description, l.quantity, l.unit_price, codes[l.tax_code_id].code, l.amount,
                        l.item.code if l.item else "") for l in estimate.lines],
        subtotal=estimate.subtotal,
        tax_lines=tax_summary(estimate.lines, codes, form_words(db)['tax_word']),
        total=estimate.total,
        notes=estimate.memo,
        footer=f"This is an estimate, not a bill. Prices include {form_words(db)['tax_word']} where shown.",
        stamp="DECLINED" if estimate.status == "declined" else None,
        currency=company.currency if company else "JMD",
    )
    from server.forms.templates import form_settings

    form.settings = form_settings(db)
    return render(form)
