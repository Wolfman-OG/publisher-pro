"""Printed purchase order (same layout as the invoice, addressed to the supplier)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from server.forms.common import form_words, FormData, FormLine, render, tax_summary
from server.forms.estimate_pdf import _party
from server.models import Company, PurchaseOrder, TaxCode


def purchase_order_pdf(db: Session, o: PurchaseOrder) -> bytes:
    company = db.query(Company).order_by(Company.id).first()
    codes = {t.id: t for t in db.query(TaxCode)}
    details = [("PO no.", o.number), ("Date", o.order_date.strftime("%d %b %Y"))]
    if o.expected_date:
        details.append(("Needed by", o.expected_date.strftime("%d %b %Y")))
    if o.reference:
        details.append(("Reference", o.reference))
    notes = "\n".join(x for x in ((f"Deliver to: {o.ship_to}" if o.ship_to else None), o.memo) if x) or None
    return render(FormData(**form_words(db),
        title="PURCHASE ORDER", number=o.number, company=_party(company), customer=_party(o.vendor),
        details=details,
        lines=[FormLine(l.description, l.quantity, l.unit_price, codes[l.tax_code_id].code, l.amount,
                        l.item.code if l.item else "") for l in o.lines],
        subtotal=o.subtotal, tax_lines=tax_summary(o.lines, codes, form_words(db)['tax_word']), total=o.total, notes=notes,
        footer=f"Please quote {o.number} on your invoice and delivery note.",
        stamp={"cancelled": "CANCELLED"}.get(o.status), currency=company.currency if company else "JMD",
        party_label="SUPPLIER", settings=__import__("server.forms.templates", fromlist=["x"]).form_settings(db)))
