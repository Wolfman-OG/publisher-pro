"""Database connection and upgrades."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

log = logging.getLogger(__name__)

_SERVER_DIR = Path(__file__).resolve().parent
MIGRATIONS_ENV_DIR = _SERVER_DIR / "migrations_env"
MIGRATIONS_DIR = _SERVER_DIR / "migrations"


class Database:
    def __init__(self, url: str, echo: bool = False) -> None:
        self.url = url
        self.engine: Engine = create_engine(url, echo=echo, pool_pre_ping=True)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def session(self) -> Iterator[Session]:
        """FastAPI dependency: one database session per request."""
        db = self.session_factory()
        try:
            yield db
        finally:
            db.close()

    def ping(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception as exc:  # noqa: BLE001 - report any connection failure
            log.warning("Database ping failed: %s", exc)
            return False

    def dispose(self) -> None:
        self.engine.dispose()


def alembic_config(url: str):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_ENV_DIR))
    cfg.set_main_option("version_locations", str(MIGRATIONS_DIR))
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def run_migrations(url: str, target: str = "head") -> None:
    """Upgrade the database to the latest version (safe to run repeatedly)."""
    from alembic import command

    log.info("Upgrading database to %s", target)
    command.upgrade(alembic_config(url), target)


def current_revision(url: str) -> Optional[str]:
    from alembic.runtime.migration import MigrationContext

    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def head_revision(url: str) -> Optional[str]:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(alembic_config(url)).get_current_head()
