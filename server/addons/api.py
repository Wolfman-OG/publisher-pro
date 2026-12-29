"""Add-on keys.

A key looks like  pp_<8 letters>_<secret>  and is shown once, when it is made; only its SHA-256 is
kept. Each key acts as its own hidden user (role "addon", never able to sign in with a password),
so the audit log shows which add-on did what, and its permissions are the ones ticked for the key,
never more than an accountant's and never users, company settings or backups.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from server.auth import hash_password, hash_token, utcnow
from server.models import ApiKey, User
from server.services import BusinessError, audit

PREFIX = "pp_"
ROLE = "addon"
API_VERSION = "1"

# What a key may never do, whatever is ticked.
NEVER = {"users.manage", "settings.manage", "backup.create", "backup.restore"}

PRESETS = {
    "read": ("Read only", {"read", "reports.view", "journal.view"}),
    "sales": ("Sales: customers, items, estimates, invoices and payments",
              {"read", "reports.view", "lists.edit", "estimates.edit", "invoices.post", "payments.post",
               "attachments.edit"}),
    "bookkeeping": ("Bookkeeping: everything an accountant does except payroll",
                    {"read", "reports.view", "journal.view", "journal.post", "lists.edit", "accounts.edit",
                     "estimates.edit", "invoices.post", "payments.post", "purchases.post", "banking.post",
                     "inventory.adjust", "attachments.edit", "budgets.edit"}),
}


def allowed_permissions() -> set[str]:
    from server.security.roles import PERMISSION_LABELS

    return set(PERMISSION_LABELS) - NEVER


def looks_like_key(token: Optional[str]) -> bool:
    return bool(token) and token.startswith(PREFIX)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:16] or "addon"


def _check_ips(values: list[str]) -> list[str]:
    out = []
    for v in values or []:
        v = str(v).strip()
        if not v:
            continue
        try:
            out.append(str(ipaddress.ip_network(v, strict=False)))
        except ValueError as exc:
            raise BusinessError(f"'{v}' isn't an address or network (for example 192.168.1.20 or 192.168.1.0/24)") \
                from exc
    return out


def create_key(db: Session, by: User, name: str, permissions: list[str], allowed_ips: Optional[list[str]] = None,
               rate_limit: int = 120, expires_at: Optional[datetime] = None, notes: Optional[str] = None
               ) -> tuple[ApiKey, str]:
    """A new key, and the key itself (shown once)."""
    name = (name or "").strip()
    if not name:
        raise BusinessError("Give the add-on a name, so you can tell its keys apart")
    perms = set(permissions or [])
    bad = perms - allowed_permissions()
    if bad:
        raise BusinessError("A key can't be given: " + ", ".join(sorted(bad)))
    if not perms:
        raise BusinessError("Tick at least one thing the add-on may do")
    if "read" not in perms:
        perms.add("read")
    if not 1 <= int(rate_limit) <= 6000:
        raise BusinessError("The limit must be between 1 and 6,000 requests a minute")
    if expires_at is not None and expires_at <= utcnow():
        raise BusinessError("The expiry date must be in the future")
    ident = secrets.token_hex(4)
    while db.scalar(select(ApiKey).where(ApiKey.prefix == PREFIX + ident)):
        ident = secrets.token_hex(4)
    secret = secrets.token_urlsafe(32)
    full = f"{PREFIX}{ident}_{secret}"
    user = User(username=f"addon.{ident}", full_name=f"Add-on: {name}"[:200],
                password_hash=hash_password(secrets.token_urlsafe(32)), role=ROLE, is_admin=False, is_active=True)
    db.add(user)
    db.flush()
    key = ApiKey(name=name, prefix=PREFIX + ident, key_hash=hash_token(full), user_id=user.id,
                 permissions=sorted(perms), allowed_ips=_check_ips(allowed_ips or []), rate_limit=int(rate_limit),
                 expires_at=expires_at, created_by=by.username if by else None, notes=notes, use_count=0,
                 is_active=True)
    db.add(key)
    db.flush()
    audit.record(db, by, "create", "api_key", key.id, f"Add-on key {key.prefix} for {name}",
                 {"permissions": sorted(perms)})
    return key, full


def update_key(db: Session, by: User, key: ApiKey, values: dict) -> ApiKey:
    if not key.is_active:
        raise BusinessError("This key has been revoked; make a new one")
    if "name" in values and values["name"] is not None:
        if not values["name"].strip():
            raise BusinessError("Give the add-on a name")
        key.name = values["name"].strip()
        key.user.full_name = f"Add-on: {key.name}"[:200]
    if values.get("permissions") is not None:
        perms = set(values["permissions"]) | {"read"}
        bad = perms - allowed_permissions()
        if bad:
            raise BusinessError("A key can't be given: " + ", ".join(sorted(bad)))
        key.permissions = sorted(perms)
    if values.get("allowed_ips") is not None:
        key.allowed_ips = _check_ips(values["allowed_ips"])
    if values.get("rate_limit") is not None:
        if not 1 <= int(values["rate_limit"]) <= 6000:
            raise BusinessError("The limit must be between 1 and 6,000 requests a minute")
        key.rate_limit = int(values["rate_limit"])
    if "expires_at" in values:
        key.expires_at = values["expires_at"]
    if "notes" in values:
        key.notes = values["notes"]
    audit.record(db, by, "update", "api_key", key.id, f"Changed add-on key {key.prefix} ({key.name})",
                 {"permissions": key.permissions})
    return key


def revoke_key(db: Session, by: User, key: ApiKey) -> ApiKey:
    if key.is_active:
        key.is_active = False
        key.revoked_at = utcnow()
        key.user.is_active = False
        audit.record(db, by, "delete", "api_key", key.id, f"Revoked add-on key {key.prefix} ({key.name})")
    return key


def key_out(k: ApiKey) -> dict:
    now = utcnow()
    state = "revoked" if not k.is_active else ("expired" if k.expires_at and k.expires_at <= now else "active")
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "username": k.user.username, "permissions": k.permissions,
            "allowed_ips": k.allowed_ips, "rate_limit": k.rate_limit,
            "expires_at": k.expires_at.isoformat() if k.expires_at else None, "state": state,
            "created_by": k.created_by, "created_at": k.created_at.isoformat() if k.created_at else None,
            "revoked_at": k.revoked_at.isoformat() if k.revoked_at else None,
            "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None, "last_ip": k.last_ip,
            "use_count": k.use_count, "notes": k.notes}


# -- checking a key on each request --------------------------------------------------------------

class RateLimiter:
    """Requests per key in the last minute (kept in memory; a restart starts afresh)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, now: Optional[float] = None) -> tuple[bool, int]:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - 60:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(60 - (now - q[0])) + 1)
            q.append(now)
            return True, 0


LIMITER = RateLimiter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _ip_allowed(ip: str, allowed: list[str]) -> bool:
    if not allowed:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(n, strict=False) for n in allowed)


def authenticate(db: Session, token: str, request: Request, company_id: str = "main"):
    """The request's stand-in session for an add-on key, or an HTTP error."""
    unauthorised = HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown, revoked or expired add-on key",
                                 headers={"WWW-Authenticate": "Bearer"})
    key = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_token(token)))
    now = utcnow()
    if key is None or not key.is_active or not key.user.is_active or (key.expires_at and key.expires_at <= now):
        raise unauthorised
    ip = _client_ip(request)
    if not _ip_allowed(ip, key.allowed_ips or []):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"This add-on key can't be used from {ip}")
    ok, wait = LIMITER.allow(f"{company_id}:{key.id}", key.rate_limit)
    if not ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many requests: this key may make {key.rate_limit} a minute",
                            headers={"Retry-After": str(wait)})
    key.last_used_at = now
    key.last_ip = ip[:64]
    key.use_count = (key.use_count or 0) + 1
    db.commit()
    user = key.user
    user.addon_permissions = set(key.permissions or []) & allowed_permissions()
    return SimpleNamespace(id=0, user=user, user_id=user.id, api_key=key, expires_at=None,
                           last_seen_at=datetime.now(timezone.utc))
