"""The audit log: who did what, and when. Entries are added in the same database
transaction as the change they describe, so a change and its record are saved
together or not at all. The database refuses to edit or delete entries."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from server.models import AuditEntry, User


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def snapshot(obj: Any, fields: Iterable[str]) -> dict:
    return {f: _plain(getattr(obj, f, None)) for f in fields}


def changes(before: dict, after: dict) -> dict:
    """{field: [old, new]} for the fields that changed."""
    out = {}
    for key in after:
        old, new = _plain(before.get(key)), _plain(after.get(key))
        if old != new:
            out[key] = [old, new]
    return out


def record(db: Session, user: Optional[User], action: str, entity: str, entity_id: Optional[int],
           summary: str, details: Optional[dict] = None, username: Optional[str] = None) -> None:
    db.add(AuditEntry(
        user_id=user.id if user else None,
        username=user.username if user else username,
        action=action,
        entity=entity,
        entity_id=entity_id,
        summary=summary,
        details={k: _plain(v) for k, v in details.items()} if details else None,
    ))
    # Stage 15c: the same change, as an event for any webhook that wants it (saved together with it).
    from server.addons import webhooks

    webhooks.queue_from_audit(db, entity, action, entity_id, summary, user.username if user else username)
