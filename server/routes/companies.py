"""Company files: list (for the login screen), create, delete."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from server.auth import get_company
from server.models import Company, User
from server.security.roles import require
from server.services import BusinessError, audit
from server.services import backup as backup_service
from shared.schemas import CompanyIn

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/companies")


@router.get("")
def list_companies(request: Request):
    """Names only, so the login screen can offer a choice. No login needed."""
    return request.app.state.companies.names()


@router.post("", status_code=201)
def create_company(payload: CompanyIn, request: Request, admin: User = Depends(require("settings.manage")),
                   current=Depends(get_company)):
    """Make a new company with the default chart of accounts and GCT codes.
    The administrator creating it becomes its administrator, with the same password."""
    registry = request.app.state.companies
    if payload.industry:
        from server.services import industries

        industries.get(payload.industry)   # a wrong choice is refused before anything is made
    cf = registry.create(payload.name)
    with cf.db.session_factory() as db:
        data = payload.model_dump()
        industry, examples = data.pop("industry", None), data.pop("industry_examples", True)
        company = Company(**data)
        new_admin = User(username=admin.username, full_name=admin.full_name, password_hash=admin.password_hash,
                         role="admin", is_admin=True, is_active=True)
        db.add_all([company, new_admin])
        db.flush()
        from server.countries.setup import apply_country

        apply_country(db, payload.country or "JM", force=payload.country not in (None, "JM"))
        if industry:
            from server.services import industries

            industries.apply(db, industry, new_admin, examples)
        audit.record(db, new_admin, "create", "company", company.id,
                     f"Company {company.name} created by {admin.username} from {current.id}")
        db.commit()
    with current.db.session_factory() as db:
        audit.record(db, None, "create", "company", None, f"Created another company: {payload.name}",
                     username=admin.username)
        db.commit()
    return {"id": cf.id, "name": payload.name}


@router.delete("/current")
def delete_current_company(request: Request, confirm_name: str, admin: User = Depends(require("settings.manage")),
                           current=Depends(get_company)):
    """Delete the company you're logged into. A final backup is kept in the backup folder."""
    registry = request.app.state.companies
    if current.id == "main":
        raise BusinessError("The first company can't be deleted")
    if confirm_name.strip().lower() != current.name.strip().lower():
        raise BusinessError("Type the company's name exactly to confirm")
    final = backup_service.create_backup(current.url, registry.main().backup_dir, kind="deleted")
    registry.delete(current.id)
    with registry.main().db.session_factory() as db:
        audit.record(db, None, "delete", "company", None,
                     f"Deleted company {current.name}; final backup {final.name}", username=admin.username)
        db.commit()
    return {"deleted": current.id, "final_backup": final.name}


class _CopyFile(BaseModel):
    filename: str = ""
    content_base64: str


@router.post("/accountant-copy", status_code=201)
def open_accountant_copy(payload: _CopyFile, request: Request, admin: User = Depends(require("settings.manage")),
                         current=Depends(get_company)):
    """The accountant opens a client's accountant's copy as a company of its own."""
    import base64
    import binascii
    import tempfile
    from pathlib import Path

    from server.db import run_migrations
    from server.services import accountant_copy as acopy

    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be read") from None
    manifest, dump = acopy.read_copy(data)
    registry = request.app.state.companies
    name = f"{manifest['company_name']} - accountant's copy {manifest['dividing_date']}"
    base, n = name, 1
    existing = {c["name"].lower() for c in registry.names()}
    while name.lower() in existing:
        n += 1
        name = f"{base} ({n})"
    cf = registry.create(name)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "company.dump"
            path.write_bytes(dump)
            backup_service._restore_file(cf.url, path)
        cf.dispose()
        run_migrations(cf.url)
        with cf.db.session_factory() as db:
            acopy.open_copy(db, manifest, admin)
            audit.record(db, None, "import", "accountant_copy", None,
                         f"Opened as an accountant's copy by {admin.username} (dividing date "
                         f"{manifest['dividing_date']})", username=admin.username)
            db.commit()
    except Exception:
        registry.delete(cf.id)
        raise
    with current.db.session_factory() as db:
        audit.record(db, None, "import", "accountant_copy", None,
                     f"Opened {manifest['company_name']}'s accountant's copy as a new company: {name}",
                     username=admin.username)
        db.commit()
    return {"id": cf.id, "name": name, "dividing_date": manifest["dividing_date"]}
