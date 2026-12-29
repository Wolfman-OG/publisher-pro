"""QuickBooks Desktop reports saved to Excel (.xlsx) or CSV.

QuickBooks lays reports out for reading: a heading block (company, title,
date), column headings, then rows where names are indented into columns to
the left of the data and groups end with 'Total ...' rows. These readers
follow that layout rather than fixed cell positions, so customised column
widths or the heading block being left out don't matter.
"""

from __future__ import annotations

from typing import Any, Optional

from server.migration.readers.common import (ReadError, ZERO, amount, clean_name, date_in_title, date_order,
                                             find_header, is_number, norm, qty, title_lines, to_date)

KINDS = {
    "trial_balance": "Trial Balance",
    "journal": "Journal",
    "open_invoices": "Open Invoices",
    "unpaid_bills": "Unpaid Bills Detail",
    "inventory_valuation": "Inventory Valuation Summary",
}

CUSTOMER_TYPES = {"invoice", "credit memo", "payment", "statement charge", "sales receipt", "journal",
                  "general journal"}
VENDOR_TYPES = {"bill", "credit", "bill credit", "item receipt", "check", "cheque", "journal", "general journal"}


def identify(rows: list[list[Any]]) -> Optional[str]:
    """Which report this is, from its title or else its columns."""
    head = " ".join(str(c) for r in rows[:8] for c in r if isinstance(c, str)).lower()
    for kind, title in (("inventory_valuation", "inventory valuation summary"), ("unpaid_bills", "unpaid bills"),
                        ("open_invoices", "open invoices"), ("trial_balance", "trial balance"),
                        ("journal", "journal")):
        if title in head:
            return kind
    cols = {norm(c) for r in rows[:40] for c in r if isinstance(c, str)}
    if {"trans #", "account", "debit", "credit"} <= cols or {"account", "debit", "credit", "type", "date"} <= cols:
        return "journal"
    if {"on hand", "asset value"} <= cols:
        return "inventory_valuation"
    if "open balance" in cols:
        types = {norm(c) for r in rows for c in r[:12] if isinstance(c, str)}
        if types & {"bill", "item receipt", "bill credit"}:
            return "unpaid_bills"
        return "open_invoices"
    if {"debit", "credit"} <= cols:
        return "trial_balance"
    return None


def _label(row: list[Any], upto: int) -> tuple[Optional[int], Optional[str]]:
    """The first text in the name columns (left of the data) and its column: its indent level."""
    for j in range(min(upto, len(row))):
        v = row[j]
        if v is not None and not is_number(v) and str(v).strip():
            return j, str(v).strip()
    return None, None


def _is_total(label: Optional[str]) -> bool:
    return bool(label) and (label.lower().startswith("total") or label.upper() == "TOTAL")


# -- Trial Balance ------------------------------------------------------------------------------

def trial_balance(rows: list[list[Any]]) -> dict:
    h, cols = find_header(rows, ["debit", "credit"])
    dcol, ccol = cols["debit"], cols["credit"]
    out = []
    for row in rows[h + 1:]:
        _, label = _label(row, min(dcol, ccol))
        if not label or _is_total(label):
            continue
        d = amount(row[dcol]) if dcol < len(row) else ZERO
        c = amount(row[ccol]) if ccol < len(row) else ZERO
        if d == 0 and c == 0:
            continue
        name, number = clean_name(label)
        out.append({"name": name, "number": number, "debit": d, "credit": c})
    if not out:
        raise ReadError("No account balances were found")
    lines = title_lines(rows, h)
    return {"as_of": date_in_title(lines), "titles": lines, "accounts": out,
            "total_debit": sum((a["debit"] for a in out), ZERO), "total_credit": sum((a["credit"] for a in out), ZERO)}


# -- Journal ------------------------------------------------------------------------------------

def journal(rows: list[list[Any]], order: Optional[str] = None) -> dict:
    h, cols = find_header(rows, ["date", "account", "debit", "credit"],
                          ["trans #", "type", "num", "name", "memo", "adj", "class"])
    get = lambda row, k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
    body = rows[h + 1:]
    order = order or date_order(get(r, "date") for r in body)
    txns: list[dict] = []
    current: Optional[dict] = None
    for row in body:
        tno, ttype, tdate, num = get(row, "trans #"), get(row, "type"), get(row, "date"), get(row, "num")
        account = get(row, "account")
        starts = (tno not in (None, "") and (current is None or str(tno) != current["trans_no"])) or \
                 (tno in (None, "") and "trans #" not in cols and ttype not in (None, ""))
        if starts and tdate not in (None, ""):
            current = {"trans_no": str(tno if tno not in (None, "") else len(txns) + 1).removesuffix(".0"),
                       "type": ttype, "date": to_date(tdate, order), "num": _text(num), "memo": None, "lines": []}
            txns.append(current)
        if account in (None, "") or current is None:
            continue  # a transaction's total line, a blank line or the report total
        if isinstance(account, str) and account.upper() == "TOTAL":
            continue
        name, _ = clean_name(account)
        memo = _text(get(row, "memo"))
        line = {"account": name, "name": _text(get(row, "name")), "memo": memo,
                "debit": amount(get(row, "debit")), "credit": amount(get(row, "credit"))}
        if line["debit"] < 0:   # a negative debit is a credit
            line["credit"], line["debit"] = line["credit"] - line["debit"], ZERO
        if line["credit"] < 0:
            line["debit"], line["credit"] = line["debit"] - line["credit"], ZERO
        if current["memo"] is None and memo:
            current["memo"] = memo
        current["lines"].append(line)
    txns = [t for t in txns if t["lines"]]
    if not txns:
        raise ReadError("No transactions were found")
    lines = title_lines(rows, h)
    return {"titles": lines, "date_order": order, "transactions": txns,
            "date_from": min(t["date"] for t in txns), "date_to": max(t["date"] for t in txns)}


def _text(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


# -- Open Invoices and Unpaid Bills Detail ------------------------------------------------------

def open_items(rows: list[list[Any]], order: Optional[str] = None) -> dict:
    h, cols = find_header(rows, ["type", "open balance"],
                          ["date", "num", "due date", "p o #", "terms", "aging", "memo", "amount"])
    first = min(cols.values())
    get = lambda row, k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
    body = rows[h + 1:]
    order = order or date_order([get(r, "date") for r in body] + [get(r, "due date") for r in body])
    path: dict[int, str] = {}
    items = []
    for row in body:
        level, label = _label(row, first)
        ttype = get(row, "type")
        if ttype in (None, ""):
            if label is None:
                continue
            if _is_total(label):
                for k in [k for k in path if k >= level]:
                    del path[k]
                continue
            for k in [k for k in path if k >= level]:
                del path[k]
            path[level] = label
            continue
        name = ":".join(path[k] for k in sorted(path))
        if not name:
            raise ReadError("A transaction row comes before any customer or supplier name")
        items.append({"name": name, "type": str(ttype).strip(), "date": to_date(get(row, "date"), order),
                      "num": _text(get(row, "num")), "due_date": to_date(get(row, "due date"), order),
                      "po": _text(get(row, "p o #")), "terms": _text(get(row, "terms")),
                      "memo": _text(get(row, "memo")), "open_balance": amount(get(row, "open balance"))})
    items = [i for i in items if i["open_balance"] != 0]
    lines = title_lines(rows, h)
    return {"as_of": date_in_title(lines), "titles": lines, "date_order": order, "items": items,
            "total": sum((i["open_balance"] for i in items), ZERO)}


# -- Inventory Valuation Summary ----------------------------------------------------------------

def inventory_valuation(rows: list[list[Any]]) -> dict:
    h, cols = find_header(rows, ["on hand", "asset value"], ["avg cost", "sales price"])
    first = min(cols.values())
    get = lambda row, k: row[cols[k]] if k in cols and cols[k] < len(row) else None  # noqa: E731
    path: dict[int, str] = {}
    items = []
    for row in rows[h + 1:]:
        level, label = _label(row, first)
        if label is None:
            continue
        if _is_total(label):
            for k in [k for k in path if k >= level]:
                del path[k]
            continue
        for k in [k for k in path if k >= level]:
            del path[k]
        on_hand, value = get(row, "on hand"), get(row, "asset value")
        if on_hand not in (None, "") or value not in (None, ""):
            items.append({"path": [path[k] for k in sorted(path)] + [label], "on_hand": qty(on_hand),
                          "avg_cost": amount(get(row, "avg cost")), "asset_value": amount(value)})
        path[level] = label
    lines = title_lines(rows, h)
    return {"as_of": date_in_title(lines), "titles": lines, "items": items,
            "total_value": sum((i["asset_value"] for i in items), ZERO)}


def parse(kind: str, rows: list[list[Any]], order: Optional[str] = None) -> dict:
    if kind == "trial_balance":
        return trial_balance(rows)
    if kind == "journal":
        return journal(rows, order)
    if kind in ("open_invoices", "unpaid_bills"):
        return open_items(rows, order)
    if kind == "inventory_valuation":
        return inventory_valuation(rows)
    raise ReadError(f"Unknown report {kind}")
