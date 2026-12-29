"""Health check and first-run setup."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DbSession

from server.auth import get_db, hash_password
from server.models import Company, User
from server.security.roles import require
from server.services import audit
from shared import __version__
from shared.schemas import HealthOut, SetupIn, SetupStatusOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.get("/health", response_model=HealthOut)
def health(request: Request):
    db_ok = request.app.state.companies.main().db.ping()
    body = HealthOut(
        status="ok" if db_ok else "degraded",
        version=__version__,
        database="ok" if db_ok else "unavailable",
    )
    return JSONResponse(body.model_dump(), status_code=200 if db_ok else 503)


def _is_set_up(db: DbSession) -> bool:
    return (db.scalar(select(func.count()).select_from(Company)) or 0) > 0


@router.get("/setup/status", response_model=SetupStatusOut)
def setup_status(db: DbSession = Depends(get_db)):
    return SetupStatusOut(needs_setup=not _is_set_up(db))


@router.post("/setup", status_code=status.HTTP_201_CREATED, response_model=SetupStatusOut)
def first_run_setup(payload: SetupIn, db: DbSession = Depends(get_db)):
    """Create the company and the first administrator. Only works once."""
    # Lock the table so two setup requests can't both succeed.
    db.execute(text("LOCK TABLE company IN EXCLUSIVE MODE"))
    if _is_set_up(db):
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Setup has already been completed")

    data = payload.company.model_dump()
    industry, examples = data.pop("industry", None), data.pop("industry_examples", True)
    company = Company(**data)
    admin = User(
        username=payload.admin.username,
        full_name=payload.admin.full_name.strip(),
        password_hash=hash_password(payload.admin.password),
        is_admin=True,
        role="admin",
        is_active=True,
    )
    db.add_all([company, admin])
    db.flush()
    from server.countries.setup import apply_country

    apply_country(db, payload.company.country or "JM", force=payload.company.country not in (None, "JM"))
    if industry:
        from server.services import industries

        industries.apply(db, industry, admin, examples)
    audit.record(db, admin, "create", "company", company.id,
                 f"First-run setup: company {company.name}, administrator {admin.username}")
    db.commit()
    log.info("First-run setup complete: company=%r admin=%r", company.name, admin.username)
    return SetupStatusOut(needs_setup=False)


@router.get("/network")
def network_status(request: Request, user=Depends(require("settings.manage"))):
    """For Company > Network Sharing: is it on, and how do other computers connect?"""
    import socket

    from server.security.tls import fingerprint_file, local_addresses

    settings = request.app.state.settings
    cert = settings.tls_cert
    return {
        "enabled": settings.network_enabled,
        "port": settings.network_port,
        "hostname": socket.gethostname(),
        "addresses": local_addresses(),
        "fingerprint": fingerprint_file(cert) if cert.is_file() else None,
    }


@router.get("/system/diagnostics")
def diagnostics(request: Request, user=Depends(require("settings.manage"))):
    """For support: versions, settings and how many records each company has. No names,
    amounts, passwords or keys."""
    import shutil
    from pathlib import Path

    from server.db import current_revision, head_revision

    settings = request.app.state.settings
    out = {"version": __version__, "host": settings.host, "port": settings.port,
           "network_sharing": settings.network_enabled, "companies": []}
    if settings.log_dir:  # the last part of the server log: what happened, and errors
        try:
            logs = sorted(Path(settings.log_dir).glob("*.log"), key=lambda p: p.stat().st_mtime)
            if logs:
                out["server_log"] = logs[-1].read_text(errors="replace").splitlines()[-300:]
        except OSError:
            pass
    for path_name in ("data_dir", "backup_dir"):
        p = getattr(settings, path_name)
        try:
            du = shutil.disk_usage(p)
            out[path_name] = {"path": str(p), "free_gb": round(du.free / 1e9, 1)}
        except OSError:
            out[path_name] = {"path": str(p), "free_gb": None}
    tables = ["customers", "vendors", "items", "invoices", "bills", "payments", "journal_entries", "journal_lines",
              "employees", "pay_runs", "users", "attachments", "qb_archive_entries", "audit_log"]
    for cf in request.app.state.companies.all():
        entry = {"id": cf.id}
        try:
            entry["revision"] = current_revision(cf.db.url)
            entry["latest"] = head_revision(cf.db.url)
            with cf.db.session_factory() as db:
                counts = {}
                for t in tables:
                    try:
                        counts[t] = db.execute(text(f"SELECT count(*) FROM {t}")).scalar()  # fixed table names
                    except Exception:  # noqa: BLE001
                        db.rollback()
                entry["counts"] = counts
        except Exception as exc:  # noqa: BLE001
            entry["error"] = str(exc)[:200]
        out["companies"].append(entry)
    return out
