"""Stage 13 security review: every route needs a login except the few that
can't (health, first-run setup, logging in, the company list on the login
screen, the industry setups); oversized requests are refused; passwords and tokens aren't stored."""

from __future__ import annotations

import re

from sqlalchemy import select

OPEN = {("GET", "/api/health"), ("GET", "/api/setup/status"), ("POST", "/api/setup"), ("POST", "/api/auth/login"),
        ("GET", "/api/companies"),
        # Stage 15c: the industry setups are fixed lists shipped with the app, shown by the setup wizard
        ("GET", "/api/industries"), ("GET", "/api/industries/{code}")}


def test_every_route_needs_a_login(client, set_up_client):
    def all_routes(routes):
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from all_routes(inner.routes)
            else:
                yield r

    checked = 0
    for route in all_routes(client.app.routes):
        path = getattr(route, "path", "")
        if not path.startswith("/api"):
            continue
        for method in sorted(getattr(route, "methods", []) - {"HEAD", "OPTIONS"}):
            if (method, path) in OPEN:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            r = client.request(method, url, json={})
            assert r.status_code == 401, f"{method} {path} answered {r.status_code} without a login"
            checked += 1
    assert checked > 150


def test_open_routes_reveal_nothing_sensitive(client, set_up_client):
    assert set(client.get("/api/health").json()) <= {"status", "version", "database"}
    assert client.post("/api/setup", json={}).status_code in (409, 422)  # setup only works once
    names = client.get("/api/companies").json()
    assert all(set(c) <= {"id", "name"} for c in names)
    assert client.get("/api/industries/nonexistent").status_code == 400


def test_big_requests_are_refused(api):
    api.app.state.max_request_bytes = 1024 * 1024   # 1 MB for the test (the real limit is far larger)
    r = api.post("/api/customers", content=b"x" * (2 * 1024 * 1024), headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    assert api.post("/api/customers", json={"name": "Small enough"}).status_code == 201


def test_passwords_and_tokens_are_not_stored(api, database):
    from server.models import Session, User

    token = api.headers["Authorization"].split()[1]
    with database.session_factory() as db:
        user = db.scalar(select(User).where(User.username == "admin"))
        assert user.password_hash.startswith("$argon2") and "Secret123" not in user.password_hash
        assert all(token not in s.token_hash and len(s.token_hash) == 64 for s in db.scalars(select(Session)))


def test_lockout_after_failed_logins(client, set_up_client):
    from tests.conftest import login

    codes = [login(client, "admin", "wrong-password").status_code for _ in range(6)]
    assert codes[0] == 401 and codes[-1] == 429
    assert login(client, "admin", "Secret123").status_code == 429  # locked for a few minutes, even with the password
