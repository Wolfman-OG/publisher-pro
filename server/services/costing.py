"""Average cost: the value of what's in stock divided by the quantity.

- Stock in (a purchase) adds its quantity and its cost (before GCT); the
  average moves towards the new price.
- Stock out (a sale) takes stock out at the current average cost. Taking out
  everything that's left takes out exactly the value that's left, so no
  rounding cents are stranded.
- Selling more than is on hand is allowed (stock goes negative, costed at the
  last average, or the item's usual cost if it never had one); the next
  purchase brings it back.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CENT = Decimal("0.01")


def money(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def unit_cost(qty: Decimal, value: Decimal, last_average: Decimal, fallback: Decimal) -> Decimal:
    if qty > 0:
        return (value / qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return last_average if last_average > 0 else (fallback or ZERO)


def value_out(qty_on_hand: Decimal, stock_value: Decimal, qty: Decimal, average: Decimal) -> Decimal:
    """Value taken out of stock when qty (> 0) leaves."""
    if qty_on_hand > 0 and qty == qty_on_hand:
        return stock_value
    if qty_on_hand > 0 and qty > qty_on_hand:
        return stock_value + money((qty - qty_on_hand) * average)
    return money(qty * average)
