"""Stage 15c: add-on keys (the same API as the app, with a key) and webhooks."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from server.addons import api as keys
from server.addons import webhooks as hooks
from tests.conftest import login, tax_code_id


def make_key(api, **kw):
    body = {"name": "Web shop", "permissions": sorted(keys.PRESETS["sales"][1]), **kw}
    r = api.post("/api/addons/keys", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def as_key(api, key):
    """Requests made with the add-on key instead of the person's sign-in."""
    headers = {"Authorization": f"Bearer {key}"}

    class C:
        def get(self, url, **kw):
            return api.get(url, headers=headers, **kw)

        def post(self, url, **kw):
            return api.post(url, headers=headers, **kw)

        def put(self, url, **kw):
            return api.put(url, headers=headers, **kw)

    return C()


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    monkeypatch.setattr(keys, "LIMITER", keys.RateLimiter())


def test_key_works_like_a_user_with_its_own_permissions(api):
    k = make_key(api)
    assert k["key"].startswith("pp_") and k["prefix"] in k["key"] and k["state"] == "active"
    listed = api.get("/api/addons/keys").json()
    assert "key" not in listed[0] and listed[0]["prefix"] == k["prefix"]       # shown once only
    shop = as_key(api, k["key"])
    me = shop.get("/api/addons/whoami").json()
    alt = api.get("/api/addons/whoami", headers={"Authorization": "", "X-Api-Key": k["key"]})
    assert alt.status_code == 200 and alt.json()["addon"] == "Web shop"
    assert me["addon"] == "Web shop" and me["api_version"] == "1" and "invoices.post" in me["permissions"]
    assert "settings.manage" not in me["permissions"]
    cust = shop.post("/api/customers", json={"name": "Online Buyer", "email": "buyer@example.com"})
    assert cust.status_code == 201, cust.text
    inv = shop.post("/api/invoices", json={"customer_id": cust.json()["id"], "invoice_date": "2026-12-01", "lines": [
        {"description": "Tiles", "quantity": "2", "unit_price": "1000", "tax_code_id": tax_code_id(api, "S")}]})
    assert inv.status_code == 201, inv.text
    # what it may not do
    r = shop.post("/api/journal", json={"entry_date": "2026-12-01", "memo": "x", "lines": []})
    assert r.status_code == 403 and "add-on key" in r.json()["detail"]
    assert shop.get("/api/users").status_code == 403
    assert shop.get("/api/addons/keys").status_code == 403
    # the audit log says which add-on did it
    log = api.get("/api/audit").json()
    rows = log["entries"] if isinstance(log, dict) else log
    assert any(e["username"] == k["username"] and "Online Buyer" in (e.get("summary") or "") for e in rows)
    # used: counted
    assert api.get("/api/addons/keys").json()[0]["use_count"] >= 4
    # it isn't a person: not listed in Users, can't sign in, can't be edited there
    assert all(u["username"] != k["username"] for u in api.get("/api/users").json())
    assert login(api, k["username"], "anything").status_code == 401
    from sqlalchemy import select

    from server.models import User

    with api.app.state.db.session_factory() as db:
        uid = db.scalar(select(User.id).where(User.username == k["username"]))
    assert api.put(f"/api/users/{uid}", json={"full_name": "x", "role": "admin"}).status_code == 400


def test_never_and_presets(api):
    assert api.post("/api/addons/keys", json={"name": "Bad", "permissions": ["users.manage"]}).status_code == 400
    assert api.post("/api/addons/keys", json={"name": "Bad", "permissions": ["backup.restore"]}).status_code == 400
    assert api.post("/api/addons/keys", json={"name": "", "permissions": ["read"]}).status_code in (400, 422)
    p = api.get("/api/addons/permissions").json()
    assert {x["key"] for x in p["presets"]} == {"read", "sales", "bookkeeping"}
    assert "users.manage" not in {x["key"] for x in p["permissions"]}
    reader = as_key(api, make_key(api, name="Report pack", permissions=["read", "reports.view"])["key"])
    assert reader.get("/api/customers").status_code == 200
    assert reader.post("/api/customers", json={"name": "No"}).status_code == 403


def test_revoke_expire_ip_and_rate_limit(api):
    k = make_key(api)
    shop = as_key(api, k["key"])
    assert shop.get("/api/customers").status_code == 200
    assert as_key(api, k["key"] + "x").get("/api/customers").status_code == 401
    # allowed addresses (the test client comes from "testclient")
    assert api.put(f"/api/addons/keys/{k['id']}", json={"allowed_ips": ["10.0.0.0/8"]}).status_code == 200
    r = shop.get("/api/customers")
    assert r.status_code == 403 and "can't be used from" in r.json()["detail"]
    assert api.put(f"/api/addons/keys/{k['id']}", json={"allowed_ips": ["nonsense"]}).status_code == 400
    api.put(f"/api/addons/keys/{k['id']}", json={"allowed_ips": [], "rate_limit": 3})
    keys.LIMITER = keys.RateLimiter()
    codes = [shop.get("/api/customers").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    assert int(shop.get("/api/customers").headers["Retry-After"]) >= 1
    api.put(f"/api/addons/keys/{k['id']}", json={"rate_limit": 100})
    keys.LIMITER = keys.RateLimiter()
    # expiry
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert api.post("/api/addons/keys", json={"name": "Old", "permissions": ["read"], "expires_at": past}).status_code == 400
    api.put(f"/api/addons/keys/{k['id']}", json={"expires_at": past})
    assert shop.get("/api/customers").status_code == 401
    assert api.get("/api/addons/keys").json()[0]["state"] == "expired"
    api.put(f"/api/addons/keys/{k['id']}", json={"expires_at": None})
    assert shop.get("/api/customers").status_code == 200
    # revoked for good
    assert api.delete(f"/api/addons/keys/{k['id']}").json()["state"] == "revoked"
    assert shop.get("/api/customers").status_code == 401
    assert api.put(f"/api/addons/keys/{k['id']}", json={"name": "Again"}).status_code == 400


def test_rate_limiter_window():
    lim = keys.RateLimiter()
    assert all(lim.allow("k", 2, now=t)[0] for t in (0, 1))
    ok, wait = lim.allow("k", 2, now=2)
    assert not ok and wait >= 58
    assert lim.allow("k", 2, now=61)[0]


def test_openapi_lists_the_stable_parts(api):
    k = make_key(api, permissions=["read"])
    spec = as_key(api, k["key"]).get("/api/addons/openapi.json").json()
    paths = spec["paths"]
    assert "/api/invoices" in paths and "/api/customers" in paths and "/api/addons/whoami" in paths
    assert not any(p.startswith(("/api/users", "/api/backups", "/api/licence", "/api/addons/keys")) for p in paths)
    assert spec["components"]["securitySchemes"]["addonKey"]["scheme"] == "bearer"


# -- webhooks ------------------------------------------------------------------------------------

class Receiver:
    def __init__(self):
        self.got, self.status = [], 200

    def transport(self):
        def handle(request: httpx.Request):
            self.got.append((request.headers, request.content))
            return httpx.Response(self.status, text="ok")
        return httpx.Client(transport=httpx.MockTransport(handle))


def test_webhooks_signed_retried_and_private_events_left_out(api):
    w = api.post("/api/addons/webhooks", json={"name": "Shop", "url": "https://shop.example.com/hook",
                                               "events": ["invoice.*", "customer.create"]})
    assert w.status_code == 201, w.text
    w = w.json()
    assert w["secret"].startswith("whsec_")
    assert "secret" not in api.get("/api/addons/webhooks").json()[0]
    cust = api.post("/api/customers", json={"name": "Hook Customer"}).json()
    api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": "2026-12-01", "lines": [
        {"description": "Tiles", "quantity": "1", "unit_price": "500", "tax_code_id": tax_code_id(api, "S")}]})
    api.post("/api/users", json={"username": "clerk", "full_name": "Clerk", "role": "sales", "password": "Clerk1234"})
    pending = api.get(f"/api/addons/webhooks/{w['id']}/deliveries").json()
    events = sorted(d["event"] for d in pending)
    assert events == ["customer.create", "invoice.post"], events         # user.create is never sent
    rx = Receiver()
    rx.status = 500
    db = api.app.state.db
    assert hooks.deliver_due(db, "main", client=rx.transport()) == 0
    d = api.get(f"/api/addons/webhooks/{w['id']}/deliveries").json()
    assert all(x["status"] == "pending" and x["attempts"] == 1 and x["last_status"] == 500 for x in d)
    assert hooks.deliver_due(db, "main", client=rx.transport()) == 0     # not due again yet
    later = datetime.now(timezone.utc) + timedelta(minutes=2)
    rx.status = 204
    assert hooks.deliver_due(db, "main", client=rx.transport(), now=later) == 2
    headers, body = rx.got[-1]
    payload = json.loads(body)
    assert payload["company"] == "main" and payload["event"] in ("customer.create", "invoice.post")
    assert headers["X-Publisher-Pro-Event"] == payload["event"] and headers["X-Publisher-Pro-Delivery"] == payload["id"]
    assert hooks.verify(w["secret"], body, headers[hooks.SIGNATURE_HEADER])
    assert not hooks.verify("whsec_wrong", body, headers[hooks.SIGNATURE_HEADER])
    assert not hooks.verify(w["secret"], body + b" ", headers[hooks.SIGNATURE_HEADER])
    assert all(x["status"] == "sent" for x in api.get(f"/api/addons/webhooks/{w['id']}/deliveries").json())
    hook = api.get("/api/addons/webhooks").json()[0]
    assert hook["failures_in_a_row"] == 0 and hook["last_success_at"] and hook["pending"] == 0


def test_webhook_gives_up_after_the_last_try(api):
    w = api.post("/api/addons/webhooks", json={"name": "Down", "url": "https://down.example.com/",
                                               "events": ["*"]}).json()
    api.post("/api/customers", json={"name": "Someone"})
    rx = Receiver()
    rx.status = 503
    db = api.app.state.db
    t = datetime.now(timezone.utc)
    for i in range(len(hooks.RETRY_MINUTES) + 1):
        hooks.deliver_due(db, "main", client=rx.transport(), now=t)
        t += timedelta(days=2)
    d = api.get(f"/api/addons/webhooks/{w['id']}/deliveries").json()[0]
    assert d["status"] == "failed" and d["attempts"] == len(hooks.RETRY_MINUTES) + 1
    assert len(rx.got) == len(hooks.RETRY_MINUTES) + 1
    # pausing a webhook stops new events; bad addresses and events are refused
    api.put(f"/api/addons/webhooks/{w['id']}", json={"is_active": False})
    api.post("/api/customers", json={"name": "Another"})
    assert len(api.get(f"/api/addons/webhooks/{w['id']}/deliveries").json()) == 1
    assert api.post("/api/addons/webhooks", json={"name": "x", "url": "ftp://x.example", "events": ["*"]}).status_code == 400
    assert api.post("/api/addons/webhooks", json={"name": "x", "url": "https://x.example", "events": []}).status_code == 400
    assert api.post("/api/addons/webhooks", json={"name": "x", "url": "https://x.example",
                                                  "events": ["drop table"]}).status_code == 400
    old = api.get("/api/addons/webhooks").json()[0]["secret_hint"]
    new = api.post(f"/api/addons/webhooks/{w['id']}/new-secret").json()
    assert new["secret"][:10] + "…" != old or new["secret"].startswith("whsec_")
    assert api.delete(f"/api/addons/webhooks/{w['id']}").status_code == 200
    assert api.get("/api/addons/webhooks").json() == []


def test_send_test_to_a_real_listener(api):
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((dict(self.headers), body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"thanks")

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        w = api.post("/api/addons/webhooks", json={"name": "Local", "url": f"http://127.0.0.1:{srv.server_port}/in",
                                                   "events": ["invoice.post"]}).json()
        r = api.post(f"/api/addons/webhooks/{w['id']}/test").json()
        assert r["ok"] and r["status"] == "sent" and r["event"] == "ping"
        headers, body = got[0]
        assert json.loads(body)["event"] == "ping"
        assert hooks.verify(w["secret"], body, headers[hooks.SIGNATURE_HEADER])
        srv.shutdown()
        bad = api.post(f"/api/addons/webhooks/{w['id']}/test").json()
        assert not bad["ok"] and bad["status"] == "pending" and bad["last_error"]
        retried = api.post(f"/api/addons/deliveries/{bad['id']}/retry").json()
        assert not retried["ok"] and retried["attempts"] == 2
    finally:
        srv.server_close()


def test_only_administrators_manage_access(api):
    api.post("/api/users", json={"username": "acct", "full_name": "Accountant", "role": "accountant",
                                 "password": "Acct12345"})
    token = login(api, "acct", "Acct12345").json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert api.get("/api/addons/keys", headers=h).status_code == 403
    assert api.post("/api/addons/webhooks", headers=h, json={"name": "x", "url": "https://x.example",
                                                             "events": ["*"]}).status_code == 403
    assert api.get("/api/addons/whoami", headers=h).json()["addon"] is None


def test_example_addon_checks_signatures_the_same_way():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("addon_example",
                                                  Path(__file__).resolve().parents[1] / "tools" / "addon_example.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import time as _t

    body = b'{"event":"invoice.post"}'
    header = hooks.sign("whsec_abc", body, int(_t.time()))
    assert mod.verify("whsec_abc", body, header) and not mod.verify("whsec_abd", body, header)
    assert not mod.verify("whsec_abc", body, hooks.sign("whsec_abc", body, int(_t.time()) - 3600))
