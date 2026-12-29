"""Dated Jamaican rates: the shipped table (rates.json) plus any rows the
company has added in the app (newer rows, or corrections)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from server.countries import rates as _rates

PATH = str(Path(__file__).with_name("rates.json"))
KINDS = ("paye_threshold", "paye_rates", "nis", "nht", "education_tax", "heart", "minimum_wage")


def shipped() -> dict:
    return _rates.shipped(PATH)


def table(overrides: Optional[list] = None) -> dict[str, list[dict]]:
    return _rates.table(PATH, overrides)


def rates_on(on: date, overrides: Optional[list] = None) -> dict:
    return _rates.rates_on(PATH, on, overrides)
