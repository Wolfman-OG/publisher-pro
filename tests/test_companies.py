"""Stage 6b: several companies in one install, each with its own database."""

import io
import shutil

import pytest

from server.main import main
from tests.conftest import login


@pytest.fixture()
def registry(api):
    reg = api.app.state.companies
    yield reg
    for cf in reg.all()[1:]:  # drop test company databases
        reg.delete(cf.id)


def headers_for(api, company_id, username="admin", password="Secret123"):
    r = api.post("/api/auth/login", json={"username": username, "password": password},
                 headers={"X-Company": company_id, "Authorization": ""})
    assert r.status_code == 200, r.text
    return {"X-Company": company_id, "Authorization": f"Bearer {r.json()['token']}"}


def test_create_and_switch_companies(api, registry):
    assert api.get("/api/companies").json() == [{"id": "main", "name": "Blue Mountain Hardware Ltd"}]
    r = api.post("/api/companies", json={"name": "Montego Bay Fisheries", "trn": "111222333"})
    assert r.status_code == 201, r.text
    new_id = r.json()["id"]
    assert new_id.startswith("montego_bay_fisheries_")
    names = {c["name"] for c in api.get("/api/companies").json()}
    assert names == {"Blue Mountain Hardware Ltd", "Montego Bay Fisheries"}

    # The administrator who made it can log into it with the same password.
    h = headers_for(api, new_id)
    me = api.get("/api/auth/me", headers=h).json()
    assert me["company"]["name"] == "Montego Bay Fisheries" and me["company"]["trn"] == "111-222-333"
    assert me["user"]["role"] == "admin"
    # Its own default chart of accounts and GCT codes.
    assert len(api.get("/api/accounts", headers=h).json()) >= 40

    # Books are separate.
    api.post("/api/customers", json={"name": "Only in Blue Mountain"})
    api.post("/api/customers", json={"name": "Only in Montego Bay"}, headers=h)
    assert [c["name"] for c in api.get("/api/customers").json()] == ["Only in Blue Mountain"]
    assert [c["name"] for c in api.get("/api/customers", headers=h).json()] == ["Only in Montego Bay"]

    # Users are separate: a user added to the new company can't log into the first.
    api.post("/api/users", headers=h, json={"username": "fiona", "full_name": "Fiona", "role": "sales",
                                            "password": "Temp1234x"})
    assert headers_for(api, new_id, "fiona", "Temp1234x")
    assert login(api, "fiona", "Temp1234x").status_code == 401

    # A token for one company doesn't work for another.
    wrong = {"X-Company": "main", "Authorization": h["Authorization"]}
    assert api.get("/api/customers", headers=wrong).status_code == 401

    # Each company has its own audit log.
    assert any("Company Montego Bay Fisheries created" in e["summary"] for e in api.get("/api/audit", headers=h).json())
    first_log = [e["summary"] for e in api.get("/api/audit").json()]
    assert not any("Added user fiona" in s for s in first_log)
    assert any("Failed login for 'fiona'" in s for s in first_log)  # her attempt here is recorded here

    assert api.post("/api/companies", json={"name": "montego bay fisheries"}).status_code == 400
    assert api.get("/api/customers", headers={"X-Company": "nope", "Authorization": h["Authorization"]}).status_code == 404


def test_only_administrators_create_companies(api, registry):
    api.post("/api/users", json={"username": "anne", "full_name": "Anne", "role": "accountant", "password": "Temp1234x"})
    h = headers_for(api, "main", "anne", "Temp1234x")
    assert api.post("/api/companies", json={"name": "Nope Ltd"}, headers=h).status_code == 403


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="PostgreSQL client tools not installed")
def test_backups_and_delete_per_company(api, registry, settings):
    new_id = api.post("/api/companies", json={"name": "Ocho Rios Tours"}).json()["id"]
    h = headers_for(api, new_id)
    made = api.post("/api/backups", headers=h).json()
    assert (settings.backup_dir / new_id / made["name"]).is_file()
    assert api.get("/api/backups").json() == []  # the first company's list is separate
    assert [b["name"] for b in api.get("/api/backups", headers=h).json()] == [made["name"]]

    # Scheduled backups run for every company.
    from server.services import scheduler

    for cf in registry.all():
        with cf.db.session_factory() as db:
            scheduler.save_schedule(db, {"time": "00:00"})
            db.commit()
        assert scheduler.run_for(cf.db, cf.url, cf.backup_dir)

    # Delete: not the first company; name must be typed; a final backup is kept.
    assert api.delete("/api/companies/current", params={"confirm_name": "x"}).status_code == 400
    assert api.delete("/api/companies/current", params={"confirm_name": "Ocho"}, headers=h).status_code == 400
    r = api.delete("/api/companies/current", params={"confirm_name": "ocho rios tours"}, headers=h)
    assert r.status_code == 200, r.text
    assert (settings.backup_dir / r.json()["final_backup"]).is_file()
    assert [c["id"] for c in api.get("/api/companies").json()] == ["main"]
    assert any("Deleted company Ocho Rios Tours" in e["summary"] for e in api.get("/api/audit").json())


def test_cli_upgrades_and_resets_every_company(api, registry, settings, monkeypatch, capsys):
    new_id = api.post("/api/companies", json={"name": "Negril Water Sports"}).json()["id"]
    monkeypatch.setenv("PUBLISHER_PRO_DB_URL", settings.db_url)
    monkeypatch.setenv("PUBLISHER_PRO_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("PUBLISHER_PRO_CONFIG", "/nonexistent")
    monkeypatch.setenv("PUBLISHER_PRO_LOG_DIR", "")
    assert main(["migrate"]) == 0
    assert "Database version (Negril Water Sports): 0020 -> 0020" in capsys.readouterr().out
    assert main(["check"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("Negril2026x\n"))
    assert main(["reset-password", "admin", new_id]) == 0
    assert headers_for(api, new_id, "admin", "Negril2026x")
    assert login(api, "admin", "Secret123").status_code == 200  # first company unchanged
