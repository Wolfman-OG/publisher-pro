"""Bank feeds (Stage 15a).

Jamaican banks don't offer a connection apps can use, so a feed watches the
folder where a bank account's statement downloads (CSV, OFX or QFX) are saved.
The Publisher Pro on that computer checks the folder while it's open and sends
each new file here; it's imported like Banking > Import Bank Statement, with
transactions matched automatically, and the same file is never imported twice.
"""

from __future__ import annotations

import fnmatch
import hashlib
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, BankFeed, BankFeedFile
from server.services import BusinessError, get_or_404

MAX_FILE = 20 * 1024 * 1024


def check(db: Session, feed: BankFeed, values: dict) -> None:
    acc = get_or_404(db, Account, values["account_id"], "Account")
    if acc.subtype not in ("bank", "cash") and not (acc.subtype == "current_liability"
                                                    and "card" in acc.name.lower()):
        raise BusinessError("Choose a bank, cash or credit card account")
    if not values.get("folder", "").strip():
        raise BusinessError("Choose the folder the statements are saved in")
    pattern = (values.get("pattern") or "").strip() or "*.csv;*.ofx;*.qfx"
    feed.account_id, feed.folder, feed.pattern = acc.id, values["folder"].strip(), pattern
    feed.name = (values.get("name") or "").strip() or acc.name
    feed.computer = (values.get("computer") or "").strip() or feed.computer or "this computer"
    feed.enabled = bool(values.get("enabled", True))


def wants(feed: BankFeed, filename: str) -> bool:
    return any(fnmatch.fnmatch(filename.lower(), p.strip().lower()) for p in feed.pattern.split(";") if p.strip())


def seen(db: Session, feed: BankFeed) -> set[str]:
    return set(db.scalars(select(BankFeedFile.sha256).where(BankFeedFile.feed_id == feed.id)))


def receive(db: Session, feed: BankFeed, filename: str, content: bytes, user_id: Optional[int]) -> dict:
    """One file from the feed's folder: imported unless it was seen before."""
    from server.services.statement_import import import_statement

    if len(content) > MAX_FILE:
        raise BusinessError("That file is too large to be a bank statement")
    digest = hashlib.sha256(content).hexdigest()
    if digest in seen(db, feed):
        return {"filename": filename, "status": "already imported"}
    rec = BankFeedFile(feed_id=feed.id, filename=filename[:255], sha256=digest, size=len(content))
    try:
        result = import_statement(db, feed.account_id, filename, content, user_id)
        rec.import_id, rec.added, rec.matched = result["import_id"], result["added"], result["matched"]
        rec.result = f"{result['added']} new, {result['matched']} matched, {result['skipped']} already there"
        status = "imported"
    except BusinessError as exc:
        rec.result, status = f"Not imported: {exc.message}", "failed"
    db.add(rec)
    feed.last_checked = datetime.now(timezone.utc)
    feed.last_result = f"{filename}: {rec.result}"
    db.flush()
    return {"filename": filename, "status": status, "result": rec.result, "added": rec.added,
            "matched": rec.matched}
