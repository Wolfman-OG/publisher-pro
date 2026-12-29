"""Automatic daily backups, run by the API service in a background thread.

A backup is due once the day's chosen time has passed and none has been made
today. If the computer was off for longer than a day, a backup is made as soon
as the service starts again. Old automatic backups beyond the number to keep
are deleted; backups made by hand are never deleted automatically.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, time, timedelta
from typing import Optional

from sqlalchemy import select

from server.models import AppSetting
from server.services import audit
from server.services import backup as backup_service

log = logging.getLogger(__name__)
KEY = "backup_schedule"
DEFAULTS = {"enabled": True, "time": "18:00", "keep": 14, "last_run": None, "last_result": None}


def get_schedule(db) -> dict:
    row = db.get(AppSetting, KEY)
    return {**DEFAULTS, **(row.value if row else {})}


def save_schedule(db, values: dict) -> dict:
    row = db.get(AppSetting, KEY)
    merged = {**get_schedule(db), **values}
    if row is None:
        db.add(AppSetting(key=KEY, value=merged))
    else:
        row.value = merged
    db.flush()
    return merged


def _at(schedule: dict) -> time:
    hours, minutes = (int(x) for x in schedule["time"].split(":"))
    return time(hours, minutes)


def next_run(schedule: dict, now: Optional[datetime] = None) -> Optional[datetime]:
    """When the next automatic backup happens (it is due once this time has passed)."""
    if not schedule["enabled"]:
        return None
    now = now or datetime.now().astimezone()
    today_at = datetime.combine(now.date(), _at(schedule), now.tzinfo)
    last = datetime.fromisoformat(schedule["last_run"]).astimezone(now.tzinfo).date() \
        if schedule.get("last_run") else None
    if last == now.date():
        return today_at + timedelta(days=1)       # already done today
    if last is not None and last < now.date() - timedelta(days=1):
        return now                                # a whole day was missed: catch up now
    return today_at


def is_due(schedule: dict, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now().astimezone()
    when = next_run(schedule, now)
    return when is not None and when <= now


def run_if_due(database, settings, now: Optional[datetime] = None) -> Optional[str]:
    """Make the scheduled backup for the first company if it's due."""
    return run_for(database, settings.db_url, settings.backup_dir, now)


def run_for(database, db_url: str, backup_dir, now: Optional[datetime] = None) -> Optional[str]:
    """Make one company's scheduled backup if it's due. Returns the backup's name, or None."""
    now = now or datetime.now().astimezone()
    with database.session_factory() as db:
        schedule = get_schedule(db)
        if not is_due(schedule, now):
            return None
    try:
        path = backup_service.create_backup(db_url, backup_dir, kind="scheduled")
        backup_service.remove_old(backup_dir, "scheduled", keep=int(schedule["keep"]))
        result, name = f"OK: {path.name}", path.name
    except Exception as exc:  # noqa: BLE001 - recorded and retried next time
        log.exception("Scheduled backup failed")
        message = getattr(exc, "message", str(exc))
        result, name = f"Failed: {message}", None
    with database.session_factory() as db:
        save_schedule(db, {"last_run": now.isoformat(), "last_result": result})
        audit.record(db, None, "backup", "backup", None,
                     f"Automatic backup {name}" if name else f"Automatic backup failed: {result[8:]}",
                     username="(automatic)")
        db.commit()
    return name


class BackupScheduler:
    """Checks once a minute in a background thread."""

    def __init__(self, companies, interval: float = 60.0) -> None:
        self.companies = companies
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="backup-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        self._stop.wait(20)  # let the service finish starting
        while not self._stop.is_set():
            from server.services import recurring

            for company in self.companies.all():
                try:
                    recurring.run_for(company.db)
                    run_for(company.db, company.url, company.backup_dir)
                except Exception:  # noqa: BLE001 - never let the thread die
                    log.exception("Backup scheduler check failed for %s", company.id)
            self._stop.wait(self.interval)
