"""Stage 10 routes: form settings (logo and wording), search, attachments,
custom fields and importing lists."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Attachment, CustomField, User
from server.security.roles import require
from server.services import audit, get_or_404
from server.services import attachments as att
from server.services import custom_fields as cf
from server.services import list_import
from server.services.search import search
from shared.schemas import AttachmentIn, CustomFieldIn, FormSettingsIn, ImportIn

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


# -- form settings ---------------------------------------------------------------------------

def _settings_out(s: dict) -> dict:
    return {**{k: v for k, v in s.items() if k != "logo_png"}, "has_logo": bool(s.get("logo_png")),
            "logo_png": s.get("logo_png")}


@router.get("/settings/forms")
def get_form_settings(db: DbSession = Depends(get_db)):
    from server.forms.templates import form_settings

    return _settings_out(form_settings(db))


@router.put("/settings/forms")
def put_form_settings(payload: FormSettingsIn, db: DbSession = Depends(get_db),
                      user: User = Depends(require("settings.manage"))):
    from server.forms.templates import save_form_settings

    s = save_form_settings(db, payload.model_dump())
    audit.record(db, user, "update", "settings", None, "Changed the form settings (logo, colour, wording)")
    db.commit()
    return _settings_out(s)


@router.post("/settings/forms/preview")
def preview_forms(payload: FormSettingsIn, db: DbSession = Depends(get_db)):
    """A sample invoice with these settings, without saving them."""
    from datetime import date, timedelta
    from decimal import Decimal

    from server.forms.common import FormData, FormLine, render
    from server.forms.estimate_pdf import _party
    from server.forms.templates import check, clean_logo, form_settings
    from server.models import Company

    s = {**form_settings(db), **check(payload.model_dump())}
    if payload.remove_logo:
        s["logo_png"] = None
    elif payload.logo_base64:
        s["logo_png"] = clean_logo(payload.logo_base64)
    company = db.query(Company).order_by(Company.id).first()
    today = date.today()
    lines = [FormLine("Sample product", Decimal("2"), Decimal("1500"), "S", Decimal("3000.00"), "SAMPLE"),
             FormLine("Sample service", Decimal("1"), Decimal("8000"), "S", Decimal("8000.00"))]
    pdf = render(FormData(
        title="INVOICE", number="INV-SAMPLE", company=_party(company),
        customer={"name": "Sample Customer Ltd", "address": "1 Harbour Street\nKingston"},
        details=[("Invoice no.", "INV-SAMPLE"), ("Date", today.strftime("%d %b %Y")),
                 ("Due date", (today + timedelta(days=30)).strftime("%d %b %Y"))],
        lines=lines, subtotal=Decimal("11000.00"), tax_lines=[("GCT 15%", Decimal("1650.00"))],
        total=Decimal("12650.00"), footer="Thank you for your business.", settings=s,
        currency=company.currency if company else "JMD"))
    return Response(pdf, media_type="application/pdf")


# -- search ---------------------------------------------------------------------------------------

@router.get("/search")
def do_search(q: str, db: DbSession = Depends(get_db)):
    return search(db, q)


# -- attachments -----------------------------------------------------------------------------------

def _att(a: Attachment) -> dict:
    return {"id": a.id, "owner_type": a.owner_type, "owner_id": a.owner_id, "filename": a.filename,
            "content_type": a.content_type, "size": a.size, "note": a.note,
            "created_at": a.created_at.isoformat() if a.created_at else None}


@router.get("/attachments")
def list_attachments(owner_type: str, owner_id: int, db: DbSession = Depends(get_db)):
    att.owner(db, owner_type, owner_id)
    return [_att(a) for a in att.list_for(db, owner_type, owner_id)]


@router.post("/attachments", status_code=201)
def add_attachment(payload: AttachmentIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("attachments.edit"))):
    a = att.add(db, payload.owner_type, payload.owner_id, payload.filename, payload.content_base64, payload.note,
                user.id)
    label = att.owner_label(att.owner(db, a.owner_type, a.owner_id))
    audit.record(db, user, "create", "attachment", a.id, f"Attached {a.filename} to {a.owner_type} {label}")
    db.commit()
    return _att(a)


@router.get("/attachments/{aid}/file")
def get_attachment_file(aid: int, db: DbSession = Depends(get_db)):
    a = get_or_404(db, Attachment, aid, "Attachment")
    return Response(a.data, media_type=a.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{a.filename}"'})


@router.delete("/attachments/{aid}")
def delete_attachment(aid: int, db: DbSession = Depends(get_db), user: User = Depends(require("attachments.edit"))):
    a = get_or_404(db, Attachment, aid, "Attachment")
    audit.record(db, user, "delete", "attachment", a.id, f"Removed attachment {a.filename} from {a.owner_type}")
    db.delete(a)
    db.commit()
    return {"deleted": aid}


# -- custom fields ----------------------------------------------------------------------------------

def _field(f: CustomField) -> dict:
    return {"id": f.id, "applies_to": f.applies_to, "name": f.name, "kind": f.kind, "choices": f.choices or [],
            "position": f.position, "is_active": f.is_active}


@router.get("/custom-fields")
def list_custom_fields(applies_to: str | None = None, include_inactive: bool = False, db: DbSession = Depends(get_db)):
    out = []
    for kind in ([applies_to] if applies_to else list(cf.APPLIES_TO)):
        out += [_field(f) for f in cf.fields_for(db, kind, active_only=not include_inactive)]
    return out


@router.post("/custom-fields", status_code=201)
def create_custom_field(payload: CustomFieldIn, db: DbSession = Depends(get_db),
                        user: User = Depends(require("settings.manage"))):
    f = cf.save_field(db, payload)
    audit.record(db, user, "create", "custom_field", f.id, f"Added custom field '{f.name}' to {f.applies_to}s")
    db.commit()
    return _field(f)


@router.put("/custom-fields/{fid}")
def update_custom_field(fid: int, payload: CustomFieldIn, db: DbSession = Depends(get_db),
                        user: User = Depends(require("settings.manage"))):
    f = get_or_404(db, CustomField, fid, "Custom field")
    cf.save_field(db, payload, f)
    audit.record(db, user, "update", "custom_field", f.id, f"Changed custom field '{f.name}'")
    db.commit()
    return _field(f)


# -- list import --------------------------------------------------------------------------------------

@router.post("/import/{kind}/preview")
def import_preview(kind: str, payload: ImportIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("lists.edit"))):
    if kind not in list_import.FIELDS:
        raise HTTPException(404, "Unknown list")
    return list_import.preview(db, kind, payload.filename, payload.content_base64, payload.mapping)


@router.post("/import/{kind}")
def import_list(kind: str, payload: ImportIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("lists.edit"))):
    if kind not in list_import.FIELDS:
        raise HTTPException(404, "Unknown list")
    result = list_import.run_import(db, kind, payload.filename, payload.content_base64, payload.mapping, payload.mode)
    if not result["errors"]:
        audit.record(db, user, "create", f"{kind}_import", None,
                     f"Imported {kind}s from {payload.filename}: {result['added']} added, "
                     f"{result['updated']} updated, {result['skipped']} skipped")
        db.commit()
    else:
        db.rollback()
    return result
