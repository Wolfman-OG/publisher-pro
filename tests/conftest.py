"""Test fixtures. Tests run against a real PostgreSQL server.

Set PUBLISHER_PRO_TEST_ADMIN_URL to a PostgreSQL account that may create
databases. The default connects over the local socket as the current user
(create one with: sudo -u postgres createuser --createdb "$USER").
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from server.config import Settings
from server.db import Database, run_migrations
from server.main import create_app

os.environ.setdefault("PUBLISHER_PRO_NO_UPDATE_CHECK", "1")  # tests never contact GitHub
ADMIN_URL = os.environ.get(
    "PUBLISHER_PRO_TEST_ADMIN_URL",
    "postgresql+psycopg:///postgres?host=/var/run/postgresql",
)


@pytest.fixture(scope="session")
def db_url():
    name = f"accounting_test_{uuid.uuid4().hex[:8]}"
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL not available for tests: {exc}")
    url = make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    run_migrations(url)
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture()
def database(db_url):
    database = Database(db_url)
    reset_database(database)
    yield database
    reset_database(database)
    database.dispose()


def reset_database(database):
    """Empty every table, then reload the default chart of accounts and GCT codes."""
    from server.models import Base
    from server.seed import load_defaults

    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with database.engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        load_defaults(conn)


@pytest.fixture()
def settings(db_url, tmp_path):
    return Settings(db_url=db_url, log_dir=None, max_failed_logins=3, lockout_minutes=5, run_scheduler=False,
                    data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")


@pytest.fixture()
def client(settings, database):
    app = create_app(settings, database)
    with TestClient(app) as c:
        yield c


SETUP = {
    "company": {"name": "Blue Mountain Hardware Ltd", "trn": "123456789", "currency": "jmd"},
    "admin": {"username": "Admin", "full_name": "Owner", "password": "Secret123"},
}


@pytest.fixture()
def set_up_client(client):
    r = client.post("/api/setup", json=SETUP)
    assert r.status_code == 201, r.text
    return client


def login(client, username="admin", password="Secret123"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.fixture()
def api(set_up_client):
    """A logged-in test client."""
    token = login(set_up_client).json()["token"]
    set_up_client.headers["Authorization"] = f"Bearer {token}"
    return set_up_client


def account_id(api, code):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == code)


def tax_code_id(api, code):
    return next(t["id"] for t in api.get("/api/tax-codes").json() if t["code"] == code)


@pytest.fixture(autouse=True)
def roomy_trial(monkeypatch):
    """Most tests sign in several people at once; the licence limit has its own tests
    (test_licensing.py puts the real trial limit back)."""
    monkeypatch.setattr("server.licensing.licence.TRIAL_USERS", 25)
