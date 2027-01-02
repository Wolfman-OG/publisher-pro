"""Setting Publisher Pro up on Windows, and taking it away again.

setup.exe (Inno Setup) copies the programs to C:\\Program Files\\Publisher Pro and runs

    server\\publisher-pro-server.exe install-windows     after installing or upgrading
    server\\publisher-pro-server.exe uninstall-windows   before removing

so the work is done by this tested Python code rather than by installer scripts:

install:
 1. C:\\ProgramData\\Publisher Pro with data, backups, logs and tls folders; only
    Administrators and the services can read it.
 2. A private PostgreSQL cluster (the bundled PostgreSQL in ...\\pgsql) in
    ProgramData\\Publisher Pro\\pgdata, listening only on 127.0.0.1 port 5433, with
    password logins (scram-sha-256). It runs as the "PublisherProDB" service.
 3. The "publisher-pro" database account (random password) and the publisher_pro database.
 4. server.conf with the database address, the folders and the PostgreSQL tools.
 5. On an upgrade, a backup of every company before the database tables are upgraded.
 6. The API as the "PublisherProAPI" service (WinSW), started automatically.

uninstall (removing the app deletes everything, as on Linux):
 the services stopped and removed, the firewall rule removed, and the whole
 ProgramData\\Publisher Pro folder (databases, logs, settings) deleted; backups are kept.

The Windows-only steps (services, permissions, firewall) go through `system`, so
everything else is tested on Linux with Linux's PostgreSQL programs.
"""

from __future__ import annotations

import configparser
import logging
import os
import secrets
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

log = logging.getLogger("server.windows_setup")

PORT = 5433
APP_ROLE = "publisher-pro"
APP_DB = "publisher_pro"
DB_SERVICE = "PublisherProDB"
API_SERVICE = "PublisherProAPI"
FIREWALL_RULE = "Publisher Pro network sharing"


def _flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(cmd: list, check: bool = True, env: Optional[dict] = None, input: Optional[str] = None) -> subprocess.CompletedProcess:
    log.info("run: %s", " ".join(str(c) for c in cmd))
    result = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=env, input=input,
                            creationflags=_flags())
    if check and result.returncode != 0:
        raise SetupError(f"{Path(str(cmd[0])).name} failed: {(result.stderr or result.stdout).strip()[-500:]}")
    return result


class SetupError(RuntimeError):
    pass


@dataclass
class Layout:
    base: Path                       # C:\ProgramData\Publisher Pro
    app_dir: Path                    # C:\Program Files\Publisher Pro
    pg_bin: Path                     # ...\pgsql\bin
    port: int = PORT
    exe: str = ".exe" if sys.platform == "win32" else ""

    @property
    def pgdata(self) -> Path:
        return self.base / "pgdata"

    @property
    def conf(self) -> Path:
        return self.base / "server.conf"

    @property
    def secrets_file(self) -> Path:
        return self.base / "data" / "database.secret"

    def tool(self, name: str) -> Path:
        return self.pg_bin / f"{name}{self.exe}"


@dataclass
class System:
    """The Windows-only steps. Tests replace these with fakes or Linux stand-ins."""
    start_db: Callable[[Layout], None]
    stop_db: Callable[[Layout], None]
    install_api: Callable[[Layout], None]
    remove_services: Callable[[Layout], None]
    restrict: Callable[[Path], None] = field(default=lambda p: None)
    remove_firewall: Callable[[], None] = field(default=lambda: None)
    allow_me: Callable[[Path], None] = field(default=lambda p: None)
    disallow_me: Callable[[Path], None] = field(default=lambda p: None)


# -- the Windows implementation ----------------------------------------------------------------------

def _sc(*args, check=False):
    return run(["sc.exe", *args], check=check)


def _wait_status(service: str, want: str, seconds: int = 60) -> None:
    for _ in range(seconds * 2):
        out = _sc("query", service).stdout
        if want in out:
            return
        time.sleep(0.5)
    raise SetupError(f"The {service} service didn't reach {want}")


def win_start_db(lay: Layout) -> None:
    if _sc("query", DB_SERVICE).returncode == 1060:      # 1060: the service doesn't exist yet
        run([lay.tool("pg_ctl"), "register", "-N", DB_SERVICE, "-D", lay.pgdata, "-S", "auto",
             "-U", "NT AUTHORITY\\NetworkService", "-w"])
        _sc("description", DB_SERVICE, "Database for Publisher Pro")
    if "RUNNING" not in _sc("query", DB_SERVICE).stdout:
        _sc("start", DB_SERVICE, check=False)
        _wait_status(DB_SERVICE, "RUNNING")


def win_stop_db(lay: Layout) -> None:
    if "RUNNING" in _sc("query", DB_SERVICE).stdout:
        _sc("stop", DB_SERVICE)
        _wait_status(DB_SERVICE, "STOPPED")


def win_install_api(lay: Layout) -> None:
    winsw = lay.app_dir / f"{API_SERVICE}.exe"
    if _sc("query", API_SERVICE).returncode == 1060:      # not installed yet
        run([winsw, "install"])
    else:
        run([winsw, "stop"], check=False)
        run([winsw, "refresh"], check=False)
    run([winsw, "start"])


def win_remove_services(lay: Layout) -> None:
    winsw = lay.app_dir / f"{API_SERVICE}.exe"
    if winsw.exists():
        run([winsw, "stop"], check=False)
        run([winsw, "uninstall"], check=False)
    else:
        _sc("stop", API_SERVICE)
        _sc("delete", API_SERVICE)
    try:
        win_stop_db(lay)
    except SetupError as exc:    # slow to stop: its data is being deleted anyway, so end it
        log.warning("%s; ending its processes", exc)
        run(["taskkill", "/F", "/T", "/FI", f"SERVICES eq {DB_SERVICE}"], check=False)
    if lay.tool("pg_ctl").exists():
        run([lay.tool("pg_ctl"), "unregister", "-N", DB_SERVICE], check=False)
    if _sc("query", DB_SERVICE).returncode != 1060:      # still registered: remove it directly
        r = _sc("delete", DB_SERVICE)
        log.info("sc delete %s: %s %s", DB_SERVICE, r.returncode, r.stdout.strip())


def win_restrict(path: Path) -> None:
    """Only Administrators, SYSTEM and the services (NetworkService, LocalService) may read it."""
    # Set the folder itself, then make everything inside inherit from it. (With /T, the folder-only
    # (OI)(CI) grants leave existing files with no permissions at all.)
    run(["icacls", path, "/inheritance:r", "/grant:r", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F",
         "*S-1-5-20:(OI)(CI)M", "*S-1-5-19:(OI)(CI)M", "/C", "/Q"], check=False)
    if any(Path(path).iterdir()):
        run(["icacls", Path(path) / "*", "/reset", "/T", "/C", "/Q"], check=False)


def _my_sid() -> str:
    # whoami prints: "COMPUTER\\user","S-1-5-21-..."
    return run(["whoami", "/user", "/fo", "csv", "/nh"]).stdout.strip().split(",")[-1].strip('"')


def win_allow_me(path: Path) -> None:
    """initdb gives up its administrator rights while it runs, so the installing user
    needs their own access to the data folder for that step."""
    run(["icacls", path, "/grant", f"*{_my_sid()}:(OI)(CI)F", "/C", "/Q"])


def win_disallow_me(path: Path) -> None:
    sid = _my_sid()
    if sid != "S-1-5-18":  # SYSTEM keeps its access
        run(["icacls", path, "/remove:g", f"*{sid}", "/C", "/Q"], check=False)


def win_remove_firewall() -> None:
    run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"], check=False)


WINDOWS = System(win_start_db, win_stop_db, win_install_api, win_remove_services, win_restrict, win_remove_firewall,
                 win_allow_me, win_disallow_me)


# -- the steps ------------------------------------------------------------------------------------

def read_secrets(lay: Layout) -> dict:
    out = {}
    if lay.secrets_file.exists():
        for line in lay.secrets_file.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def write_secrets(lay: Layout, values: dict) -> None:
    lay.secrets_file.parent.mkdir(parents=True, exist_ok=True)
    lay.secrets_file.write_text("".join(f"{k} = {v}\n" for k, v in values.items()))
    try:
        os.chmod(lay.secrets_file, 0o600)
    except OSError:
        pass


def make_folders(lay: Layout, system: System) -> None:
    for sub in ("data", "backups", "logs", "tls"):
        (lay.base / sub).mkdir(parents=True, exist_ok=True)
    system.restrict(lay.base)


def init_cluster(lay: Layout, superuser_password: str) -> bool:
    """A new database cluster, unless one is already there. True if it was made."""
    if (lay.pgdata / "PG_VERSION").exists():
        return False
    lay.pgdata.parent.mkdir(parents=True, exist_ok=True)
    pwfile = lay.base / "data" / ".pw"
    pwfile.write_text(superuser_password + "\n")
    try:
        run([lay.tool("initdb"), "-D", lay.pgdata, "-U", "postgres", "--pwfile", pwfile, "-E", "UTF8",
             "--auth=scram-sha-256", "--locale=C", "--no-instructions"])
    finally:
        pwfile.unlink(missing_ok=True)
    with (lay.pgdata / "postgresql.conf").open("a", encoding="utf-8") as f:
        f.write(f"\n# Publisher Pro\nlisten_addresses = '127.0.0.1'\nport = {lay.port}\n")
    (lay.pgdata / "pg_hba.conf").write_text(
        "# Publisher Pro: password logins from this computer only\n"
        "host all all 127.0.0.1/32 scram-sha-256\n"
        "host all all ::1/128 scram-sha-256\n")
    return True


def _admin_env(lay: Layout, superuser_password: str) -> dict:
    env = dict(os.environ)
    env.update(PGHOST="127.0.0.1", PGPORT=str(lay.port), PGUSER="postgres", PGPASSWORD=superuser_password,
               PGDATABASE="postgres")
    return env


def wait_ready(lay: Layout, superuser_password: str, seconds: int = 60) -> None:
    for _ in range(seconds * 2):
        r = run([lay.tool("psql"), "-XtAc", "SELECT 1"], check=False, env=_admin_env(lay, superuser_password))
        if r.returncode == 0:
            return
        time.sleep(0.5)
    raise SetupError("PostgreSQL didn't start")


def _psql(lay: Layout, pw: str, sql: str) -> str:
    return run([lay.tool("psql"), "-XtAc", sql], env=_admin_env(lay, pw)).stdout.strip()


def ensure_role_and_database(lay: Layout, superuser_password: str, app_password: str) -> None:
    pw_sql = app_password.replace("'", "''")
    if _psql(lay, superuser_password, f"SELECT 1 FROM pg_roles WHERE rolname='{APP_ROLE}'") != "1":
        _psql(lay, superuser_password, f"CREATE ROLE \"{APP_ROLE}\" LOGIN CREATEDB PASSWORD '{pw_sql}'")
    else:
        _psql(lay, superuser_password, f"ALTER ROLE \"{APP_ROLE}\" LOGIN CREATEDB PASSWORD '{pw_sql}'")
    if _psql(lay, superuser_password, f"SELECT 1 FROM pg_database WHERE datname='{APP_DB}'") != "1":
        run([lay.tool("createdb"), "--owner", APP_ROLE, "--encoding", "UTF8", "--template", "template0",
             APP_DB], env=_admin_env(lay, superuser_password))


def db_url(lay: Layout, app_password: str, database: str = APP_DB) -> str:
    return f"postgresql+psycopg://{APP_ROLE}:{quote(app_password, safe='')}@127.0.0.1:{lay.port}/{database}"


def write_config(lay: Layout, app_password: str) -> None:
    """server.conf: created the first time; on upgrades only the database line and the
    folders are refreshed, so the user's own changes (network sharing, ports) stay."""
    cp = configparser.ConfigParser(interpolation=None)
    if lay.conf.exists():
        cp.read(lay.conf, encoding="utf-8")
    for section in ("database", "server", "security", "logging", "backup", "data", "network"):
        if not cp.has_section(section):
            cp.add_section(section)
    cp["database"]["url"] = db_url(lay, app_password)
    cp["database"]["bin"] = str(lay.pg_bin)
    cp["server"].setdefault("host", "127.0.0.1")
    cp["server"].setdefault("port", "8765")
    cp["security"].setdefault("session_hours", "12")
    cp["security"].setdefault("max_failed_logins", "5")
    cp["security"].setdefault("lockout_minutes", "5")
    cp["logging"]["dir"] = str(lay.base / "logs")
    cp["logging"].setdefault("level", "INFO")
    cp["backup"]["dir"] = str(lay.base / "backups")
    cp["data"]["dir"] = str(lay.base / "data")
    cp["network"].setdefault("enabled", "false")
    cp["network"].setdefault("port", "8766")
    cp["network"]["cert"] = str(lay.base / "tls" / "server.crt")
    cp["network"]["key"] = str(lay.base / "tls" / "server.key")
    with lay.conf.open("w", encoding="utf-8") as f:
        f.write("# Publisher Pro server settings (written by the installer; your changes to\n"
                "# [server] and [network] are kept on upgrades).\n")
        cp.write(f)


def backup_companies(lay: Layout, app_password: str, old_version: str, new_version: str) -> list[Path]:
    """Before an upgrade: a backup of every company that has tables."""
    from server.config import load_settings
    from server.services.companies import CompanyRegistry

    settings = load_settings(lay.conf)
    made = []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    env = dict(os.environ, PGPASSWORD=app_password)
    for cf in CompanyRegistry(settings).all():
        folder = Path(cf.backup_dir)
        folder.mkdir(parents=True, exist_ok=True)
        has = run([lay.tool("psql"), "-XtAc", "SELECT count(*) FROM pg_tables WHERE schemaname='public'",
                   "-h", "127.0.0.1", "-p", str(lay.port), "-U", APP_ROLE, cf.db_name], check=False, env=env)
        if has.returncode != 0 or not has.stdout.strip().isdigit() or int(has.stdout.strip()) == 0:
            continue
        out = folder / f"pre-upgrade-{old_version}-to-{new_version}-{stamp}.dump"
        run([lay.tool("pg_dump"), "--format=custom", f"--file={out}", "-h", "127.0.0.1", "-p", str(lay.port),
             "-U", APP_ROLE, cf.db_name], env=env)
        made.append(out)
        olds = sorted(folder.glob("pre-upgrade-*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in olds[10:]:
            p.unlink(missing_ok=True)
    return made


def migrate(lay: Layout) -> None:
    from server.config import load_settings
    from server.db import run_migrations
    from server.services.companies import CompanyRegistry

    for cf in CompanyRegistry(load_settings(lay.conf)).all():
        run_migrations(cf.url)


def install(lay: Layout, system: System, new_version: str) -> dict:
    """Install or upgrade. Returns what was done, for the installer's log."""
    done: dict = {"version": new_version}
    make_folders(lay, system)
    sec = read_secrets(lay)
    old_version = sec.get("version", "")
    if "superuser" not in sec:
        sec["superuser"] = secrets.token_urlsafe(24)
    if "app" not in sec:
        sec["app"] = secrets.token_urlsafe(24)
    write_secrets(lay, sec)   # saved before anything uses them, so a failed install can be retried
    system.allow_me(lay.base)
    try:
        done["cluster_created"] = init_cluster(lay, sec["superuser"])
    finally:
        system.disallow_me(lay.base)
    system.start_db(lay)
    wait_ready(lay, sec["superuser"])
    ensure_role_and_database(lay, sec["superuser"], sec["app"])
    write_config(lay, sec["app"])
    if old_version and old_version != new_version:
        done["backups"] = [str(p) for p in backup_companies(lay, sec["app"], old_version, new_version)]
    os.environ["PUBLISHER_PRO_CONFIG"] = str(lay.conf)
    migrate(lay)
    sec["version"] = new_version
    write_secrets(lay, sec)
    system.install_api(lay)
    system.restrict(lay.base)
    done["upgraded_from"] = old_version or None
    return done


def uninstall(lay: Layout, system: System, users_dir: Optional[Path] = None) -> None:
    """Remove the services, the firewall rule, the company data, logs and settings. Backups are kept.

    users_dir (C:\\Users) also removes each person's client logs and print cache."""
    try:
        system.remove_services(lay)
    finally:
        system.remove_firewall()
        for _ in range(10):    # the database service may take a moment to let go of its files
            if _remove_all_but_backups(lay.base):
                break
            time.sleep(1)
        if users_dir and users_dir.is_dir():
            for person in users_dir.iterdir():
                shutil.rmtree(person / "AppData" / "Local" / "PublisherPro", ignore_errors=True)


def _remove_all_but_backups(base: Path) -> bool:
    """True once nothing but backups is left (and the folder itself is gone if there are none)."""
    if not base.exists():
        return True
    backups = base / "backups"
    keep = backups.is_dir() and any(p.is_file() for p in backups.rglob("*"))
    left = False
    for item in list(base.iterdir()):
        if keep and item == backups:
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item, ignore_errors=True)
        else:
            try:
                item.unlink()
            except OSError:
                pass
        left = left or item.exists()
    if not keep and not left:
        try:
            base.rmdir()
        except OSError:
            return False
    return not left


def layout_from_args(base: Optional[str], app_dir: Optional[str]) -> Layout:
    from shared.platform_paths import install_dir, windows_base

    app = Path(app_dir) if app_dir else install_dir()
    return Layout(base=Path(base) if base else windows_base(), app_dir=app, pg_bin=app / "pgsql" / "bin")
