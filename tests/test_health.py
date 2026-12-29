from fastapi.testclient import TestClient

from server.config import Settings
from server.db import Database, current_revision, head_revision
from server.main import create_app, main
from shared import __version__


def test_health_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": __version__, "database": "ok"}


def test_health_reports_database_down():
    url = "postgresql+psycopg://nobody@127.0.0.1:1/none?connect_timeout=1"
    app = create_app(Settings(db_url=url, log_dir=None), Database(url))
    with TestClient(app) as c:
        r = c.get("/api/health")
    assert r.status_code == 503
    assert r.json()["database"] == "unavailable"


def test_database_is_at_latest_version(db_url):
    assert current_revision(db_url) == head_revision(db_url) == "0020"


def test_migrate_is_repeatable(db_url, monkeypatch, capsys):
    monkeypatch.setenv("PUBLISHER_PRO_DB_URL", db_url)
    monkeypatch.setenv("PUBLISHER_PRO_CONFIG", "/nonexistent")
    assert main(["migrate"]) == 0
    assert main(["check"]) == 0
    assert "Database version: 0020 (latest: 0020)" in capsys.readouterr().out


def test_api_docs_are_not_exposed(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
