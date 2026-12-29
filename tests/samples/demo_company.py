"""A realistic small Jamaican business over the last three months, used for
screen tests and for the app screenshots in each stage's delivery.

fill(api) works through the API, so the data is posted exactly as the app
would post it."""

from __future__ import annotations

import io
from datetime import date, timedelta


def month_start(d: date, back: int) -> date:
    y, m = d.year, d.month - back
    while m < 1:
        m += 12
        y -= 1
    return date(y, m, 1)


def logo_png() -> bytes:
    """A simple made-up logo: a teal circle with 'MB' and the company name."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (900, 260), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((10, 10, 250, 250), fill=(31, 111, 92, 255))
    d.ellipse((40, 40, 220, 220), outline=(255, 214, 102, 255), width=10)
    try:
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 92)
        name = ImageFont.truetype("DejaVuSans-Bold.ttf", 64)
        small = ImageFont.truetype("DejaVuSans.ttf", 36)
    except OSError:
        big = name = small = ImageFont.load_default()
    d.text((130, 130), "MB", font=big, fill="white", anchor="mm")
    d.text((285, 95), "Montego Bay", font=name, fill=(31, 111, 92, 255), anchor="lm")
    d.text((288, 170), "SUPPLIES LTD", font=small, fill=(90, 90, 90, 255), anchor="lm")
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def fill(api, today: date | None = None) -> dict:
    """Post three months of trading. Returns ids that tests may want."""
    t = today or date.today()
    m0, m1, m2 = month_start(t, 2), month_start(t, 1), month_start(t, 0)   # oldest to current month
    acc = {a["code"]: a for a in api.get("/api/accounts")}
    expense_accounts = {a["name"]: a["id"] for a in acc.values() if a["subtype"] == "expense"}

    def exp_acc(*names):
        for n in names:
            for k, v in expense_accounts.items():
                if n.lower() in k.lower():
                    return v
        return next(iter(expense_accounts.values()))

    api.post("/api/banking/deposits", {"account_id": acc["1010"]["id"], "deposit_date": (m0 + timedelta(days=1)).isoformat(),
                                       "received_from": "Owner", "lines": [{"account_id": acc["3000"]["id"],
                                                                            "description": "Owner's capital",
                                                                            "amount": "1500000"}]})
    parish = api.post("/api/custom-fields", {"applies_to": "customer", "name": "Parish", "kind": "choice",
                                             "choices": ["Kingston", "St. Andrew", "St. James", "St. Ann",
                                                         "Westmoreland", "Hanover"]})
    customers = {}
    for name, contact, phone, p, terms in (
            ("Negril Builders Ltd", "Paul Grant", "876-957-2000", "Westmoreland", 30),
            ("Ocho Rios Resort", "Ann Brown", "876-974-1000", "St. Ann", 30),
            ("Rose Hall Villas", "Marcia Reid", "876-953-4400", "St. James", 15),
            ("Kingston Contractors", "Devon Clarke", "876-922-3100", "Kingston", 30),
            ("Cash Sales", None, None, "St. James", 0)):
        customers[name] = api.post("/api/customers", {"name": name, "contact_name": contact, "phone": phone,
                                                      "terms_days": terms, "custom": {str(parish["id"]): p}})
    vendors = {}
    for name, terms in (("Caribbean Cement Co", 30), ("Island Paints Ltd", 30), ("Tile Importers Ltd", 15),
                        ("JPS", 14), ("Digicel Business", 14), ("Fairview Properties", 0)):
        vendors[name] = api.post("/api/vendors", {"name": name, "terms_days": terms})
    items = {}
    for code, name, price, cost, vendor, reorder in (
            ("CEM-42", "Cement 42.5kg bag", "1650", "1100", "Caribbean Cement Co", "80"),
            ("PNT-5G", "Exterior paint 5 gal", "14500", "9800", "Island Paints Ltd", "10"),
            ("TIL-12", "Floor tile 12x12 (box)", "4200", "2600", "Tile Importers Ltd", "40"),
            ("BLK-6", "6in concrete block", "210", "120", "Caribbean Cement Co", "500")):
        items[code] = api.post("/api/items", {"code": code, "name": name, "price": price, "cost": cost,
                                              "track_stock": True, "reorder_point": reorder,
                                              "preferred_vendor_id": vendors[vendor]["id"]})
    items["DEL"] = api.post("/api/items", {"code": "DEL", "name": "Delivery within 20 km", "kind": "service",
                                           "price": "3500"})
    items["LAB"] = api.post("/api/items", {"code": "LAB", "name": "Labour per day", "kind": "service",
                                           "price": "9000"})
    api.post("/api/inventory/adjustments", {"adjustment_date": (m0 + timedelta(days=1)).isoformat(),
                                            "account_id": acc["3000"]["id"], "reason": "Opening stock", "lines": [
        {"item_id": items["CEM-42"]["id"], "change": "200", "unit_cost": "1080"},
        {"item_id": items["PNT-5G"]["id"], "change": "25", "unit_cost": "9600"},
        {"item_id": items["TIL-12"]["id"], "change": "120", "unit_cost": "2550"},
        {"item_id": items["BLK-6"]["id"], "change": "2000", "unit_cost": "118"}]})

    def line(code, qty, price=None):
        it = items[code]
        return {"item_id": it["id"], "description": it["name"], "quantity": str(qty),
                "unit_price": str(price if price is not None else it["price"])}

    invoices = []
    for i, start in enumerate((m0, m1, m2)):
        bump = 1 + i * 0.15
        # Purchases
        api.post("/api/bills", {"vendor_id": vendors["Caribbean Cement Co"]["id"], "vendor_ref": f"CC-{4100 + i}",
                                "bill_date": (start + timedelta(days=3)).isoformat(),
                                "lines": [{"item_id": items["CEM-42"]["id"], "description": "Cement", "quantity": "150",
                                           "unit_price": "1100"},
                                          {"item_id": items["BLK-6"]["id"], "description": "Blocks", "quantity": "1500",
                                           "unit_price": "120"}]})
        api.post("/api/bills", {"vendor_id": vendors["Island Paints Ltd"]["id"], "vendor_ref": f"IP-{880 + i}",
                                "bill_date": (start + timedelta(days=6)).isoformat(),
                                "lines": [{"item_id": items["PNT-5G"]["id"], "description": "Paint", "quantity": "12",
                                           "unit_price": "9800"}]})
        # Sales
        for day, cust, lines in ((5, "Negril Builders Ltd", [line("CEM-42", int(60 * bump)), line("BLK-6", int(800 * bump)),
                                                              line("DEL", 2)]),
                                 (9, "Ocho Rios Resort", [line("PNT-5G", int(6 * bump)), line("LAB", 3)]),
                                 (14, "Rose Hall Villas", [line("TIL-12", int(18 * bump)), line("DEL", 1)]),
                                 (19, "Kingston Contractors", [line("CEM-42", int(40 * bump)), line("BLK-6", 300)])):
            when = start + timedelta(days=day)
            if when > t:
                continue
            invoices.append(api.post("/api/invoices", {"customer_id": customers[cust]["id"], "invoice_date": when.isoformat(),
                                                       "reference": f"PO {7000 + len(invoices)}", "lines": lines}))
        when = start + timedelta(days=11)
        if when <= t:
            api.post("/api/sales-receipts", {"customer_id": customers["Cash Sales"]["id"], "receipt_date": when.isoformat(),
                                             "method": "cash", "lines": [line("CEM-42", 12), line("PNT-5G", 1)]})
        # Running costs
        for day, payee, acct_names, amount, tax in ((1, "Fairview Properties", ("rent",), "120000", "E"),
                                                    (8, "JPS", ("utilit", "electric"), "38000", "S"),
                                                    (8, "Digicel Business", ("telephone", "phone", "utilit"), "9500", "S")):
            when = start + timedelta(days=day)
            if when > t:
                continue
            tc = next(x["id"] for x in api.get("/api/tax-codes") if x["code"] == tax)
            api.post("/api/expenses", {"vendor_id": vendors[payee]["id"], "expense_date": when.isoformat(),
                                       "method": "cheque" if payee == "Fairview Properties" else "bank_transfer",
                                       "lines": [{"account_id": exp_acc(*acct_names), "description": f"{payee} {start:%B}",
                                                  "quantity": "1", "unit_price": amount, "tax_code_id": tc}]})
    # Customers pay most of the older invoices; we pay last month's bills.
    for inv in invoices:
        if inv["invoice_date"] < m2.isoformat():
            api.post("/api/payments", {"customer_id": inv["customer_id"],
                                       "payment_date": min(t, date.fromisoformat(inv["invoice_date"]) + timedelta(days=20)).isoformat(),
                                       "amount": inv["total"], "method": "cheque",
                                       "allocations": [{"invoice_id": inv["id"], "amount": inv["total"]}]})
    for b in api.get("/api/bills", status="open"):
        if b["bill_date"] < m2.isoformat():
            api.post("/api/bill-payments", {"vendor_id": b["vendor_id"], "payment_date": min(t, date.fromisoformat(b["due_date"])).isoformat(),
                                            "method": "cheque", "allocations": [{"bill_id": b["id"], "amount": b["balance"]}]})
    latest = [i for i in invoices if i["invoice_date"] >= m2.isoformat()]
    if latest:
        api.post("/api/credit-notes", {"customer_id": latest[0]["customer_id"], "credit_date": t.isoformat(),
                                       "invoice_id": latest[0]["id"], "memo": "2 damaged bags returned",
                                       "lines": [line("CEM-42", 2)]})
    return {"customers": customers, "vendors": vendors, "items": items, "invoices": invoices, "parish": parish,
            "months": (m0, m1, m2)}


def fill_payroll(api, today: date | None = None) -> dict:
    """Five employees, last month's pay run approved and paid (with its S01 paid),
    timesheets this month and this month's pay run prepared as a draft."""
    t = today or date.today()
    this_month = month_start(t, 0)
    last_month = month_start(t, 1)
    last_end = this_month - timedelta(days=1)
    import calendar
    this_end = this_month.replace(day=calendar.monthrange(this_month.year, this_month.month)[1])
    people = [
        dict(first_name="Marcia", last_name="Reid", job_title="Office manager", trn="104225871", nis_number="B402117",
             annual_salary="2400000", pension_percent="5", employer_pension_percent="5", bank_name="NCB",
             bank_account="404112233",
             recurring=[{"name": "Travel allowance", "kind": "earning", "amount": "15000", "taxable": True}]),
        dict(first_name="Devon", last_name="Clarke", job_title="Yard supervisor", trn="105338902",
             nis_number="C118765", annual_salary="1500000", bank_name="Scotiabank", bank_account="880045671",
             recurring=[{"name": "Staff loan", "kind": "deduction", "amount": "5000"}]),
        dict(first_name="Andrea", last_name="Campbell", job_title="Sales clerk", trn="106441229", nis_number="A229871",
             annual_salary="1200000", bank_name="JN Bank", bank_account="221900453"),
        dict(first_name="Leroy", last_name="Hall", job_title="Driver", trn="107552340", nis_number="D332190",
             pay_type="hourly", hourly_rate="650", bank_name="NCB", bank_account="404998877"),
        dict(first_name="Kevin", last_name="Brown", job_title="Loader", trn="108663451", nis_number="E441002",
             pay_type="hourly", hourly_rate="520"),
    ]
    emps = {}
    for p in people:
        body = {"pay_frequency": "monthly", "pay_type": "salary", "hire_date": "2024-01-08", **p}
        e = api.post("/api/payroll/employees", body)
        emps[e["name"]] = e
    acc = {a["code"]: a["id"] for a in api.get("/api/accounts")}
    run = api.post("/api/payroll/runs", {"frequency": "monthly", "period_start": last_month.isoformat(),
                                         "period_end": last_end.isoformat(),
                                         "pay_date": (last_end - timedelta(days=2)).isoformat()})
    api.post(f"/api/payroll/runs/{run['id']}/approve", {"reviewed_by": "J. Brown, CPA"})
    api.post(f"/api/payroll/runs/{run['id']}/pay", {"account_id": acc["1010"],
                                                     "payment_date": (last_end - timedelta(days=2)).isoformat()})
    api.post("/api/payroll/statutory-payments", {"period": last_month.strftime("%Y-%m"),
                                                 "payment_date": min(t, this_month + timedelta(days=10)).isoformat(),
                                                 "account_id": acc["1010"], "reference": "TAJ 778812"})
    d = this_month
    while d <= min(t, this_end):
        if d.weekday() < 5:
            for name, ot in (("Leroy Hall", "1" if d.day % 5 == 0 else "0"), ("Kevin Brown", "0")):
                api.post("/api/payroll/timesheets", {"employee_id": emps[name]["id"], "work_date": d.isoformat(),
                                                     "hours": "8", "overtime_hours": ot})
        d += timedelta(days=1)
    draft = api.post("/api/payroll/runs", {"frequency": "monthly", "period_start": this_month.isoformat(),
                                           "period_end": this_end.isoformat(),
                                           "pay_date": (this_end - timedelta(days=3)).isoformat()})
    marcia = next(l for l in draft["lines"] if l["employee_name"] == "Marcia Reid")
    draft = api.put(f"/api/payroll/runs/{draft['id']}/lines/{marcia['id']}", {
        "extras": [{"name": "Christmas bonus", "kind": "earning", "amount": "50000", "taxable": True}]})
    return {"employees": emps, "posted_run": run, "draft_run": draft}
