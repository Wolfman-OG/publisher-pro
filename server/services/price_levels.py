"""Price levels: a customer can get a set percentage off (or on) every item,
with fixed prices for particular items."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Customer, Item, PriceLevel, PriceLevelItem


def price_for(db: Session, item: Item, level: Optional[PriceLevel]) -> Decimal:
    if level is None or not level.is_active:
        return Decimal(item.price)
    fixed = db.scalar(select(PriceLevelItem.price).where(PriceLevelItem.price_level_id == level.id,
                                                         PriceLevelItem.item_id == item.id))
    if fixed is not None:
        return Decimal(fixed)
    return (Decimal(item.price) * (100 + Decimal(level.percent)) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def prices_for_customer(db: Session, customer: Customer) -> dict[int, Decimal]:
    level = db.get(PriceLevel, customer.price_level_id) if customer.price_level_id else None
    return {i.id: price_for(db, i, level) for i in db.scalars(select(Item).where(Item.is_active.is_(True)))}
