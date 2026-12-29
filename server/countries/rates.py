"""Dated rate tables shared by every country pack: the shipped table (rates.json
in the pack's folder) plus rows the company has added in the app."""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

OPTIONAL_KINDS = ("minimum_wage",)


@lru_cache(maxsize=None)
def shipped(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def table(path: str, overrides: Optional[list] = None) -> dict[str, list[dict]]:
    """Every row by kind, oldest first; a company row replaces a shipped row with the same date."""
    out = {k: {r["from"]: {**r, "origin": "built in"} for r in rows} for k, rows in shipped(path).items()}
    for o in overrides or []:
        out.setdefault(o["kind"], {})[o["from"]] = {**o["values"], "from": o["from"], "origin": "added in the app",
                                                    "source": o.get("source") or ""}
    return {k: [rows[d] for d in sorted(rows)] for k, rows in out.items()}


def rates_on(path: str, on: date, overrides: Optional[list] = None) -> dict:
    result = {}
    for kind, rows in table(path, overrides).items():
        current = None
        for row in rows:
            if date.fromisoformat(row["from"]) <= on:
                current = row
        if current is None and kind not in OPTIONAL_KINDS:
            raise ValueError(f"No {kind} rate in force on {on}")
        result[kind] = current
    return result
