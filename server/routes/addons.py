"""Stage 15c routes: Company > Add-on Access (keys and webhooks), and what an add-on asks first."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.addons import api as keys
from server.addons import webhooks as hooks
from server.auth import current_user, get_company, get_db
from server.models import ApiKey, Company, User, WebhookDelivery, WebhookEndpoint
from server.security.roles import PERMISSION_LABELS, require, user_permissions
from server.services import BusinessError, audit, get_or_404
from shared import APP_NAME, __version__

router = APIRouter(prefix="/api/addons")
admin_only = require("settings.manage")

# The parts of the API that add-ons can rely on from one version to the next.
STABLE = ("customers", "vendors", "items", "accounts", "account-types", "tax-codes", "estimates", "sales-orders",
          "invoices", "payments", "sales-receipts", "credit-notes", "refunds", "bills", "bill-payments", "expenses",
          "purchase-orders", "journal", "reports", "jobs", "inventory", "pdf", "search", "currencies",
          "exchange-rates", "attachments", "addons/whoami", "auth/me")


class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    permissions: List[str]
    allowed_ips: List[str] = []
    rate_limit: int = 120
    expires_at: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class KeyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    permissions: Optional[List[str]] = None
    allowed_ips: Optional[List[str]] = None
    rate_limit: Optional[int] = None
    expires_at: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class WebhookIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=2000)
    events: List[str]
    is_active: bool = True


class WebhookUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    url: Optional[str] = Field(default=None, max_length=2000)
    events: Optional[List[str]] = None
    is_active: Optional[bool] = None


# -- for add-ons --------------------------------------------------------------------------------

@router.get("/whoami")
def whoami(request: Request, user: User = Depends(current_user), db: DbSession = Depends(get_db),
           company=Depends(get_company)):
    """Who this key (or person) is, in which company, and what it may do: an add-on's first call."""
    c = db.scalar(select(Company).order_by(Company.id).limit(1))
    key = db.scalar(select(ApiKey).where(ApiKey.user_id == user.id)) if user.role == keys.ROLE else None
    return {"app": APP_NAME, "app_version": __version__, "api_version": keys.API_VERSION,
            "company": {"id": company.id, "name": c.name if c else None, "country": c.country if c else None,
                        "currency": c.currency if c else None},
            "user": user.username, "addon": key.name if key else None,
            "key": key.prefix if key else None, "permissions": sorted(user_permissions(user))}


@router.get("/openapi.json")
def openapi(request: Request, user: User = Depends(current_user)):
    """The API's description (OpenAPI 3) for the parts add-ons can rely on."""
    from fastapi.openapi.utils import get_openapi

    spec = get_openapi(title=f"{APP_NAME} add-on API", version=keys.API_VERSION,
                       description="Send `Authorization: Bearer <add-on key>` and, for a company other than the "
                                   "first, `X-Company: <company id>`. See the developer guide (docs/addon_api.md).",
                       routes=request.app.routes)
    spec["paths"] = {p: v for p, v in spec["paths"].items()
                     if any(p == f"/api/{s}" or p.startswith(f"/api/{s}/") for s in STABLE)}
    spec["components"] = spec.get("components", {})
    spec["components"]["securitySchemes"] = {"addonKey": {"type": "http", "scheme": "bearer"}}
    spec["security"] = [{"addonKey": []}]
    return spec


# -- keys (administrators) ----------------------------------------------------------------------

@router.get("/permissions")
def permissions(admin: User = Depends(admin_only)):
    allowed = keys.allowed_permissions()
    return {"permissions": [{"key": k, "label": v} for k, v in PERMISSION_LABELS.items() if k in allowed],
            "presets": [{"key": k, "label": label, "permissions": sorted(p)} for k, (label, p) in keys.PRESETS.items()],
            "never": sorted(keys.NEVER), "events": hooks.COMMON_EVENTS}


@router.get("/keys")
def list_keys(db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    return [keys.key_out(k) for k in db.scalars(select(ApiKey).order_by(ApiKey.is_active.desc(), ApiKey.name))]


@router.post("/keys", status_code=201)
def create_key(payload: KeyIn, db: DbSession = Depends(get_db), admin: User = Depends(admin_only),
               company=Depends(get_company)):
    key, secret = keys.create_key(db, admin, payload.name, payload.permissions, payload.allowed_ips,
                                  payload.rate_limit, payload.expires_at, payload.notes)
    db.commit()
    return {**keys.key_out(key), "key": secret, "company_id": company.id}


@router.put("/keys/{key_id}")
def update_key(key_id: int, payload: KeyUpdate, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    key = get_or_404(db, ApiKey, key_id, "Add-on key")
    keys.update_key(db, admin, key, payload.model_dump(exclude_unset=True))
    db.commit()
    return keys.key_out(key)


@router.delete("/keys/{key_id}")
def revoke_key(key_id: int, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    key = get_or_404(db, ApiKey, key_id, "Add-on key")
    keys.revoke_key(db, admin, key)
    db.commit()
    return keys.key_out(key)


# -- webhooks (administrators) -------------------------------------------------------------------

@router.get("/webhooks")
def list_webhooks(db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    return [hooks.endpoint_out(e, db) for e in db.scalars(select(WebhookEndpoint).order_by(WebhookEndpoint.name))]


@router.post("/webhooks", status_code=201)
def create_webhook(payload: WebhookIn, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    e = WebhookEndpoint(name=payload.name.strip(), url=hooks.check_url(payload.url),
                        events=hooks.check_events(payload.events), secret=hooks.new_secret(),
                        is_active=payload.is_active, created_by=admin.username, failures_in_a_row=0)
    db.add(e)
    db.flush()
    audit.record(db, admin, "create", "webhook", e.id, f"Webhook {e.name} to {e.url}", {"events": e.events})
    db.commit()
    return {**hooks.endpoint_out(e, db), "secret": e.secret}


@router.put("/webhooks/{hook_id}")
def update_webhook(hook_id: int, payload: WebhookUpdate, db: DbSession = Depends(get_db),
                   admin: User = Depends(admin_only)):
    e = get_or_404(db, WebhookEndpoint, hook_id, "Webhook")
    v = payload.model_dump(exclude_unset=True)
    if v.get("name") is not None:
        if not v["name"].strip():
            raise BusinessError("Give the webhook a name")
        e.name = v["name"].strip()
    if v.get("url") is not None:
        e.url = hooks.check_url(v["url"])
    if v.get("events") is not None:
        e.events = hooks.check_events(v["events"])
    if v.get("is_active") is not None:
        e.is_active = v["is_active"]
        if e.is_active:
            e.failures_in_a_row = 0
    audit.record(db, admin, "update", "webhook", e.id, f"Changed webhook {e.name}", {"events": e.events})
    db.commit()
    return hooks.endpoint_out(e, db)


@router.post("/webhooks/{hook_id}/new-secret")
def new_secret(hook_id: int, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    e = get_or_404(db, WebhookEndpoint, hook_id, "Webhook")
    e.secret = hooks.new_secret()
    audit.record(db, admin, "update", "webhook", e.id, f"New signing secret for webhook {e.name}")
    db.commit()
    return {**hooks.endpoint_out(e, db), "secret": e.secret}


@router.delete("/webhooks/{hook_id}")
def delete_webhook(hook_id: int, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    e = get_or_404(db, WebhookEndpoint, hook_id, "Webhook")
    audit.record(db, admin, "delete", "webhook", e.id, f"Deleted webhook {e.name} ({e.url})")
    db.delete(e)
    db.commit()
    return {"deleted": hook_id}


@router.post("/webhooks/{hook_id}/test")
def test_webhook(hook_id: int, db: DbSession = Depends(get_db), admin: User = Depends(admin_only),
                 company=Depends(get_company)):
    """Send a 'ping' now and say what came back."""
    e = get_or_404(db, WebhookEndpoint, hook_id, "Webhook")
    d = hooks.queue_ping(db, e, admin.username)
    db.commit()
    ok = hooks.send(db, d, company.id)
    return {"ok": ok, **hooks.delivery_out(d)}


@router.get("/webhooks/{hook_id}/deliveries")
def deliveries(hook_id: int, limit: int = 100, db: DbSession = Depends(get_db), admin: User = Depends(admin_only)):
    get_or_404(db, WebhookEndpoint, hook_id, "Webhook")
    rows = db.scalars(select(WebhookDelivery).where(WebhookDelivery.endpoint_id == hook_id)
                      .order_by(WebhookDelivery.id.desc()).limit(max(1, min(limit, 500))))
    return [hooks.delivery_out(d) for d in rows]


@router.post("/deliveries/{delivery_id}/retry")
def retry_delivery(delivery_id: int, db: DbSession = Depends(get_db), admin: User = Depends(admin_only),
                   company=Depends(get_company)):
    d = get_or_404(db, WebhookDelivery, delivery_id, "Delivery")
    hooks.retry(db, d)
    db.commit()
    ok = hooks.send(db, d, company.id)
    return {"ok": ok, **hooks.delivery_out(d)}
