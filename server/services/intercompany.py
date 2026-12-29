"""Intercompany transactions between company files in the same install (Stage 14c).

Each company has one Intercompany Balances account. Its debit balance is what
other companies owe it; a credit balance is what it owes them. Every
transaction is posted in both companies at once, as mirror images, and kept
by counterpart, so the two sides can be checked against each other.

    We charge them          us: Dr Intercompany / Cr income      them: Dr expense / Cr Intercompany
    We send them money      us: Dr Intercompany / Cr bank        them: Dr bank    / Cr Intercompany
    They charge us          the reverse of "we charge them"
    They send us money      the reverse of "we send them money"
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, Company, IntercompanyEntry, JournalEntry, User
from server.services import ZERO, BusinessError, money
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry

KINDS = {  # key: (label, sign from the side that starts it, our account must be money?)
    "charge": ("We charge them", 1, False),
    "send": ("We send them money", 1, True),
    "charged": ("They charge us", -1, False),
    "receive": ("They send us money", -1, True),
}
MIRROR = {"charge": "charged", "send": "receive", "charged": "charge", "receive": "send"}


def other_user(db_there: Session, username: str) -> User:
    """The same person's login in the other company, allowed to post journal entries."""
    from server.security.roles import has

    u = db_there.scalar(select(User).where(func.lower(User.username) == username.lower()))
    if u is None or not u.is_active:
        raise BusinessError(f"You ({username}) need a login with the same username in the other company")
    if not has(u, "journal.post"):
        raise BusinessError(f"Your login in the other company ({u.username}) can't post journal entries")
    return u


def check_account(db: Session, account_id: Optional[int], kind: str, where: str) -> Account:
    acc = db.get(Account, account_id) if account_id else None
    if acc is None or not acc.is_active:
        raise BusinessError(f"Choose an active account for {where}")
    if acc.system_key == "intercompany":
        raise BusinessError(f"Choose the other side of the entry for {where}, not the Intercompany account")
    if acc.subtype in ("accounts_receivable", "accounts_payable"):
        raise BusinessError(f"Receivables and payables can't be used for {where}; use the Intercompany account")
    if KINDS[kind][2] and acc.subtype not in ("bank", "cash"):
        raise BusinessError(f"Money sent or received needs a bank or cash account for {where}")
    if acc.currency:
        raise BusinessError(f"{acc.name} is in {acc.currency}; intercompany entries are in the home currency")
    return acc


def _post(db: Session, kind: str, sign: int, on: date, amount: Decimal, account: Account, counterpart_id: str,
          counterpart_name: str, memo: Optional[str], link: str, started_here: bool,
          user_id: Optional[int]) -> IntercompanyEntry:
    ic = account_by_key(db, "intercompany")
    e = IntercompanyEntry(number=next_number(db, "intercompany"), link_id=link, counterpart_id=counterpart_id,
                          counterpart_name=counterpart_name, kind=kind, entry_date=on, amount=amount * sign,
                          account_id=account.id, memo=(memo or "").strip() or None, started_here=started_here,
                          created_by=user_id)
    db.add(e)
    db.flush()
    label = f"Intercompany {e.number}: {KINDS[kind][0].lower()} - {counterpart_name}" + (f" ({e.memo})" if e.memo else "")
    lines = ([LineIn(ic.id, debit=amount, description=label), LineIn(account.id, credit=amount, description=label)]
             if sign > 0 else
             [LineIn(account.id, debit=amount, description=label), LineIn(ic.id, credit=amount, description=label)])
    e.journal_entry_id = post_entry(db, on, lines, memo=label, source_type="intercompany", source_id=e.id,
                                    user_id=user_id).id
    db.flush()
    return e


def _company_name(db: Session, fallback: str) -> str:
    return db.scalar(select(Company.name).order_by(Company.id).limit(1)) or fallback


def create(here, there, db_here: Session, db_there: Session, user: User, kind: str, on: date, amount,
           my_account_id: int, their_account_id: int, memo: Optional[str]) -> IntercompanyEntry:
    """Post the transaction in both companies. here/there: the company files."""
    if kind not in KINDS:
        raise BusinessError("Choose what kind of transaction this is")
    if here.id == there.id:
        raise BusinessError("Choose a different company")
    amount = money(amount)
    if amount <= 0:
        raise BusinessError("The amount must be more than zero")
    them = other_user(db_there, user.username)
    mine = check_account(db_here, my_account_id, kind, "this company")
    theirs = check_account(db_there, their_account_id, MIRROR[kind], "the other company")
    link = str(uuid.uuid4())
    here_name, there_name = _company_name(db_here, here.name), _company_name(db_there, there.name)
    e_there = _post(db_there, MIRROR[kind], KINDS[MIRROR[kind]][1], on, amount, theirs, here.id, here_name, memo,
                    link, False, them.id)
    e_here = _post(db_here, kind, KINDS[kind][1], on, amount, mine, there.id, there_name, memo, link, True, user.id)
    e_here.counterpart_number, e_there.counterpart_number = e_there.number, e_here.number
    db_there.flush()
    db_here.flush()
    return e_here


def void(here, db_here: Session, db_there: Optional[Session], user: User, e: IntercompanyEntry, reason: str) -> None:
    if e.status != "posted":
        raise BusinessError(f"{e.number} is already void")
    void_entry(db_here, db_here.get(JournalEntry, e.journal_entry_id), reason or f"{e.number} voided",
               allow_source=True)
    e.status = "void"
    if db_there is not None:
        other_user(db_there, user.username)
        mirror = db_there.scalar(select(IntercompanyEntry).where(IntercompanyEntry.link_id == e.link_id,
                                                                 IntercompanyEntry.counterpart_id == here.id))
        if mirror is not None and mirror.status == "posted":
            void_entry(db_there, db_there.get(JournalEntry, mirror.journal_entry_id),
                       reason or f"{mirror.number} voided", allow_source=True)
            mirror.status = "void"
    db_here.flush()


def balances(db: Session, as_of: Optional[date] = None) -> dict[str, dict]:
    """By counterpart: positive = they owe us."""
    q = select(IntercompanyEntry.counterpart_id, IntercompanyEntry.counterpart_name,
               func.sum(IntercompanyEntry.amount), func.count(IntercompanyEntry.id)) \
        .where(IntercompanyEntry.status == "posted").group_by(IntercompanyEntry.counterpart_id,
                                                              IntercompanyEntry.counterpart_name)
    if as_of:
        q = q.where(IntercompanyEntry.entry_date <= as_of)
    out: dict[str, dict] = {}
    for cid, name, total, n in db.execute(q):
        row = out.setdefault(cid, {"company_id": cid, "name": name, "balance": ZERO, "entries": 0})
        row["balance"] += money(total)
        row["entries"] += n
        row["name"] = name
    return out


def check_with(registry, here, db_here: Session, as_of: Optional[date] = None) -> list[dict]:
    """Each counterpart's balance here, and what their books say, side by side."""
    mine = balances(db_here, as_of)
    names = {n["id"]: n["name"] for n in registry.names()}
    ids = set(mine) | {c.id for c in registry.all() if c.id != here.id}
    rows = []
    for cid in ids:
        try:
            cf = registry.get(cid)
        except Exception:  # noqa: BLE001  (deleted since)
            cf = None
        ours = mine.get(cid, {}).get("balance", ZERO)
        theirs = None
        if cf is not None:
            try:
                with cf.db.session_factory() as db:
                    theirs = -balances(db, as_of).get(here.id, {}).get("balance", ZERO)
            except Exception:  # noqa: BLE001  (a company that can't be opened)
                theirs = None
        if ours == 0 and not theirs and cid not in mine:
            continue
        rows.append({"company_id": cid, "name": names.get(cid) or mine.get(cid, {}).get("name", cid), "ours": ours,
                     "theirs": theirs, "matches": theirs is not None and theirs == ours,
                     "entries": mine.get(cid, {}).get("entries", 0)})
    return sorted(rows, key=lambda r: r["name"].lower())
