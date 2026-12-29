"""Stage 6a: users and roles, the audit log, scheduled backups."""

import shutil
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from server.services import scheduler
from tests.conftest import account_id, login


def as_user(client, username, password="Temp1234x"):
    r = login(client, username, password)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def team(api):
    """One user per role, created by the administrator."""
    ids = {}
    for name, role in (("anne", "accountant"), ("sam", "sales"), ("vic", "viewer")):
        r = api.post("/api/users", json={"username": name, "full_name": name.title(), "role": role,
                                         "password": "Temp1234x"})
        assert r.status_code == 201, r.text
        assert r.json()["must_change_password"] is True
        ids[name] = r.json()["id"]
    return ids


def test_role_permissions(api, team):
    admin_headers = dict(api.headers)
    cust = api.post("/api/customers", json={"name": "Island Grill"}).json()
    bank, capital = account_id(api, "1010"), account_id(api, "3000")
    headers = {name: as_user(api, name) for name in ("anne", "sam", "vic")}
    api.headers.pop("Authorization")

    def status(who, method, path, **kw):
        h = admin_headers if who == "admin" else headers[who]
        return api.request(method, path, headers=h, **kw).status_code

    je = {"entry_date": "2026-12-01", "lines": [{"account_id": bank, "debit": "5"},
                                                {"account_id": capital, "credit": "5"}]}
    inv = {"customer_id": cust["id"], "invoice_date": "2026-12-01",
           "lines": [{"description": "x", "quantity": "1", "unit_price": "10"}]}
    cases = [
        # (method, path, body, allowed roles)
        ("GET", "/api/customers", None, {"admin", "anne", "sam", "vic"}),
        ("POST", "/api/customers", {"name": "New customer"}, {"admin", "anne", "sam"}),
        ("POST", "/api/invoices", inv, {"admin", "anne", "sam"}),
        ("GET", "/api/journal", None, {"admin", "anne", "vic"}),
        ("POST", "/api/journal", je, {"admin", "anne"}),
        ("GET", "/api/reports/trial-balance", None, {"admin", "anne", "vic"}),
        ("POST", "/api/accounts", lambda who: {"code": f"109{len(who)}{who[0]}", "name": who, "type": "asset",
                                               "subtype": "bank"}, {"admin", "anne"}),
        ("GET", "/api/users", None, {"admin"}),
        ("GET", "/api/audit", None, {"admin", "anne"}),
        ("GET", "/api/backups/schedule", None, {"admin", "anne"}),
        ("PUT", "/api/backups/schedule", {"enabled": True, "time": "19:30", "keep": 7}, {"admin"}),
    ]
    for method, path, body, allowed in cases:
        for who in ("admin", "anne", "sam", "vic"):
            data = body(who) if callable(body) else body
            code = status(who, method, path, json=data) if data is not None else status(who, method, path)
            if who in allowed:
                assert code in (200, 201), f"{who} should be allowed {method} {path}: {code}"
            else:
                assert code == 403, f"{who} should be refused {method} {path}: {code}"

    r = api.post("/api/journal", json=je, headers=headers["sam"])
    assert "Sales clerk" in r.json()["detail"] and "Ask an administrator" in r.json()["detail"]


def test_login_returns_role_and_permissions(api, team):
    body = login(api, "sam", "Temp1234x").json()
    assert body["user"]["role"] == "sales"
    assert "invoices.post" in body["user"]["permissions"] and "journal.post" not in body["user"]["permissions"]
    assert body["user"]["must_change_password"] is True


def test_must_change_password_cleared(api, team):
    h = as_user(api, "vic")
    same = api.post("/api/auth/change-password", headers=h,
                    json={"current_password": "Temp1234x", "new_password": "Temp1234x"})
    assert same.status_code == 400
    assert api.post("/api/auth/change-password", headers=h,
                    json={"current_password": "Temp1234x", "new_password": "Viewer2026"}).status_code == 204
    assert login(api, "vic", "Viewer2026").json()["user"]["must_change_password"] is False


def test_admin_rules(api, team):
    me = api.get("/api/auth/me").json()["user"]
    r = api.put(f"/api/users/{me['id']}", json={"full_name": "Owner", "role": "accountant", "is_active": True})
    assert r.status_code == 400 and "at least one active administrator" in r.json()["detail"]
    # Promote Anne, then the original admin may step down.
    api.put(f"/api/users/{team['anne']}", json={"full_name": "Anne", "role": "admin", "is_active": True})
    assert api.put(f"/api/users/{me['id']}", json={"full_name": "Owner", "role": "accountant",
                                                   "is_active": True}).status_code == 200
    assert api.post("/api/users", json={"username": "anne", "full_name": "x", "role": "viewer",
                                        "password": "Temp1234x"}).status_code in (400, 403)


def test_deactivated_user_is_signed_out(api, team):
    h = as_user(api, "sam")
    assert api.get("/api/customers", headers=h).status_code == 200
    api.put(f"/api/users/{team['sam']}", json={"full_name": "Sam", "role": "sales", "is_active": False})
    assert api.get("/api/customers", headers=h).status_code == 401
    assert login(api, "sam", "Temp1234x").status_code == 403


def test_admin_resets_a_password(api, team):
    login(api, "sam", "Wrong0000a")
    assert api.post(f"/api/users/{team['sam']}/reset-password", json={"password": "Fresh2026x"}).status_code == 204
    body = login(api, "sam", "Fresh2026x").json()
    assert body["user"]["must_change_password"] is True


def test_audit_log_records_changes(api, team, database):
    cust = api.post("/api/customers", json={"name": "Kingston Bakery", "terms_days": 30}).json()
    api.put(f"/api/customers/{cust['id']}", json={**cust, "terms_days": 15, "phone": "876-555-0101"})
    login(api, "nobody", "whatever1")
    inv = api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": "2026-12-01",
                                          "lines": [{"description": "Bread", "quantity": "10", "unit_price": "250"}]}).json()
    api.post(f"/api/invoices/{inv['id']}/void", json={"reason": "duplicate"})

    log = api.get("/api/audit").json()
    summaries = [e["summary"] for e in log]
    assert any(s.startswith("Added customer Kingston Bakery") for s in summaries)
    change = next(e for e in log if e["summary"] == "Changed customer Kingston Bakery")
    assert change["details"] == {"terms_days": [30, 15], "phone": [None, "876-555-0101"]}
    assert change["username"] == "admin"
    assert any("Failed login for 'nobody'" in s for s in summaries)
    assert any(s.startswith(f"Posted invoice {inv['number']}") for s in summaries)
    voided = next(e for e in log if e["action"] == "void")
    assert voided["details"] == {"reason": "duplicate"}
    assert any(s == "First-run setup: company Blue Mountain Hardware Ltd, administrator admin" for s in summaries)

    only_customers = api.get("/api/audit", params={"entity": "customer"}).json()
    assert {e["entity"] for e in only_customers} == {"customer"}
    assert len(api.get("/api/audit", params={"search": "bakery"}).json()) >= 2

    # Nobody can change or delete the record, not even with direct database access.
    with database.engine.connect() as conn:
        for sql in ("UPDATE audit_log SET summary = 'x'", "DELETE FROM audit_log"):
            with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
                conn.execute(text(sql))
            conn.rollback()


def test_schedule_timing():
    tz = timezone(timedelta(hours=-5))
    now = datetime(2026, 12, 24, 17, 0, tzinfo=tz)
    s = {**scheduler.DEFAULTS, "time": "18:00"}
    assert scheduler.next_run(s, now) == now.replace(hour=18)        # never run: today 18:00
    assert not scheduler.is_due(s, now)
    assert scheduler.is_due(s, now.replace(hour=18, minute=1))
    s["last_run"] = now.replace(hour=9).isoformat()                   # already ran today
    assert scheduler.next_run(s, now) == (now + timedelta(days=1)).replace(hour=18)
    s["last_run"] = (now - timedelta(days=1)).isoformat()             # yesterday: today at 18:00
    assert scheduler.next_run(s, now) == now.replace(hour=18)
    s["last_run"] = (now - timedelta(days=3)).isoformat()             # PC was off: catch up now
    assert scheduler.is_due(s, now)
    assert scheduler.next_run({**s, "enabled": False}, now) is None


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="PostgreSQL client tools not installed")
def test_scheduled_backup_runs_and_keeps_n(api, database, settings, tmp_path):
    settings.backup_dir = tmp_path
    api.app.state.settings.backup_dir = tmp_path
    with database.session_factory() as db:
        scheduler.save_schedule(db, {"enabled": True, "time": "00:00", "keep": 2})
        db.commit()
    base = datetime.now().astimezone()
    names = []
    for day in range(4):  # four days in a row
        now = base + timedelta(days=day)
        names.append(scheduler.run_if_due(database, settings, now))
        assert scheduler.run_if_due(database, settings, now) is None  # not twice on the same day
    assert all(names)
    kept = [b["name"] for b in api.get("/api/backups").json() if b["kind"] == "scheduled"]
    assert len(kept) == 2
    sched = api.get("/api/backups/schedule").json()
    assert sched["last_result"].startswith("OK: scheduled-")
    assert any(e["username"] == "(automatic)" for e in api.get("/api/audit", params={"entity": "backup"}).json())
