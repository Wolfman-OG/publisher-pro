"""The read-only QuickBooks archive: the history from the Journal export,
kept for looking things up. It isn't part of these books and can't be changed."""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from server.models import QbArchiveEntry, QbArchiveLine


def search(db: Session, q: Optional[str] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
           txn_type: Optional[str] = None, limit: int = 500, offset: int = 0) -> dict:
    stmt = select(QbArchiveEntry)
    if date_from:
        stmt = stmt.where(QbArchiveEntry.txn_date >= date_from)
    if date_to:
        stmt = stmt.where(QbArchiveEntry.txn_date <= date_to)
    if txn_type:
        stmt = stmt.where(QbArchiveEntry.txn_type == txn_type)
    for word in (q or "").split():
        like = f"%{word}%"
        lines = select(QbArchiveLine.entry_id).where(or_(QbArchiveLine.account.ilike(like), QbArchiveLine.name.ilike(like),
                                                         QbArchiveLine.memo.ilike(like)))
        stmt = stmt.where(or_(QbArchiveEntry.num.ilike(like), QbArchiveEntry.name.ilike(like),
                              QbArchiveEntry.memo.ilike(like), QbArchiveEntry.txn_type.ilike(like),
                              QbArchiveEntry.id.in_(lines)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(QbArchiveEntry.txn_date, QbArchiveEntry.id).offset(offset).limit(limit))
    return {"total": total, "entries": [entry_out(e, lines=False) for e in rows]}


def types(db: Session) -> list[str]:
    return [t for t in db.scalars(select(QbArchiveEntry.txn_type).distinct().order_by(QbArchiveEntry.txn_type)) if t]


def entry_out(e: QbArchiveEntry, lines: bool = True) -> dict:
    out = {"id": e.id, "trans_no": e.trans_no, "type": e.txn_type, "date": e.txn_date.isoformat(), "num": e.num,
           "name": e.name, "memo": e.memo, "amount": str(e.amount)}
    if lines:
        out["lines"] = [{"account": l.account, "account_id": l.account_id, "name": l.name, "memo": l.memo,
                         "debit": str(l.debit), "credit": str(l.credit)} for l in e.lines]
    return out


def as_report(db: Session, **filters):
    from server.reports.engine import Col, Report, company_name

    found = search(db, limit=100000, **filters)
    rep = Report("qb_archive", "QuickBooks Archive", "Transactions brought from QuickBooks (read-only)",
                 [Col("date", "Date", "date"), Col("type", "Type"), Col("num", "Num"), Col("name", "Name"),
                  Col("memo", "Memo"), Col("amount", "Amount", "money")], company=company_name(db))
    for e in found["entries"]:
        rep.add("normal", 0, None, date=date.fromisoformat(e["date"]), type=e["type"], num=e["num"], name=e["name"],
                memo=e["memo"], amount=__import__("decimal").Decimal(e["amount"]))
    rep.notes.append(f"{found['total']} transaction(s).")
    return rep
