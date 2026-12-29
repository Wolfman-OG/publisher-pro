"""Matching QuickBooks accounts and sales tax codes to this app's.

Accounts with a special job in both programs (receivables, payables,
inventory, GCT, retained earnings, cost of goods sold) are matched to the
app's own. An account with exactly the same name is matched too. Everything
else becomes a new account with QuickBooks' name and, where it's free,
QuickBooks' number. The person importing can change any of it.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.migration.readers.iif import ACCOUNT_TYPES
from server.models import Account, TaxCode

CLEARING_KEY = "qb_clearing"
CLEARING_CODE, CLEARING_NAME = "3999", "QuickBooks Migration Clearing"
BANDS = {"asset": 1000, "liability": 2000, "equity": 3000, "income": 4000, "expense": 6000}


def _special(acc: dict) -> Optional[str]:
    """The app's system account for a QuickBooks account with a special job."""
    name, t, extra = acc["name"].lower(), acc["qb_type"], (acc.get("special") or "")
    if t == "AR":
        return "accounts_receivable"
    if t == "AP":
        return "accounts_payable"
    if extra == "INVENTORYASSET" or (t == "OCASSET" and name == "inventory asset"):
        return "inventory"
    if extra == "SALESTAX" or re.search(r"sales tax payable|gct payable|gct output|output tax", name):
        return "gct_payable"
    if re.search(r"gct input|input tax|gct recoverable|gct receivable", name) and t in ("OCASSET", "OASSET"):
        return "gct_recoverable"
    if extra == "RETEARNINGS" or name == "retained earnings":
        return "retained_earnings"
    if t == "COGS" and name == "cost of goods sold":
        return "cost_of_sales"
    return None


def _type_for(acc: dict) -> tuple[str, str]:
    t, s = ACCOUNT_TYPES.get(acc["qb_type"], ("asset", "current_asset"))
    if acc["qb_type"] == "BANK" and re.search(r"petty cash|cash on hand|cash in hand|\bcash\b(?!.*bank)", acc["name"].lower()):
        s = "cash"
    return t, s


def suggest_accounts(db: Session, qb_accounts: list[dict], balances: dict[str, Any]) -> dict[str, dict]:
    """{QuickBooks full name: {'action': 'map', 'account_id': ...} or {'action': 'create', ...}}"""
    existing = list(db.scalars(select(Account)))
    by_key = {a.system_key: a for a in existing if a.system_key}
    by_name = {a.name.strip().lower(): a for a in existing}
    used = {a.code for a in existing} | {CLEARING_CODE}
    out: dict[str, dict] = {}
    for acc in qb_accounts:
        if not acc.get("posting"):
            continue
        key = _special(acc)
        if key and key in by_key:
            out[acc["name"]] = {"action": "map", "account_id": by_key[key].id, "why": "same job"}
            continue
        flat = acc["name"].replace(":", " - ")
        same = by_name.get(flat.lower())
        t, s = _type_for(acc)
        if same is not None and same.type == t:
            out[acc["name"]] = {"action": "map", "account_id": same.id, "why": "same name"}
            continue
        code = _free_code(acc.get("number"), t, s, used)
        used.add(code)
        out[acc["name"]] = {"action": "create", "code": code, "name": flat[:120], "type": t, "subtype": s,
                            "description": acc.get("description"), "why": "new"}
    return out


def _free_code(number: Optional[str], t: str, s: str, used: set[str]) -> str:
    if number and len(number) <= 20 and number not in used:
        return number
    start = int(number) if number and number.isdigit() else (5000 if s == "cost_of_sales" else BANDS.get(t, 9000))
    n = start + 1
    while str(n) in used:
        n += 1
    return str(n)


def suggest_tax_codes(db: Session, codes: list[str]) -> dict[str, Optional[int]]:
    """QuickBooks sales tax codes ('Tax', 'Non', or your own) -> this app's GCT codes."""
    tc = {t.code: t.id for t in db.scalars(select(TaxCode))}
    out = {}
    for c in codes:
        n = c.strip().lower()
        if re.search(r"zero|^z$|^zr$", n):
            out[c] = tc.get("Z")
        elif re.search(r"^non|exempt|^e$|^ex$|^n$", n):
            out[c] = tc.get("E")
        elif re.search(r"tour", n):
            out[c] = tc.get("TR")
        elif re.search(r"phone|tel", n):
            out[c] = tc.get("T")
        else:
            out[c] = tc.get("S")
    return out


def tax_codes_used(iif: dict) -> list[str]:
    codes = {i.get("tax_code") for i in iif.get("items", [])} | {c.get("tax_code") for c in iif.get("customers", [])}
    codes |= {s["name"] for s in iif.get("sales_tax_codes", [])}
    return sorted(c for c in codes if c)


def defaults(db: Session, data: dict) -> dict:
    """The starting choices for a session's mapping."""
    iif = data.get("iif", {})
    tb = {a["name"]: a["debit"] - a["credit"] for a in data.get("trial_balance", {}).get("accounts", [])}
    return {"accounts": suggest_accounts(db, iif.get("accounts", []), tb),
            "tax_codes": suggest_tax_codes(db, tax_codes_used(iif)),
            "options": {"archive": True, "deactivate_unused": True, "import_inactive": True}}
