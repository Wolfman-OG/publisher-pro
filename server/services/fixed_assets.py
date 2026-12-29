"""Stage 14b-1: the fixed asset register and depreciation.

Depreciation is worked out month by month, from the month in depreciation_start:
- straight line: (cost - salvage) / life in months;
- reducing balance: the yearly rate on what's left (net book value), a twelfth each month;
never taking the asset below its salvage value. A depreciation run posts one
journal entry for every asset and month not yet depreciated, up to the chosen
month end (debit depreciation expense, credit accumulated depreciation).

Buying an asset is entered as usual (a bill or cheque to the asset account);
the register then tracks it. For an asset bought before this app, enter the
depreciation already taken as 'opening depreciation' (it's already in the books).
These are book figures; Jamaican capital allowances for tax are worked out separately.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, DepreciationLine, DepreciationRun, FixedAsset, JournalEntry
from server.services import BusinessError, get_or_404
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry

ZERO = Decimal("0.00")


def money(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def next_month_end(d: date) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, calendar.monthrange(y, m)[1])


def posted(db: Session, asset: FixedAsset) -> dict[date, Decimal]:
    """Depreciation already posted for an asset, by month end."""
    rows = db.execute(select(DepreciationLine.period_end, DepreciationLine.amount)
                      .join(DepreciationRun, DepreciationRun.id == DepreciationLine.run_id)
                      .where(DepreciationLine.asset_id == asset.id, DepreciationRun.status == "posted"))
    return {d: Decimal(a) for d, a in rows}


def month_charge(asset: FixedAsset, nbv: Decimal) -> Decimal:
    floor = Decimal(asset.salvage_value)
    if nbv <= floor:
        return ZERO
    if asset.method == "reducing_balance":
        charge = money(nbv * Decimal(asset.rate_percent or 0) / 100 / 12)
    else:
        charge = money((Decimal(asset.cost) - floor) / Decimal(asset.life_months or 1))
    return min(charge, nbv - floor)


def schedule(asset: FixedAsset, through: date, done: Optional[dict] = None) -> list[dict]:
    """Every month's depreciation from the start up to `through` (posted months as posted)."""
    done = done or {}
    rows = []
    acc = Decimal(asset.opening_depreciation)
    d = month_end(asset.depreciation_start)
    stop = min(through, month_end(asset.disposal_date)) if asset.disposal_date else through
    while d <= stop:
        nbv = Decimal(asset.cost) - acc
        amt = done.get(d, month_charge(asset, nbv))
        if amt == 0 and nbv <= Decimal(asset.salvage_value) and d not in done:
            break
        acc += amt
        rows.append({"period_end": d, "amount": amt, "accumulated": acc, "book_value": Decimal(asset.cost) - acc,
                     "posted": d in done})
        d = next_month_end(d)
    return rows


def accumulated(db: Session, asset: FixedAsset, as_of: Optional[date] = None) -> Decimal:
    q = (select(func.coalesce(func.sum(DepreciationLine.amount), 0))
         .join(DepreciationRun, DepreciationRun.id == DepreciationLine.run_id)
         .where(DepreciationLine.asset_id == asset.id, DepreciationRun.status == "posted"))
    if as_of:
        q = q.where(DepreciationLine.period_end <= as_of)
    return Decimal(asset.opening_depreciation) + Decimal(db.scalar(q))


def check_accounts(db: Session, asset_id: int, dep_id: int, exp_id: int) -> None:
    for aid, types, label in ((asset_id, ("asset",), "asset account"), (dep_id, ("asset",), "accumulated depreciation account"),
                              (exp_id, ("expense",), "depreciation expense account")):
        a = db.get(Account, aid)
        if a is None or a.type not in types:
            raise BusinessError(f"Choose the {label}")


def create(db: Session, data: dict) -> FixedAsset:
    method = data.get("method", "straight_line")
    if method == "straight_line" and not (data.get("life_months") or 0) > 0:
        raise BusinessError("Enter the useful life in months (for example 60 for five years)")
    if method == "reducing_balance" and not (data.get("rate_percent") or 0) > 0:
        raise BusinessError("Enter the yearly depreciation rate, for example 25%")
    if Decimal(data["cost"]) <= 0:
        raise BusinessError("Enter what the asset cost")
    if Decimal(data.get("salvage_value") or 0) >= Decimal(data["cost"]):
        raise BusinessError("The salvage value must be less than the cost")
    if Decimal(data.get("opening_depreciation") or 0) > Decimal(data["cost"]) - Decimal(data.get("salvage_value") or 0):
        raise BusinessError("The depreciation already taken is more than the asset can be depreciated by")
    check_accounts(db, data["asset_account_id"], data["depreciation_account_id"], data["expense_account_id"])
    data = dict(data)
    if not data.get("depreciation_start"):
        data["depreciation_start"] = data["purchase_date"]
    a = FixedAsset(number=next_number(db, "fixed_asset"), **data)
    db.add(a)
    db.flush()
    return a


def due(db: Session, through: date) -> list[tuple[FixedAsset, date, Decimal]]:
    """(asset, month end, amount) for every month not yet depreciated up to `through`."""
    out = []
    for a in db.scalars(select(FixedAsset).where(FixedAsset.status == "active").order_by(FixedAsset.number)):
        done = posted(db, a)
        for row in schedule(a, month_end(through), done):
            if not row["posted"] and row["amount"] > 0:
                out.append((a, row["period_end"], row["amount"]))
    return out


def run(db: Session, through: date, user_id: Optional[int]) -> list[DepreciationRun]:
    """Post depreciation up to the end of `through`'s month: one run (journal entry) per month."""
    items = due(db, through)
    if not items:
        raise BusinessError(f"There's no depreciation to post up to {month_end(through):%d %b %Y}")
    by_month: dict[date, list] = {}
    for a, d, amt in items:
        by_month.setdefault(d, []).append((a, amt))
    runs = []
    for d in sorted(by_month):
        lines, total = [], ZERO
        r = DepreciationRun(period_end=d, created_by=user_id, status="posted")
        for a, amt in by_month[d]:
            label = f"Depreciation {a.number} {a.name}, {d:%b %Y}"
            lines += [LineIn(a.expense_account_id, debit=amt, description=label),
                      LineIn(a.depreciation_account_id, credit=amt, description=label)]
            r.lines.append(DepreciationLine(asset_id=a.id, period_end=d, amount=amt))
            total += amt
        r.total = total
        db.add(r)
        db.flush()
        r.journal_entry_id = post_entry(db, d, lines, memo=f"Depreciation for {d:%B %Y}", source_type="depreciation",
                                        source_id=r.id, user_id=user_id).id
        runs.append(r)
    db.flush()
    return runs


def undo_last_run(db: Session) -> DepreciationRun:
    r = db.scalar(select(DepreciationRun).where(DepreciationRun.status == "posted")
                  .order_by(DepreciationRun.period_end.desc(), DepreciationRun.id.desc()).limit(1))
    if r is None:
        raise BusinessError("No depreciation has been posted")
    if r.journal_entry_id:
        void_entry(db, db.get(JournalEntry, r.journal_entry_id), "Depreciation run undone", allow_source=True)
    r.status = "void"
    db.flush()
    return r


def dispose(db: Session, asset: FixedAsset, on: date, proceeds: Decimal, account_id: Optional[int],
            user_id: Optional[int]) -> JournalEntry:
    """Sold or scrapped: take the asset and its depreciation out, and record the gain or loss.
    Depreciation must be posted up to the month before (it isn't charged for the month of disposal)."""
    if asset.status != "active":
        raise BusinessError("This asset has already been disposed of")
    if on < asset.purchase_date:
        raise BusinessError("The disposal date is before the purchase date")
    from datetime import timedelta

    before = date(on.year, on.month, 1) - timedelta(days=1)   # the month before the disposal
    pending = [r for r in schedule(asset, before, posted(db, asset)) if not r["posted"] and r["amount"] > 0]
    if pending:
        raise BusinessError(f"Post depreciation up to {pending[-1]['period_end']:%d %b %Y} first (Run depreciation)")
    acc = accumulated(db, asset)
    proceeds = money(proceeds or 0)
    gain = proceeds - (Decimal(asset.cost) - acc)
    label = f"Disposal of {asset.number} {asset.name}"
    lines = [LineIn(asset.asset_account_id, credit=Decimal(asset.cost), description=label)]
    if acc:
        lines.append(LineIn(asset.depreciation_account_id, debit=acc, description=label))
    if proceeds:
        if account_id is None:
            raise BusinessError("Choose the account the money went into")
        lines.append(LineIn(account_id, debit=proceeds, description=label))
    disposal = account_by_key(db, "asset_disposal")
    if gain > 0:
        lines.append(LineIn(disposal.id, credit=gain, description=f"Gain on {label.lower()}"))
    elif gain < 0:
        lines.append(LineIn(disposal.id, debit=-gain, description=f"Loss on {label.lower()}"))
    entry = post_entry(db, on, lines, memo=label, source_type="asset_disposal", source_id=asset.id, user_id=user_id)
    asset.status = "disposed"
    asset.disposal_date = on
    asset.disposal_proceeds = proceeds
    asset.disposal_entry_id = entry.id
    db.flush()
    return entry
