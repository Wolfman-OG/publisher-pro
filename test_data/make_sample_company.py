#!/usr/bin/env python3
"""Create a sample Jamaican hardware company in Publisher Pro, with a year of activity (2026).

Run it on the computer where Publisher Pro is installed, with an administrator's login:

    python3 make_sample_company.py

It makes a NEW company file and only writes there. Your existing company is not changed.
All names, numbers and amounts are made up. Needs only Python 3.
"""
import argparse
import base64
import getpass
import json
import random
import sys
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from datetime import date, timedelta

NAME = "Sample - Blue Mountain Hardware Ltd"
YEAR = 2026
rng = random.Random(876)
problems: list[str] = []


class Api:
    def __init__(self, base):
        self.base, self.token, self.company = base.rstrip("/"), None, "main"

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode())
        req.add_header("Content-Type", "application/json")
        req.add_header("X-Company", self.company)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path}: {e.code} {e.read().decode()[:300]}") from None

    def get(self, p):
        return self.call("GET", p)

    def post(self, p, b=None):
        return self.call("POST", p, b if b is not None else {})

    def put(self, p, b):
        return self.call("PUT", p, b)


def attempt(label, fn, *args):
    """Run one step; note a failure and carry on, so one problem doesn't lose the rest."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001
        problems.append(f"{label}: {exc}")
        return None


def d(month, day):
    return date(YEAR, month, min(day, monthrange(YEAR, month)[1]))


def workday(month, day):
    x = d(month, day)
    if x.weekday() == 6:  # closed on Sunday
        x += timedelta(days=1 if x.day < monthrange(YEAR, month)[1] else -1)
    return x


# code, name, unit, selling price, cost, average sold per month
PRODUCTS = [
    ("CEMENT-42", "Cement 42.5 kg bag", "bag", 1950, 1550, 620),
    ("REBAR-12", "Steel rebar 1/2 in x 20 ft", "length", 1850, 1420, 260),
    ("REBAR-38", "Steel rebar 3/8 in x 20 ft", "length", 1120, 850, 240),
    ("LUMBER-2X4", "Lumber 2x4 x 12 ft", "each", 1650, 1180, 220),
    ("PLY-34", "Plywood 3/4 in 4x8", "sheet", 9800, 7400, 45),
    ("BLOCK-6", "Concrete block 6 in", "each", 190, 135, 1800),
    ("SAND-YD", "Washed sand", "yard", 9500, 6800, 30),
    ("ZINC-10", "Zinc roofing sheet 10 ft", "sheet", 3400, 2550, 130),
    ("NAIL-3", "Nails 3 in", "lb", 280, 175, 300),
    ("WIRE-TIE", "Tie wire", "lb", 320, 210, 120),
    ("PVC-12", "PVC pipe 1/2 in x 19 ft", "length", 780, 520, 150),
    ("PVC-4", "PVC drain pipe 4 in x 19 ft", "length", 5200, 3800, 30),
    ("ELB-12", "PVC elbow 1/2 in", "each", 90, 45, 400),
    ("TAPE-PT", "Thread seal tape", "roll", 120, 60, 150),
    ("CABLE-12", "Electrical cable 12 AWG", "metre", 260, 170, 900),
    ("BREAKER-20", "Circuit breaker 20 A", "each", 1450, 950, 60),
    ("BULB-LED", "LED bulb 12 W", "each", 450, 260, 180),
    ("TILE-16", "Floor tile 16x16 (box)", "box", 4300, 3100, 70),
    ("GROUT-5", "Tile grout 5 lb", "bag", 850, 560, 50),
    ("TOOL-HAMMER", "Claw hammer", "each", 1600, 1000, 35),
    ("TOOL-SAW", "Hand saw 22 in", "each", 2100, 1350, 20),
    ("TOOL-TAPE", "Measuring tape 25 ft", "each", 1150, 700, 40),
    ("TOOL-DRILL", "Cordless drill 18 V", "each", 22500, 16500, 8),
    ("MACHETE", "Machete 22 in", "each", 1300, 850, 45),
    ("BARROW", "Wheelbarrow", "each", 12500, 9200, 10),
]
# scale the monthly volumes to a busy store (about J$140 million of sales a year)
PRODUCTS = [(*p[:3], round(p[3] * 1.06 / 5) * 5, p[4], p[5] * 7) for p in PRODUCTS]
SERVICES = [("DELIVERY", "Delivery within parish", "trip", 4500), ("TOOL-RENT", "Tool rental", "day", 3000),
            ("CUT-SVC", "Cutting and bending service", "hour", 2500), ("INSTALL", "Installation labour", "hour", 3500),
            ("SITE-VISIT", "Site visit and estimate", "each", 6000)]

VENDORS = [  # name, town, terms, kind, product codes
    ("Island Cement Distributors", "Kingston 11", 30, "Materials", ["CEMENT-42", "BLOCK-6", "SAND-YD", "GROUT-5"]),
    ("Caribbean Steel Supplies", "Spanish Town", 30, "Materials", ["REBAR-12", "REBAR-38", "ZINC-10", "NAIL-3", "WIRE-TIE"]),
    ("Cockpit Country Lumber Co.", "Falmouth", 15, "Materials", ["LUMBER-2X4", "PLY-34"]),
    ("Kingston Plumbing Wholesale", "Kingston 5", 30, "Materials", ["PVC-12", "PVC-4", "ELB-12", "TAPE-PT"]),
    ("Portmore Electrical Imports", "Portmore", 30, "Materials", ["CABLE-12", "BREAKER-20", "BULB-LED"]),
    ("Mandeville Tile Centre", "Mandeville", 45, "Materials", ["TILE-16"]),
    ("Tradesman Tools Jamaica", "Kingston 10", 30, "Equipment", ["TOOL-HAMMER", "TOOL-SAW", "TOOL-TAPE",
                                                                "TOOL-DRILL", "MACHETE", "BARROW"]),
]
SERVICE_VENDORS = [("Jamaica Power Utility (sample)", "Utilities", "Electricity"),
                   ("Parish Water Supply (sample)", "Utilities", "Water"),
                   ("IslandLink Telecom (sample)", "Utilities", "Phone"),
                   ("Harbour View Properties", "Services", "Rent"),
                   ("SureGuard Security", "Services", "Security"),
                   ("Blue Line Fuel Station", "Services", "Fuel")]

CUSTOMERS = [  # name, town, terms (0 = cash), orders per month
    ("Walk-in Cash Customer", "Papine", 0, 0), ("Brown's Construction Ltd", "Kingston 6", 30, 6),
    ("Campbell & Sons Builders", "Portmore", 30, 5), ("Reid Property Developers", "Kingston 8", 45, 4),
    ("Morant Bay Contractors", "Morant Bay", 30, 3), ("Grant Plumbing Services", "Half Way Tree", 15, 4),
    ("Thompson Electrical", "Spanish Town", 15, 3), ("St. Andrew Community School", "Kingston 19", 30, 2),
    ("Hillside Guest House", "Port Antonio", 30, 1), ("Williams Roofing", "May Pen", 30, 3),
    ("Marcia Bennett", "Mona", 15, 1), ("Devon Clarke", "Gordon Town", 15, 1),
    ("Liguanea Apartments Strata", "Kingston 6", 30, 2), ("Mavis Bank Farmers Co-op", "Mavis Bank", 30, 2),
    ("Ocho Rios Resort Maintenance", "Ocho Rios", 45, 2), ("Patrick Henry Masonry", "Papine", 15, 3),
]


def build(api):
    gct = {t["code"]: t["id"] for t in api.get("/api/tax-codes")}
    accounts = api.get("/api/accounts")
    acct = {a["code"]: a["id"] for a in accounts}
    bank, savings, cash = acct["1010"], acct["1020"], acct["1000"]

    def by_name(*words, types=("expense",)):
        for w in words:
            for a in accounts:
                if a["type"] in types and w.lower() in a["name"].lower():
                    return a["id"]
        return next(a["id"] for a in accounts if a["type"] in types)

    print("  opening balances...")
    api.post("/api/journal", {"entry_date": str(d(1, 1)), "memo": "Owner's opening investment", "lines": [
        {"account_id": bank, "debit": 14_000_000}, {"account_id": savings, "debit": 2_000_000},
        {"account_id": cash, "debit": 150_000}, {"account_id": acct["3000"], "credit": 16_150_000}]})

    print("  warehouses, vendors, items, customers...")
    yard = attempt("yard warehouse", api.post, "/api/warehouses", {"name": "Back Yard", "code": "YARD"})
    types = {v["name"]: v for v in api.get("/api/vendor-types")}
    for n in ("Materials", "Equipment", "Utilities", "Services"):
        if n not in types:
            types[n] = attempt(f"supplier type {n}", api.post, "/api/vendor-types", {"name": n})

    def vendor(name, town, terms, kind, **extra):
        body = {"name": name, "address": f"{town}, Jamaica", "terms_days": terms,
                "phone": f"876-555-{rng.randrange(1000, 9999)}",
                "email": f"accounts@{''.join(c for c in name.lower() if c.isalnum())[:18]}.example",
                "trn": f"{rng.randrange(100, 999)}-{rng.randrange(100, 999)}-{rng.randrange(100, 999)}", **extra}
        if types.get(kind):
            body["vendor_type_id"] = types[kind]["id"]
        return api.post("/api/vendors", body)["id"]

    supplier = {}
    for name, town, terms, kind, codes in VENDORS:
        vid = vendor(name, town, terms, kind)
        supplier.update({c: vid for c in codes})
    service_vendor = {what: vendor(name, "Kingston", 15, kind) for name, kind, what in SERVICE_VENDORS}

    existing = {i["code"]: i for i in api.get("/api/items")}
    item = {}
    for code, name, unit, price, cost, monthly in PRODUCTS:
        body = {"code": code, "name": name, "kind": "product", "unit": unit, "price": price, "cost": cost,
                "tax_code_id": gct["S"], "track_stock": True, "preferred_vendor_id": supplier[code],
                "reorder_point": max(monthly // 12, 2), "reorder_qty": max(monthly // 5, 5),
                "barcode": f"876{rng.randrange(10**9, 10**10)}"}
        old = existing.get(code)
        if old:
            row = api.put(f"/api/items/{old['id']}", body)
        else:
            row = api.post("/api/items", body)
        item[code] = row["id"]
    for code, name, unit, price in SERVICES:
        body = {"code": code, "name": name, "kind": "service", "unit": unit, "price": price, "tax_code_id": gct["S"]}
        old = existing.get(code)
        item[code] = (api.put(f"/api/items/{old['id']}", body) if old else api.post("/api/items", body))["id"]

    price = {p[0]: p[3] for p in PRODUCTS} | {s[0]: s[3] for s in SERVICES}
    label = {p[0]: p[1] for p in PRODUCTS} | {s[0]: s[1] for s in SERVICES}
    cost = {p[0]: p[4] for p in PRODUCTS}

    level = attempt("price level", api.post, "/api/price-levels", {"name": "Contractor", "percent": -5})
    customer = {}
    for name, town, terms, _ in CUSTOMERS:
        body = {"name": name, "address": f"{town}, Jamaica", "terms_days": terms,
                "phone": f"876-555-{rng.randrange(1000, 9999)}",
                "email": f"{''.join(c for c in name.lower() if c.isalnum())[:18]}@example.com"}
        if level and any(w in name for w in ("Construction", "Builders", "Contractors", "Developers", "Roofing")):
            body["price_level_id"] = level["id"]
        customer[name] = api.post("/api/customers", body)["id"]

    for applies, name in (("customer", "Site contact"), ("item", "Aisle"), ("vendor", "Account number")):
        attempt(f"custom field {name}", api.post, "/api/custom-fields", {"applies_to": applies, "name": name})

    # Opening stock: about two months' worth of everything.
    api.post("/api/inventory/adjustments", {"adjustment_date": str(d(1, 2)), "reason": "Opening stock count",
             "account_id": acct["3000"], "lines": [
                 {"item_id": item[p[0]], "change": int(p[5] * 0.4), "unit_cost": p[4]} for p in PRODUCTS]})

    def line(code, qty):
        return {"item_id": item[code], "description": label[code], "quantity": qty,
                "unit_price": price[code], "tax_code_id": gct["S"]}

    def basket(big):
        codes = rng.sample([p for p in PRODUCTS], rng.randint(2, 5) if big else rng.randint(1, 3))
        lines = []
        for p in codes:
            share = rng.uniform(0.01, 0.05) if big else rng.uniform(0.004, 0.012)
            qty = max(1, round(p[5] * share))
            sold[p[0]] = sold.get(p[0], 0) + qty
            lines.append(line(p[0], qty))
        if big and rng.random() < 0.3:
            lines.append(line("DELIVERY", 1))
        return lines

    sold: dict = {}
    unpaid_inv: list = []    # (pay_date, customer_id, invoice)
    unpaid_bills: list = []  # (pay_date, vendor_id, bill)
    jobs = []
    for cname, jname in (("Reid Property Developers", "Barbican townhouses"),
                         ("Brown's Construction Ltd", "Stony Hill residence"),
                         ("St. Andrew Community School", "Classroom block repairs")):
        j = attempt(f"job {jname}", api.post, "/api/jobs", {"customer_id": customer[cname], "name": jname,
                    "estimated_income": 2_500_000, "estimated_cost": 1_800_000, "start_date": str(d(3, 1))})
        if j:
            jobs.append((customer[cname], j["id"]))

    def expense(month, day, what, account_words, amount, tax="S"):
        attempt(f"expense {what} month {month}", api.post, "/api/expenses", {
            "vendor_id": service_vendor[what], "expense_date": str(workday(month, day)), "method": "bank_transfer",
            "account_id": bank, "lines": [{"account_id": by_name(*account_words), "description": what,
                                           "unit_price": amount, "tax_code_id": gct[tax]}]})

    for m in range(1, 13):
        print(f"  {date(YEAR, m, 1):%B %Y}: purchases, sales, payments, expenses...")
        season = {1: .9, 2: .92, 3: 1.0, 4: 1.05, 5: 1.08, 6: 1.1, 7: 1.0, 8: .95, 9: .92, 10: .95, 11: 1.08,
                  12: 1.2}[m]

        # Restock what was sold last month, through purchase orders turned into bills.
        if m > 1:
            by_vendor: dict = {}
            for code, qty in sold.items():
                by_vendor.setdefault(supplier[code], []).append(
                    {"item_id": item[code], "description": label[code], "quantity": qty,
                     "unit_price": cost[code], "tax_code_id": gct["S"]})
            sold.clear()
            for vid, lines in by_vendor.items():
                def restock(vid=vid, lines=lines):
                    po = api.post("/api/purchase-orders", {"vendor_id": vid, "order_date": str(workday(m, 2)),
                                  "expected_date": str(workday(m, 5)), "lines": lines})
                    bill = api.post("/api/bills/from-order", {"purchase_order_id": po["id"],
                                    "bill_date": str(workday(m, 5)), "vendor_ref": f"SI-{m:02d}{vid:03d}"})
                    unpaid_bills.append((workday(m, 5) + timedelta(days=28), vid, bill))
                attempt(f"restock month {m}", restock)

        # Credit sales.
        for cname, _, terms, per_month in CUSTOMERS:
            for _ in range(round(per_month * season)):
                day = workday(m, rng.randint(3, 28))
                body = {"customer_id": customer[cname], "invoice_date": str(day), "lines": basket(True)}
                for cid, jid in jobs:
                    if cid == customer[cname] and m >= 3 and rng.random() < 0.5:
                        body["job_id"] = jid
                inv = attempt("invoice", api.post, "/api/invoices", body)
                if inv:
                    # most pay near the due date, some late, a few not yet
                    late = rng.choice([-5, -2, 0, 0, 3, 7, 12, 35])
                    unpaid_inv.append((day + timedelta(days=terms + late), customer[cname], inv))

        # Counter (cash, card) sales.
        for _ in range(round(45 * season)):
            attempt("sales receipt", api.post, "/api/sales-receipts", {
                "customer_id": customer["Walk-in Cash Customer"], "receipt_date": str(workday(m, rng.randint(2, 28))),
                "method": rng.choice(["cash", "cash", "card", "card", "bank_transfer"]),
                "deposit_account_id": bank, "lines": basket(False)})

        # Money in.
        month_end = d(m, 31)
        for row in sorted([r for r in unpaid_inv if r[0] <= month_end], key=lambda r: r[0]):
            unpaid_inv.remove(row)
            when, cid, inv = row
            when = max(when, date.fromisoformat(inv["invoice_date"]), d(m, 1))
            amount = float(inv["total"])
            if rng.random() < 0.06:
                amount = round(amount * 0.5, 2)  # part payment
            attempt("customer payment", api.post, "/api/payments", {
                "customer_id": cid, "payment_date": str(min(when, month_end)), "amount": amount,
                "method": rng.choice(["cheque", "bank_transfer", "bank_transfer", "cash"]),
                "deposit_account_id": bank, "allocations": [{"invoice_id": inv["id"], "amount": amount}]})

        # Money out to suppliers.
        for row in [r for r in unpaid_bills if r[0] <= month_end]:
            unpaid_bills.remove(row)
            when, vid, bill = row
            attempt("bill payment", api.post, "/api/bill-payments", {
                "vendor_id": vid, "payment_date": str(max(when, d(m, 1))), "method": "cheque", "account_id": bank,
                "allocations": [{"bill_id": bill["id"], "amount": bill["total"]}]})

        expense(m, 1, "Rent", ("rent",), 285_000)
        expense(m, 12, "Electricity", ("electric", "utilit"), rng.randrange(88_000, 130_000))
        expense(m, 14, "Water", ("water", "utilit"), rng.randrange(14_000, 26_000), "E")
        expense(m, 16, "Phone", ("telephone", "phone", "internet", "utilit"), 24_500)
        expense(m, 20, "Security", ("security",), 96_000)
        for day in (6, 20):
            expense(m, day, "Fuel", ("vehicle fuel", "fuel", "motor"), rng.randrange(28_000, 45_000), "E")

    return {"gct": gct, "accounts": accounts, "acct": acct, "item": item, "price": price, "line": line,
            "customer": customer, "jobs": jobs, "yard": yard, "by_name": by_name, "vendor": vendor}


def payroll(api, c):
    print("  payroll: employees and 12 months of pay runs (the slow part)...")
    bank = c["acct"]["1010"]
    staff = [("Andre", "Campbell", "Store Manager", 3_600_000), ("Kerry-Ann", "Brown", "Accounts Officer", 2_700_000),
             ("Dwayne", "Reid", "Sales Supervisor", 2_200_000), ("Shanice", "Grant", "Cashier", 1_350_000),
             ("Omar", "Williams", "Counter Sales", 1_300_000), ("Tanisha", "Morgan", "Counter Sales", 1_300_000),
             ("Ricardo", "Palmer", "Delivery Driver", 1_500_000), ("Jermaine", "Ellis", "Yard Foreman", 1_650_000)]
    for i, (first, last, title, salary) in enumerate(staff):
        attempt(f"employee {first}", api.post, "/api/payroll/employees", {
            "first_name": first, "last_name": last, "job_title": title, "annual_salary": salary,
            "pay_frequency": "monthly", "pay_type": "salary", "hire_date": str(date(2022 + i % 3, 2 + i, 1)),
            "date_of_birth": str(date(1980 + i * 2, 3, 10 + i)), "trn": f"9{i:02d}-000-{100 + i}",
            "nis_number": f"S{100000 + i}", "pension_percent": 5 if salary > 2_000_000 else 0,
            "employer_pension_percent": 5 if salary > 2_000_000 else 0})
    hourly = []
    for i, (first, last) in enumerate((("Kemar", "Lewis"), ("Nadine", "Foster"))):
        e = attempt(f"employee {first}", api.post, "/api/payroll/employees", {
            "first_name": first, "last_name": last, "job_title": "Yard Helper", "pay_type": "hourly",
            "pay_frequency": "weekly", "hourly_rate": 550, "hire_date": str(d(11, 2)),
            "date_of_birth": str(date(1999, 5, 5 + i)), "trn": f"8{i:02d}-000-{200 + i}", "nis_number": f"W{200000 + i}"})
        if e:
            hourly.append(e["id"])

    def run(freq, start, end, pay_date, pay=True):
        r = api.post("/api/payroll/runs", {"frequency": freq, "period_start": str(start), "period_end": str(end),
                     "pay_date": str(pay_date)})
        api.post(f"/api/payroll/runs/{r['id']}/approve", {"reviewed_by": "Andre Campbell"})
        if pay:
            api.post(f"/api/payroll/runs/{r['id']}/pay", {"account_id": bank, "payment_date": str(pay_date)})

    for m in range(1, 13):
        attempt(f"monthly pay run {m}", run, "monthly", d(m, 1), d(m, 31), workday(m, 27))
        if m < 12:  # December's statutory deductions are left for you to pay
            attempt(f"statutory payment {m}", api.post, "/api/payroll/statutory-payments", {
                "period": f"{YEAR}-{m:02d}", "payment_date": str(workday(m + 1, 12)), "account_id": bank})
    start = d(12, 7)  # Monday
    for week in range(3):
        monday = start + timedelta(weeks=week)
        for e in hourly:
            for offset in range(6):
                attempt("timesheet", api.post, "/api/payroll/timesheets", {
                    "employee_id": e, "work_date": str(monday + timedelta(days=offset)),
                    "hours": 8 if offset < 5 else 4, "overtime_hours": rng.choice([0, 0, 1, 2])})
        if week < 2:  # the third week's timesheets are left for you to run
            attempt(f"weekly pay run {week + 1}", run, "weekly", monday, monday + timedelta(days=6),
                    monday + timedelta(days=4))


def extras(api, c):
    acct, line, cust, item = c["acct"], c["line"], c["customer"], c["item"]
    bank, savings = acct["1010"], acct["1020"]
    print("  estimates, orders, credit notes, recurring invoices...")
    for i, cname in enumerate(("Reid Property Developers", "Campbell & Sons Builders", "Marcia Bennett",
                               "Hillside Guest House", "Williams Roofing", "Devon Clarke")):
        e = attempt("estimate", api.post, "/api/estimates", {
            "customer_id": cust[cname], "estimate_date": str(d(12, 3 + i * 3)), "expiry_date": str(date(2027, 1, 31)),
            "memo": "Materials quotation", "lines": [line("CEMENT-42", 40 + i * 10), line("BLOCK-6", 200),
                                                     line("REBAR-12", 25)]})
        if e and i == 0:
            attempt("estimate status", api.post, f"/api/estimates/{e['id']}/status", {"status": "accepted"})
            attempt("sales order from estimate", api.post, f"/api/estimates/{e['id']}/sales-order")
    attempt("sales order", api.post, "/api/sales-orders", {
        "customer_id": cust["Morant Bay Contractors"], "order_date": str(d(12, 22)),
        "lines": [line("ZINC-10", 60), line("LUMBER-2X4", 50)]})
    for cname, code, qty in (("Grant Plumbing Services", "PVC-12", 5), ("Brown's Construction Ltd", "TILE-16", 3),
                             ("Thompson Electrical", "CABLE-12", 20)):
        attempt("credit note", api.post, "/api/credit-notes", {
            "customer_id": cust[cname], "credit_date": str(d(12, 18)), "memo": "Goods returned",
            "lines": [line(code, qty)]})
    for name, cname, freq, code, qty in (
            ("Monthly tool rental", "Liguanea Apartments Strata", "monthly", "TOOL-RENT", 4),
            ("Quarterly maintenance supplies", "Ocho Rios Resort Maintenance", "quarterly", "BULB-LED", 40)):
        attempt(f"recurring {name}", api.post, "/api/recurring", {
            "name": name, "customer_id": cust[cname], "frequency": freq, "next_date": str(date(2027, 1, 1)),
            "lines": [line(code, qty)]})

    print("  banking and inventory...")
    for m in (3, 6, 9, 12):
        attempt("transfer to savings", api.post, "/api/banking/transfers", {
            "transfer_date": str(workday(m, 24)), "from_account_id": bank, "to_account_id": savings,
            "amount": 500_000, "memo": "Savings"})
    rows = ["Date,Description,Amount", "2026-12-01,OPENING CHARGES,-1250.00", "2026-12-24,SAVINGS TRANSFER,-500000.00",
            "2026-12-31,MONTHLY SERVICE CHARGE,-2450.00", "2026-12-31,INTEREST EARNED,8312.55"]
    pays = [p for p in api.get("/api/payments") if str(p.get("payment_date", "")).startswith(f"{YEAR}-12")]
    rows += [f"{p['payment_date']},DEPOSIT {p['number']},{float(p['amount']):.2f}" for p in pays[:12]]
    attempt("bank statement import", api.post, "/api/banking/statements/import", {
        "account_id": bank, "filename": "sample-december.csv",
        "content_base64": base64.b64encode("\n".join(rows).encode()).decode()})
    if c["yard"]:
        main = next((w["id"] for w in api.get("/api/warehouses") if w.get("is_default")), None)
        if main:
            attempt("stock transfer", api.post, "/api/stock-transfers", {
                "transfer_date": str(d(12, 28)), "from_warehouse_id": main, "to_warehouse_id": c["yard"]["id"],
                "lines": [{"item_id": item["BLOCK-6"], "quantity": 100}, {"item_id": item["SAND-YD"], "quantity": 5}]})
    attempt("damaged stock", api.post, "/api/inventory/adjustments", {
        "adjustment_date": str(d(11, 30)), "reason": "Rain-damaged cement",
        "lines": [{"item_id": item["CEMENT-42"], "change": -12}]})

    def kit():
        row = api.post("/api/items", {"code": "KIT-STARTER", "name": "Home starter tool kit", "kind": "assembly",
                       "price": 4500, "tax_code_id": c["gct"]["S"], "track_stock": True,
                       "components": [{"component_id": item[x], "quantity": 1}
                                      for x in ("TOOL-HAMMER", "TOOL-TAPE", "MACHETE")]})
        api.post("/api/builds", {"item_id": row["id"], "quantity": 5, "build_date": str(d(12, 15))})
    attempt("assembly kit", kit)

    def tracked(code, name, tracking, lots, qty, price, cost):
        row = api.post("/api/items", {"code": code, "name": name, "price": price, "cost": cost, "track_stock": True,
                       "tax_code_id": c["gct"]["S"], "tracking": tracking})
        api.post("/api/inventory/adjustments", {"adjustment_date": str(d(12, 1)), "reason": "First delivery",
                 "lines": [{"item_id": row["id"], "change": qty, "unit_cost": cost, "lots": lots}]})
    attempt("serial-numbered item", tracked, "GEN-3500", "Generator 3500 W", "serial",
            "SN1001\nSN1002\nSN1003\nSN1004", 4, 95_000, 72_000)
    attempt("lot-tracked item", tracked, "PAINT-WHT", "Emulsion paint white 5 gal", "lot",
            f"LOT-A {date(2027, 12, 31)} 30", 30, 14_500, 10_800)

    print("  fixed assets, loan, vehicles, budget, dollar supplier...")
    dep = c["by_name"]("depreciation")
    for name, account, cost, months, when in (("Delivery truck", "1510", 6_800_000, 60, d(1, 15)),
                                              ("Forklift", "1500", 2_400_000, 84, d(2, 10)),
                                              ("Shelving and counters", "1500", 950_000, 120, d(1, 5))):
        attempt(f"asset {name}", api.post, "/api/fixed-assets", {
            "name": name, "asset_account_id": acct[account], "depreciation_account_id": acct["1590"],
            "expense_account_id": dep, "purchase_date": str(when), "cost": cost, "life_months": months,
            "salvage_value": round(cost * 0.1)})
        attempt(f"pay for {name}", api.post, "/api/journal", {"entry_date": str(when), "memo": f"Bought {name}",
                "lines": [{"account_id": acct[account], "debit": cost}, {"account_id": bank, "credit": cost}]})
    attempt("depreciation", api.post, "/api/depreciation/run", {"through": str(d(11, 30))})

    def loan():
        ln = api.post("/api/loans", {"name": "Working capital loan", "lender": "Sample Credit Union",
                      "liability_account_id": acct["2700"], "interest_account_id": c["by_name"]("interest"),
                      "principal": 3_000_000, "annual_rate": 11.5, "start_date": str(d(3, 1)),
                      "first_payment_date": str(d(4, 1)), "term_months": 36, "received_into_account_id": bank})
        for m in range(4, 13):
            api.post(f"/api/loans/{ln['id']}/payments", {"payment_date": str(workday(m, 1)), "account_id": bank})
    attempt("loan", loan)

    def mileage():
        truck = api.post("/api/vehicles", {"name": "Isuzu delivery truck", "plate": "SAMPLE-1"})
        attempt("mileage rate", api.post, "/api/mileage/rates", {"effective_from": str(d(1, 1)),
                "cost_rate": 85, "billing_rate": 150})
        for i in range(24):
            cname = rng.choice(CUSTOMERS[1:])[0]
            api.post("/api/mileage/trips", {"trip_date": str(workday(1 + i // 2, 8 + (i % 2) * 12)),
                     "vehicle_id": truck["id"], "driver": "Ricardo Palmer", "distance": rng.randint(8, 95),
                     "purpose": f"Delivery to {cname}", "customer_id": cust[cname], "billable": i >= 20})
    attempt("mileage", mileage)

    attempt("budget", api.post, "/api/budgets", {"name": "2027 budget", "fiscal_year": 2027,
            "copy_from": "last_year", "increase_percent": 8})

    def usd():
        attempt("turn on USD", api.put, "/api/currencies/USD", {"is_active": True})
        for m in range(1, 13):
            api.post("/api/exchange-rates", {"currency": "USD", "rate_date": str(d(m, 1)), "rate": 157 + m * 0.35})
        vid = c["vendor"]("Miami Building Imports (sample)", "Miami, USA via Kingston", 30, "Materials", currency="USD")
        for m, amount in ((5, 4200), (10, 6100), (12, 3800)):
            api.post("/api/bills", {"vendor_id": vid, "bill_date": str(workday(m, 9)), "vendor_ref": f"MBI-{m}",
                     "lines": [{"account_id": acct.get("5010") or c["by_name"]("freight"), "description":
                                "Imported fittings", "unit_price": amount}]})
    attempt("US dollar supplier", usd)

    print("  users...")
    for user, full, role in (("maria", "Maria Sample (accountant)", "accountant"),
                             ("john", "John Sample (sales clerk)", "sales"),
                             ("auditor", "Audit Sample (viewer)", "viewer")):
        attempt(f"user {user}", api.post, "/api/users", {
            "username": user, "full_name": full, "role": role, "password": "Sample-Pass-2026"})


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8765", help="where Publisher Pro's server is")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", help="asked for if not given")
    args = ap.parse_args()
    api = Api(args.url)
    password = args.password or getpass.getpass(f"Publisher Pro password for {args.username}: ")
    try:
        api.token = api.post("/api/auth/login", {"username": args.username, "password": password})["token"]
    except urllib.error.URLError:
        sys.exit("Can't reach Publisher Pro. Run this on the computer where it is installed.")
    except RuntimeError as exc:
        sys.exit(f"Could not log in: {exc}")
    print(f"Creating '{NAME}' (this takes a few minutes)...")
    try:
        made = api.post("/api/companies", {"name": NAME, "country": "JM", "industry": "hardware",
                        "address": "12 Sample Road, Papine, Kingston 6", "phone": "876-555-0100",
                        "email": "info@bluemountainhardware.example", "trn": "000-000-000"})
    except RuntimeError as exc:
        sys.exit(f"Could not create the company: {exc}\nIf it already exists, delete it in the app first.")
    api.company, api.token = made["id"], None   # each company has its own login
    api.token = api.post("/api/auth/login", {"username": args.username, "password": password})["token"]
    context = build(api)
    attempt("payroll", payroll, api, context)
    extras(api, context)
    print(f"\nDone. In Publisher Pro, log out and choose '{NAME}' on the login window.")
    if problems:
        print(f"\n{len(problems)} step(s) did not work:")
        for p in problems[:40]:
            print("  -", p)


if __name__ == "__main__":
    main()
