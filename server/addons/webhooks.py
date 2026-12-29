"""Webhooks: telling an add-on when something happens in the books.

Every change the app makes is written to the audit log in the same transaction as the change
(services/audit.py). Each audit entry about the books also becomes an event, "<thing>.<action>"
such as invoice.post, payment.void or customer.create, and is queued for each webhook that wants
it, in that same transaction: an event is sent only if the change was saved.

A background thread posts the queued events as JSON, signed with the webhook's secret
(HMAC-SHA256 over "<timestamp>.<body>", in the X-Publisher-Pro-Signature header as t=...,v1=...),
and tries again later (1 minute, 5, 30, 2 hours, 6, 12, 24) when the add-on doesn't answer 2xx.
The add-on then asks the API for the details it needs, with its key.
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlparse

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from server.models import WebhookDelivery, WebhookEndpoint
from shared import __version__

log = logging.getLogger(__name__)

RETRY_MINUTES = [1, 5, 30, 120, 360, 720, 1440]   # after the first try: 8 tries in all
TIMEOUT = 10.0
KEEP_DAYS = 30
SIGNATURE_HEADER = "X-Publisher-Pro-Signature"

# Not sent to add-ons: people's logins, settings, payroll (personal pay), and add-on access itself.
PRIVATE = {"user", "session", "licence", "settings", "email", "migration", "accountant_copy", "pay_run",
           "statutory_payment", "payroll_rate", "employee", "timesheet", "api_key", "webhook", "company", "backup",
           "tax_filing"}

# Events people usually want, for the window's list (any "<thing>.<action>" from the audit log works).
COMMON_EVENTS = [
    "customer.create", "customer.update", "vendor.create", "vendor.update", "item.create", "item.update",
    "estimate.create", "estimate.update", "sales_order.create", "invoice.post", "invoice.void", "payment.post",
    "payment.void", "sales_receipt.post", "credit_note.post", "refund.post", "purchase_order.create", "bill.post",
    "bill_payment.post", "expense.post", "journal.post", "transfer.post", "deposit.post", "inventory.adjust",
]


def utcnow() -> datetime:
    from server.auth import utcnow as now

    return now()


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(24)


def sign(secret: str, body: bytes, timestamp: int) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def verify(secret: str, body: bytes, header: str, tolerance: int = 300, now: Optional[float] = None) -> bool:
    """How an add-on checks a delivery (also used by the tests and shown in the developer guide)."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs((now or time.time()) - ts) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, ts), header)


def wants(endpoint: WebhookEndpoint, event: str) -> bool:
    return any(fnmatch.fnmatchcase(event, pattern) for pattern in (endpoint.events or []))


def check_url(url: str) -> str:
    from server.services import BusinessError

    url = (url or "").strip()
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise BusinessError("The address must start with https:// (or http:// for a program on your own network)")
    return url


def check_events(events: list[str]) -> list[str]:
    from server.services import BusinessError

    out = sorted({e.strip() for e in events or [] if e and e.strip()})
    if not out:
        raise BusinessError("Choose at least one event (or * for everything)")
    for e in out:
        if not all(c.isalnum() or c in "._*" for c in e):
            raise BusinessError(f"'{e}' isn't an event name, such as invoice.post or invoice.*")
    return out


# -- queueing (called from audit.record) ---------------------------------------------------------

def queue_from_audit(db: Session, entity: str, action: str, entity_id: Optional[int], summary: str,
                     username: Optional[str]) -> int:
    if entity in PRIVATE:
        return 0
    event = f"{entity}.{action}"
    endpoints = [e for e in db.scalars(select(WebhookEndpoint).where(WebhookEndpoint.is_active.is_(True)))
                 if wants(e, event)]
    now = utcnow()
    for e in endpoints:
        uid = "evt_" + uuid.uuid4().hex
        db.add(WebhookDelivery(endpoint_id=e.id, uid=uid, event=event, status="pending", attempts=0,
                               next_attempt_at=now,
                               payload={"id": uid, "event": event, "entity": entity, "entity_id": entity_id,
                                        "action": action, "summary": summary, "by": username,
                                        "occurred_at": now.isoformat(), "api_version": "1"}))
    return len(endpoints)


def queue_ping(db: Session, endpoint: WebhookEndpoint, username: Optional[str]) -> WebhookDelivery:
    now = utcnow()
    uid = "evt_" + uuid.uuid4().hex
    d = WebhookDelivery(endpoint_id=endpoint.id, uid=uid, event="ping", status="pending", attempts=0,
                        next_attempt_at=now,
                        payload={"id": uid, "event": "ping", "entity": None, "entity_id": None, "action": "ping",
                                 "summary": f"Test from Publisher Pro for {endpoint.name}", "by": username,
                                 "occurred_at": now.isoformat(), "api_version": "1"})
    db.add(d)
    db.flush()
    return d


# -- sending --------------------------------------------------------------------------------------

def send(db: Session, delivery: WebhookDelivery, company_id: str, client=None) -> bool:
    import httpx

    endpoint = db.get(WebhookEndpoint, delivery.endpoint_id)
    payload = {**delivery.payload, "company": company_id}
    body = json.dumps(payload, separators=(",", ":"), default=str).encode()
    headers = {"Content-Type": "application/json", "User-Agent": f"Publisher-Pro/{__version__}",
               "X-Publisher-Pro-Event": delivery.event, "X-Publisher-Pro-Delivery": delivery.uid,
               SIGNATURE_HEADER: sign(endpoint.secret, body, int(time.time()))}
    now = utcnow()
    delivery.attempts += 1
    ok = False
    try:
        own = client is None
        client = client or httpx.Client(timeout=TIMEOUT, follow_redirects=False)
        try:
            r = client.post(endpoint.url, content=body, headers=headers)
        finally:
            if own:
                client.close()
        delivery.last_status = r.status_code
        ok = 200 <= r.status_code < 300
        delivery.last_error = None if ok else f"HTTP {r.status_code}: {r.text[:300]}"
    except Exception as exc:  # noqa: BLE001 - any network problem is retried
        delivery.last_status = None
        delivery.last_error = f"{type(exc).__name__}: {exc}"[:500]
    if ok:
        delivery.status, delivery.sent_at, delivery.next_attempt_at = "sent", now, None
        endpoint.last_success_at, endpoint.failures_in_a_row = now, 0
    else:
        endpoint.last_failure_at = now
        endpoint.failures_in_a_row = (endpoint.failures_in_a_row or 0) + 1
        if delivery.attempts > len(RETRY_MINUTES):
            delivery.status, delivery.next_attempt_at = "failed", None
        else:
            delivery.next_attempt_at = now + timedelta(minutes=RETRY_MINUTES[delivery.attempts - 1])
    db.commit()
    return ok


def deliver_due(database, company_id: str, client=None, now: Optional[datetime] = None, limit: int = 50) -> int:
    """Send what's due for one company. Returns how many were sent successfully."""
    now = now or utcnow()
    sent = 0
    with database.session_factory() as db:
        due = list(db.scalars(select(WebhookDelivery).join(WebhookEndpoint)
                              .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now,
                                     WebhookEndpoint.is_active.is_(True))
                              .order_by(WebhookDelivery.id).limit(limit)))
        for d in due:
            sent += send(db, d, company_id, client)
        cutoff = now - timedelta(days=KEEP_DAYS)
        db.execute(delete(WebhookDelivery).where(WebhookDelivery.status.in_(("sent", "failed")),
                                                 WebhookDelivery.created_at < cutoff))
        db.commit()
    return sent


def retry(db: Session, delivery: WebhookDelivery) -> WebhookDelivery:
    delivery.status, delivery.next_attempt_at = "pending", utcnow()
    if delivery.attempts > len(RETRY_MINUTES):
        delivery.attempts = len(RETRY_MINUTES)
    return delivery


def endpoint_out(e: WebhookEndpoint, db: Optional[Session] = None) -> dict:
    out = {"id": e.id, "name": e.name, "url": e.url, "events": e.events, "is_active": e.is_active,
           "created_by": e.created_by, "created_at": e.created_at.isoformat() if e.created_at else None,
           "last_success_at": e.last_success_at.isoformat() if e.last_success_at else None,
           "last_failure_at": e.last_failure_at.isoformat() if e.last_failure_at else None,
           "failures_in_a_row": e.failures_in_a_row, "secret_hint": e.secret[:10] + "…"}
    if db is not None:
        from sqlalchemy import func

        out["pending"] = db.scalar(select(func.count(WebhookDelivery.id)).where(
            WebhookDelivery.endpoint_id == e.id, WebhookDelivery.status == "pending")) or 0
    return out


def delivery_out(d: WebhookDelivery) -> dict:
    return {"id": d.id, "uid": d.uid, "event": d.event, "status": d.status, "attempts": d.attempts,
            "summary": (d.payload or {}).get("summary"), "last_status": d.last_status, "last_error": d.last_error,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "sent_at": d.sent_at.isoformat() if d.sent_at else None,
            "next_attempt_at": d.next_attempt_at.isoformat() if d.next_attempt_at else None}


class WebhookDispatcher:
    """Sends due webhook deliveries for every company, every few seconds."""

    def __init__(self, companies, interval: float = 5.0) -> None:
        self.companies = companies
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="webhooks", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=TIMEOUT + 5)

    def _loop(self) -> None:
        self._stop.wait(10)
        while not self._stop.is_set():
            for company in self.companies.all():
                try:
                    deliver_due(company.db, company.id)
                except Exception:  # noqa: BLE001 - never let the thread die
                    log.exception("Webhook delivery failed for %s", company.id)
            self._stop.wait(self.interval)
