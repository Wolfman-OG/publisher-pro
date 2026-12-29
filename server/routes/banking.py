"""Stage 8 routes (banking): transfers, other deposits, account register,
statement import and matching, reconciliation."""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import (Account, BankDeposit, BankTransfer, JournalEntry, JournalLine, Reconciliation,
                           StatementLine, User)
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import banking as bank
from server.services import reconciliation as rec_service
from server.services import statement_import as imp
from shared.schemas import (ClearIn, DepositIn, ReconcileStartIn, StatementCreateIn, StatementMatchIn,
                            StatementUploadIn, TransferIn, VoidIn)

router = APIRouter(prefix="/api/banking", dependencies=[Depends(current_user)])


@router.get("/accounts")
def money_accounts(db: DbSession = Depends(get_db)):
    """Bank and cash accounts (and card accounts) with their book balance and last reconciliation."""
    from sqlalchemy import func

    out = []
    for a in db.scalars(select(Account).where(Account.is_active.is_(True),
                                              Account.subtype.in_(("bank", "cash", "current_liability")))
                        .order_by(Account.code)):
        if a.subtype == "current_liability" and "card" not in a.name.lower():
            continue
        bal = db.scalar(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                        .where(JournalLine.account_id == a.id, JournalEntry.status == "posted"))
        last = rec_service.last_finished(db, a.id)
        draft = rec_service.draft_for(db, a.id)
        new_lines = db.scalar(select(func.count(StatementLine.id)).where(StatementLine.account_id == a.id,
                                                                        StatementLine.status == "new"))
        out.append(plain({"id": a.id, "code": a.code, "name": a.name, "subtype": a.subtype, "balance": bal,
                          "reconciled_to": last.statement_date if last else None,
                          "reconciled_balance": last.statement_balance if last else None,
                          "reconciliation_in_progress": draft.id if draft else None,
                          "unmatched_statement_lines": new_lines}))
    return out


@router.get("/register/{account_id}")
def register(account_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
             db: DbSession = Depends(get_db)):
    account = bank.money_account(db, account_id, allow_card=True)
    return plain(bank.register(db, account, date_from, date_to))


# -- transfers and deposits ------------------------------------------------------------------------

def _transfer(t: BankTransfer) -> dict:
    return plain({"id": t.id, "number": t.number, "transfer_date": t.transfer_date,
                  "from_account_id": t.from_account_id, "from_account": t.from_account.name,
                  "to_account_id": t.to_account_id, "to_account": t.to_account.name, "amount": t.amount,
                  "to_amount": t.to_amount, "memo": t.memo, "status": t.status})


@router.get("/transfers")
def list_transfers(db: DbSession = Depends(get_db)):
    return [_transfer(t) for t in db.scalars(select(BankTransfer).order_by(BankTransfer.transfer_date.desc(),
                                                                          BankTransfer.id.desc()).limit(2000))]


@router.post("/transfers", status_code=201)
def new_transfer(payload: TransferIn, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    t = bank.create_transfer(db, payload, user.id)
    audit.record(db, user, "post", "transfer", t.id,
                 f"Transferred {t.amount:,.2f} from {t.from_account.name} to {t.to_account.name} ({t.number})")
    db.commit()
    return _transfer(t)


@router.post("/transfers/{tid}/void")
def void_transfer(tid: int, payload: VoidIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("banking.post"))):
    t = get_or_404(db, BankTransfer, tid, "Transfer")
    bank.void_document(db, t, payload.reason)
    audit.record(db, user, "void", "transfer", t.id, f"Voided transfer {t.number}", {"reason": payload.reason})
    db.commit()
    return _transfer(t)


def _deposit(d: BankDeposit) -> dict:
    return plain({"id": d.id, "number": d.number, "deposit_date": d.deposit_date, "account_id": d.account_id,
                  "account_name": d.account.name, "received_from": d.received_from, "memo": d.memo,
                  "total": d.total, "status": d.status,
                  "lines": [{"account_id": l.account_id, "account_name": f"{l.account.code} {l.account.name}",
                             "description": l.description, "amount": l.amount} for l in d.lines]})


@router.get("/deposits")
def list_deposits(db: DbSession = Depends(get_db)):
    return [_deposit(d) for d in db.scalars(select(BankDeposit).order_by(BankDeposit.deposit_date.desc(),
                                                                        BankDeposit.id.desc()).limit(2000))]


@router.post("/deposits", status_code=201)
def new_deposit(payload: DepositIn, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    d = bank.create_deposit(db, payload, user.id)
    audit.record(db, user, "post", "deposit", d.id, f"Deposited {d.total:,.2f} to {d.account.name} ({d.number})")
    db.commit()
    return _deposit(d)


@router.post("/deposits/{did}/void")
def void_deposit(did: int, payload: VoidIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("banking.post"))):
    d = get_or_404(db, BankDeposit, did, "Deposit")
    bank.void_document(db, d, payload.reason)
    audit.record(db, user, "void", "deposit", d.id, f"Voided deposit {d.number}", {"reason": payload.reason})
    db.commit()
    return _deposit(d)


# -- statement import ------------------------------------------------------------------------------------

def _sl(db: DbSession, sl: StatementLine, cache: dict) -> dict:
    data = {"id": sl.id, "account_id": sl.account_id, "txn_date": sl.txn_date, "description": sl.description,
            "reference": sl.reference, "amount": sl.amount, "status": sl.status, "journal_line_id": sl.journal_line_id,
            "matched_to": None}
    if sl.journal_line_id:
        line = db.get(JournalLine, sl.journal_line_id)
        entry = db.get(JournalEntry, line.entry_id)
        info = bank.describe(db, entry, cache)
        data["matched_to"] = {"date": entry.entry_date, **info}
    return plain(data)


@router.post("/statements/import", status_code=201)
def import_statement(payload: StatementUploadIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("banking.post"))):
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be uploaded") from None
    result = imp.import_statement(db, payload.account_id, payload.filename, content, user.id)
    acc = db.get(Account, payload.account_id)
    audit.record(db, user, "create", "statement_import", result["import_id"],
                 f"Imported {result['added']} statement lines into {acc.name} from {payload.filename} "
                 f"({result['matched']} matched, {result['skipped']} already there)")
    db.commit()
    return result


@router.get("/statements/{account_id}/lines")
def statement_lines(account_id: int, status: Optional[str] = None, db: DbSession = Depends(get_db)):
    q = (select(StatementLine).where(StatementLine.account_id == account_id)
         .order_by(StatementLine.txn_date.desc(), StatementLine.id.desc()))
    if status:
        q = q.where(StatementLine.status == status)
    cache: dict = {}
    return [_sl(db, sl, cache) for sl in db.scalars(q.limit(5000))]


@router.get("/statement-lines/{sid}/candidates")
def line_candidates(sid: int, db: DbSession = Depends(get_db)):
    """Entries in the books this line could be (same amount, within 60 days)."""
    sl = get_or_404(db, StatementLine, sid, "Statement line")
    cache: dict = {}
    return plain([{"journal_line_id": l.id, "date": e.entry_date, **bank.describe(db, e, cache),
                   "memo": l.description or e.memo, "amount": l.debit - l.credit}
                  for l, e in imp.candidates(db, sl, days=60)])


@router.post("/statement-lines/{sid}/match")
def match_line(sid: int, payload: StatementMatchIn, db: DbSession = Depends(get_db),
               user: User = Depends(require("banking.post"))):
    sl = get_or_404(db, StatementLine, sid, "Statement line")
    imp.match(db, sl, payload.journal_line_id)
    db.commit()
    return _sl(db, sl, {})


@router.post("/statement-lines/{sid}/unmatch")
def unmatch_line(sid: int, ignore: bool = False, db: DbSession = Depends(get_db),
                 user: User = Depends(require("banking.post"))):
    sl = get_or_404(db, StatementLine, sid, "Statement line")
    imp.unmatch(db, sl, ignore=ignore)
    db.commit()
    return _sl(db, sl, {})


@router.post("/statement-lines/{sid}/create", status_code=201)
def create_from_line(sid: int, payload: StatementCreateIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("banking.post"))):
    sl = get_or_404(db, StatementLine, sid, "Statement line")
    doc = imp.create_from_line(db, sl, payload.account_id, payload.tax_code_id, payload.vendor_id, payload.memo,
                               user.id)
    kind = "expense" if sl.amount < 0 else "deposit"
    audit.record(db, user, "post", kind, doc.id, f"Recorded {doc.number} for {abs(sl.amount):,.2f} from the bank "
                                                 f"statement ({sl.description[:60]})")
    db.commit()
    return {**_sl(db, sl, {}), "created": {"type": kind, "id": doc.id, "number": doc.number}}


# -- reconciliation ------------------------------------------------------------------------------------------

@router.get("/reconciliations")
def list_reconciliations(account_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = select(Reconciliation).order_by(Reconciliation.statement_date.desc(), Reconciliation.id.desc())
    if account_id:
        q = q.where(Reconciliation.account_id == account_id)
    return [plain({"id": r.id, "account_id": r.account_id, "account_name": r.account.name,
                   "statement_date": r.statement_date, "statement_balance": r.statement_balance,
                   "opening_balance": r.opening_balance, "status": r.status,
                   "finished_at": r.finished_at.isoformat() if r.finished_at else None}) for r in db.scalars(q)]


@router.post("/reconciliations", status_code=201)
def start_reconciliation(payload: ReconcileStartIn, db: DbSession = Depends(get_db),
                         user: User = Depends(require("banking.post"))):
    r = rec_service.start(db, payload.account_id, payload.statement_date, payload.statement_balance, user.id)
    db.commit()
    return plain(rec_service.summary(db, r))


@router.get("/reconciliations/{rid}")
def get_reconciliation(rid: int, db: DbSession = Depends(get_db)):
    return plain(rec_service.summary(db, get_or_404(db, Reconciliation, rid, "Reconciliation")))


@router.post("/reconciliations/{rid}/clear")
def clear_lines(rid: int, payload: ClearIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("banking.post"))):
    r = get_or_404(db, Reconciliation, rid, "Reconciliation")
    rec_service.set_cleared(db, r, payload.line_ids, payload.cleared)
    db.commit()
    return plain(rec_service.summary(db, r))


@router.post("/reconciliations/{rid}/finish")
def finish_reconciliation(rid: int, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    r = get_or_404(db, Reconciliation, rid, "Reconciliation")
    rec_service.finish(db, r)
    audit.record(db, user, "post", "reconciliation", r.id,
                 f"Reconciled {r.account.name} to {r.statement_date:%d %b %Y}, balance {r.statement_balance:,.2f}")
    db.commit()
    return plain(rec_service.summary(db, r))


@router.post("/reconciliations/{rid}/cancel")
def cancel_reconciliation(rid: int, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    r = get_or_404(db, Reconciliation, rid, "Reconciliation")
    rec_service.cancel(db, r)
    db.commit()
    return {"cancelled": rid}


@router.post("/reconciliations/undo-last")
def undo_last(account_id: int, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    r = rec_service.undo_last(db, account_id)
    audit.record(db, user, "void", "reconciliation", r.id,
                 f"Undid the {r.account.name} reconciliation to {r.statement_date:%d %b %Y}")
    db.commit()
    return {"undone": r.id, "statement_date": r.statement_date.isoformat()}
