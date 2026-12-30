"""Several companies in one install, like QuickBooks company files.

Each company has its own PostgreSQL database: its own books, users, audit log,
settings and backups. The list of companies is a small file in the app's data
folder (/var/lib/publisher-pro/companies.json). The first company, made at
install, always exists and uses the original database; it has the id "main".

Every request says which company it is for (the X-Company header, "main" if
absent), and the server uses that company's database for everything.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from server.db import Database, run_migrations
from server.services import BusinessError, NotFound

log = logging.getLogger(__name__)
MAIN = "main"


@dataclass
class CompanyFile:
    id: str
    name: str
    db_name: str
    url: str
    backup_dir: Path
    created_at: Optional[str] = None
    _db: Optional[Database] = field(default=None, repr=False)

    @property
    def db(self) -> Database:
        if self._db is None:
            self._db = Database(self.url)
        return self._db

    def dispose(self) -> None:
        if self._db is not None:
            self._db.dispose()


class CompanyRegistry:
    def __init__(self, settings, main_database: Optional[Database] = None) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._open: dict[str, CompanyFile] = {}
        main_db_name = make_url(settings.db_url).database
        self._main = CompanyFile(MAIN, "", main_db_name, settings.db_url, settings.backup_dir, _db=main_database)

    # -- the list on disk ------------------------------------------------------
    @property
    def catalog_path(self) -> Path:
        return Path(self.settings.data_dir) / "companies.json"

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            return [c for c in data.get("companies", []) if c.get("id") != MAIN]
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            log.error("Could not read %s: %s", self.catalog_path, exc)
            return []

    def _write(self, entries: list[dict]) -> None:
        self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.catalog_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"companies": entries}, indent=2), encoding="utf-8")
        tmp.replace(self.catalog_path)

    def _url_for(self, db_name: str) -> str:
        return make_url(self.settings.db_url).set(database=db_name).render_as_string(hide_password=False)

    def _file(self, entry: dict) -> CompanyFile:
        cached = self._open.get(entry["id"])
        if cached is not None:
            cached.name = entry["name"]
            return cached
        cf = CompanyFile(entry["id"], entry["name"], entry["db_name"], self._url_for(entry["db_name"]),
                         Path(self.settings.backup_dir) / entry["id"], entry.get("created_at"))
        self._open[cf.id] = cf
        return cf

    # -- lookups -----------------------------------------------------------------
    def main(self) -> CompanyFile:
        self._main.backup_dir = Path(self.settings.backup_dir)  # settings may change (tests)
        return self._main

    def all(self) -> list[CompanyFile]:
        return [self.main()] + [self._file(e) for e in self._read()]

    def get(self, company_id: Optional[str]) -> CompanyFile:
        company_id = (company_id or MAIN).strip().lower()
        if company_id == MAIN:
            return self.main()
        for e in self._read():
            if e["id"] == company_id:
                return self._file(e)
        raise NotFound("Company")

    def names(self) -> list[dict]:
        """For the login screen. The main company's name comes from its database."""
        out = []
        for cf in self.all():
            name = cf.name
            if cf.id == MAIN:
                name = self._company_name(cf) or "Main company"
            out.append({"id": cf.id, "name": name})
        return out

    def _company_name(self, cf: CompanyFile) -> Optional[str]:
        try:
            with cf.db.engine.connect() as conn:
                return conn.execute(text("SELECT name FROM company ORDER BY id LIMIT 1")).scalar()
        except Exception:  # noqa: BLE001 - not set up yet or not reachable
            return None

    # -- create and delete ---------------------------------------------------------
    def create(self, name: str) -> CompanyFile:
        name = name.strip()
        if not name:
            raise BusinessError("Enter the company name")
        with self._lock:
            entries = self._read()
            if any(n["name"].lower() == name.lower() for n in self.names()):
                raise BusinessError(f"There is already a company called {name}")
            slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "company"
            company_id = f"{slug}_{secrets.token_hex(2)}"
            db_name = f"{make_url(self.settings.db_url).database}_{company_id}"
            engine = create_engine(self.settings.db_url, isolation_level="AUTOCOMMIT")
            # PostgreSQL on Windows has no "C.UTF-8" locale; "C" is what the installer's cluster uses.
            locale = "C" if sys.platform == "win32" else "C.UTF-8"
            try:
                with engine.connect() as conn:
                    conn.execute(text(
                        f'CREATE DATABASE "{db_name}" TEMPLATE template0 ENCODING \'UTF8\' '
                        f"LC_COLLATE '{locale}' LC_CTYPE '{locale}'"
                    ))
            except Exception as exc:  # noqa: BLE001
                raise BusinessError(f"The company database could not be created ({exc.__class__.__name__}). "
                                    "Run Publisher Pro's installer again to repair permissions.") from exc
            finally:
                engine.dispose()
            entry = {"id": company_id, "name": name, "db_name": db_name,
                     "created_at": datetime.now(timezone.utc).isoformat()}
            try:
                run_migrations(self._url_for(db_name))  # tables, chart of accounts, GCT codes
            except Exception:
                self._drop(db_name)
                raise
            entries.append(entry)
            self._write(entries)
            log.info("Created company %r (database %s)", name, db_name)
            return self._file(entry)

    def rename(self, company_id: str, name: str) -> None:
        if company_id == MAIN:
            return  # the main company's name lives in its own database
        with self._lock:
            entries = self._read()
            for e in entries:
                if e["id"] == company_id:
                    e["name"] = name
            self._write(entries)

    def delete(self, company_id: str) -> None:
        if company_id == MAIN:
            raise BusinessError("The first company can't be deleted")
        with self._lock:
            cf = self.get(company_id)
            cf.dispose()
            self._open.pop(company_id, None)
            self._drop(cf.db_name)
            self._write([e for e in self._read() if e["id"] != company_id])
            log.warning("Deleted company %r (database %s)", cf.name, cf.db_name)

    def _drop(self, db_name: str) -> None:
        engine = create_engine(self.settings.db_url, isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        finally:
            engine.dispose()

    def dispose_all(self) -> None:
        for cf in [self._main, *self._open.values()]:
            cf.dispose()

