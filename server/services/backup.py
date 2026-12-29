"""Backup and restore with PostgreSQL's own tools (pg_dump / pg_restore).

Backups are full copies of the company database in PostgreSQL's compressed
"custom" format, kept in the backup folder (/var/backups/publisher-pro).
Before every restore a safety backup of the current data is made, so a
restore can itself be undone.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.engine import make_url

from server.services import BusinessError

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.dump$")
MAGIC = b"PGDMP"
KINDS = ("before-restore", "pre-upgrade", "uploaded", "scheduled", "deleted", "manual")  # every custom-format dump starts with this


def _pg_env(db_url: str) -> dict:
    url = make_url(db_url)
    env = dict(os.environ)
    host = url.query.get("host") or url.host
    if host:
        env["PGHOST"] = host if isinstance(host, str) else host[0]
    if url.port:
        env["PGPORT"] = str(url.port)
    if url.username:
        env["PGUSER"] = url.username
    if url.password:
        env["PGPASSWORD"] = url.password
    env["PGDATABASE"] = url.database or ""
    return env


PG_BIN: Optional[Path] = None   # set from server.conf [database] bin; Windows: the bundled PostgreSQL


def _tool(name: str) -> str:
    from shared.platform_paths import WINDOWS, pg_bin

    for folder in (PG_BIN, pg_bin()):
        if folder:
            exe = Path(folder) / (name + (".exe" if WINDOWS else ""))
            if exe.is_file():
                return str(exe)
    path = shutil.which(name)
    if path is None:
        raise BusinessError(f"The PostgreSQL tool '{name}' is not installed"
                            + ("" if WINDOWS else " (package postgresql-client)"))
    return path


def _run(cmd: list[str], env: dict) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # Windows: no console window flashing up
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600, creationflags=flags)
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip().splitlines()
        raise BusinessError("Backup tool failed: " + (message[-1] if message else f"exit {result.returncode}"))


def check_name(name: str) -> str:
    if not NAME_RE.match(name):
        raise BusinessError("Invalid backup name")
    return name


def create_backup(db_url: str, folder: Path, kind: str = "manual") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"{kind}-{stamp}.dump"
    n = 1
    while path.exists():
        n += 1
        path = folder / f"{kind}-{stamp}-{n}.dump"
    tmp = path.with_suffix(".partial")
    _run([_tool("pg_dump"), "--format=custom", "--no-owner", f"--file={tmp}"], _pg_env(db_url))
    os.chmod(tmp, 0o600)  # contains password hashes
    tmp.rename(path)
    return path


def list_backups(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    out = []
    for p in folder.glob("*.dump"):
        st = p.stat()
        kind = next((k for k in KINDS if p.name.startswith(k + "-")), "manual")
        out.append({"name": p.name, "size": st.st_size, "kind": kind,
                    "created_at": datetime.fromtimestamp(st.st_mtime, timezone.utc)})
    out.sort(key=lambda b: b["created_at"], reverse=True)
    return out


def backup_path(folder: Path, name: str) -> Path:
    path = folder / check_name(name)
    if not path.is_file():
        raise BusinessError("Backup not found", status_code=404)
    return path


def save_upload(folder: Path, filename: str, data: bytes) -> Path:
    if not data.startswith(MAGIC):
        raise BusinessError("That file is not a backup made by this app")
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).stem)[:80] or "upload"
    path = folder / f"uploaded-{datetime.now():%Y%m%d-%H%M%S}-{stem}.dump"
    path.write_bytes(data)
    os.chmod(path, 0o600)
    return path


def _wipe(db_url: str) -> None:
    """Drop every table and function in the company database (all owned by the app's account)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            names = conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars().all()
            for name in names:
                conn.execute(text(f'DROP TABLE IF EXISTS "{name}" CASCADE'))
            # Functions too (the audit log's write protection), so the backup can recreate them.
            functions = conn.execute(text(
                "SELECT p.oid::regprocedure::text FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
            )).scalars().all()
            for signature in functions:
                conn.execute(text(f"DROP FUNCTION IF EXISTS {signature} CASCADE"))
    finally:
        engine.dispose()


def _restore_file(db_url: str, path: Path) -> None:
    env = _pg_env(db_url)
    _wipe(db_url)
    _run([_tool("pg_restore"), "--no-owner", "--single-transaction", "--exit-on-error",
          f"--dbname={env['PGDATABASE']}", str(path)], env)


def restore_backup(db_url: str, folder: Path, name: str, before_restore=None) -> Path:
    """Replace the database contents with a backup, then upgrade it to this app version.
    Returns the safety backup that was made first.

    before_restore: called after the safety backup, to close the app's own
    database connections.
    """
    from server.db import run_migrations

    source = backup_path(folder, name)
    with source.open("rb") as f:
        if f.read(5) != MAGIC:
            raise BusinessError("That file is not a backup made by this app")
    safety = create_backup(db_url, folder, kind="before-restore")
    if before_restore is not None:
        before_restore()
    try:
        _restore_file(db_url, source)
        run_migrations(db_url)  # an older backup is upgraded to the current tables
    except Exception as exc:
        # Put the data back exactly as it was.
        _restore_file(db_url, safety)
        message = exc.message if isinstance(exc, BusinessError) else str(exc)
        raise BusinessError(f"Restore failed and your data was put back as it was. ({message})") from exc
    return safety


def remove_old(folder: Path, kind: str, keep: int) -> None:
    olds = [b for b in list_backups(folder) if b["kind"] == kind][keep:]
    for b in olds:
        (folder / b["name"]).unlink(missing_ok=True)


def latest(folder: Path) -> Optional[dict]:
    items = list_backups(folder)
    return items[0] if items else None
