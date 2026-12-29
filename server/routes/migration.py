"""Stage 12 routes: importing a company from QuickBooks Desktop, and the
read-only QuickBooks archive."""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.migration import archive, loader, mapping, probe, reconcile, store
from server.migration.readers.common import ReadError
from server.models import Account, MigrationSession, QbArchiveEntry, TaxCode, User
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from shared.schemas import MigrationFileIn, MigrationSettingsIn

router = APIRouter(prefix="/api/migration", dependencies=[Depends(current_user)])


def _session(db: DbSession, sid: int) -> MigrationSession:
    return get_or_404(db, MigrationSession, sid, "Import")


def _out(db: DbSession, s: MigrationSession, with_check: bool = True) -> dict:
    data = store.bundle(s)
    out = {"id": s.id, "source": s.source, "status": s.status,
           "cutover_date": s.cutover_date.isoformat() if s.cutover_date else None, "date_order": s.date_order,
           "files": [{"id": f.id, "filename": f.filename, "kind": f.kind, "size": f.size} for f in s.files],
           "settings": s.settings or {}, "progress": loader._report(s, s.status in ("loaded", "finished")),
           "result": s.result or {}, "finished_at": s.finished_at.isoformat() if s.finished_at else None}
    if with_check and s.status == "draft":
        out["check"] = store.jsonable(probe.check(db, data, s.cutover_date, s.date_order))
        tb = {a["name"]: a["debit"] - a["credit"] for a in data.get("trial_balance", {}).get("accounts", [])}
        out["qb_accounts"] = {a["name"]: {"type": a["type_label"], "balance": str(tb[a["name"]]) if a["name"] in tb else None}
                              for a in data.get("iif", {}).get("accounts", []) if a["posting"]}
    return out


def _editable(s: MigrationSession) -> None:
    if s.status != "draft":
        raise BusinessError("The import has started; its files and choices can't be changed now")


@router.get("")
def list_sessions(db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    return [_out(db, s, with_check=False) for s in db.scalars(select(MigrationSession).order_by(MigrationSession.id))]


@router.post("", status_code=201)
def new_session(db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    open_ = db.scalar(select(MigrationSession).where(MigrationSession.status.in_(("draft", "loading", "loaded"))))
    if open_:
        return _out(db, open_)  # carry on with the one already started
    s = MigrationSession(status="draft", settings={}, progress={}, result={}, created_by=user.id)
    db.add(s)
    db.commit()
    return _out(db, s)


@router.get("/{sid}")
def get_session(sid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    return _out(db, _session(db, sid))


@router.post("/{sid}/files", status_code=201)
def add_file(sid: int, payload: MigrationFileIn, db: DbSession = Depends(get_db),
             user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    _editable(s)
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BusinessError("The file couldn't be read") from exc
    try:
        f = store.add_file(db, s, payload.filename, data)
    except ReadError as exc:
        raise BusinessError(str(exc)) from exc
    s.settings = _merge_defaults(db, s)
    db.commit()
    return {"file": {"id": f.id, "filename": f.filename, "kind": f.kind}, "session": _out(db, s)}


@router.delete("/{sid}/files/{fid}")
def remove_file(sid: int, fid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    _editable(s)
    s.files = [f for f in s.files if f.id != fid]
    db.flush()
    s.settings = _merge_defaults(db, s)
    db.commit()
    return _out(db, s)


def _merge_defaults(db: DbSession, s: MigrationSession) -> dict:
    """Suggestions for anything new in the files, keeping the choices already made."""
    d = mapping.defaults(db, store.bundle(s))
    cur = dict(s.settings or {})
    accounts = {k: v for k, v in (cur.get("accounts") or {}).items() if k in d["accounts"]}
    taken = {v["code"] for v in accounts.values() if v.get("action") == "create"}
    for k, v in d["accounts"].items():
        if k not in accounts:
            if v["action"] == "create" and v["code"] in taken:
                v = dict(v, code=mapping._free_code(None, v["type"], v["subtype"], taken |
                                                    set(db.scalars(select(Account.code)))))
            accounts[k] = v
            if v["action"] == "create":
                taken.add(v["code"])
    taxes = {**d["tax_codes"], **{k: v for k, v in (cur.get("tax_codes") or {}).items() if k in d["tax_codes"]}}
    options = {**d["options"], **(cur.get("options") or {})}
    return {"accounts": accounts, "tax_codes": taxes, "options": options}


@router.put("/{sid}")
def update_session(sid: int, payload: MigrationSettingsIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    _editable(s)
    if payload.cutover_date is not None:
        s.cutover_date = payload.cutover_date
    if payload.date_order and payload.date_order != s.date_order:
        s.date_order = payload.date_order
        try:
            store.reread(db, s)
        except ReadError as exc:
            raise BusinessError(str(exc)) from exc
    settings = dict(s.settings or {})
    if payload.accounts is not None:
        valid_ids = set(db.scalars(select(Account.id)))
        codes = set(db.scalars(select(Account.code)))
        new_codes = []
        for name, ch in payload.accounts.items():
            if ch.get("action") == "map" and ch.get("account_id") not in valid_ids:
                raise BusinessError(f"Choose an existing account for '{name}'")
            if ch.get("action") == "create":
                code = str(ch.get("code") or "").strip()
                if not code or code in codes or code in new_codes:
                    raise BusinessError(f"Account code '{code}' for '{name}' is missing or already used")
                if ch.get("type") not in mapping.BANDS:
                    raise BusinessError(f"Choose a type for the new account '{name}'")
                new_codes.append(code)
        settings["accounts"] = {**(settings.get("accounts") or {}), **payload.accounts}
    if payload.tax_codes is not None:
        valid = set(db.scalars(select(TaxCode.id)))
        if any(v not in valid for v in payload.tax_codes.values()):
            raise BusinessError("Choose a GCT code for each QuickBooks sales tax code")
        settings["tax_codes"] = {**(settings.get("tax_codes") or {}), **payload.tax_codes}
    if payload.options is not None:
        settings["options"] = {**(settings.get("options") or {}), **payload.options}
    s.settings = settings
    db.commit()
    return _out(db, s)


@router.post("/{sid}/start")
def start(sid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    _editable(s)
    check = probe.check(db, store.bundle(s), s.cutover_date, s.date_order)
    if not check["ok"]:
        raise BusinessError("Fix the problems listed before importing: " +
                            next(p["text"] for p in check["problems"] if p["level"] == "error"))
    s.status = "loading"
    s.progress = {"steps": {}, "started_by": user.username}
    audit.record(db, user, "create", "migration", s.id,
                 f"Started importing from QuickBooks (opening balances at {s.cutover_date:%d %b %Y})")
    db.commit()
    return _out(db, s)


@router.post("/{sid}/run")
def run(sid: int, seconds: float = 3.0, db: DbSession = Depends(get_db),
        user: User = Depends(require("settings.manage"))):
    """Do the next part of the import. If anything fails, that part is undone and
    the error is returned; running again carries on from the same place."""
    s = _session(db, sid)
    try:
        report = loader.run(db, s, user.id, seconds=min(max(seconds, 0.2), 20), commit=db.commit)
    except BusinessError as exc:
        db.rollback()
        s = _session(db, sid)
        prog = dict(s.progress or {})
        prog["error"] = str(exc)
        s.progress = prog
        db.commit()
        raise
    prog = dict(s.progress or {})
    prog.pop("error", None)
    s.progress = prog
    if report["finished"]:
        res = s.result or {}
        audit.record(db, user, "update", "migration", s.id,
                     "QuickBooks import loaded: " + ("everything matches QuickBooks" if res.get("ok") else
                                                     f"{res.get('differences')} difference(s) to check"))
    db.commit()
    return report


@router.post("/{sid}/compare")
def compare_again(sid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    if s.status not in ("loaded", "finished"):
        raise BusinessError("The import hasn't finished loading")
    s.result = store.jsonable(reconcile.compare(db, s))
    db.commit()
    return s.result


@router.get("/{sid}/comparison.{fmt}")
def comparison_file(sid: int, fmt: str, db: DbSession = Depends(get_db),
                    user: User = Depends(require("settings.manage"))):
    from server.reports.export import to_csv, to_pdf, to_xlsx

    s = _session(db, sid)
    rep = reconcile.as_report(db, s)
    return _file(rep, fmt, "QuickBooks Comparison")


def _file(rep, fmt: str, name: str):
    from server.reports.export import to_csv, to_pdf, to_xlsx

    if fmt == "pdf":
        return Response(to_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})
    if fmt == "xlsx":
        return Response(to_xlsx(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    if fmt == "csv":
        return Response(to_csv(rep), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    raise HTTPException(404, "Unknown format")


@router.post("/{sid}/finish")
def finish(sid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    out = loader.finish(db, s)
    audit.record(db, user, "update", "migration", s.id, "Finished the QuickBooks import", details=out)
    db.commit()
    return {**_out(db, s), **out}


@router.delete("/{sid}")
def discard(sid: int, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    s = _session(db, sid)
    if s.status != "draft":
        raise BusinessError("Only an import that hasn't started can be discarded. To start again after loading, "
                            "delete this company and import into a new one.")
    db.delete(s)
    db.commit()
    return {"ok": True}


# -- the archive ------------------------------------------------------------------------------

@router.get("/archive/entries")
def archive_search(q: Optional[str] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                   type: Optional[str] = None, limit: int = 500, offset: int = 0, db: DbSession = Depends(get_db),
                   user: User = Depends(require("reports.view"))):
    out = archive.search(db, q, date_from, date_to, type, min(limit, 5000), offset)
    out["types"] = archive.types(db)
    return out


@router.get("/archive/entries/{eid}")
def archive_entry(eid: int, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return archive.entry_out(get_or_404(db, QbArchiveEntry, eid, "Archived transaction"))


@router.get("/archive/export.{fmt}")
def archive_export(fmt: str, q: Optional[str] = None, date_from: Optional[date] = None,
                   date_to: Optional[date] = None, type: Optional[str] = None, db: DbSession = Depends(get_db),
                   user: User = Depends(require("reports.view"))):
    return _file(archive.as_report(db, q=q, date_from=date_from, date_to=date_to, txn_type=type), fmt,
                 "QuickBooks Archive")
