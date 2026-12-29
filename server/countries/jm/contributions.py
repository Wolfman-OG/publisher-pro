"""NIS, NHT, Education Tax and HEART for one pay period."""

from __future__ import annotations

from decimal import Decimal

from server.countries.base import money


def nis(gross: Decimal, r: dict, periods: int) -> tuple[Decimal, Decimal, Decimal]:
    """(employee, employer, the pay it was worked out on, after the ceiling)."""
    base = min(gross, money(Decimal(r["ceiling_annual"]) / periods))
    return (money(base * Decimal(r["employee"]) / 100), money(base * Decimal(r["employer"]) / 100), base)


def nht(gross: Decimal, r: dict) -> tuple[Decimal, Decimal]:
    return money(gross * Decimal(r["employee"]) / 100), money(gross * Decimal(r["employer"]) / 100)


def education_tax(statutory: Decimal, r: dict) -> tuple[Decimal, Decimal]:
    return money(statutory * Decimal(r["employee"]) / 100), money(statutory * Decimal(r["employer"]) / 100)


def heart(gross: Decimal, r: dict) -> Decimal:
    return money(gross * Decimal(r["employer"]) / 100)
