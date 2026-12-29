"""Importing customers, suppliers or items from a spreadsheet (CSV or Excel),
for example a list exported from another program.

The columns are matched by their headings (Name, Phone, E-mail, TRN...), and
custom fields by their names. A preview shows how each row will be read before
anything is saved. Rows whose name (or item code) is already in the app are
skipped, or updated if asked.
"""

from __future__ import annotations

import base64
import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Customer, Item, Vendor
from server.services import BusinessError
from server.services.custom_fields import fields_for

FIELDS = {
    "customer": {
        "name": ("name", "customer", "customer name", "company", "company name", "full name", "display name"),
        "contact_name": ("contact", "contact name", "contact person", "attention"),
        "email": ("email", "e-mail", "email address", "e-mail address"),
        "phone": ("phone", "telephone", "tel", "phone number", "mobile", "cell"),
        "address": ("address", "billing address", "street", "address 1"),
        "trn": ("trn", "tax registration number", "tax id", "tax number"),
        "terms_days": ("terms", "terms days", "payment terms", "credit days", "days"),
        "notes": ("notes", "note", "comments", "memo"),
    },
    "vendor": {
        "name": ("name", "vendor", "supplier", "vendor name", "supplier name", "company", "company name"),
        "print_name": ("print name", "print on cheque as", "cheque name", "check name"),
        "contact_name": ("contact", "contact name", "contact person"),
        "email": ("email", "e-mail", "email address"),
        "phone": ("phone", "telephone", "tel", "phone number", "mobile"),
        "address": ("address", "street", "address 1"),
        "trn": ("trn", "tax registration number", "tax id", "tax number"),
        "terms_days": ("terms", "terms days", "payment terms", "credit days", "days"),
        "notes": ("notes", "note", "comments", "memo"),
    },
    "item": {
        "code": ("code", "item code", "item", "sku", "part number", "item number", "product code"),
        "name": ("name", "description", "item name", "product", "product name", "sales description"),
        "kind": ("kind", "type", "item type"),
        "unit": ("unit", "uom", "unit of measure"),
        "price": ("price", "sales price", "selling price", "rate", "unit price"),
        "cost": ("cost", "purchase cost", "unit cost", "buying price"),
        "reorder_point": ("reorder point", "reorder level", "minimum", "min qty"),
    },
}
REQUIRED = {"customer": ("name",), "vendor": ("name",), "item": ("code", "name")}
MODELS = {"customer": Customer, "vendor": Vendor, "item": Item}
KEY = {"customer": "name", "vendor": "name", "item": "code"}


def read_table(filename: str, content_base64: str) -> tuple[list[str], list[list[str]]]:
    try:
        raw = base64.b64decode(content_base64, validate=True)
    except ValueError:
        raise BusinessError("The file could not be uploaded") from None
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        try:
            ws = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
        except Exception:  # noqa: BLE001
            raise BusinessError("That Excel file couldn't be read") from None
        rows = [["" if v is None else (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)).strip()
                 for v in r] for r in ws.iter_rows(values_only=True)]
    else:
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        raise BusinessError("The file needs a row of headings and at least one row below it")
    return rows[0], rows[1:]


def guess_mapping(db: Session, kind: str, headings: list[str]) -> dict:
    lower = [h.strip().lower() for h in headings]
    mapping = {}
    for field, options in FIELDS[kind].items():
        for opt in options:
            if opt in lower and lower.index(opt) not in mapping.values():
                mapping[field] = lower.index(opt)
                break
    for f in fields_for(db, kind):
        if f.name.lower() in lower:
            mapping[f"custom:{f.id}"] = lower.index(f.name.lower())
    return mapping


def _record(db: Session, kind: str, row: list[str], mapping: dict) -> dict:
    data, custom = {}, {}
    for field, col in mapping.items():
        value = row[col].strip() if col is not None and col < len(row) else ""
        if field.startswith("custom:"):
            custom[field.split(":", 1)[1]] = value
            continue
        if value == "":
            continue
        if field in ("price", "cost", "reorder_point"):
            try:
                value = str(Decimal(value.replace(",", "").replace("$", "")))
            except InvalidOperation:
                raise BusinessError(f"{field.replace('_', ' ')} '{value}' is not a number") from None
        elif field == "terms_days":
            digits = "".join(ch for ch in value if ch.isdigit())  # "Net 30" -> 30
            if not digits:
                raise BusinessError(f"terms '{value}' should be a number of days")
            value = int(digits)
        elif field == "kind":
            value = "service" if value.lower().startswith(("serv", "labour", "labor")) else "product"
        data[field] = value
    if custom:
        data["custom"] = custom
    return data


def _resolve_mapping(db: Session, kind: str, headings: list[str], mapping: Optional[dict]) -> dict:
    if mapping is None:
        mapping = guess_mapping(db, kind, headings)
    else:  # field -> heading text from the app
        lower = [h.strip().lower() for h in headings]
        resolved = {}
        for field, heading in mapping.items():
            if heading:
                if heading.strip().lower() not in lower:
                    raise BusinessError(f"The file has no column called {heading}")
                resolved[field] = lower.index(heading.strip().lower())
        mapping = resolved
    missing = [f for f in REQUIRED[kind] if f not in mapping]
    if missing:
        raise BusinessError("Choose which column holds: " + ", ".join(m.replace("_", " ") for m in missing))
    return mapping


def preview(db: Session, kind: str, filename: str, content_base64: str, mapping: Optional[dict]) -> dict:
    if kind not in FIELDS:
        raise BusinessError("You can import customers, suppliers or items")
    headings, rows = read_table(filename, content_base64)
    guessed = guess_mapping(db, kind, headings) if mapping is None else None
    try:
        used = _resolve_mapping(db, kind, headings, mapping)
    except BusinessError as exc:
        used, problem = {}, exc.message
    else:
        problem = None
    from shared.schemas import CustomerIn, ItemIn, VendorIn
    from server.services.custom_fields import clean_values

    schema = {"customer": CustomerIn, "vendor": VendorIn, "item": ItemIn}[kind]
    model = MODELS[kind]
    key = KEY[kind]
    out = []
    for n, row in enumerate(rows[:200], start=2):
        entry = {"row": n, "values": {}, "status": "new", "problem": None}
        if used:
            try:
                rec = _record(db, kind, row, used)
                entry["values"] = rec
                k = rec.get(key, "")
                if not k:
                    raise BusinessError(f"no {key}")
                schema.model_validate(rec)                     # the same checks the forms make
                clean_values(db, kind, rec.get("custom"))
                if db.scalar(select(model.id).where(func.lower(getattr(model, key)) == k.lower())):
                    entry["status"] = "exists"
            except ValidationError as exc:
                first = exc.errors()[0]
                entry["status"] = "error"
                entry["problem"] = f"{first['loc'][0] if first['loc'] else ''}: {first['msg']}"
            except BusinessError as exc:
                entry["status"], entry["problem"] = "error", exc.message
        out.append(entry)
    fields = [{"key": f, "label": f.replace("_", " ").capitalize()} for f in FIELDS[kind]]
    fields += [{"key": f"custom:{f.id}", "label": f.name} for f in fields_for(db, kind)]
    mapping_by_heading = {f: headings[c] for f, c in (guessed or used).items()}
    return {"headings": headings, "row_count": len(rows), "fields": fields, "mapping": mapping_by_heading,
            "required": list(REQUIRED[kind]), "rows": out, "problem": problem}


def run_import(db: Session, kind: str, filename: str, content_base64: str, mapping: Optional[dict], mode: str) -> dict:
    """Validate every row like the forms do; nothing is saved unless every row can be read."""
    from shared.schemas import CustomerIn, ItemIn, VendorIn
    from server.services.custom_fields import clean_values

    schema = {"customer": CustomerIn, "vendor": VendorIn, "item": ItemIn}[kind]
    headings, rows = read_table(filename, content_base64)
    used = _resolve_mapping(db, kind, headings, mapping)
    model, key = MODELS[kind], KEY[kind]
    added = updated = skipped = 0
    errors = []
    seen = set()
    plans = []
    for n, row in enumerate(rows, start=2):
        try:
            rec = _record(db, kind, row, used)
            if not rec.get(key):
                raise BusinessError(f"no {key}")
            if rec[key].lower() in seen:
                raise BusinessError(f"{rec[key]} is in the file twice")
            seen.add(rec[key].lower())
            existing = db.scalar(select(model).where(func.lower(getattr(model, key)) == rec[key].lower()))
            if existing is not None and mode == "skip":
                plans.append(("skip", None, None))
                continue
            if existing is not None:
                base = schema.model_validate(existing, from_attributes=True).model_dump() if kind != "vendor" else {
                    f: getattr(existing, f) for f in schema.model_fields}
                merged = {**base, **{k: v for k, v in rec.items() if k != "custom"}}
                merged["custom"] = {**(existing.custom or {}), **rec.get("custom", {})}
                validated = schema.model_validate(merged)
            else:
                validated = schema.model_validate(rec)
            data = validated.model_dump()
            data["custom"] = clean_values(db, kind, data.get("custom"), existing.custom if existing else None)
            plans.append(("update" if existing is not None else "add", existing, data))
        except ValidationError as exc:
            first = exc.errors()[0]
            errors.append({"row": n, "problem": f"{first['loc'][0] if first['loc'] else ''}: {first['msg']}"})
        except BusinessError as exc:
            errors.append({"row": n, "problem": exc.message})
    if errors:
        return {"added": 0, "updated": 0, "skipped": 0, "errors": errors[:50], "error_count": len(errors)}
    for action, existing, data in plans:
        if action == "skip":
            skipped += 1
            continue
        if kind == "item":
            _save_item(db, existing, data)
        else:
            obj = existing or model()
            for k, v in data.items():
                setattr(obj, k, v)
            if existing is None:
                db.add(obj)
        if action == "add":
            added += 1
        else:
            updated += 1
    db.flush()
    return {"added": added, "updated": updated, "skipped": skipped, "errors": [], "error_count": 0}


def _save_item(db: Session, existing: Optional[Item], data: dict) -> None:
    from server.routes.items import _apply
    from shared.schemas import ItemIn

    item = existing or Item()
    custom = data.pop("custom", {})
    _apply(db, item, ItemIn.model_validate({**data, "custom": custom}))
    if existing is None:
        db.add(item)
    db.flush()
