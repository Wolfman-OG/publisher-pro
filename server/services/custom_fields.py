"""Custom fields: extra fields a company adds to customers, suppliers or items
(for example 'Parish', 'Account manager', 'Shelf'). Values are kept on each
record keyed by the field's id, so renaming a field keeps its values."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import CustomField
from server.services import BusinessError

APPLIES_TO = ("customer", "vendor", "item")
KINDS = ("text", "number", "date", "choice")


def fields_for(db: Session, applies_to: str, active_only: bool = True) -> list[CustomField]:
    q = select(CustomField).where(CustomField.applies_to == applies_to).order_by(CustomField.position, CustomField.id)
    if active_only:
        q = q.where(CustomField.is_active.is_(True))
    return list(db.scalars(q))


def save_field(db: Session, payload, field: Optional[CustomField] = None) -> CustomField:
    if payload.applies_to not in APPLIES_TO:
        raise BusinessError("Custom fields can be added to customers, suppliers or items")
    if payload.kind not in KINDS:
        raise BusinessError("Choose text, number, date or a list of choices")
    name = payload.name.strip()
    clash = db.scalar(select(CustomField).where(CustomField.applies_to == payload.applies_to,
                                                func.lower(CustomField.name) == name.lower()))
    if clash is not None and (field is None or clash.id != field.id):
        raise BusinessError(f"There is already a field called {name}")
    choices = [c.strip() for c in (payload.choices or []) if c and c.strip()]
    if payload.kind == "choice" and not choices:
        raise BusinessError("Give at least one choice")
    if field is None:
        field = CustomField(applies_to=payload.applies_to)
        db.add(field)
    elif field.applies_to != payload.applies_to:
        raise BusinessError("A field can't be moved to another kind of record")
    field.name, field.kind, field.choices = name, payload.kind, choices
    field.position, field.is_active = payload.position, payload.is_active
    db.flush()
    return field


def clean_values(db: Session, applies_to: str, values: Optional[dict], existing: Optional[dict] = None) -> dict:
    """Check values against the field definitions; returns {field_id: value} with blanks removed.
    Values of inactive fields already on the record are kept."""
    fields = {str(f.id): f for f in fields_for(db, applies_to, active_only=False)}
    out = {k: v for k, v in (existing or {}).items() if k in fields and not fields[k].is_active}
    for key, value in (values or {}).items():
        f = fields.get(str(key))
        if f is None:
            raise BusinessError("Unknown custom field")
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        value = str(value).strip()
        if f.kind == "number":
            try:
                value = str(Decimal(value.replace(",", "")))
            except InvalidOperation:
                raise BusinessError(f"{f.name} must be a number") from None
        elif f.kind == "date":
            try:
                value = date.fromisoformat(value).isoformat()
            except ValueError:
                raise BusinessError(f"{f.name} must be a date (YYYY-MM-DD)") from None
        elif f.kind == "choice" and value not in f.choices:
            raise BusinessError(f"{f.name} must be one of: {', '.join(f.choices)}")
        elif f.kind == "text":
            value = value[:500]
        out[str(f.id)] = value
    return out
