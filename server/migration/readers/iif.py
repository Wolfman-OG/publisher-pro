"""QuickBooks Desktop IIF list exports (File > Utilities > Export > Lists to IIF Files).

An IIF file is tab-separated text. A line starting with '!' names the columns
of the records that follow it ('!ACCNT', then 'ACCNT' lines). One file can hold
several lists. Values may be wrapped in double quotes.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, Optional

from server.migration.readers.common import ReadError, amount, clean_name, decode, leaf, qty

# QuickBooks account types (ACCNTTYPE) -> this app's type and subtype.
ACCOUNT_TYPES = {
    "BANK": ("asset", "bank"),
    "AR": ("asset", "accounts_receivable"),
    "OCASSET": ("asset", "current_asset"),
    "FIXASSET": ("asset", "fixed_asset"),
    "OASSET": ("asset", "current_asset"),
    "AP": ("liability", "accounts_payable"),
    "CCARD": ("liability", "current_liability"),
    "OCLIAB": ("liability", "current_liability"),
    "LTLIAB": ("liability", "long_term_liability"),
    "EQUITY": ("equity", "equity"),
    "INC": ("income", "income"),
    "EXINC": ("income", "other_income"),
    "COGS": ("expense", "cost_of_sales"),
    "EXP": ("expense", "expense"),
    "EXEXP": ("expense", "other_expense"),
}
TYPE_LABELS = {
    "BANK": "Bank", "AR": "Accounts Receivable", "OCASSET": "Other Current Asset", "FIXASSET": "Fixed Asset",
    "OASSET": "Other Asset", "AP": "Accounts Payable", "CCARD": "Credit Card", "OCLIAB": "Other Current Liability",
    "LTLIAB": "Long Term Liability", "EQUITY": "Equity", "INC": "Income", "EXINC": "Other Income",
    "COGS": "Cost of Goods Sold", "EXP": "Expense", "EXEXP": "Other Expense", "NONPOSTING": "Non-Posting",
}

# QuickBooks item types (INVITEMTYPE). Only these become items here.
ITEM_KINDS = {
    "INVENTORY": ("product", True), "INVENTORYASSEMBLY": ("product", True), "ASSEMBLY": ("product", True),
    "PART": ("product", False), "NONINVENTORY": ("product", False), "NON-INVENTORY": ("product", False),
    "SERV": ("service", False), "SERVICE": ("service", False), "OTHC": ("service", False),
    "OTHERCHARGE": ("service", False),
}
ITEM_SKIPPED = {
    "COMPTAX": "sales tax item", "STAX": "sales tax item", "GRP": "group", "GROUP": "group",
    "SUBT": "subtotal", "SUBTOTAL": "subtotal", "DISC": "discount", "DISCOUNT": "discount",
    "PMT": "payment", "PAYMENT": "payment", "STAXGRP": "sales tax group", "COMPTAXGRP": "sales tax group",
}

TRN = re.compile(r"^\d{3}-?\d{3}-?\d{3}$")


def parse(data: bytes) -> dict[str, list[dict]]:
    """{'ACCNT': [{'NAME': ..., ...}, ...], 'CUST': [...], ...}"""
    text = decode(data)
    lists: dict[str, list[dict]] = {}
    headers: dict[str, list[str]] = {}
    for n, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        cells = [_unquote(c) for c in raw.rstrip("\r\n").split("\t")]
        key = cells[0].strip()
        if key.startswith("!"):
            headers[key[1:].upper()] = [c.strip().upper() for c in cells]
            continue
        kind = key.upper()
        if kind in ("HDR", "ENDTRNS"):
            continue
        cols = headers.get(kind)
        if cols is None:
            raise ReadError(f"Line {n}: a {kind} record comes before its !{kind} heading line. "
                            "Is this an IIF file exported from QuickBooks?")
        record = {cols[i]: cells[i].strip() for i in range(1, min(len(cols), len(cells))) if cols[i]}
        lists.setdefault(kind, []).append(record)
    if not lists:
        raise ReadError("No lists were found in this IIF file")
    return lists


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        v = v[1:-1].replace('""', '"')
    return v


def looks_like_iif(data: bytes) -> bool:
    head = decode(data[:4000]).lstrip()
    return head.startswith("!") and "\t" in head.split("\n", 1)[0]


# -- turning records into plain data -----------------------------------------------------------

def _yes(v: Optional[str]) -> bool:
    return (v or "").strip().upper() in ("Y", "YES", "TRUE", "1")


def _address(r: dict, prefix: str) -> Optional[str]:
    lines = [r.get(f"{prefix}{i}", "").strip() for i in range(1, 6)]
    return "\n".join(l for l in lines if l) or None


def terms_days(name: Optional[str], terms: dict[str, int]) -> Optional[int]:
    """'Net 30' -> 30, 'Due on receipt' -> 0, or the days of a terms record."""
    if not name:
        return None
    if name in terms:
        return terms[name]
    if "receipt" in name.lower():
        return 0
    m = re.search(r"(\d+)", name)
    return int(m.group(1)) if m else None


def accounts(lists: dict) -> list[dict]:
    out = []
    for r in lists.get("ACCNT", []):
        full, number = clean_name(r.get("NAME", ""))
        if not full:
            continue
        qb_type = (r.get("ACCNTTYPE") or "").upper()
        out.append({
            "name": full, "number": (r.get("ACCNUM") or "").strip() or number, "qb_type": qb_type,
            "type_label": TYPE_LABELS.get(qb_type, qb_type), "description": r.get("DESC") or None,
            "inactive": _yes(r.get("HIDDEN")), "posting": qb_type in ACCOUNT_TYPES,
            "special": (r.get("EXTRA") or "").strip().upper() or None,
        })
    return out


def terms(lists: dict) -> dict[str, int]:
    out = {}
    for r in lists.get("TERMS", []):
        name = r.get("NAME", "").strip()
        days = r.get("DUEDAYS") or r.get("NETDUE") or ""
        if name and str(days).strip().lstrip("-").isdigit():
            out[name] = int(days)
    return out


def _trn(*values: Optional[str]) -> Optional[str]:
    for v in values:
        v = (v or "").strip()
        if TRN.match(v):
            d = re.sub(r"\D", "", v)
            return f"{d[:3]}-{d[3:6]}-{d[6:]}"
    return None


def customers(lists: dict) -> tuple[list[dict], list[dict]]:
    """Customers, and jobs ('Customer:Job' names in QuickBooks)."""
    t = terms(lists)
    custs, jobs = [], []
    for r in lists.get("CUST", []):
        full = r.get("NAME", "").strip()
        if not full:
            continue
        custom = [r.get(f"CUSTFLD{i}") for i in range(1, 16)]
        if ":" in full:
            parent = full.rsplit(":", 1)[0]
            status = (r.get("JOBSTATUS") or "").lower()
            jobs.append({"name": full, "customer": parent.split(":")[0], "job": leaf(full),
                         "description": r.get("JOBDESC") or None,
                         "closed": status in ("closed", "finished", "not awarded") or _yes(r.get("HIDDEN"))})
            continue
        company = r.get("COMPANYNAME") or ""
        contact = r.get("CONT1") or " ".join(x for x in (r.get("FIRSTNAME"), r.get("LASTNAME")) if x) or None
        notes = "\n".join(x for x in (r.get("NOTE"), r.get("NOTEPAD")) if x) or None
        custs.append({
            "name": full, "company": company or None, "contact": contact,
            "phone": r.get("PHONE1") or None, "email": r.get("EMAIL") or None,
            "address": _address(r, "BADDR"), "terms_days": terms_days(r.get("TERMS"), t),
            "tax_code": (r.get("SALESTAXCODE") or ("Tax" if _yes(r.get("TAXABLE")) else "")).strip() or None,
            "trn": _trn(r.get("RESALENUM"), r.get("TAXID"), *custom), "notes": notes,
            "inactive": _yes(r.get("HIDDEN")), "price_level": r.get("PRICELEVEL") or None,
            "limit": amount(r.get("LIMIT")) if r.get("LIMIT") else None,
        })
    return custs, jobs


def vendors(lists: dict) -> list[dict]:
    t = terms(lists)
    out = []
    for r in lists.get("VEND", []):
        name = r.get("NAME", "").strip()
        if not name:
            continue
        custom = [r.get(f"CUSTFLD{i}") for i in range(1, 16)]
        contact = r.get("CONT1") or " ".join(x for x in (r.get("FIRSTNAME"), r.get("LASTNAME")) if x) or None
        out.append({
            "name": name, "print_as": (r.get("PRINTAS") or "").strip() or None, "contact": contact,
            "phone": r.get("PHONE1") or None, "email": r.get("EMAIL") or None, "address": _address(r, "ADDR"),
            "terms_days": terms_days(r.get("TERMS"), t), "trn": _trn(r.get("TAXID"), *custom),
            "notes": "\n".join(x for x in (r.get("NOTE"), r.get("NOTEPAD")) if x) or None,
            "inactive": _yes(r.get("HIDDEN")),
        })
    return out


def items(lists: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Items to bring in, items left out (with the reason), and sales tax items (for the rates)."""
    keep, skipped, tax_items = [], [], []
    for r in lists.get("INVITEM", []):
        full = r.get("NAME", "").strip()
        if not full:
            continue
        t = (r.get("INVITEMTYPE") or "").upper().replace(" ", "")
        if t in ("COMPTAX", "STAX"):
            rate = (r.get("PRICE") or "").replace("%", "").strip()
            tax_items.append({"name": full, "rate": rate or None, "description": r.get("DESC") or None})
        if t not in ITEM_KINDS:
            skipped.append({"name": full, "qb_type": t, "reason": ITEM_SKIPPED.get(t, f"type {t or 'unknown'}")})
            continue
        kind, track = ITEM_KINDS[t]

        def acct(key):
            v = (r.get(key) or "").strip()
            return clean_name(v)[0] if v else None

        price = (r.get("PRICE") or "").replace("%", "").strip()
        keep.append({
            "name": full, "code": leaf(full), "qb_type": t, "kind": kind, "track_stock": track,
            "description": (r.get("DESC") or "").strip() or leaf(full),
            "purchase_description": r.get("PURCHASEDESC") or None,
            "income_account": acct("ACCNT"), "cogs_account": acct("COGSACCNT"), "asset_account": acct("ASSETACCNT"),
            "price": amount(price) if price else Decimal("0"), "cost": amount(r.get("COST")) if r.get("COST") else Decimal("0"),
            "tax_code": (r.get("SALESTAXCODE") or ("Tax" if _yes(r.get("TAXABLE")) else "Non")).strip(),
            "preferred_vendor": (r.get("PREFVEND") or "").strip() or None,
            "reorder_point": qty(r.get("REORDERPOINT")) if r.get("REORDERPOINT") else None,
            "quantity": qty(r.get("QNTY")) if r.get("QNTY") else None,
            "inactive": _yes(r.get("HIDDEN")),
        })
    return keep, skipped, tax_items


def sales_tax_codes(lists: dict) -> list[dict]:
    out = []
    for r in lists.get("SALESTAXCODE", []):
        name = r.get("NAME", "").strip()
        if name:
            out.append({"name": name, "description": r.get("DESC") or None,
                        "taxable": _yes(r.get("TAXABLE") or r.get("ISTAXABLE"))})
    return out


def summary(lists: dict) -> dict[str, Any]:
    custs, jobs = customers(lists)
    keep, skipped, tax_items = items(lists)
    return {"accounts": accounts(lists), "customers": custs, "jobs": jobs, "vendors": vendors(lists),
            "items": keep, "items_skipped": skipped, "tax_items": tax_items, "terms": terms(lists),
            "sales_tax_codes": sales_tax_codes(lists),
            "other_lists": sorted(k for k in lists if k not in ("ACCNT", "CUST", "VEND", "INVITEM", "TERMS",
                                                                 "SALESTAXCODE"))}
