"""Keeping an import's files and progress: parsed data saved as JSON, and the
record of what each QuickBooks record became here."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import MigrationFile, MigrationRecord, MigrationSession

MONEY_KEYS = {"debit", "credit", "open_balance", "asset_value", "avg_cost", "price", "cost", "total", "limit",
              "total_debit", "total_credit", "total_value", "quickbooks", "here", "difference"}
QTY_KEYS = {"on_hand", "reorder_point", "quantity", "qb_qty", "qty", "qty_difference"}
DATE_KEYS = {"date", "due_date", "as_of", "date_from", "date_to"}


def jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def revive(v: Any, key: Optional[str] = None) -> Any:
    """Back from JSON: amounts to Decimal and dates to date, by their key."""
    if isinstance(v, dict):
        return {k: revive(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [revive(x, key) for x in v]
    if v is None or not isinstance(v, str):
        return v
    if key in MONEY_KEYS or key in QTY_KEYS:
        return Decimal(v)
    if key in DATE_KEYS:
        return date.fromisoformat(v)
    return v


def bundle(session: MigrationSession) -> dict[str, Any]:
    """Everything read from the session's files, by kind. Several IIF files are merged;
    for a report, the last file added wins."""
    out: dict[str, Any] = {}
    for f in session.files:
        data = revive(f.parsed)
        if f.kind == "iif":
            merged = out.setdefault("iif", {})
            for k, v in data.items():
                if isinstance(v, list):
                    seen = {x.get("name") for x in merged.get(k, []) if isinstance(x, dict)}
                    merged.setdefault(k, []).extend(x for x in v if not isinstance(x, dict) or x.get("name") not in seen)
                elif isinstance(v, dict):
                    merged.setdefault(k, {}).update(v)
        else:
            out[f.kind] = data
    return out


def records(db: Session, session_id: int, kind: str) -> dict[str, Optional[int]]:
    return dict(db.execute(select(MigrationRecord.qb_key, MigrationRecord.app_id)
                           .where(MigrationRecord.session_id == session_id, MigrationRecord.kind == kind)).all())


def remember(db: Session, session_id: int, kind: str, qb_key: str, app_id: Optional[int]) -> None:
    db.add(MigrationRecord(session_id=session_id, kind=kind, qb_key=qb_key[:400], app_id=app_id))


def add_file(db: Session, session: MigrationSession, filename: str, data: bytes) -> MigrationFile:
    from server.migration.readers import read

    kind, parsed = read(filename, data, session.date_order)
    f = MigrationFile(session_id=session.id, filename=filename[:255], kind=kind, size=len(data), data=data,
                      parsed=jsonable(parsed))
    if kind != "iif":  # a newer copy of the same report replaces the old one
        for old in [x for x in session.files if x.kind == kind]:
            session.files.remove(old)
    session.files.append(f)
    if parsed.get("date_order") in ("dmy", "mdy") and not session.date_order:
        session.date_order = parsed["date_order"]
    if kind == "trial_balance" and parsed.get("as_of") and not session.cutover_date:
        session.cutover_date = parsed["as_of"]
    db.flush()
    return f


def reread(db: Session, session: MigrationSession) -> None:
    """Read every file again, after the date order was changed."""
    from server.migration.readers import read

    for f in session.files:
        if f.kind in ("journal", "open_invoices", "unpaid_bills"):
            _, parsed = read(f.filename, f.data, session.date_order)
            f.parsed = jsonable(parsed)
    db.flush()
