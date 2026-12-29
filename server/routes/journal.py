"""Journal entries and the trial balance."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession, selectinload

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.models import JournalEntry, User
from server.services import ZERO, BusinessError, get_or_404
from server.services.posting import LineIn, post_entry, reverse_entry, trial_balance, void_entry
from shared.schemas import (
    JournalEntryIn,
    JournalEntryOut,
    JournalLineOut,
    ReverseIn,
    TrialBalanceOut,
    TrialBalanceRow,
    VoidIn,
)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def entry_out(db: DbSession, e: JournalEntry) -> JournalEntryOut:
    out = JournalEntryOut.model_validate(e, from_attributes=True)
    out.lines = []
    for l in e.lines:
        line = JournalLineOut.model_validate(l)
        line.account_code = l.account.code
        line.account_name = l.account.name
        out.lines.append(line)
    out.total = sum((l.debit for l in e.lines), ZERO)
    out.reversed_by = db.scalar(
        select(JournalEntry.number).where(JournalEntry.reverses_id == e.id, JournalEntry.status == "posted")
    )
    return out


@router.get("/journal", response_model=list[JournalEntryOut], dependencies=[Depends(require("journal.view"))])
def list_entries(date_from: Optional[date] = None, date_to: Optional[date] = None,
                 source_type: Optional[str] = None, db: DbSession = Depends(get_db)):
    q = (select(JournalEntry).options(selectinload(JournalEntry.lines))
         .order_by(JournalEntry.entry_date.desc(), JournalEntry.id.desc()))
    if date_from:
        q = q.where(JournalEntry.entry_date >= date_from)
    if date_to:
        q = q.where(JournalEntry.entry_date <= date_to)
    if source_type:
        q = q.where(JournalEntry.source_type == source_type)
    return [entry_out(db, e) for e in db.scalars(q.limit(1000))]


@router.get("/journal/{entry_id}", response_model=JournalEntryOut, dependencies=[Depends(require("journal.view"))])
def get_entry(entry_id: int, db: DbSession = Depends(get_db)):
    return entry_out(db, get_or_404(db, JournalEntry, entry_id, "Journal entry"))


@router.post("/journal", response_model=JournalEntryOut, status_code=201)
def create_entry(payload: JournalEntryIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("journal.post"))):
    lines = [LineIn(l.account_id, l.debit, l.credit, l.description, l.customer_id, job_id=l.job_id)
             for l in payload.lines]
    from server.models import Account
    from server.services.currency import account_currency

    for l in lines:
        acc = db.get(Account, l.account_id)
        if acc is not None and account_currency(db, acc):
            raise BusinessError(f"{acc.code} {acc.name} is in {acc.currency}; use a transfer, payment or expense "
                                "to change it")
    entry = post_entry(db, payload.entry_date, lines, memo=payload.memo, user_id=user.id)
    total = sum((l.debit for l in entry.lines), Decimal("0"))
    audit.record(db, user, "post", "journal", entry.id,
                 f"Posted journal entry {entry.number} for {total:,.2f}" + (f": {entry.memo}" if entry.memo else ""))
    db.commit()
    return entry_out(db, entry)


@router.post("/journal/{entry_id}/void", response_model=JournalEntryOut)
def void(entry_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
         user: User = Depends(require("journal.post"))):
    entry = get_or_404(db, JournalEntry, entry_id, "Journal entry")
    void_entry(db, entry, payload.reason)
    audit.record(db, user, "void", "journal", entry.id, f"Voided journal entry {entry.number}",
                 {"reason": payload.reason})
    db.commit()
    return entry_out(db, entry)


@router.post("/journal/{entry_id}/reverse", response_model=JournalEntryOut, status_code=201)
def reverse(entry_id: int, payload: ReverseIn, db: DbSession = Depends(get_db),
            user: User = Depends(require("journal.post"))):
    entry = get_or_404(db, JournalEntry, entry_id, "Journal entry")
    new = reverse_entry(db, entry, payload.reverse_date, user_id=user.id, memo=payload.memo)
    audit.record(db, user, "post", "journal", new.id, f"Reversed journal entry {entry.number} with {new.number}")
    db.commit()
    return entry_out(db, new)


@router.get("/reports/trial-balance", response_model=TrialBalanceOut, dependencies=[Depends(require("reports.view"))])
def get_trial_balance(as_of: Optional[date] = None, db: DbSession = Depends(get_db)):
    as_of = as_of or date.today()
    rows = [
        TrialBalanceRow(account_id=a.id, code=a.code, name=a.name, type=a.type, debit=dr, credit=cr)
        for a, dr, cr in trial_balance(db, as_of)
    ]
    return TrialBalanceOut(
        as_of=as_of,
        rows=rows,
        total_debit=sum((r.debit for r in rows), Decimal("0")),
        total_credit=sum((r.credit for r in rows), Decimal("0")),
    )
