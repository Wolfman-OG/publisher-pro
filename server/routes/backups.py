"""Backup and restore."""

from __future__ import annotations

import base64
import binascii
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse

from server.auth import current_user, get_company
from server.models import User
from server.security.roles import require
from server.services import BusinessError, audit
from server.services import backup as svc
from shared.schemas import BackupOut, BackupScheduleIn, BackupScheduleOut, BackupUploadIn

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/backups", dependencies=[Depends(current_user)])
MAX_UPLOAD = 2 * 1024 * 1024 * 1024


def _audit(company, user: User, action: str, summary: str, details=None) -> None:
    with company.db.session_factory() as db:
        audit.record(db, None, action, "backup", None, summary, details, username=user.username)
        db.commit()


@router.get("/schedule", response_model=BackupScheduleOut, dependencies=[Depends(require("backup.create"))])
def get_schedule(request: Request, company=Depends(get_company)):
    from server.services import scheduler

    with company.db.session_factory() as db:
        values = scheduler.get_schedule(db)
    return BackupScheduleOut(**values, next_run=scheduler.next_run(values))


@router.put("/schedule", response_model=BackupScheduleOut)
def set_schedule(payload: BackupScheduleIn, request: Request, user: User = Depends(require("settings.manage")),
                 company=Depends(get_company)):
    from server.services import scheduler

    with company.db.session_factory() as db:
        before = scheduler.get_schedule(db)
        values = scheduler.save_schedule(db, payload.model_dump())
        audit.record(db, user, "update", "settings", None, "Changed the automatic backup schedule",
                     audit.changes({k: before[k] for k in ("enabled", "time", "keep")}, payload.model_dump()))
        db.commit()
    return BackupScheduleOut(**values, next_run=scheduler.next_run(values))


@router.get("", response_model=list[BackupOut], dependencies=[Depends(require("backup.create"))])
def list_backups(request: Request, company=Depends(get_company)):
    return svc.list_backups(company.backup_dir)


@router.post("", response_model=BackupOut, status_code=201)
def make_backup(request: Request, user: User = Depends(require("backup.create")), company=Depends(get_company)):
    path = svc.create_backup(company.url, company.backup_dir, kind="manual")
    log.info("Backup %s made by %s", path.name, user.username)
    _audit(company, user, "backup", f"Made backup {path.name}")
    return next(b for b in svc.list_backups(company.backup_dir) if b["name"] == path.name)


@router.get("/{name}")
def download_backup(name: str, request: Request, user: User = Depends(require("backup.create")),
                    company=Depends(get_company)):
    path = svc.backup_path(company.backup_dir, name)
    _audit(company, user, "export", f"Saved a copy of backup {name}")
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@router.post("/upload", response_model=BackupOut, status_code=201)
def upload_backup(payload: BackupUploadIn, request: Request, user: User = Depends(require("backup.restore")),
                  company=Depends(get_company)):
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be uploaded") from None
    if len(data) > MAX_UPLOAD:
        raise BusinessError("The file is too large")
    folder = company.backup_dir
    path = svc.save_upload(folder, payload.filename, data)
    return next(b for b in svc.list_backups(folder) if b["name"] == path.name)


@router.post("/{name}/restore")
def restore(name: str, request: Request, user: User = Depends(require("backup.restore")),
            company=Depends(get_company)):
    db = company.db
    log.warning("Restore of %s for %r started by %s", name, company.id, user.username)
    safety = svc.restore_backup(company.url, company.backup_dir, name, before_restore=db.dispose)
    db.dispose()  # drop pooled connections to the replaced tables
    log.warning("Restore of %s finished; safety copy %s", name, safety.name)
    # Recorded in the restored data, so the log shows when it was put back.
    _audit(company, user, "restore", f"Restored backup {name}", {"safety_backup": safety.name})
    return {"restored": name, "safety_backup": safety.name}
