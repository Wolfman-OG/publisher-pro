"""Loading the QuickBooks data, step by step.

Each call does a batch and saves it; what each QuickBooks record became is
noted (migration_records), so if the import stops (the computer is turned off,
a step fails) running it again carries on from where it was without making
anything twice.

How the balances come across, at the opening balances (cutover) date:
- One opening entry posts every Trial Balance balance except receivables and
  payables, plus the difference to a clearing account.
- Each open invoice and credit is brought in as its own invoice or credit note
  (receivables against the clearing account), so customers can pay them here.
- Each unpaid bill is brought in as a bill (clearing against payables); a
  supplier credit becomes a balance on the supplier's account.
- When the open items add up to the Trial Balance, the clearing account ends
  at zero. The comparison checks this.
- Stock quantities and values are set from the Inventory Valuation Summary
  (their value is already in the opening entry's inventory balance).
"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.migration import mapping, store
from server.migration.names import Resolver
from server.models import (Account, Bill, BillLine, CreditNote, CreditNoteLine, Customer, Invoice, InvoiceLine, Item,
                           Job, MigrationSession, QbArchiveEntry, QbArchiveLine, TaxCode, Vendor)
from server.services import BusinessError
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry

ZERO = Decimal("0.00")
BATCH = 200

STEPS = [
    ("accounts", "Accounts"),
    ("customers", "Customers"),
    ("vendors", "Suppliers"),
    ("jobs", "Jobs"),
    ("items", "Items"),
    ("opening", "Opening balances"),
    ("invoices", "Open invoices and credits"),
    ("bills", "Unpaid bills"),
    ("stock", "Stock on hand"),
    ("archive", "QuickBooks history (archive)"),
    ("compare", "Comparing with QuickBooks"),
]


class Ctx:
    def __init__(self, db: Session, session: MigrationSession, user_id: Optional[int]):
        self.db, self.s, self.user_id = db, session, user_id
        self.data = store.bundle(session)
        self.iif = self.data.get("iif", {})
        self.settings = session.settings or {}
        self.cutover = session.cutover_date

    def rec(self, kind: str) -> dict:
        return store.records(self.db, self.s.id, kind)

    def remember(self, kind: str, key: str, app_id: Optional[int]) -> None:
        store.remember(self.db, self.s.id, kind, key, app_id)

    def account(self, qb_name: Optional[str]) -> Optional[int]:
        if not qb_name:
            return None
        return self.rec("account").get(qb_name)

    def tax(self, code: Optional[str]) -> Optional[int]:
        return (self.settings.get("tax_codes") or {}).get(code or "")

    def clearing(self) -> Account:
        acc = self.db.scalar(select(Account).where(Account.system_key == mapping.CLEARING_KEY))
        if acc is None:
            code = mapping.CLEARING_CODE
            while self.db.scalar(select(Account).where(Account.code == code)):
                code = str(int(code) - 1)
            acc = Account(code=code, name=mapping.CLEARING_NAME, type="equity", subtype="equity",
                          system_key=mapping.CLEARING_KEY,
                          description="Used while bringing balances from QuickBooks; it should be zero afterwards.")
            self.db.add(acc)
            self.db.flush()
        return acc

    def exempt(self) -> int:
        return self.db.scalar(select(TaxCode.id).where(TaxCode.code == "E")) or \
            self.db.scalar(select(TaxCode.id).where(TaxCode.kind == "exempt"))


def _todo(items: list, done: dict, key: Callable) -> list:
    return [x for x in items if key(x) not in done]


# -- the steps ----------------------------------------------------------------------------------
# Each returns (done so far, total). A step is finished when done == total.

def step_accounts(c: Ctx, limit: int):
    qb = [a for a in c.iif.get("accounts", []) if a["posting"]]
    done = c.rec("account")
    choices = c.settings.get("accounts", {})
    for a in _todo(qb, done, lambda a: a["name"])[:limit]:
        ch = choices.get(a["name"])
        if not ch:
            raise BusinessError(f"Choose an account for QuickBooks account '{a['name']}'")
        if ch["action"] == "map":
            acc_id = ch["account_id"]
        else:
            code = ch["code"]
            if c.db.scalar(select(Account).where(Account.code == code)):
                raise BusinessError(f"Account code {code} is already used; choose another for '{a['name']}'")
            acc = Account(code=code, name=ch["name"][:120], type=ch["type"], subtype=ch["subtype"],
                          description=ch.get("description"), is_active=True)
            c.db.add(acc)
            c.db.flush()
            acc_id = acc.id
        c.remember("account", a["name"], acc_id)
    c.clearing()
    return len(c.rec("account")), len(qb)


def step_customers(c: Ctx, limit: int):
    custs = c.iif.get("customers", [])
    if not c.settings.get("options", {}).get("import_inactive", True):
        custs = [x for x in custs if not x["inactive"]]
    done = c.rec("customer")
    existing = {n.lower(): i for i, n in c.db.execute(select(Customer.id, Customer.name))}
    for x in _todo(custs, done, lambda x: x["name"])[:limit]:
        cid = existing.get(x["name"].lower())
        if cid is None:
            tax = x.get("tax_code")
            # 'Tax' means the item's own GCT code applies, so no customer override.
            override = None if not tax or tax.lower() in ("tax", "taxable") else c.tax(tax)
            cust = Customer(name=x["name"][:200], contact_name=(x.get("contact") or "")[:120] or None,
                            email=(x.get("email") or "")[:200] or None, phone=(x.get("phone") or "")[:50] or None,
                            address=x.get("address"), trn=x.get("trn"),
                            terms_days=x["terms_days"] if x.get("terms_days") is not None else 30,
                            tax_code_id=override, notes=x.get("notes"), is_active=not x["inactive"], custom={})
            c.db.add(cust)
            c.db.flush()
            cid = cust.id
        c.remember("customer", x["name"], cid)
    return len(c.rec("customer")), len(custs)


def step_vendors(c: Ctx, limit: int):
    vends = c.iif.get("vendors", [])
    if not c.settings.get("options", {}).get("import_inactive", True):
        vends = [x for x in vends if not x["inactive"]]
    done = c.rec("vendor")
    existing = {n.lower(): i for i, n in c.db.execute(select(Vendor.id, Vendor.name))}
    for x in _todo(vends, done, lambda x: x["name"])[:limit]:
        vid = existing.get(x["name"].lower())
        if vid is None:
            v = Vendor(name=x["name"][:200], contact_name=(x.get("contact") or "")[:120] or None,
                       email=(x.get("email") or "")[:200] or None, phone=(x.get("phone") or "")[:60] or None,
                       address=x.get("address"), trn=x.get("trn"),
                       terms_days=x["terms_days"] if x.get("terms_days") is not None else 30,
                       print_name=(x.get("print_as") or "")[:200] or None, notes=x.get("notes"),
                       is_active=not x["inactive"], custom={})
            c.db.add(v)
            c.db.flush()
            vid = v.id
        c.remember("vendor", x["name"], vid)
    return len(c.rec("vendor")), len(vends)


def step_jobs(c: Ctx, limit: int):
    jobs = c.iif.get("jobs", [])
    custs = c.rec("customer")
    done = c.rec("job")
    for j in _todo(jobs, done, lambda j: j["name"])[:limit]:
        cid = custs.get(j["customer"])
        if cid is None:  # the customer was left out (inactive)
            c.remember("job", j["name"], None)
            continue
        job = Job(customer_id=cid, name=j["job"][:200], description=j.get("description"),
                  status="closed" if j["closed"] else "active")
        c.db.add(job)
        c.db.flush()
        c.remember("job", j["name"], job.id)
    return len(c.rec("job")), len(jobs)


def step_items(c: Ctx, limit: int):
    items = c.iif.get("items", [])
    if not c.settings.get("options", {}).get("import_inactive", True):
        items = [x for x in items if not x["inactive"]]
    done = c.rec("item")
    vendors = c.rec("vendor")
    sales = account_by_key(c.db, "sales")
    inventory = account_by_key(c.db, "inventory")
    codes = {x.lower() for x in c.db.scalars(select(Item.code))}
    std = c.db.scalar(select(TaxCode.id).where(TaxCode.code == "S"))
    for x in _todo(items, done, lambda x: x["name"])[:limit]:
        code, n = x["code"][:40], 2
        while code.lower() in codes:
            code = f"{x['code'][:36]} ({n})"
            n += 1
        codes.add(code.lower())
        asset = c.account(x.get("asset_account"))
        item = Item(code=code, name=(x.get("description") or x["code"])[:200], kind=x["kind"], unit="each",
                    price=x.get("price") or Decimal("0"), cost=x.get("cost") or Decimal("0"),
                    income_account_id=c.account(x.get("income_account")) or sales.id,
                    tax_code_id=c.tax(x.get("tax_code")) or std,
                    expense_account_id=c.account(x.get("cogs_account")),
                    track_stock=x["track_stock"],
                    asset_account_id=asset if asset and asset != inventory.id else None,
                    reorder_point=x.get("reorder_point"),
                    preferred_vendor_id=vendors.get(x.get("preferred_vendor") or ""),
                    is_active=not x["inactive"], custom={})
        c.db.add(item)
        c.db.flush()
        c.remember("item", x["name"], item.id)
    return len(c.rec("item")), len(items)


def _qb_type(c: Ctx) -> dict[str, str]:
    return {a["name"]: a["qb_type"] for a in c.iif.get("accounts", [])}


def step_opening(c: Ctx, limit: int):
    if c.rec("opening"):
        return 1, 1
    types = _qb_type(c)
    accounts = c.rec("account")
    by_app: dict[int, Decimal] = defaultdict(lambda: ZERO)
    ar_ap = ZERO
    for a in c.data["trial_balance"]["accounts"]:
        bal = a["debit"] - a["credit"]
        if types.get(a["name"]) in ("AR", "AP"):
            ar_ap += bal
            continue
        app = accounts.get(a["name"])
        if app is None:
            raise BusinessError(f"Account '{a['name']}' from the Trial Balance has no account here")
        by_app[app] += bal
    clearing = c.clearing()
    memo = f"Opening balances from QuickBooks at {c.cutover:%d %b %Y}"
    lines = [LineIn(acc, debit=v if v > 0 else ZERO, credit=-v if v < 0 else ZERO, description=memo)
             for acc, v in by_app.items() if v != 0]
    if ar_ap:
        lines.append(LineIn(clearing.id, debit=ar_ap if ar_ap > 0 else ZERO, credit=-ar_ap if ar_ap < 0 else ZERO,
                            description="Customers' and suppliers' open items, brought in one by one"))
    entry_id = None
    if len(lines) >= 2:
        entry = post_entry(c.db, c.cutover, lines, memo=memo, source_type="migration", source_id=c.s.id,
                           user_id=c.user_id)
        entry_id = entry.id
    c.remember("opening", "trial_balance", entry_id)
    return 1, 1


def _open_items(c: Ctx, kind: str) -> list[dict]:
    rep = c.data.get(kind)
    if not rep:
        return []
    return [dict(i, key=f"{i['name']}|{i['type']}|{i['num'] or ''}|{n}") for n, i in enumerate(rep["items"])]


def step_invoices(c: Ctx, limit: int):
    items = _open_items(c, "open_invoices")
    done = c.rec("invoice")
    custs, jobs = c.rec("customer"), c.rec("job")
    resolve = Resolver(list(custs) + list(jobs))
    ar = account_by_key(c.db, "accounts_receivable")
    clearing, exempt = c.clearing(), c.exempt()
    for i in _todo(items, done, lambda i: i["key"])[:limit]:
        full = resolve(i["name"])
        if full is None:
            raise BusinessError(f"Open Invoices: '{i['name']}' isn't a customer that was brought in")
        cid = custs.get(full.split(":")[0]) or custs.get(full)
        job_id = jobs.get(full) if ":" in full else None
        amount = i["open_balance"]
        original = f"QuickBooks {i['type'].lower()} {i['num'] or ''}".strip()
        when = i["date"] or c.cutover
        desc = f"Balance of {original} dated {when:%d %b %Y}, brought forward"
        if amount > 0:
            due = max(i.get("due_date") or when, when)
            inv = Invoice(number=next_number(c.db, "invoice"), customer_id=cid, invoice_date=when, due_date=due,
                          status="open", job_id=job_id, reference=(original[:60]),
                          memo=f"Brought forward from QuickBooks" + (f"; P.O. {i['po']}" if i.get("po") else ""),
                          subtotal=amount, tax_total=ZERO, total=amount, amount_paid=ZERO, created_by=c.user_id)
            inv.lines.append(InvoiceLine(line_no=1, description=desc, quantity=Decimal("1"), unit_price=amount,
                                         tax_code_id=exempt, tax_rate=ZERO, amount=amount, tax_amount=ZERO,
                                         income_account_id=clearing.id))
            c.db.add(inv)
            c.db.flush()
            entry = post_entry(c.db, c.cutover, [
                LineIn(ar.id, debit=amount, description=f"Invoice {inv.number} ({original})", customer_id=cid),
                LineIn(clearing.id, credit=amount, description=f"Invoice {inv.number} ({original})")],
                memo=f"Invoice {inv.number} brought forward from QuickBooks", source_type="invoice",
                source_id=inv.id, user_id=c.user_id)
            inv.journal_entry_id = entry.id
            c.remember("invoice", i["key"], inv.id)
        else:
            amount = -amount
            cn = CreditNote(number=next_number(c.db, "credit_note"), customer_id=cid, credit_date=when,
                            memo=f"Unused credit brought forward from QuickBooks ({original})",
                            subtotal=amount, tax_total=ZERO, total=amount, status="posted", created_by=c.user_id)
            cn.lines.append(CreditNoteLine(line_no=1, description=desc, quantity=Decimal("1"), unit_price=amount,
                                           tax_code_id=exempt, tax_rate=ZERO, amount=amount, tax_amount=ZERO,
                                           income_account_id=clearing.id))
            c.db.add(cn)
            c.db.flush()
            entry = post_entry(c.db, c.cutover, [
                LineIn(clearing.id, debit=amount, description=f"Credit note {cn.number} ({original})"),
                LineIn(ar.id, credit=amount, description=f"Credit note {cn.number} ({original})", customer_id=cid)],
                memo=f"Credit note {cn.number} brought forward from QuickBooks", source_type="credit_note",
                source_id=cn.id, user_id=c.user_id)
            cn.journal_entry_id = entry.id
            c.remember("invoice", i["key"], cn.id)
    return len(c.rec("invoice")), len(items)


def step_bills(c: Ctx, limit: int):
    items = _open_items(c, "unpaid_bills")
    done = c.rec("bill")
    vendors = c.rec("vendor")
    resolve = Resolver(vendors)
    ap = account_by_key(c.db, "accounts_payable")
    clearing, exempt = c.clearing(), c.exempt()
    for i in _todo(items, done, lambda i: i["key"])[:limit]:
        full = resolve(i["name"])
        if full is None:
            raise BusinessError(f"Unpaid Bills: '{i['name']}' isn't a supplier that was brought in")
        vid = vendors[full]
        amount = i["open_balance"]
        original = f"QuickBooks {i['type'].lower()} {i['num'] or ''}".strip()
        when = i["date"] or c.cutover
        desc = f"Balance of {original} dated {when:%d %b %Y}, brought forward"
        if amount > 0:
            due = max(i.get("due_date") or when, when)
            bill = Bill(number=next_number(c.db, "bill"), vendor_id=vid, vendor_ref=(i["num"] or "")[:60] or None,
                        bill_date=when, due_date=due, status="open", amount_paid=ZERO,
                        memo="Brought forward from QuickBooks", subtotal=amount, tax_total=ZERO, total=amount,
                        created_by=c.user_id)
            bill.lines.append(BillLine(line_no=1, account_id=clearing.id, description=desc, quantity=Decimal("1"),
                                       unit_price=amount, tax_code_id=exempt, tax_rate=ZERO, amount=amount,
                                       tax_amount=ZERO))
            c.db.add(bill)
            c.db.flush()
            entry = post_entry(c.db, c.cutover, [
                LineIn(clearing.id, debit=amount, description=f"Bill {bill.number} ({original})"),
                LineIn(ap.id, credit=amount, description=f"Bill {bill.number} ({original})", vendor_id=vid)],
                memo=f"Bill {bill.number} brought forward from QuickBooks", source_type="bill", source_id=bill.id,
                user_id=c.user_id)
            bill.journal_entry_id = entry.id
            c.remember("bill", i["key"], bill.id)
        else:
            amount = -amount
            entry = post_entry(c.db, c.cutover, [
                LineIn(ap.id, debit=amount, description=f"Supplier credit {original}", vendor_id=vid),
                LineIn(clearing.id, credit=amount, description=f"Supplier credit {original}")],
                memo=f"Supplier credit brought forward from QuickBooks ({original})", source_type="migration",
                source_id=c.s.id, user_id=c.user_id)
            c.remember("bill", i["key"], entry.id)
    return len(c.rec("bill")), len(items)


def step_stock(c: Ctx, limit: int):
    from server.services.stock_moves import _apply

    iv = c.data.get("inventory_valuation")
    rows = [r for r in (iv["items"] if iv else []) if r["on_hand"] or r["asset_value"]]
    rows = [dict(r, key=":".join(r["path"])) for r in rows]
    done = c.rec("stock")
    items = c.rec("item")
    resolve = Resolver(items)
    for r in _todo(rows, done, lambda r: r["key"])[:limit]:
        full = resolve(r["path"])
        item = c.db.get(Item, items[full]) if full and items.get(full) else None
        if item is None:
            c.remember("stock", r["key"], None)
            continue
        if not item.track_stock:
            item.track_stock = True
        _apply(c.db, item, r["on_hand"], r["asset_value"], c.cutover, "migration", c.s.id, None,
               "Opening stock from QuickBooks")
        c.remember("stock", r["key"], item.id)
    return len(c.rec("stock")), len(rows)


def step_archive(c: Ctx, limit: int):
    jn = c.data.get("journal")
    if not jn or not c.settings.get("options", {}).get("archive", True):
        return 0, 0
    txns = [t for t in jn["transactions"] if t["date"] <= c.cutover]
    done = c.rec("archive")
    accounts = c.rec("account")
    for t in _todo(txns, done, lambda t: t["trans_no"])[:limit * 2]:
        e = QbArchiveEntry(session_id=c.s.id, trans_no=t["trans_no"][:30], txn_type=(t.get("type") or "")[:40] or None,
                           txn_date=t["date"], num=(t.get("num") or "")[:60] or None,
                           name=next((l["name"] for l in t["lines"] if l.get("name")), None),
                           memo=t.get("memo"), amount=sum((l["debit"] for l in t["lines"]), ZERO))
        for n, l in enumerate(t["lines"], start=1):
            e.lines.append(QbArchiveLine(line_no=n, account=l["account"][:300], account_id=accounts.get(l["account"]),
                                         name=(l.get("name") or "")[:300] or None, memo=l.get("memo"),
                                         debit=l["debit"], credit=l["credit"]))
        c.db.add(e)
        c.db.flush()
        c.remember("archive", t["trans_no"], e.id)
    return len(c.rec("archive")), len(txns)


def step_compare(c: Ctx, limit: int):
    from server.migration.reconcile import compare

    c.s.result = store.jsonable(compare(c.db, c.s))
    return 1, 1


RUNNERS = {"accounts": step_accounts, "customers": step_customers, "vendors": step_vendors, "jobs": step_jobs,
           "items": step_items, "opening": step_opening, "invoices": step_invoices, "bills": step_bills,
           "stock": step_stock, "archive": step_archive, "compare": step_compare}


def run(db: Session, session: MigrationSession, user_id: Optional[int], seconds: float = 3.0,
        batch: Optional[int] = None, commit: Optional[Callable[[], None]] = None) -> dict:
    """Do the next batches for up to `seconds`, then report progress. Call again until finished.
    Each batch is saved (commit) as soon as it's done, so a failure only undoes the batch it was in."""
    batch = batch or BATCH
    if session.status not in ("loading",):
        raise BusinessError("This import isn't loading")
    c = Ctx(db, session, user_id)
    start = time.monotonic()
    progress = dict(session.progress or {})
    steps = progress.setdefault("steps", {})
    for key, label in STEPS:
        st = steps.get(key, {})
        if st.get("finished"):
            continue
        while True:
            done, total = RUNNERS[key](c, batch)
            db.flush()
            steps[key] = {"label": label, "done": done, "total": total, "finished": done >= total}
            progress["current"] = key
            session.progress = store.jsonable(progress)
            if commit:
                commit()
            if done >= total or time.monotonic() - start > seconds:
                break
        if not steps[key]["finished"]:
            return _report(session, finished=False)
        if time.monotonic() - start > seconds:
            break
    finished = all(steps.get(k, {}).get("finished") for k, _ in STEPS)
    if finished:
        session.status = "loaded"
        progress["current"] = None
        session.progress = store.jsonable(progress)
    return _report(session, finished=finished)


def _report(session: MigrationSession, finished: bool) -> dict:
    steps = (session.progress or {}).get("steps", {})
    return {"status": session.status, "finished": finished, "current": (session.progress or {}).get("current"),
            "steps": [{"key": k, "label": label, **steps.get(k, {"done": 0, "total": None, "finished": False})}
                      for k, label in STEPS]}


def finish(db: Session, session: MigrationSession) -> dict:
    """After the comparison has been checked: tidy up and close the import."""
    from server.services.posting import account_balance

    if session.status != "loaded":
        raise BusinessError("Finish the import first")
    c = Ctx(db, session, None)
    made_inactive = []
    accounts = c.rec("account")
    qb_inactive = {a["name"] for a in c.iif.get("accounts", []) if a.get("inactive")}
    mapped = set(v for v in accounts.values() if v)
    from server.models import JournalLine

    used = set(db.scalars(select(JournalLine.account_id).distinct()))
    used |= set(db.scalars(select(Item.income_account_id).distinct())) | \
        set(x for x in db.scalars(select(Item.expense_account_id).distinct()) if x)
    clearing = c.clearing()
    if account_balance(db, clearing.id, session.cutover_date) == 0:
        clearing.is_active = False
        made_inactive.append(clearing.name)
    for name in qb_inactive:
        acc = db.get(Account, accounts.get(name)) if accounts.get(name) else None
        if acc and acc.is_active and account_balance(db, acc.id, session.cutover_date) == 0 and acc.system_key is None:
            acc.is_active = False
            made_inactive.append(acc.name)
    if session.settings.get("options", {}).get("deactivate_unused", True):
        from server.payroll.settings import get_settings

        used |= {v for v in get_settings(db)["accounts"].values() if v}  # payroll posts to these
        for acc in db.scalars(select(Account).where(Account.is_active.is_(True), Account.system_key.is_(None))):
            if acc.id not in mapped and acc.id not in used:
                acc.is_active = False
                made_inactive.append(acc.name)
    session.status = "finished"
    session.finished_at = datetime.now(timezone.utc)
    return {"made_inactive": sorted(made_inactive)}
