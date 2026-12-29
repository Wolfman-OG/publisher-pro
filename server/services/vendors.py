"""What we owe each supplier, from the accounts payable ledger, and unpaid
bills by age."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Bill, JournalEntry, JournalLine
from server.services import ZERO
from server.services.posting import account_by_key

BUCKETS = ("current", "1-30", "31-60", "61-90", "over 90")


def balances(db: Session) -> dict[int, Decimal]:
    ap = account_by_key(db, "accounts_payable")
    rows = db.execute(
        select(JournalLine.vendor_id, func.sum(JournalLine.credit - JournalLine.debit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.account_id == ap.id, JournalLine.vendor_id.is_not(None),
               JournalEntry.status == "posted")
        .group_by(JournalLine.vendor_id))
    return {vid: Decimal(total) for vid, total in rows}


def bucket(due: date, as_of: date) -> str:
    days = (as_of - due).days
    if days <= 0:
        return "current"
    if days <= 30:
        return "1-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "over 90"


def unpaid_bills(db: Session, as_of: date) -> dict:
    """Every open bill dated on or before as_of, grouped by supplier, with ageing."""
    out: dict[int, dict] = {}
    totals = {b: ZERO for b in BUCKETS}
    for bill in db.scalars(select(Bill).where(Bill.status == "open", Bill.bill_date <= as_of)
                           .order_by(Bill.due_date, Bill.id)):
        v = out.setdefault(bill.vendor_id, {"vendor_id": bill.vendor_id, "vendor_name": bill.vendor.name,
                                            "bills": [], "total": ZERO, **{b: ZERO for b in BUCKETS}})
        b = bucket(bill.due_date, as_of)
        v["bills"].append({"id": bill.id, "number": bill.number, "vendor_ref": bill.vendor_ref,
                           "bill_date": bill.bill_date, "due_date": bill.due_date, "total": bill.total,
                           "balance": bill.home_balance, "days_overdue": max(0, (as_of - bill.due_date).days),
                           "bucket": b})
        v[b] += bill.home_balance
        v["total"] += bill.home_balance
        totals[b] += bill.home_balance
    vendors = sorted(out.values(), key=lambda v: v["vendor_name"].lower())
    return {"as_of": as_of, "vendors": vendors, "totals": {**totals, "total": sum(totals.values(), ZERO)}}
