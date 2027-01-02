"""The Windows install and uninstall steps (server/windows_setup.py).

The Windows-only parts (services, permissions, firewall) are replaced by Linux
stand-ins, so the rest runs for real here: a private PostgreSQL cluster with
password logins, the app's database account and database, server.conf, the
database tables, an upgrade with backups, and an uninstall that removes everything but the backups.
"""

from __future__ import annotations

import configparser
import glob
import os
import shutil
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from server import windows_setup as ws

ROOT = Path(__file__).resolve().parents[1]


def test_config_keeps_the_users_changes(tmp_path):
    lay = ws.Layout(base=tmp_path, app_dir=tmp_path / "app", pg_bin=tmp_path / "app" / "pgsql" / "bin")
    ws.write_config(lay, "p@ss/word")
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(lay.conf)
    assert cp["database"]["url"] == "postgresql+psycopg://publisher-pro:p%40ss%2Fword@127.0.0.1:5433/publisher_pro"
    assert cp["backup"]["dir"] == str(tmp_path / "backups") and cp["network"]["enabled"] == "false"
    cp["network"]["enabled"] = "true"
    cp["server"]["port"] = "9000"
    with lay.conf.open("w") as f:
        cp.write(f)
    ws.write_config(lay, "new")
    cp2 = configparser.ConfigParser(interpolation=None)
    cp2.read(lay.conf)
    assert cp2["network"]["enabled"] == "true" and cp2["server"]["port"] == "9000"
    assert cp2["database"]["url"].endswith(":new@127.0.0.1:5433/publisher_pro")
    from server.config import load_settings

    s = load_settings(lay.conf)
    assert s.data_dir == tmp_path / "data" and s.pg_bin == lay.pg_bin and s.port == 9000


def test_uninstall_keeps_only_backups_even_if_a_service_step_fails(tmp_path):
    lay = ws.Layout(base=tmp_path / "Publisher Pro", app_dir=tmp_path, pg_bin=tmp_path)
    (lay.base / "data").mkdir(parents=True)
    (lay.base / "data" / "companies.json").write_text("{}")
    (lay.base / "server.conf").write_text("x")
    (lay.base / "backups" / "abc").mkdir(parents=True)
    (lay.base / "backups" / "abc" / "company.ppbackup").write_text("keep me")
    cache = tmp_path / "Users" / "jane" / "AppData" / "Local" / "PublisherPro"
    cache.mkdir(parents=True)
    calls = []

    def boom(_lay):
        calls.append("services")
        raise ws.SetupError("service didn't stop")

    system = ws.System(start_db=lambda l: None, stop_db=lambda l: None, install_api=lambda l: None,
                       remove_services=boom, remove_firewall=lambda: calls.append("firewall"))
    with pytest.raises(ws.SetupError):
        ws.uninstall(lay, system, users_dir=tmp_path / "Users")
    assert calls == ["services", "firewall"] and not cache.exists()
    assert [p.name for p in lay.base.iterdir()] == ["backups"]
    assert (lay.base / "backups" / "abc" / "company.ppbackup").read_text() == "keep me"


PG_BIN = sorted(glob.glob("/usr/lib/postgresql/*/bin"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(not PG_BIN or shutil.which("runuser") is None or os.geteuid() != 0,
                    reason="needs PostgreSQL's programs and root (to run them as the postgres account)")
def test_install_upgrade_and_uninstall_with_a_real_cluster():
    """PostgreSQL refuses to run as root, so the steps run as the postgres account."""
    import tempfile

    work = Path(tempfile.mkdtemp(prefix="pp-winsetup-", dir="/tmp"))
    shutil.chown(work, "postgres")
    port = _free_port()
    script = work / "run.py"
    script.write_text(textwrap.dedent(f'''
        import json, os, subprocess, sys
        sys.path.insert(0, {str(ROOT)!r})
        from pathlib import Path
        from server import windows_setup as ws

        bin_ = Path({PG_BIN[-1]!r})
        lay = ws.Layout(base=Path({str(work)!r}) / "Publisher Pro", app_dir=Path({str(work)!r}), pg_bin=bin_,
                        port={port}, exe="")
        log = lay.base / "pg.log"

        def start(l):
            subprocess.run([l.tool("pg_ctl"), "start", "-D", l.pgdata, "-l", log, "-w"], check=True,
                           capture_output=True)

        def stop(l):
            subprocess.run([l.tool("pg_ctl"), "stop", "-D", l.pgdata, "-m", "fast", "-w"], capture_output=True)

        api = []
        system = ws.System(start_db=start, stop_db=stop, install_api=lambda l: api.append("api"),
                           remove_services=stop)
        out = {{}}
        first = ws.install(lay, system, "0.24.0")
        out["first"] = first
        sec = ws.read_secrets(lay)
        out["secret_keys"] = sorted(sec)
        env = dict(os.environ, PGPASSWORD=sec["app"])
        q = lambda sql: subprocess.run([lay.tool("psql"), "-XtAc", sql, "-h", "127.0.0.1", "-p", "{port}",
                                         "-U", "publisher-pro", "publisher_pro"], env=env, capture_output=True,
                                        text=True).stdout.strip()
        out["tables"] = int(q("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))
        out["version_table"] = q("SELECT version_num FROM alembic_version")
        bad = subprocess.run([lay.tool("psql"), "-XtAc", "SELECT 1", "-h", "127.0.0.1", "-p", "{port}",
                              "-U", "publisher-pro", "publisher_pro"], env=dict(os.environ, PGPASSWORD="wrong"),
                             capture_output=True, text=True)
        out["wrong_password_refused"] = bad.returncode != 0
        out["listen"] = "listen_addresses = '127.0.0.1'" in (lay.pgdata / "postgresql.conf").read_text()
        # the app itself can use the settings the installer wrote
        os.environ["PUBLISHER_PRO_CONFIG"] = str(lay.conf)
        from server.config import load_settings
        from server.services import backup
        s = load_settings(lay.conf)
        backup.PG_BIN = s.pg_bin
        manual = backup.create_backup(s.db_url, s.backup_dir)
        out["manual_backup"] = manual.exists()
        stop(lay)
        second = ws.install(lay, system, "0.24.1")        # an upgrade
        out["second"] = second
        out["api_installs"] = len(api)
        out["same_password"] = ws.read_secrets(lay)["app"] == sec["app"]
        stop(lay)
        ws.uninstall(lay, system)
        out["only_backups_left"] = [p.name for p in lay.base.iterdir()] == ["backups"]
        print(json.dumps(out))
    '''))
    env = {"PATH": os.environ["PATH"], "HOME": str(work), "PUBLISHER_PRO_LOG_DIR": ""}
    r = subprocess.run(["runuser", "-u", "postgres", "--", sys.executable, str(script)], capture_output=True,
                       text=True, env=env, cwd=str(work), timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    import json

    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["first"]["cluster_created"] is True and out["first"]["upgraded_from"] is None
    assert out["secret_keys"] == ["app", "superuser", "version"]
    assert out["tables"] > 50 and out["version_table"] and out["wrong_password_refused"] and out["listen"]
    assert out["manual_backup"]
    assert out["second"]["cluster_created"] is False and out["second"]["upgraded_from"] == "0.24.0"
    assert len(out["second"]["backups"]) == 1 and "pre-upgrade-0.24.0-to-0.24.1" in out["second"]["backups"][0]
    assert out["api_installs"] == 2 and out["same_password"] and out["only_backups_left"]
    shutil.rmtree(work, ignore_errors=True)
