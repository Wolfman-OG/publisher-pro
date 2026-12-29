"""Login, password hashing and session tokens."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.models import Session, User

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters

# Used to spend the same time on unknown usernames as on real ones,
# so response times don't reveal which usernames exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password-0")

LOGIN_FAILED = "Incorrect username or password"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LoginError(Exception):
    def __init__(self, message: str = LOGIN_FAILED, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def authenticate(
    db: DbSession,
    username: str,
    password: str,
    max_failed: int,
    lockout_minutes: int,
) -> User:
    """Check a username and password. Raises LoginError on failure."""
    username = (username or "").strip().lower()
    user = db.scalar(select(User).where(User.username == username))
    now = utcnow()

    if user is None or user.role == "addon":   # add-on keys never sign in with a password
        verify_password(_DUMMY_HASH, password)
        raise LoginError()

    if user.locked_until is not None and user.locked_until > now:
        raise LoginError(
            "Too many failed attempts. Try again in a few minutes.", status_code=429
        )

    if not verify_password(user.password_hash, password):
        user.failed_logins = (user.failed_logins or 0) + 1
        if user.failed_logins >= max_failed:
            user.locked_until = now + timedelta(minutes=lockout_minutes)
            user.failed_logins = 0
        db.commit()
        raise LoginError()

    if not user.is_active:
        raise LoginError("This account is disabled", status_code=403)

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    db.commit()
    return user


def create_session(db: DbSession, user: User, hours: int) -> tuple[str, Session]:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    session = Session(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=now + timedelta(hours=hours),
        last_seen_at=now,
    )
    db.add(session)
    # Housekeeping: drop this user's expired sessions.
    for old in list(user.sessions):
        if old.expires_at <= now:
            db.delete(old)
    db.commit()
    return token, session


def _bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()


def get_company(request: Request, x_company: Optional[str] = Header(default=None)):
    """The company this request is for (X-Company header; the first company if absent)."""
    return request.app.state.companies.get(x_company)


def get_db(company=Depends(get_company)):
    yield from company.db.session()


def current_session(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    db: DbSession = Depends(get_db),
) -> Session:
    token = _bearer_token(authorization)
    if token is None and (request.headers.get("x-api-key") or "").startswith("pp_"):
        token = request.headers["x-api-key"].strip()   # Stage 15c: add-on key in its own header
    unauthorised = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not logged in or session expired",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if token is None:
        raise unauthorised
    if token.startswith("pp_"):   # Stage 15c: an add-on key instead of a signed-in person
        from server.addons import api as addon_api

        company = getattr(request.state, "company_id", None) or request.headers.get("x-company") or "main"
        return addon_api.authenticate(db, token, request, company)
    session = db.scalar(select(Session).where(Session.token_hash == hash_token(token)))
    now = utcnow()
    if session is None or session.expires_at <= now or not session.user.is_active:
        raise unauthorised
    # Sliding expiry: activity keeps the session alive.
    hours = request.app.state.settings.session_hours
    session.last_seen_at = now
    session.expires_at = now + timedelta(hours=hours)
    db.commit()
    return session


def current_user(session: Session = Depends(current_session)) -> User:
    return session.user
