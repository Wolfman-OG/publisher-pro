"""Where Publisher Pro keeps its files on each operating system.

Linux (the .deb):                         Windows (setup.exe):
  settings  /etc/publisher-pro              C:\\ProgramData\\Publisher Pro\\server.conf
  data      /var/lib/publisher-pro          C:\\ProgramData\\Publisher Pro\\data
  backups   /var/backups/publisher-pro      C:\\ProgramData\\Publisher Pro\\backups
  logs      /var/log/publisher-pro          C:\\ProgramData\\Publisher Pro\\logs
  database  PostgreSQL over its socket,     the bundled PostgreSQL, as the
            peer login as publisher-pro     "PublisherProDB" service on port 5433,
                                            with a password set by the installer
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
API_SERVICE = "PublisherProAPI" if WINDOWS else "publisher-pro-api.service"
DB_SERVICE = "PublisherProDB"


def windows_base() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Publisher Pro"


def install_dir() -> Path:
    """Where the programs are: next to the running .exe when frozen (PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent   # ...\Publisher Pro\server\x.exe -> ...\Publisher Pro
    return Path(r"C:\Program Files\Publisher Pro") if WINDOWS else Path("/opt/publisher-pro")


def defaults(windows: bool = WINDOWS) -> dict:
    if windows:
        base = windows_base()
        return {"config": base / "server.conf", "data": base / "data", "backups": base / "backups",
                "logs": base / "logs", "tls_cert": base / "tls" / "server.crt", "tls_key": base / "tls" / "server.key",
                "db_url": "postgresql+psycopg://publisher-pro@127.0.0.1:5433/publisher_pro"}
    return {"config": Path("/etc/publisher-pro/server.conf"), "data": Path("/var/lib/publisher-pro"),
            "backups": Path("/var/backups/publisher-pro"), "logs": Path("/var/log/publisher-pro"),
            "tls_cert": Path("/etc/publisher-pro/tls/server.crt"), "tls_key": Path("/etc/publisher-pro/tls/server.key"),
            "db_url": "postgresql+psycopg://publisher-pro@/publisher_pro?host=/var/run/postgresql"}


def pg_bin() -> Path | None:
    """The bundled PostgreSQL programs on Windows (pg_dump, pg_restore, psql)."""
    if not WINDOWS:
        return None
    for candidate in (install_dir() / "pgsql" / "bin", Path(r"C:\Program Files\Publisher Pro\pgsql\bin")):
        if candidate.is_dir():
            return candidate
    return None
