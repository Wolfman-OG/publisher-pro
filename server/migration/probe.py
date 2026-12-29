"""Checking the files before anything is imported: what was found, what's
missing, and whether the reports agree with each other.

An 'error' stops the import until it's fixed; a 'warning' is something to look
at; a 'note' is for information."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.migration.names import Resolver
from server.models import Customer, Item, JournalEntry, Vendor

ZERO = Decimal("0.00")


def _m(v: Decimal) -> str:
    return f"{v:,.2f}"


def check(db: Session, data: dict, cutover: Optional[date], date_order: Optional[str]) -> dict[str, Any]:
    problems: list[dict] = []

    def add(level: str, text: str, kind: str = "general"):
        problems.append({"level": level, "text": text, "kind": kind})

    iif = data.get("iif")
    tb = data.get("trial_balance")
    counts: dict[str, int] = {}

    if db.scalar(select(func.count()).select_from(JournalEntry)):
        add("error", "This company already has transactions. Import QuickBooks into a new, empty company "
                     "(File > New Company), so the opening balances aren't added to existing ones.")
    if not iif:
        add("error", "The lists file is needed: in QuickBooks choose File > Utilities > Export > Lists to IIF Files, "
                     "tick Chart of Accounts, Customer List, Vendor List, Item List and Terms List.", "iif")
    if not tb:
        add("error", "The Trial Balance is needed: in QuickBooks choose Reports > Accountant & Taxes > Trial Balance, "
                     "set the date to the last day before you start using Publisher Pro, and export it.", "trial_balance")
    if cutover is None:
        add("error", "Choose the date of your opening balances (the date of the Trial Balance).")

    accounts = {a["name"]: a for a in (iif or {}).get("accounts", [])}
    customers = {c["name"] for c in (iif or {}).get("customers", [])}
    jobs = {j["name"] for j in (iif or {}).get("jobs", [])}
    vendors = {v["name"] for v in (iif or {}).get("vendors", [])}
    items = {i["name"]: i for i in (iif or {}).get("items", [])}
    if iif:
        counts.update(accounts=sum(1 for a in accounts.values() if a["posting"]), customers=len(customers),
                      jobs=len(jobs), suppliers=len(vendors), items=len(items))
        for kind, label in (("customers", "customers"), ("vendors", "suppliers"), ("items", "items"),
                            ("accounts", "accounts")):
            if not iif.get(kind):
                add("warning", f"The lists file has no {label}. Was that list ticked when it was exported?", "iif")
        if iif.get("items_skipped"):
            kinds = defaultdict(list)
            for s in iif["items_skipped"]:
                kinds[s["reason"]].append(s["name"])
            add("note", "Not brought in as items (this app handles them differently): " +
                "; ".join(f"{k}: {', '.join(v[:5])}{'…' if len(v) > 5 else ''}" for k, v in kinds.items()), "iif")
        for t in iif.get("tax_items", []):
            if t.get("rate") and Decimal(t["rate"]) not in (Decimal("15"), Decimal("0")):
                add("warning", f"QuickBooks sales tax item {t['name']} is {t['rate']}%. GCT codes here keep their "
                               "own rates (Lists > GCT Codes).", "iif")
        existing = {n.lower() for n in db.scalars(select(Customer.name))}
        same = [c for c in customers if c.lower() in existing]
        if same:
            add("note", f"{len(same)} customer(s) already here with the same name will be used, not added again.")
        existing_v = {n.lower() for n in db.scalars(select(Vendor.name))}
        if any(v.lower() in existing_v for v in vendors):
            add("note", "Suppliers already here with the same name will be used, not added again.")
        existing_i = {c.lower() for c in db.scalars(select(Item.code))}
        if any(i["code"].lower() in existing_i for i in items.values()):
            add("note", "Items whose code is already used here get a number added to their code.")

    ar = ap = inv_value = ZERO
    if tb:
        if tb["total_debit"] != tb["total_credit"]:
            add("error", f"The Trial Balance doesn't balance: debits {_m(tb['total_debit'])}, credits "
                         f"{_m(tb['total_credit'])}. Export it again from QuickBooks.", "trial_balance")
        if tb.get("as_of") and cutover and tb["as_of"] != cutover:
            add("warning", f"The Trial Balance is dated {tb['as_of']:%d %b %Y}, but the opening balances date is "
                           f"{cutover:%d %b %Y}.", "trial_balance")
        counts["balances"] = len(tb["accounts"])
        for a in tb["accounts"]:
            qb = accounts.get(a["name"])
            if iif and qb is None:
                add("error", f"Account '{a['name']}' is in the Trial Balance but not in the lists file. Export the "
                             "Chart of Accounts again.", "trial_balance")
                continue
            bal = a["debit"] - a["credit"]
            t = qb["qb_type"] if qb else ""
            ar += bal if t == "AR" else ZERO
            ap -= bal if t == "AP" else ZERO
            if qb and (qb.get("special") == "INVENTORYASSET" or qb["name"].lower() == "inventory asset"):
                inv_value += bal

    resolve_c = Resolver(customers | jobs)
    oi = data.get("open_invoices")
    if oi:
        counts["open_invoices"] = sum(1 for i in oi["items"] if i["open_balance"] > 0)
        counts["customer_credits"] = sum(1 for i in oi["items"] if i["open_balance"] < 0)
        missing = sorted({i["name"] for i in oi["items"] if resolve_c(i["name"]) is None})
        for n in missing[:10]:
            add("error", f"Open Invoices lists '{n}', who isn't in the customer list.", "open_invoices")
        if tb and oi["total"] != ar:
            add("error", f"Open Invoices add up to {_m(oi['total'])} but Accounts Receivable in the Trial Balance is "
                         f"{_m(ar)}. Both reports must be for the same date.", "open_invoices")
        if oi.get("as_of") and cutover and oi["as_of"] != cutover:
            add("warning", f"Open Invoices is dated {oi['as_of']:%d %b %Y}, not {cutover:%d %b %Y}.", "open_invoices")
    elif tb and ar != 0:
        add("error", f"Customers owe {_m(ar)}: export Reports > Customers & Receivables > Open Invoices "
                     "for the same date, so each invoice can be paid here.", "open_invoices")

    resolve_v = Resolver(vendors)
    ub = data.get("unpaid_bills")
    if ub:
        counts["unpaid_bills"] = sum(1 for i in ub["items"] if i["open_balance"] > 0)
        counts["supplier_credits"] = sum(1 for i in ub["items"] if i["open_balance"] < 0)
        missing = sorted({i["name"] for i in ub["items"] if resolve_v(i["name"]) is None})
        for n in missing[:10]:
            add("error", f"Unpaid Bills lists '{n}', who isn't in the supplier list.", "unpaid_bills")
        if tb and ub["total"] != ap:
            add("error", f"Unpaid Bills add up to {_m(ub['total'])} but Accounts Payable in the Trial Balance is "
                         f"{_m(ap)}. Both reports must be for the same date.", "unpaid_bills")
        if counts["supplier_credits"]:
            add("note", "Supplier credits are brought in as a balance on the supplier's account (this app has no "
                        "separate supplier credit form yet). Take them off when you next pay that supplier.",
                "unpaid_bills")
    elif tb and ap != 0:
        add("error", f"You owe suppliers {_m(ap)}: export Reports > Vendors & Payables > Unpaid Bills Detail "
                     "for the same date.", "unpaid_bills")

    iv = data.get("inventory_valuation")
    tracked = [i for i in items.values() if i["track_stock"]]
    resolve_i = Resolver(items)
    if iv:
        counts["stock_items"] = sum(1 for i in iv["items"] if i["on_hand"] or i["asset_value"])
        for i in iv["items"]:
            hit = resolve_i(i["path"])
            if hit is None and (i["on_hand"] or i["asset_value"]):
                add("warning", f"Inventory Valuation lists '{':'.join(i['path'])}', which isn't in the item list; "
                               "its stock won't be brought in.", "inventory_valuation")
            elif i["on_hand"] < 0:
                add("warning", f"{hit} has {i['on_hand']} on hand in QuickBooks (below zero).", "inventory_valuation")
        if tb and iv["total_value"] != inv_value:
            add("warning", f"Inventory Valuation adds up to {_m(iv['total_value'])} but Inventory Asset in the Trial "
                           f"Balance is {_m(inv_value)}.", "inventory_valuation")
    elif tracked:
        add("warning", f"{len(tracked)} items track stock, but there's no Inventory Valuation Summary, so they'll "
                       "start with nothing on hand.", "inventory_valuation")

    jn = data.get("journal")
    if jn:
        counts["history"] = len(jn["transactions"])
        if cutover and jn["date_to"] > cutover:
            add("warning", f"The Journal goes on to {jn['date_to']:%d %b %Y}, after the opening balances date. "
                           "Only transactions up to that date are kept in the archive.", "journal")
        unknown = sorted({l["account"] for t in jn["transactions"] for l in t["lines"]} - set(accounts))
        if iif and unknown:
            add("warning", "The Journal uses accounts that aren't in the lists file: " + ", ".join(unknown[:5]),
                "journal")
        if tb:
            sums = defaultdict(lambda: ZERO)
            for t in jn["transactions"]:
                if cutover is None or t["date"] <= cutover:
                    for l in t["lines"]:
                        sums[l["account"]] += l["debit"] - l["credit"]
            tbv = {a["name"]: a["debit"] - a["credit"] for a in tb["accounts"]}
            off = [n for n in set(sums) | set(tbv) if sums.get(n, ZERO) != tbv.get(n, ZERO)]
            if off:
                add("note", f"The Journal starts on {jn['date_from']:%d %b %Y}; it doesn't add up to the Trial "
                            f"Balance for {len(off)} account(s), so it probably doesn't go back to the start of the "
                            "company file. That's fine: it's only kept for reference.", "journal")
        if jn.get("date_order") == "unknown" and not date_order:
            add("warning", "Check the date order: the dates in the Journal could be read either way.", "journal")
    else:
        add("note", "No Journal: the QuickBooks history won't be kept in the archive. Export Reports > Accountant "
                    "& Taxes > Journal (all dates) to keep it.", "journal")

    return {"counts": counts, "problems": problems, "ok": not any(p["level"] == "error" for p in problems),
            "ar": str(ar), "ap": str(ap)}
