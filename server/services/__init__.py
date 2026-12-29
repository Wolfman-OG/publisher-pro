"""Business rules. Routes call these; these never import FastAPI."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class BusinessError(Exception):
    """A rule was broken. The message is shown to the user as-is (HTTP 400)."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class NotFound(BusinessError):
    def __init__(self, what: str) -> None:
        super().__init__(f"{what} not found", status_code=404)


def money(value: Any) -> Decimal:
    """Round to cents, half up (the usual commercial rounding)."""
    return Decimal(str(value if value is not None else "0")).quantize(CENT, rounding=ROUND_HALF_UP)


def get_or_404(db, model, obj_id: int, what: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound(what)
    return obj
