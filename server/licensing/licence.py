"""Licences: buy once, updates for life, counted by users signed in at once.

A licence is a short signed text block. It names the business and how many
people may be signed in at the same time (across all companies on this
server). It never expires. Without one, the app runs as a trial: everything
works, with up to TRIAL_USERS people at once, and after TRIAL_DAYS it shows a
reminder. Nothing is ever locked: the books are always the owner's.

Licence format (what tools/make_license.py writes):

    -----BEGIN PUBLISHER PRO LICENCE-----
    <base64 of the JSON details>.<base64 of the Ed25519 signature>
    -----END PUBLISHER PRO LICENCE-----

The signature covers the JSON exactly as written, and 'key' in the JSON names
the public key in keys.LICENCE_KEYS that checks it.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from server.licensing import ed25519, keys

PRODUCT = "publisher-pro"
OLD_PRODUCTS = ("accounting-app",)   # licences issued before the app was named Publisher Pro
TRIAL_DAYS = 30
TRIAL_USERS = 3
ACTIVE_MINUTES = 3     # the app checks in every 30 seconds while it's open
BEGIN = "-----BEGIN PUBLISHER PRO LICENCE-----"
END = "-----END PUBLISHER PRO LICENCE-----"
OLD_MARKERS = ("ACCOUNTING APP LICENCE",)


class LicenceError(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make(details: dict, secret: bytes) -> str:
    """Sign licence details (used by tools/make_license.py)."""
    body = json.dumps(details, separators=(",", ":"), sort_keys=True).encode()
    token = f"{_b64(body)}.{_b64(ed25519.sign(secret, body))}"
    lines = [token[i:i + 64] for i in range(0, len(token), 64)]
    return "\n".join([BEGIN, *lines, END]) + "\n"


def read(text: str) -> dict:
    """The details of a licence, after checking its signature."""
    text = (text or "").strip()
    for old in OLD_MARKERS:
        text = text.replace(old, "PUBLISHER PRO LICENCE")
    m = re.search(re.escape(BEGIN) + r"(.*?)" + re.escape(END), text, re.S)
    token = re.sub(r"\s+", "", m.group(1) if m else text)
    if token.count(".") != 1:
        raise LicenceError("That isn't a licence key. Paste the whole block, from BEGIN to END.")
    body_b64, sig_b64 = token.split(".")
    try:
        body, sig = _unb64(body_b64), _unb64(sig_b64)
        details = json.loads(body)
    except (ValueError, json.JSONDecodeError) as exc:
        raise LicenceError("The licence key is damaged. Paste it again, exactly as you received it.") from exc
    public = keys.LICENCE_KEYS.get(str(details.get("key")))
    if public is None or not ed25519.verify(bytes.fromhex(public), body, sig):
        raise LicenceError("This licence key isn't valid for Publisher Pro (the signature doesn't match).")
    if details.get("product") not in (PRODUCT, *OLD_PRODUCTS):
        raise LicenceError("This licence key is for a different product.")
    users = details.get("users")
    if not isinstance(users, int) or users < 1:
        raise LicenceError("The licence key doesn't say how many users it covers.")
    return details


# -- where things are kept ----------------------------------------------------------------------

def licence_path(settings) -> Path:
    return Path(settings.data_dir) / "licence.key"


def trial_path(settings) -> Path:
    return Path(settings.data_dir) / "trial-started"


def trial_started(settings) -> date:
    path = trial_path(settings)
    try:
        return date.fromisoformat(path.read_text().strip())
    except (OSError, ValueError):
        today = datetime.now(timezone.utc).date()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(today.isoformat())
        except OSError:
            pass
        return today


def installed(settings) -> Optional[dict]:
    try:
        text = licence_path(settings).read_text()
    except OSError:
        return None
    try:
        return read(text)
    except LicenceError:
        return None


def install(settings, text: str) -> dict:
    details = read(text)
    path = licence_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n")
    path.chmod(0o640)
    return details


def remove(settings) -> None:
    try:
        licence_path(settings).unlink()
    except FileNotFoundError:
        pass


# -- who is signed in ---------------------------------------------------------------------------

def active_sessions(registry, now: Optional[datetime] = None) -> list[dict]:
    """Everyone signed in recently, across every company on this server."""
    from sqlalchemy import select

    from server.models import Session, User

    now = now or datetime.now(timezone.utc)
    since = now - timedelta(minutes=ACTIVE_MINUTES)
    out = []
    for cf in registry.all():
        try:
            with cf.db.session_factory() as db:
                rows = db.execute(select(Session, User).join(User, User.id == Session.user_id)
                                  .where(Session.last_seen_at >= since, Session.expires_at > now))
                for s, u in rows:
                    out.append({"company_id": cf.id, "session_id": s.id, "username": u.username,
                                "full_name": u.full_name, "last_seen": s.last_seen_at.isoformat()})
        except Exception:  # noqa: BLE001 - a company that can't be opened has nobody signed in
            continue
    return out


def users_signed_in(registry, except_username: Optional[str] = None) -> set[str]:
    """People (by username) signed in now. Someone signed in to two companies counts once."""
    return {s["username"].lower() for s in active_sessions(registry)
            if s["username"].lower() != (except_username or "").lower()}


def status(settings, registry=None) -> dict[str, Any]:
    details = installed(settings)
    today = datetime.now(timezone.utc).date()
    started = trial_started(settings)
    out: dict[str, Any] = {"trial_days": TRIAL_DAYS}
    if details:
        out.update(state="licensed", users=details["users"], licensee=details.get("licensee"),
                   email=details.get("email"), licence_id=details.get("id"), issued=details.get("issued"),
                   updates=details.get("updates", "lifetime"), reminder=None)
    else:
        left = TRIAL_DAYS - (today - started).days
        out.update(state="trial", users=TRIAL_USERS, trial_started=started.isoformat(), trial_days_left=max(left, 0),
                   reminder=None if left > 7 else
                   (f"Your trial ends in {left} day{'s' if left != 1 else ''}. Enter a licence key in "
                    "Help > Licence." if left > 0 else
                    "Your trial has ended. Everything still works: please buy a licence and enter it in "
                    "Help > Licence."))
    if registry is not None:
        signed_in = active_sessions(registry)
        out["signed_in"] = signed_in
        out["in_use"] = len({s["username"].lower() for s in signed_in})
    return out


def check_seat(settings, registry, username: str) -> None:
    """Refuse a sign-in when the licence's users are all signed in already."""
    st = status(settings)
    others = users_signed_in(registry, except_username=username)
    if len(others) >= st["users"]:
        who = ", ".join(sorted(others))
        kind = "licence" if st["state"] == "licensed" else "trial"
        taken = (f"The 1 user this {kind} allows is already signed in" if st["users"] == 1 else
                 f"All {st['users']} users this {kind} allows are signed in")
        raise LicenceError(f"{taken} ({who}). Ask someone to sign out, or ask your administrator to add users "
                           "to the licence.")
