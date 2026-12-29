"""PAYE income tax for one pay period (see the package docstring for the order)."""

from __future__ import annotations

from decimal import Decimal

from server.countries.base import money


def paye(statutory: Decimal, threshold: Decimal, rates: dict, periods: int) -> tuple[Decimal, Decimal]:
    """Returns (tax, chargeable income). Bands are on statutory income: nothing up to the
    threshold, the basic rate up to the higher-rate point, the higher rate above it."""
    higher_from = money(Decimal(rates["higher_from_annual"]) / periods)
    basic, higher = Decimal(rates["basic"]) / 100, Decimal(rates["higher"]) / 100
    chargeable = max(Decimal("0.00"), statutory - threshold)
    in_basic = max(Decimal("0"), min(statutory, higher_from) - threshold)
    in_higher = max(Decimal("0"), statutory - max(higher_from, threshold))
    return money(in_basic * basic + in_higher * higher), chargeable
