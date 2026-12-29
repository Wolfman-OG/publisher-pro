"""Users (administrators only) and the audit log."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db, hash_password
from server.models import AuditEntry, Session, User
from server.routes.login import user_out
from server.security.roles import ROLE_LABELS, require
from server.services import BusinessError, audit, get_or_404
from shared.schemas import AuditOut, PasswordResetIn, UserCreateIn, UserOut, UserUpdateIn

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def _person(db: DbSession, user_id: int) -> User:
    """A person's login (add-on keys are looked after in Company > Add-on Access)."""
    user = get_or_404(db, User, user_id, "User")
    if user.role == "addon":
        raise BusinessError("That login belongs to an add-on key: change it in Company > Add-on Access")
    return user


def _active_admins(db: DbSession, excluding: Optional[int] = None) -> int:
    q = select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
    if excluding is not None:
        q = q.where(User.id != excluding)
    return db.scalar(q) or 0


@router.get("/roles")
def roles():
    from server.security.roles import PERMISSION_LABELS, ROLE_PERMISSIONS

    return [{"role": r, "label": ROLE_LABELS[r],
             "can": [PERMISSION_LABELS[p] for p in sorted(ROLE_PERMISSIONS[r])]} for r in ROLE_LABELS]


@router.get("/users", response_model=list[UserOut], dependencies=[Depends(require("users.manage"))])
def list_users(db: DbSession = Depends(get_db)):
    return [user_out(u) for u in db.scalars(select(User).where(User.role != "addon").order_by(User.username))]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(payload: UserCreateIn, db: DbSession = Depends(get_db),
                admin: User = Depends(require("users.manage"))):
    if db.scalar(select(User).where(User.username == payload.username)):
        raise BusinessError(f"The username {payload.username} is already taken")
    user = User(username=payload.username, full_name=payload.full_name.strip(), role=payload.role,
                is_admin=payload.role == "admin", is_active=True,
                password_hash=hash_password(payload.password), must_change_password=True)
    db.add(user)
    db.flush()
    audit.record(db, admin, "create", "user", user.id,
                 f"Added user {user.username} ({ROLE_LABELS[user.role]})")
    db.commit()
    return user_out(user)


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdateIn, db: DbSession = Depends(get_db),
                admin: User = Depends(require("users.manage"))):
    user = _person(db, user_id)
    losing_admin = user.role == "admin" and user.is_active and (payload.role != "admin" or not payload.is_active)
    if losing_admin and _active_admins(db, excluding=user.id) == 0:
        raise BusinessError("There must always be at least one active administrator")
    before = audit.snapshot(user, ("full_name", "role", "is_active"))
    user.full_name = payload.full_name.strip()
    user.role = payload.role
    user.is_admin = payload.role == "admin"
    user.is_active = payload.is_active
    if not payload.is_active:
        db.execute(delete(Session).where(Session.user_id == user.id))  # signed out at once
    audit.record(db, admin, "update", "user", user.id, f"Changed user {user.username}",
                 audit.changes(before, audit.snapshot(user, before)))
    db.commit()
    return user_out(user)


@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(user_id: int, payload: PasswordResetIn, db: DbSession = Depends(get_db),
                   admin: User = Depends(require("users.manage"))):
    """Give the user a temporary password; they must choose their own at next login."""
    user = _person(db, user_id)
    user.password_hash = hash_password(payload.password)
    user.must_change_password = user.id != admin.id
    user.failed_logins = 0
    user.locked_until = None
    if user.id != admin.id:
        db.execute(delete(Session).where(Session.user_id == user.id))
    audit.record(db, admin, "password", "user", user.id, f"Reset the password for {user.username}")
    db.commit()


@router.get("/audit", response_model=list[AuditOut], dependencies=[Depends(require("audit.view"))])
def audit_log(date_from: Optional[date] = None, date_to: Optional[date] = None,
              username: Optional[str] = None, entity: Optional[str] = None, search: str = "",
              limit: int = 1000, db: DbSession = Depends(get_db)):
    q = select(AuditEntry).order_by(AuditEntry.at.desc(), AuditEntry.id.desc())
    tz = datetime.now().astimezone().tzinfo  # dates are the server's local days
    if date_from:
        q = q.where(AuditEntry.at >= datetime.combine(date_from, time.min, tz))
    if date_to:
        q = q.where(AuditEntry.at < datetime.combine(date_to + timedelta(days=1), time.min, tz))
    if username:
        q = q.where(AuditEntry.username == username)
    if entity:
        q = q.where(AuditEntry.entity == entity)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(AuditEntry.summary.ilike(like), AuditEntry.username.ilike(like)))
    return list(db.scalars(q.limit(max(1, min(limit, 5000)))))

