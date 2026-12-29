from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from server.auth import hash_password, hash_token, verify_password
from server.models import Session, User
from tests.conftest import SETUP, login


def auth(token):
    return {"Authorization": f"Bearer {token}"}


# --- password hashing -------------------------------------------------------

def test_password_hash_roundtrip():
    h = hash_password("Secret123")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "Secret123")
    assert not verify_password(h, "secret123")
    assert not verify_password("garbage", "Secret123")


# --- first-run setup --------------------------------------------------------

def test_setup_status_before_and_after(client):
    assert client.get("/api/setup/status").json() == {"needs_setup": True}
    assert client.post("/api/setup", json=SETUP).status_code == 201
    assert client.get("/api/setup/status").json() == {"needs_setup": False}


def test_setup_only_runs_once(set_up_client):
    r = set_up_client.post("/api/setup", json=SETUP)
    assert r.status_code == 409


def test_setup_normalises_values(set_up_client, database):
    r = login(set_up_client)
    body = r.json()
    assert body["company"]["trn"] == "123-456-789"
    assert body["company"]["currency"] == "JMD"
    assert body["user"]["username"] == "admin"
    assert body["user"]["is_admin"] is True
    with database.session_factory() as db:
        stored = db.scalar(select(User.password_hash))
    assert "Secret123" not in stored


def test_setup_rejects_weak_password(client):
    bad = {**SETUP, "admin": {**SETUP["admin"], "password": "short"}}
    r = client.post("/api/setup", json=bad)
    assert r.status_code == 422
    assert "at least 8 characters" in r.json()["detail"]
    assert client.get("/api/setup/status").json() == {"needs_setup": True}


def test_setup_rejects_bad_trn(client):
    bad = {**SETUP, "company": {**SETUP["company"], "trn": "12345"}}
    r = client.post("/api/setup", json=bad)
    assert r.status_code == 422
    assert "TRN" in r.json()["detail"]


def test_login_before_setup_is_refused(client):
    assert login(client).status_code == 409


# --- login and sessions -----------------------------------------------------

def test_login_and_me(set_up_client):
    r = login(set_up_client, username="  ADMIN ")
    assert r.status_code == 200
    token = r.json()["token"]
    me = set_up_client.get("/api/auth/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["company"]["name"] == "Blue Mountain Hardware Ltd"
    assert me.json()["user"]["last_login_at"] is not None


def test_wrong_password_and_unknown_user_look_the_same(set_up_client):
    a = login(set_up_client, password="Wrong1234")
    b = login(set_up_client, username="nobody")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_token_stored_only_as_hash(set_up_client, database):
    token = login(set_up_client).json()["token"]
    with database.session_factory() as db:
        stored = db.scalar(select(Session.token_hash))
    assert stored == hash_token(token)
    assert stored != token


def test_me_requires_valid_token(set_up_client):
    assert set_up_client.get("/api/auth/me").status_code == 401
    assert set_up_client.get("/api/auth/me", headers=auth("made-up")).status_code == 401
    assert set_up_client.get("/api/auth/me", headers={"Authorization": "Basic x"}).status_code == 401


def test_logout_ends_session(set_up_client):
    token = login(set_up_client).json()["token"]
    assert set_up_client.post("/api/auth/logout", headers=auth(token)).status_code == 204
    assert set_up_client.get("/api/auth/me", headers=auth(token)).status_code == 401


def test_expired_session_is_rejected(set_up_client, database):
    token = login(set_up_client).json()["token"]
    with database.session_factory() as db:
        db.execute(
            update(Session).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        db.commit()
    assert set_up_client.get("/api/auth/me", headers=auth(token)).status_code == 401


def test_lockout_after_repeated_failures(set_up_client):
    for _ in range(3):  # settings fixture allows 3 failures
        assert login(set_up_client, password="Wrong1234").status_code == 401
    r = login(set_up_client)  # correct password, but locked
    assert r.status_code == 429


def test_disabled_user_cannot_log_in(set_up_client, database):
    with database.session_factory() as db:
        db.execute(update(User).values(is_active=False))
        db.commit()
    assert login(set_up_client).status_code == 403


def test_change_password(set_up_client):
    t1 = login(set_up_client).json()["token"]
    t2 = login(set_up_client).json()["token"]
    r = set_up_client.post(
        "/api/auth/change-password",
        json={"current_password": "Secret123", "new_password": "NewSecret456"},
        headers=auth(t1),
    )
    assert r.status_code == 204
    # The other session is signed out; this one stays.
    assert set_up_client.get("/api/auth/me", headers=auth(t2)).status_code == 401
    assert set_up_client.get("/api/auth/me", headers=auth(t1)).status_code == 200
    assert login(set_up_client).status_code == 401
    assert login(set_up_client, password="NewSecret456").status_code == 200


def test_change_password_needs_current_password(set_up_client):
    t = login(set_up_client).json()["token"]
    r = set_up_client.post(
        "/api/auth/change-password",
        json={"current_password": "Wrong1234", "new_password": "NewSecret456"},
        headers=auth(t),
    )
    assert r.status_code == 400
