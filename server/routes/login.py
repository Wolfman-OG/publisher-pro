"""Login, logout and the current user."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import (
    LoginError,
    authenticate,
    create_session,
    current_session,
    current_user,
    get_db,
    hash_password,
    verify_password,
)
from server.models import Company, Session, User
from server.security.roles import user_permissions
from server.services import audit
from shared.schemas import (
    ChangePasswordIn,
    CompanyOut,
    LoginIn,
    LoginOut,
    MeOut,
    UserOut,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth")


def user_out(user: User) -> UserOut:
    out = UserOut.model_validate(user)
    out.permissions = sorted(user_permissions(user))
    return out


def _company(db: DbSession) -> Company:
    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    if company is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "First-run setup has not been done")
    return company


@router.post("/login", response_model=LoginOut)
def login(payload: LoginIn, request: Request, db: DbSession = Depends(get_db)):
    settings = request.app.state.settings
    company = _company(db)
    try:
        user = authenticate(
            db,
            payload.username,
            payload.password,
            settings.max_failed_logins,
            settings.lockout_minutes,
        )
    except LoginError as exc:
        log.info("Failed login for %r: %s", payload.username, exc.message)
        audit.record(db, None, "login_failed", "user", None,
                     f"Failed login for '{(payload.username or '').strip().lower()[:32]}': {exc.message}",
                     username=(payload.username or "").strip().lower()[:32])
        db.commit()
        raise HTTPException(exc.status_code, exc.message) from None
    from server.licensing.licence import LicenceError, check_seat

    try:
        check_seat(settings, request.app.state.companies, user.username)
    except LicenceError as exc:
        audit.record(db, user, "login_failed", "user", user.id, f"{user.username} couldn't log in: {exc}")
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    token, session = create_session(db, user, settings.session_hours)
    audit.record(db, user, "login", "user", user.id, f"{user.username} logged in")
    db.commit()
    log.info("User %r logged in", user.username)
    return LoginOut(
        token=token,
        expires_at=session.expires_at,
        user=user_out(user),
        company=CompanyOut.model_validate(company),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(session: Session = Depends(current_session), db: DbSession = Depends(get_db)):
    obj = db.get(Session, session.id)
    if obj is not None:
        db.delete(obj)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    return MeOut(user=user_out(user), company=CompanyOut.model_validate(_company(db)))


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordIn,
    session: Session = Depends(current_session),
    db: DbSession = Depends(get_db),
):
    user = db.get(User, session.user_id)
    if not verify_password(user.password_hash, payload.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if verify_password(user.password_hash, payload.new_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a password different from the current one")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    audit.record(db, user, "password", "user", user.id, f"{user.username} changed their password")
    # Sign out every other session for this user.
    for other in list(user.sessions):
        if other.id != session.id:
            db.delete(other)
    db.commit()
    log.info("User %r changed their password", user.username)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
