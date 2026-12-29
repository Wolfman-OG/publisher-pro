"""Comparing the new books with QuickBooks at the opening balances date.

Every account, every customer's and supplier's balance, and every stock item's
quantity and value should match QuickBooks exactly, and the clearing account
should be zero. Anything that doesn't is listed with the difference."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.migration import mapping, store
from server.migration.names import Resolver
from server.models import (Account, Customer, Item, JournalEntry, JournalLine, MigrationRecord, MigrationSession,
                           QbArchiveEntry, QbArchiveLine, StockMove, Vendor)
from server.services.posting import account_by_key

ZERO = Decimal("0.00")


def _party_balances(db: Session, account_id: int, column, as_of, sign: int) -> dict[int, Decimal]:
    rows = db.execute(
        select(column, func.sum(JournalLine.debit - JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.account_id == account_id, column.is_not(None), JournalEntry.status == "posted",
               JournalEntry.entry_date <= as_of)
        .group_by(column))
    return {k: Decimal(v) * sign for k, v in rows}


def _account_balances(db: Session, as_of) -> dict[int, Decimal]:
    rows = db.execute(
        select(JournalLine.account_id, func.sum(JournalLine.debit - JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.status == "posted", JournalEntry.entry_date <= as_of)
        .group_by(JournalLine.account_id))
    return {k: Decimal(v) for k, v in rows}


def _section(title: str, columns: list[tuple[str, str]], rows: list[dict], diff_keys: list[str]) -> dict:
    off = [r for r in rows if any(r.get(k) not in (None, 0, ZERO) for k in diff_keys)]
    return {"title": title, "columns": columns, "rows": rows, "differences": len(off)}


def compare(db: Session, session: MigrationSession) -> dict[str, Any]:
    data = store.bundle(session)
    iif = data.get("iif", {})
    cutover = session.cutover_date
    types = {a["name"]: a["qb_type"] for a in iif.get("accounts", [])}
    rec = store.records(db, session.id, "account")
    sections = []

    # Accounts
    qb_by_app: dict[int, Decimal] = defaultdict(lambda: ZERO)
    names: dict[int, list[str]] = defaultdict(list)
    for a in data.get("trial_balance", {}).get("accounts", []):
        app = rec.get(a["name"])
        if app is None:
            continue
        qb_by_app[app] += a["debit"] - a["credit"]
        names[app].append(a["name"])
    app_bal = _account_balances(db, cutover)
    clearing = db.scalar(select(Account).where(Account.system_key == mapping.CLEARING_KEY))
    ids = set(qb_by_app) | {k for k, v in app_bal.items() if v}
    if clearing:
        ids.add(clearing.id)
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.id.in_(ids)))} if ids else {}
    rows = []
    for aid in sorted(ids, key=lambda i: accounts[i].code):
        a = accounts[aid]
        qb, app = qb_by_app.get(aid, ZERO), app_bal.get(aid, ZERO)
        rows.append({"code": a.code, "account": a.name, "quickbooks": qb, "here": app, "difference": app - qb,
                     "from": ", ".join(names.get(aid, [])) or ("(clearing account: should be zero)"
                                                               if clearing and aid == clearing.id else "")})
    sections.append(_section("Accounts", [("code", "Code"), ("account", "Account"), ("from", "QuickBooks account"),
                                          ("quickbooks", "QuickBooks"), ("here", "Here"), ("difference", "Difference")],
                             rows, ["difference"]))

    # Customers and suppliers
    for key, kind, title, label, model, column, acc_key, sign, list_key in (
            ("open_invoices", "customer", "Customer balances", "Customer", Customer, JournalLine.customer_id,
             "accounts_receivable", 1, "customers"),
            ("unpaid_bills", "vendor", "Supplier balances", "Supplier", Vendor, JournalLine.vendor_id,
             "accounts_payable", -1, "vendors")):
        party_rec = store.records(db, session.id, kind)
        resolve = Resolver(list(party_rec) + ([j["name"] for j in iif.get("jobs", [])] if kind == "customer" else []))
        qb: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for i in (data.get(key) or {}).get("items", []):
            full = resolve(i["name"]) or i["name"]
            qb[full.split(":")[0]] += i["open_balance"]
        here = _party_balances(db, account_by_key(db, acc_key).id, column, cutover, sign)
        id_to_name = {v: k for k, v in party_rec.items() if v}
        extra = {id_to_name.get(pid) or db.get(model, pid).name: v for pid, v in here.items()}
        rows = []
        for name in sorted(set(qb) | {k for k, v in extra.items() if v}):
            q, h = qb.get(name, ZERO), extra.get(name, ZERO)
            rows.append({"name": name, "quickbooks": q, "here": h, "difference": h - q})
        sections.append(_section(title, [("name", label), ("quickbooks", "QuickBooks"), ("here", "Here"),
                                         ("difference", "Difference")], rows, ["difference"]))

    # Stock
    items = store.records(db, session.id, "item")
    resolve = Resolver(items)
    qb_stock: dict[str, tuple[Decimal, Decimal]] = {}
    for r in (data.get("inventory_valuation") or {}).get("items", []):
        full = resolve(r["path"])
        if full and (r["on_hand"] or r["asset_value"]):
            q, v = qb_stock.get(full, (Decimal("0"), ZERO))
            qb_stock[full] = (q + r["on_hand"], v + r["asset_value"])
    moves = dict((iid, (q, v)) for iid, q, v in db.execute(
        select(StockMove.item_id, func.sum(StockMove.quantity), func.sum(StockMove.value))
        .where(StockMove.move_date <= cutover).group_by(StockMove.item_id)))
    rows = []
    for full in sorted(set(qb_stock) | {k for k, v in items.items() if v in moves}):
        iid = items.get(full)
        item = db.get(Item, iid) if iid else None
        q, v = qb_stock.get(full, (Decimal("0"), ZERO))
        hq, hv = moves.get(iid, (Decimal("0"), ZERO))
        rows.append({"item": item.code if item else full, "qb_qty": q, "qty": Decimal(hq), "qty_difference": Decimal(hq) - q,
                     "quickbooks": v, "here": Decimal(hv), "difference": Decimal(hv) - v})
    # All the stock's value must equal the inventory account balance(s).
    inv_accounts = {account_by_key(db, "inventory").id} | set(
        x for x in db.scalars(select(Item.asset_account_id).where(Item.track_stock.is_(True))) if x)
    stock_total = sum((r["here"] for r in rows), ZERO)
    inv_total = sum((app_bal.get(a, ZERO) for a in inv_accounts), ZERO)
    if rows or inv_total:
        rows.append({"item": "Total stock against the inventory account(s)", "qb_qty": None, "qty": None,
                     "qty_difference": None, "quickbooks": inv_total, "here": stock_total,
                     "difference": stock_total - inv_total})
    sections.append(_section("Stock on hand", [("item", "Item"), ("qb_qty", "QuickBooks qty"), ("qty", "Qty here"),
                                               ("qty_difference", "Qty difference"), ("quickbooks", "QuickBooks value"),
                                               ("here", "Value here"), ("difference", "Difference")],
                             rows, ["qty_difference", "difference"]))
    must_match = sum(s["differences"] for s in sections)

    # The archive against the Trial Balance (for information)
    archive_note = None
    count = db.scalar(select(func.count()).select_from(QbArchiveEntry).where(QbArchiveEntry.session_id == session.id))
    if count:
        sums = dict(db.execute(
            select(QbArchiveLine.account, func.sum(QbArchiveLine.debit - QbArchiveLine.credit))
            .join(QbArchiveEntry, QbArchiveEntry.id == QbArchiveLine.entry_id)
            .where(QbArchiveEntry.session_id == session.id).group_by(QbArchiveLine.account)).all())
        tb = {a["name"]: a["debit"] - a["credit"] for a in data.get("trial_balance", {}).get("accounts", [])}
        off = sorted(n for n in set(sums) | set(tb) if Decimal(sums.get(n) or 0) != tb.get(n, ZERO))
        archive_note = (f"The archive holds {count} QuickBooks transactions" +
                        (" and adds up to the Trial Balance." if not off else
                         f"; it doesn't add up to the Trial Balance for {len(off)} account(s), so the Journal "
                         "probably doesn't start at the beginning of the company file. It's kept for reference only."))

    loaded = dict(db.execute(select(MigrationRecord.kind, func.count()).where(MigrationRecord.session_id == session.id)
                             .group_by(MigrationRecord.kind)).all())
    return {"ok": must_match == 0, "differences": must_match, "cutover": cutover, "sections": sections,
            "archive_note": archive_note, "loaded": loaded}


def as_report(db: Session, session: MigrationSession):
    """The comparison in the report engine's shape, for PDF, Excel and CSV."""
    from server.reports.engine import Col, Report, company_name

    result = store.revive(session.result or {})
    rep = Report("qb_comparison", "QuickBooks Comparison",
                 f"Opening balances at {session.cutover_date:%d %B %Y}" if session.cutover_date else "",
                 [Col("a", ""), Col("b", ""), Col("q", "QuickBooks", "money"), Col("h", "Here", "money"),
                  Col("d", "Difference", "money")], company=company_name(db))
    for s in result.get("sections", []):
        rep.add("section", 0, None, a=f"{s['title']} ({s['differences']} difference{'s' if s['differences'] != 1 else ''})")
        for r in s["rows"]:
            if s["title"] == "Accounts":
                rep.add("normal", 1, None, a=f"{r['code']} {r['account']}", b=r["from"], q=r["quickbooks"],
                        h=r["here"], d=r["difference"])
            elif s["title"] == "Stock on hand":
                qty = "" if r["qb_qty"] is None else f"qty {r['qb_qty']:g} / {r['qty']:g}"
                rep.add("normal" if qty else "subtotal", 1, None, a=r["item"], b=qty, q=r["quickbooks"],
                        h=r["here"], d=r["difference"])
            else:
                rep.add("normal", 1, None, a=r["name"], b="", q=r["quickbooks"], h=r["here"], d=r["difference"])
    rep.notes.append("Everything matches QuickBooks." if result.get("ok") else
                     f"{result.get('differences', 0)} line(s) don't match QuickBooks.")
    if result.get("archive_note"):
        rep.notes.append(result["archive_note"])
    return rep
