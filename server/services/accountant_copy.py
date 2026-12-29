"""The accountant's copy (Stage 14c).

The business makes a copy of its books for its accountant, with a dividing
date. Until the accountant's changes come back (or the restriction is removed):

- in the business's company, nothing dated on or before the dividing date can
  be posted, voided or changed; work after that date carries on as normal;
- in the accountant's copy (opened as a separate company), the accountant can
  only make journal entries dated on or before the dividing date (and void
  them), and add or change accounts.

The accountant exports their changes to a small file. Importing it into the
business's company applies the new and changed accounts, the journal entries
and the voids, and lifts the restriction.
"""

from __future__ import annotations

import contextvars
import io
import json
import uuid
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import (Account, AppSetting, Company, Customer, Job, JournalEntry, JournalLine, User, Vendor)
from server.services import BusinessError, money

KEY = "accountant_copy"
FORMAT = "publisher-pro-accountant-copy"
CHANGES_FORMAT = "publisher-pro-accountant-changes"
_bypass = contextvars.ContextVar("accountant_copy_bypass", default=False)
ACCOUNTANT_SOURCES = ("journal", "reversal")


def status(db: Session) -> Optional[dict]:
    row = db.get(AppSetting, KEY)
    return dict(row.value) if row and row.value else None


def _save(db: Session, value: Optional[dict]) -> None:
    row = db.get(AppSetting, KEY)
    if value is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value
    db.flush()


def _dividing(st: dict) -> date:
    return date.fromisoformat(st["dividing_date"])


def check(db: Session, entry_date: date, source_type: str, action: str = "post") -> None:
    """Called before anything is posted or voided."""
    if _bypass.get():
        return
    st = status(db)
    if not st:
        return
    d = _dividing(st)
    if st["mode"] == "client" and entry_date <= d:
        raise BusinessError(
            f"Your accountant has a copy of your books up to {d:%d %b %Y}, so nothing dated on or before then can "
            f"be {'voided' if action == 'void' else 'posted'} until their changes are imported (Company > "
            "Accountant's Copy). Date it after the dividing date, or remove the restriction.")
    if st["mode"] == "accountant":
        if source_type not in ACCOUNTANT_SOURCES:
            raise BusinessError("This is an accountant's copy: make journal entries (and change accounts) here. "
                                "Other transactions are entered in the business's own company.")
        if entry_date > d:
            raise BusinessError(f"In this accountant's copy, entries must be dated on or before the dividing date, "
                                f"{d:%d %b %Y}")


# -- the business ------------------------------------------------------------------------------

def create(company_file, db: Session, dividing: date, user: User) -> Path:
    """Write the copy file (the backup plus a manifest) and restrict the books."""
    from server.services import backup
    from shared import __version__

    st = status(db)
    if st:
        raise BusinessError("An accountant's copy is already out (dividing date "
                            f"{_dividing(st):%d %b %Y}). Import its changes or remove the restriction first."
                            if st["mode"] == "client" else "This company is itself an accountant's copy")
    if dividing > date.today():
        raise BusinessError("The dividing date can't be in the future")
    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    copy_id = str(uuid.uuid4())
    db.commit()  # the copy is of the books as they are now
    dump = backup.create_backup(company_file.url, Path(company_file.backup_dir), kind="accountant")
    manifest = {"format": FORMAT, "copy_id": copy_id, "company_name": company.name if company else "",
                "dividing_date": dividing.isoformat(), "created_at": datetime.now(timezone.utc).isoformat(),
                "created_by": user.username, "app_version": __version__, "home_currency": company.currency
                if company else "JMD"}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(company_file.backup_dir) / f"accountant-copy-{stamp}.acopy"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.write(dump, "company.dump")
    dump.unlink(missing_ok=True)
    out.chmod(0o600)
    _save(db, {"mode": "client", "copy_id": copy_id, "dividing_date": dividing.isoformat(),
               "created_at": manifest["created_at"], "created_by": user.username, "file": out.name})
    return out


def remove(db: Session) -> dict:
    st = status(db)
    if not st or st["mode"] != "client":
        raise BusinessError("There is no accountant's copy restriction to remove")
    _save(db, None)
    return st


def read_changes(data: bytes) -> dict:
    try:
        changes = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BusinessError("That file isn't an accountant's changes file") from None
    if not isinstance(changes, dict) or changes.get("format") != CHANGES_FORMAT:
        raise BusinessError("That file isn't an accountant's changes file")
    return changes


def _check_changes(db: Session, changes: dict) -> dict:
    st = status(db)
    if not st or st["mode"] != "client":
        raise BusinessError("No accountant's copy is out for this company, so there are no changes to import")
    if changes.get("copy_id") != st["copy_id"]:
        raise BusinessError("These changes are for a different accountant's copy (made on "
                            f"{changes.get('copy_created_at', '?')[:10]})")
    return st


def preview(db: Session, changes: dict) -> dict:
    _check_changes(db, changes)
    return {"accounts_new": changes["accounts_new"], "accounts_changed": changes["accounts_changed"],
            "entries": changes["entries"], "voids": changes["voids"], "dividing_date": changes["dividing_date"],
            "exported_at": changes["exported_at"], "accountant": changes.get("exported_by")}


def _party(db: Session, model, pid: Optional[int], name: Optional[str]):
    if not pid and not name:
        return None
    obj = db.get(model, pid) if pid else None
    if obj is not None and (not name or obj.name.lower() == name.lower()):
        return obj.id
    obj = db.scalar(select(model).where(func.lower(model.name) == (name or "").lower())) if name else None
    return obj.id if obj else None


def apply(db: Session, changes: dict, user: User) -> dict:
    from server.services.posting import LineIn, post_entry, void_entry

    _check_changes(db, changes)
    notes, done = [], {"accounts_new": 0, "accounts_changed": 0, "entries": 0, "voids": 0}
    token = _bypass.set(True)
    try:
        for a in changes["accounts_new"]:
            if db.scalar(select(Account).where(Account.code == a["code"])):
                notes.append(f"Account {a['code']} already exists here, so it was not added again")
                continue
            db.add(Account(code=a["code"], name=a["name"], type=a["type"], subtype=a["subtype"],
                           description=a.get("description"), is_active=a.get("is_active", True)))
            done["accounts_new"] += 1
        db.flush()
        for a in changes["accounts_changed"]:
            acc = db.scalar(select(Account).where(Account.code == a["old_code"]))
            if acc is None:
                notes.append(f"Account {a['old_code']} isn't here any more, so its change was skipped")
                continue
            if a["code"] != acc.code and db.scalar(select(Account).where(Account.code == a["code"])):
                notes.append(f"Account code {a['code']} is already used here; {acc.code} kept its code")
            else:
                acc.code = a["code"]
            acc.name, acc.description = a["name"], a.get("description")
            if not acc.system_key:
                acc.is_active = a.get("is_active", acc.is_active)
            done["accounts_changed"] += 1
        db.flush()
        codes = {a.code: a.id for a in db.scalars(select(Account))}
        for v in changes["voids"]:
            e = db.scalar(select(JournalEntry).where(JournalEntry.number == v["number"]))
            if e is None or e.status != "posted" or e.source_type not in ACCOUNTANT_SOURCES:
                notes.append(f"{v['number']} couldn't be voided here (it isn't a posted journal entry)")
                continue
            void_entry(db, e, f"Voided by your accountant: {v.get('reason') or ''}".strip())
            done["voids"] += 1
        for e in changes["entries"]:
            lines = []
            for l in e["lines"]:
                acc_id = codes.get(l["account_code"])
                if acc_id is None:
                    raise BusinessError(f"The accountant's entry {e['number']} uses account {l['account_code']}, "
                                        "which doesn't exist here")
                cid = _party(db, Customer, l.get("customer_id"), l.get("customer_name"))
                vid = _party(db, Vendor, l.get("vendor_id"), l.get("vendor_name"))
                jid = _party(db, Job, l.get("job_id"), l.get("job_name"))
                lines.append(LineIn(acc_id, debit=Decimal(l["debit"]), credit=Decimal(l["credit"]),
                                    description=l.get("description"), customer_id=cid, vendor_id=vid, job_id=jid))
            memo = f"From your accountant ({e['number']} in their copy)" + (f": {e['memo']}" if e.get("memo") else "")
            post_entry(db, date.fromisoformat(e["entry_date"]), lines, memo=memo, user_id=user.id)
            done["entries"] += 1
    finally:
        _bypass.reset(token)
    _save(db, None)
    return {"applied": done, "notes": notes}


# -- the accountant ----------------------------------------------------------------------------

def read_copy(data: bytes) -> tuple[dict, bytes]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        manifest = json.loads(z.read("manifest.json"))
        dump = z.read("company.dump")
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise BusinessError("That file isn't an accountant's copy made by this app") from None
    if manifest.get("format") != FORMAT:
        raise BusinessError("That file isn't an accountant's copy made by this app")
    return manifest, dump


def open_copy(db: Session, manifest: dict, admin: User) -> None:
    """In the newly restored copy: mark it, remember where it started, and let the accountant log in."""
    existing = db.scalar(select(User).where(func.lower(User.username) == admin.username.lower()))
    if existing is None:
        db.add(User(username=admin.username, full_name=admin.full_name, password_hash=admin.password_hash,
                    role="admin", is_admin=True, is_active=True))
    else:
        existing.password_hash, existing.role, existing.is_admin, existing.is_active = \
            admin.password_hash, "admin", True, True
    accounts = {str(a.id): {"code": a.code, "name": a.name, "description": a.description,
                            "is_active": a.is_active} for a in db.scalars(select(Account))}
    _save(db, {"mode": "accountant", "copy_id": manifest["copy_id"], "dividing_date": manifest["dividing_date"],
               "client_name": manifest["company_name"], "copy_created_at": manifest["created_at"],
               "opened_at": datetime.now(timezone.utc).isoformat(), "opened_by": admin.username,
               "last_entry_id": db.scalar(select(func.max(JournalEntry.id))) or 0,
               "last_account_id": db.scalar(select(func.max(Account.id))) or 0, "accounts": accounts})


def _entry(db: Session, e: JournalEntry) -> dict:
    lines = []
    for l in e.lines:
        cust = db.get(Customer, l.customer_id) if l.customer_id else None
        vend = db.get(Vendor, l.vendor_id) if l.vendor_id else None
        job = db.get(Job, l.job_id) if l.job_id else None
        lines.append({"account_code": l.account.code, "account_name": l.account.name, "debit": str(l.debit),
                      "credit": str(l.credit), "description": l.description,
                      "customer_id": l.customer_id, "customer_name": cust.name if cust else None,
                      "vendor_id": l.vendor_id, "vendor_name": vend.name if vend else None,
                      "job_id": l.job_id, "job_name": job.name if job else None})
    return {"number": e.number, "entry_date": e.entry_date.isoformat(), "memo": e.memo, "lines": lines,
            "total": str(money(sum((l.debit for l in e.lines), Decimal("0"))))}


def changes(db: Session) -> dict:
    st = status(db)
    if not st or st["mode"] != "accountant":
        raise BusinessError("This company isn't an accountant's copy")
    opened = datetime.fromisoformat(st["opened_at"])
    entries = db.scalars(select(JournalEntry).where(JournalEntry.id > st["last_entry_id"],
                                                    JournalEntry.status == "posted",
                                                    JournalEntry.source_type.in_(ACCOUNTANT_SOURCES))
                         .order_by(JournalEntry.entry_date, JournalEntry.id))
    voids = db.scalars(select(JournalEntry).where(JournalEntry.id <= st["last_entry_id"],
                                                  JournalEntry.status == "void",
                                                  JournalEntry.voided_at >= opened,
                                                  JournalEntry.source_type.in_(ACCOUNTANT_SOURCES)))
    new, changed = [], []
    for a in db.scalars(select(Account).order_by(Account.code)):
        if a.id > st["last_account_id"]:
            new.append({"code": a.code, "name": a.name, "type": a.type, "subtype": a.subtype,
                        "description": a.description, "is_active": a.is_active})
            continue
        before = st["accounts"].get(str(a.id))
        if before and (before["code"], before["name"], before.get("description"), before["is_active"]) != \
                (a.code, a.name, a.description, a.is_active):
            changed.append({"old_code": before["code"], "code": a.code, "old_name": before["name"], "name": a.name,
                            "description": a.description, "is_active": a.is_active})
    return {"format": CHANGES_FORMAT, "copy_id": st["copy_id"], "client_name": st["client_name"],
            "dividing_date": st["dividing_date"], "copy_created_at": st["copy_created_at"],
            "exported_at": datetime.now(timezone.utc).isoformat(), "accounts_new": new, "accounts_changed": changed,
            "entries": [_entry(db, e) for e in entries],
            "voids": [{"number": e.number, "entry_date": e.entry_date.isoformat(), "memo": e.memo,
                       "reason": e.void_reason} for e in voids]}
