"""Server settings.

Settings are read, in order of priority, from:
1. Environment variables (PUBLISHER_PRO_DB_URL, PUBLISHER_PRO_HOST, PUBLISHER_PRO_PORT,
   PUBLISHER_PRO_LOG_DIR, PUBLISHER_PRO_LOG_LEVEL, PUBLISHER_PRO_BACKUP_DIR)
2. The config file named by PUBLISHER_PRO_CONFIG, or the default for the operating
   system (/etc/publisher-pro/server.conf; C:\\ProgramData\\Publisher Pro\\server.conf)
3. Built-in defaults (shared/platform_paths.py)
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from shared.platform_paths import defaults

_D = defaults()
DEFAULT_CONFIG_PATH = _D["config"]

# Linux: peer authentication over the local PostgreSQL socket; the service runs as
# the "publisher-pro" system user, which maps to a database role of the same name,
# so no password is stored anywhere. Windows: the installer writes the URL, with a
# random password, into server.conf (readable only by administrators and the service).
DEFAULT_DB_URL = _D["db_url"]


@dataclass
class Settings:
    db_url: str = DEFAULT_DB_URL
    host: str = "127.0.0.1"
    port: int = 8765
    log_dir: Optional[Path] = _D["logs"]
    log_level: str = "INFO"
    backup_dir: Path = _D["backups"]
    data_dir: Path = _D["data"]
    session_hours: int = 12
    max_failed_logins: int = 5
    lockout_minutes: int = 5
    run_scheduler: bool = True
    # Network mode (Company > Network Sharing): other computers connect over TLS.
    network_enabled: bool = False
    network_port: int = 8766
    tls_cert: Path = _D["tls_cert"]
    tls_key: Path = _D["tls_key"]
    pg_bin: Optional[Path] = None          # where pg_dump and pg_restore are (Windows: the bundled PostgreSQL)
    config_file: Optional[Path] = field(default=None)


def load_settings(config_path: Optional[Path] = None) -> Settings:
    settings = Settings()

    path = config_path or Path(os.environ.get("PUBLISHER_PRO_CONFIG", DEFAULT_CONFIG_PATH))
    parser = configparser.ConfigParser(interpolation=None)
    if path.is_file():
        parser.read(path, encoding="utf-8")
        settings.config_file = path
        settings.db_url = parser.get("database", "url", fallback=settings.db_url)
        settings.host = parser.get("server", "host", fallback=settings.host)
        settings.port = parser.getint("server", "port", fallback=settings.port)
        settings.session_hours = parser.getint(
            "security", "session_hours", fallback=settings.session_hours
        )
        settings.max_failed_logins = parser.getint(
            "security", "max_failed_logins", fallback=settings.max_failed_logins
        )
        settings.lockout_minutes = parser.getint(
            "security", "lockout_minutes", fallback=settings.lockout_minutes
        )
        log_dir = parser.get("logging", "dir", fallback=None)
        if log_dir is not None:
            settings.log_dir = Path(log_dir) if log_dir.strip() else None
        settings.log_level = parser.get("logging", "level", fallback=settings.log_level)
        settings.network_enabled = parser.getboolean("network", "enabled", fallback=False)
        settings.network_port = parser.getint("network", "port", fallback=settings.network_port)
        settings.tls_cert = Path(parser.get("network", "cert", fallback=str(settings.tls_cert)))
        settings.tls_key = Path(parser.get("network", "key", fallback=str(settings.tls_key)))
        backup_dir = parser.get("backup", "dir", fallback=None)
        if backup_dir:
            settings.backup_dir = Path(backup_dir)
        data_dir = parser.get("data", "dir", fallback=None)
        if data_dir:
            settings.data_dir = Path(data_dir)
        pg_bin = parser.get("database", "bin", fallback=None)
        if pg_bin:
            settings.pg_bin = Path(pg_bin)

    env = os.environ
    settings.db_url = env.get("PUBLISHER_PRO_DB_URL", settings.db_url)
    settings.host = env.get("PUBLISHER_PRO_HOST", settings.host)
    settings.port = int(env.get("PUBLISHER_PRO_PORT", settings.port))
    if "PUBLISHER_PRO_LOG_DIR" in env:
        settings.log_dir = Path(env["PUBLISHER_PRO_LOG_DIR"]) if env["PUBLISHER_PRO_LOG_DIR"] else None
    settings.log_level = env.get("PUBLISHER_PRO_LOG_LEVEL", settings.log_level)
    if "PUBLISHER_PRO_DATA_DIR" in env:
        settings.data_dir = Path(env["PUBLISHER_PRO_DATA_DIR"])
    if "PUBLISHER_PRO_BACKUP_DIR" in env:
        settings.backup_dir = Path(env["PUBLISHER_PRO_BACKUP_DIR"])
    return settings
