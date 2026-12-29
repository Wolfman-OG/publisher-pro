"""Jamaica's names for the payroll return figures (kept for older imports).
The figures themselves are worked out in server/payroll/returns.py for any country."""

from __future__ import annotations

from server.payroll.returns import employee_year, month_bounds, monthly, runs_between  # noqa: F401

KEYS = ("paye", "nis", "nht", "education_tax", "heart")
LABELS = {"paye": "PAYE income tax", "nis": "NIS", "nht": "NHT", "education_tax": "Education Tax",
          "heart": "HEART/NSTA"}


def s01(db, period: str) -> dict:
    return monthly(db, period)
