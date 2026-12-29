"""Estimates and reading quote PDFs."""

from __future__ import annotations

import base64
import binascii
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.forms.estimate_pdf import estimate_pdf
from server.models import Customer, Estimate, Invoice, Item, User
from server.pdf.item_matcher import match_customer, match_item
from server.pdf.pdf_extractor import ExtractionError, extract
from server.services import BusinessError, get_or_404
from server.services.estimates import save_estimate, set_status
from shared.schemas import (
    DocLineOut,
    EstimateIn,
    EstimateOut,
    ExtractedLineOut,
    ExtractOut,
    MatchOut,
    PdfIn,
    StatusIn,
)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
MAX_PDF_BYTES = 20 * 1024 * 1024


def estimate_out(db: DbSession, e: Estimate) -> EstimateOut:
    out = EstimateOut.model_validate(e)
    out.customer_name = e.customer.name
    out.lines = [DocLineOut.model_validate(l) for l in e.lines]
    out.invoice_id = db.scalar(select(Invoice.id).where(Invoice.estimate_id == e.id, Invoice.status != "void"))
    return out


@router.get("/estimates", response_model=list[EstimateOut])
def list_estimates(status: Optional[str] = None, customer_id: Optional[int] = None,
                   db: DbSession = Depends(get_db)):
    q = select(Estimate).order_by(Estimate.estimate_date.desc(), Estimate.id.desc())
    if status:
        q = q.where(Estimate.status == status)
    if customer_id:
        q = q.where(Estimate.customer_id == customer_id)
    return [estimate_out(db, e) for e in db.scalars(q.limit(1000))]


@router.get("/estimates/{estimate_id}", response_model=EstimateOut)
def get_estimate(estimate_id: int, db: DbSession = Depends(get_db)):
    return estimate_out(db, get_or_404(db, Estimate, estimate_id, "Estimate"))


@router.post("/estimates", response_model=EstimateOut, status_code=201)
def create_estimate(payload: EstimateIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("estimates.edit"))):
    e = save_estimate(db, payload, user.id)
    audit.record(db, user, "create", "estimate", e.id,
                 f"Created estimate {e.number} for {e.customer.name}, total {e.total:,.2f}"
                 + (f" (from {e.source_filename})" if e.source_filename else ""))
    db.commit()
    return estimate_out(db, e)


@router.put("/estimates/{estimate_id}", response_model=EstimateOut)
def update_estimate(estimate_id: int, payload: EstimateIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("estimates.edit"))):
    e = get_or_404(db, Estimate, estimate_id, "Estimate")
    before = audit.snapshot(e, ("customer_id", "estimate_date", "expiry_date", "reference", "memo", "total"))
    save_estimate(db, payload, user.id, estimate=e)
    audit.record(db, user, "update", "estimate", e.id, f"Changed estimate {e.number}",
                 audit.changes(before, audit.snapshot(e, before)))
    db.commit()
    return estimate_out(db, e)


@router.post("/estimates/{estimate_id}/status", response_model=EstimateOut)
def change_status(estimate_id: int, payload: StatusIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("estimates.edit"))):
    e = get_or_404(db, Estimate, estimate_id, "Estimate")
    old = e.status
    set_status(db, e, payload.status)
    audit.record(db, user, "update", "estimate", e.id, f"Marked estimate {e.number} {e.status}",
                 {"status": [old, e.status]})
    db.commit()
    return estimate_out(db, e)


@router.get("/estimates/{estimate_id}/pdf")
def print_estimate(estimate_id: int, db: DbSession = Depends(get_db)):
    e = get_or_404(db, Estimate, estimate_id, "Estimate")
    return Response(estimate_pdf(db, e), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{e.number}.pdf"'})


@router.post("/pdf/extract", response_model=ExtractOut)
def extract_pdf(payload: PdfIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("estimates.edit"))):
    """Read a quote PDF and suggest matching customer and items. Saves nothing."""
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be uploaded") from None
    if len(data) > MAX_PDF_BYTES:
        raise BusinessError("The PDF is larger than 20 MB")
    if not data.startswith(b"%PDF"):
        raise BusinessError("That file is not a PDF")
    try:
        quote = extract(data)
    except ExtractionError as exc:
        raise BusinessError(str(exc)) from None

    customers = [{"id": c.id, "name": c.name} for c in db.scalars(select(Customer).where(Customer.is_active.is_(True)))]
    items = [{"id": i.id, "code": i.code, "name": i.name, "price": i.price}
             for i in db.scalars(select(Item).where(Item.is_active.is_(True)))]
    names = {c["id"]: c["name"] for c in customers}
    labels = {i["id"]: f"{i['code']}  {i['name']}" for i in items}

    cm = match_customer(quote.customer_name, customers)
    lines = []
    for l in quote.lines:
        best, candidates = match_item(l.code, l.description, l.unit_price, items)
        lines.append(ExtractedLineOut(
            code=l.code, description=l.description, quantity=l.quantity, unit_price=l.unit_price, amount=l.amount,
            match=MatchOut(id=best.id, label=labels.get(best.id, ""), score=best.score, reason=best.reason),
            candidates=[MatchOut(id=c.id, label=labels.get(c.id, ""), score=c.score, reason=c.reason)
                        for c in candidates],
        ))
    return ExtractOut(
        filename=payload.filename, layout=quote.layout, quote_number=quote.quote_number,
        quote_date=quote.quote_date, customer_name=quote.customer_name,
        customer_match=MatchOut(id=cm.id, label=names.get(cm.id, ""), score=cm.score, reason=cm.reason),
        lines=lines, subtotal=quote.subtotal, tax=quote.tax, total=quote.total,
        lines_total=quote.lines_total, warnings=quote.warnings,
    )
