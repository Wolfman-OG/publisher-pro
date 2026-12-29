"""Stage 15c: industry setups. A ready start for a kind of business, added on top of the country's
chart of accounts and tax codes: extra accounts, example items and custom fields, with tips on the
parts of the app that kind of business uses. Applying one only adds what isn't there yet (matched by
account code, item code, or custom field name); nothing is renamed or removed, so it can be applied
when the company is made or later, and more than one can be applied."""

from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, Company, CustomField, Item, TaxCode, User
from server.services import BusinessError, audit

FOLDER = Path(__file__).resolve().parents[1] / "seed" / "industries"


@lru_cache(maxsize=1)
def _all() -> dict[str, dict]:
    out = {}
    for f in FOLDER.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        out[d["code"]] = d
    return out


def all_industries() -> list[dict]:
    return sorted(_all().values(), key=lambda d: (d.get("order", 99), d["name"]))


def get(code: Optional[str]) -> dict:
    d = _all().get((code or "").strip().lower())
    if d is None:
        raise BusinessError("Choose one of the industries in the list")
    return d


def summary(d: dict) -> dict:
    return {"code": d["code"], "name": d["name"], "description": d["description"],
            "accounts": len(d["accounts"]), "items": len(d["items"]), "custom_fields": len(d["custom_fields"])}


def apply(db: Session, code: str, user: Optional[User], examples: bool = True) -> dict:
    """Add what the industry setup has and the company hasn't. Returns what was added and skipped."""
    from server.routes.items import _apply as apply_item
    from shared.schemas import ItemIn

    d = get(code)
    added = {"accounts": [], "items": [], "custom_fields": []}
    skipped = []
    accounts = {a.code: a for a in db.scalars(select(Account))}
    for a in d["accounts"]:
        have = accounts.get(a["code"])
        if have is not None:
            if have.name.lower() != a["name"].lower():
                skipped.append(f"Account {a['code']} is already {have.name}, so {a['name']} wasn't added")
            continue
        acc = Account(code=a["code"], name=a["name"], type=a["type"], subtype=a["subtype"],
                      description=a.get("description"), is_active=True)
        db.add(acc)
        accounts[acc.code] = acc
        added["accounts"].append(f"{a['code']} {a['name']}")
    db.flush()
    if examples:
        taxes = {t.code: t for t in db.scalars(select(TaxCode))}
        for it in d["items"]:
            if db.scalar(select(Item).where(func.lower(Item.code) == it["code"].lower())):
                skipped.append(f"Item {it['code']} is already in the item list")
                continue
            tax = taxes.get(it.get("tax_code", "S")) or taxes.get("S")
            income = accounts.get(it["income_account"])
            expense = accounts.get(it.get("expense_account")) if it.get("expense_account") else None
            payload = ItemIn(code=it["code"], name=it["name"], kind=it["kind"], unit=it.get("unit", "each"),
                             price=Decimal("0"), income_account_id=income.id if income else None,
                             tax_code_id=tax.id if tax else None, track_stock=bool(it.get("track_stock")),
                             expense_account_id=expense.id if expense else None,
                             reorder_point=Decimal(it["reorder_point"]) if it.get("reorder_point") else None)
            item = Item()
            apply_item(db, item, payload)
            db.add(item)
            db.flush()
            added["items"].append(f"{it['code']} {it['name']}")
    fields = {(f.applies_to, f.name.lower()) for f in db.scalars(select(CustomField))}
    position = db.scalar(select(func.coalesce(func.max(CustomField.position), 0))) or 0
    for f in d["custom_fields"]:
        if (f["applies_to"], f["name"].lower()) in fields:
            continue
        position += 1
        db.add(CustomField(applies_to=f["applies_to"], name=f["name"], kind=f["kind"], choices=f.get("choices", []),
                           position=position, is_active=True))
        added["custom_fields"].append(f"{f['applies_to']}: {f['name']}")
    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    if company is not None and (d["code"] != "general" or not company.industry):
        company.industry = d["code"]
    db.flush()
    audit.record(db, user, "update", "company", company.id if company else None,
                 f"Industry setup: {d['name']} (added {len(added['accounts'])} accounts, {len(added['items'])} "
                 f"items, {len(added['custom_fields'])} custom fields)", {"industry": d["code"], **{
                     k: len(v) for k, v in added.items()}}, username=None if user else "(setup)")
    return {"industry": d["code"], "name": d["name"], "added": added, "skipped": skipped, "tips": d["tips"]}
