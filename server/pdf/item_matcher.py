"""Match quote lines to your items (by code, description and price) and
the quote's customer name to your customers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Optional, Sequence

ITEM_THRESHOLD = 0.6
CUSTOMER_THRESHOLD = 0.8
STOP_WORDS = {"the", "a", "an", "of", "and", "for", "with", "x", "ltd", "limited", "co", "company", "inc"}


@dataclass
class Match:
    id: Optional[int]
    score: float
    reason: str  # code | description | name | none


def normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", (text or "").lower()))


def tokens(text: str) -> set[str]:
    return {t for t in normalise(text).split() if t not in STOP_WORDS}


def similarity(a: str, b: str) -> float:
    """0..1: the better of character-sequence similarity and word overlap."""
    na, nb = normalise(a), normalise(b)
    if not na or not nb:
        return 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = tokens(a), tokens(b)
    overlap = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    return max(seq, overlap)


def match_item(code: Optional[str], description: str, unit_price: Optional[Decimal],
               items: Sequence[dict]) -> tuple[Match, list[Match]]:
    """Returns the best match and up to three candidates, best first."""
    if code:
        wanted = code.strip().lower()
        for item in items:
            if item["code"].strip().lower() == wanted:
                m = Match(item["id"], 1.0, "code")
                return m, [m]

    scored = []
    for item in items:
        score = similarity(description, item["name"])
        price = item.get("price")
        if unit_price is not None and price is not None and Decimal(price) > 0:
            if abs(Decimal(price) - unit_price) <= Decimal(price) * Decimal("0.01"):
                score = min(1.0, score + 0.1)  # same price: likely the same item
        scored.append(Match(item["id"], round(score, 3), "description"))
    scored.sort(key=lambda m: m.score, reverse=True)
    candidates = [m for m in scored[:3] if m.score > 0.3]
    if candidates and candidates[0].score >= ITEM_THRESHOLD:
        return candidates[0], candidates
    return Match(None, candidates[0].score if candidates else 0.0, "none"), candidates


def match_customer(name: Optional[str], customers: Sequence[dict]) -> Match:
    if not name:
        return Match(None, 0.0, "none")
    best = Match(None, 0.0, "none")
    for c in customers:
        score = 1.0 if normalise(c["name"]) == normalise(name) else similarity(name, c["name"])
        if score > best.score:
            best = Match(c["id"], round(score, 3), "name")
    if best.score < CUSTOMER_THRESHOLD:
        return Match(None, best.score, "none")
    return best
