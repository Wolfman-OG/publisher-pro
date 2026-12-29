"""Bank reconciliation: ticking off each entry that appears on the bank
statement until the cleared balance equals the statement's ending balance.

- One reconciliation in progress per account. The opening balance is the
  last finished reconciliation's ending balance.
- Ticked lines carry the reconciliation's id; once finished they are locked:
  the entry can't be voided until the reconciliation is undone.
- Only the most recent finished reconciliation can be undone.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from server.models import JournalEntry, JournalLine, Reconciliation, StatementLine
from server.services import ZERO, BusinessError, money
from server.services.banking import describe, money_account


def last_finished(db: Session, account_id: int) -> Optional[Reconciliation]:
    return db.scalar(select(Reconciliation).where(Reconciliation.account_id == account_id,
                                                  Reconciliation.status == "finished")
                     .order_by(Reconciliation.statement_date.desc(), Reconciliation.id.desc()).limit(1))


def draft_for(db: Session, account_id: int) -> Optional[Reconciliation]:
    return db.scalar(select(Reconciliation).where(Reconciliation.account_id == account_id,
                                                  Reconciliation.status == "draft"))


def start(db: Session, account_id: int, statement_date: date, statement_balance: Decimal,
          user_id: Optional[int]) -> Reconciliation:
    account = money_account(db, account_id, allow_card=True)
    from server.services.currency import account_currency

    if account_currency(db, account):
        raise BusinessError(f"{account.name} is in {account.currency}; reconciling foreign-currency accounts "
                            "is not available yet")
    if draft_for(db, account.id) is not None:
        raise BusinessError(f"A reconciliation of {account.name} is already in progress; carry on with it or "
                            "cancel it")
    last = last_finished(db, account.id)
    if last is not None and statement_date <= last.statement_date:
        raise BusinessError(f"{account.name} is already reconciled to {last.statement_date:%d %b %Y}; "
                            "choose a later statement date")
    rec = Reconciliation(account_id=account.id, statement_date=statement_date,
                         statement_balance=money(statement_balance),
                         opening_balance=last.statement_balance if last else ZERO, created_by=user_id)
    db.add(rec)
    db.flush()
    tick_matched(db, rec)
    return rec


def _lines_query(rec: Reconciliation):
    return (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == rec.account_id, JournalEntry.status == "posted",
                   JournalEntry.entry_date <= rec.statement_date,
                   (JournalLine.reconciliation_id.is_(None)) | (JournalLine.reconciliation_id == rec.id)))


def tick_matched(db: Session, rec: Reconciliation) -> int:
    """Tick every entry matched to an imported statement line dated up to the statement date."""
    matched = set(db.scalars(select(StatementLine.journal_line_id).where(
        StatementLine.account_id == rec.account_id, StatementLine.status == "matched",
        StatementLine.txn_date <= rec.statement_date)))
    ids = [l.id for l, _e in db.execute(_lines_query(rec)) if l.id in matched and l.reconciliation_id is None]
    if ids:
        db.execute(update(JournalLine).where(JournalLine.id.in_(ids)).values(reconciliation_id=rec.id))
        db.expire_all()
    return len(ids)


def set_cleared(db: Session, rec: Reconciliation, line_ids: Iterable[int], cleared: bool) -> None:
    if rec.status != "draft":
        raise BusinessError("This reconciliation is finished")
    allowed = {l.id for l, _e in db.execute(_lines_query(rec))}
    ids = [i for i in line_ids if i in allowed]
    if len(ids) != len(list(line_ids)):
        raise BusinessError("Some of those entries aren't part of this reconciliation")
    db.execute(update(JournalLine).where(JournalLine.id.in_(ids))
               .values(reconciliation_id=rec.id if cleared else None))
    db.expire_all()


def summary(db: Session, rec: Reconciliation) -> dict:
    rows, cache = [], {}
    deposits = payments = ZERO
    for line, entry in db.execute(_lines_query(rec).order_by(JournalEntry.entry_date, JournalEntry.id)):
        ticked = line.reconciliation_id == rec.id
        if ticked:
            deposits += line.debit
            payments += line.credit
        rows.append({"line_id": line.id, "date": entry.entry_date, **describe(db, entry, cache),
                     "memo": line.description or entry.memo, "money_in": line.debit, "money_out": line.credit,
                     "cleared": ticked})
    cleared_balance = rec.opening_balance + deposits - payments
    return {"id": rec.id, "account_id": rec.account_id, "account_name": rec.account.name,
            "statement_date": rec.statement_date, "statement_balance": rec.statement_balance,
            "opening_balance": rec.opening_balance, "status": rec.status, "cleared_deposits": deposits,
            "cleared_payments": payments, "cleared_balance": cleared_balance,
            "difference": rec.statement_balance - cleared_balance, "rows": rows}


def finish(db: Session, rec: Reconciliation) -> None:
    s = summary(db, rec)
    if s["difference"] != 0:
        raise BusinessError(f"The cleared balance is {s['cleared_balance']:,.2f} but the statement says "
                            f"{rec.statement_balance:,.2f} (difference {s['difference']:,.2f}). Tick or untick "
                            "entries until the difference is 0.00")
    rec.status = "finished"
    rec.finished_at = datetime.now(timezone.utc)
    db.flush()


def cancel(db: Session, rec: Reconciliation) -> None:
    if rec.status != "draft":
        raise BusinessError("Only a reconciliation in progress can be cancelled")
    db.execute(update(JournalLine).where(JournalLine.reconciliation_id == rec.id).values(reconciliation_id=None))
    db.delete(rec)
    db.flush()


def undo_last(db: Session, account_id: int) -> Reconciliation:
    if draft_for(db, account_id) is not None:
        raise BusinessError("Cancel the reconciliation in progress first")
    last = last_finished(db, account_id)
    if last is None:
        raise BusinessError("This account has no finished reconciliation")
    _ = last.account.name  # keep for the audit message after the row is deleted
    db.execute(update(JournalLine).where(JournalLine.reconciliation_id == last.id).values(reconciliation_id=None))
    db.delete(last)
    db.flush()
    return last


def guard_void(db: Session, entry: JournalEntry) -> None:
    """Called before voiding: a reconciled entry can't be voided; a merely ticked one is unticked."""
    ids = [l.reconciliation_id for l in entry.lines if l.reconciliation_id]
    for rec in db.scalars(select(Reconciliation).where(Reconciliation.id.in_(ids))) if ids else []:
        if rec.status == "finished":
            raise BusinessError(f"{entry.number} is part of the {rec.account.name} reconciliation to "
                                f"{rec.statement_date:%d %b %Y}. Undo that reconciliation first.")
    for l in entry.lines:
        l.reconciliation_id = None
    db.execute(update(StatementLine).where(StatementLine.journal_line_id.in_([l.id for l in entry.lines]))
               .values(journal_line_id=None, status="new"))
