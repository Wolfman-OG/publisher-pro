"""A sample QuickBooks Desktop 2024 company, "Port Antonio Hardware Ltd", and the
files QuickBooks would export from it: an IIF file of lists and the reports the
import reads (Trial Balance, Journal, Open Invoices, Unpaid Bills Detail,
Inventory Valuation Summary), laid out the way QuickBooks lays them out.

The transactions are simulated once and every report is worked out from them,
so the files agree with each other, like exports from one real company file.
These are made-up files: the import must still be checked against real
QuickBooks 2024 exports.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
CUTOVER = date(2026, 11, 30)
COMPANY = "Port Antonio Hardware Ltd"


def money(v) -> Decimal:
    return D(v).quantize(D("0.01"), rounding=ROUND_HALF_UP)


# -- lists ----------------------------------------------------------------------------------------

ACCOUNTS = [  # (number, full name, IIF type, description)
    ("1000", "Petty Cash", "BANK", ""),
    ("1010", "NCB Chequing", "BANK", "NCB Port Antonio"),
    ("1020", "Scotiabank Savings", "BANK", ""),
    ("1200", "Accounts Receivable", "AR", ""),
    ("1300", "Inventory Asset", "OCASSET", ""),
    ("1350", "Undeposited Funds", "OCASSET", "Payments not yet deposited"),
    ("1400", "GCT Input Tax", "OCASSET", ""),
    ("1500", "Equipment", "FIXASSET", ""),
    ("1510", "Equipment:Accumulated Depreciation", "FIXASSET", ""),
    ("2000", "Accounts Payable", "AP", ""),
    ("2200", "Sales Tax Payable", "OCLIAB", "GCT collected"),
    ("2300", "Payroll Liabilities", "OCLIAB", ""),
    ("2700", "Bank Loan", "LTLIAB", "JN Bank loan"),
    ("3000", "Opening Balance Equity", "EQUITY", ""),
    ("3100", "Owner's Equity", "EQUITY", ""),
    ("3900", "Retained Earnings", "EQUITY", ""),
    ("4000", "Sales", "INC", ""),
    ("4100", "Installation Income", "INC", ""),
    ("4900", "Interest Income", "EXINC", ""),
    ("5000", "Cost of Goods Sold", "COGS", ""),
    ("6100", "Rent Expense", "EXP", ""),
    ("6200", "Utilities", "EXP", ""),
    ("6210", "Utilities:Electricity", "EXP", ""),
    ("6220", "Utilities:Water", "EXP", ""),
    ("6300", "Bank Service Charges", "EXP", ""),
    ("6400", "Payroll Expenses", "EXP", ""),
    ("6900", "Miscellaneous", "EXEXP", ""),
    ("", "Estimates", "NONPOSTING", ""),
    ("", "Purchase Orders", "NONPOSTING", ""),
]
NUMBER = {name: num for num, name, _, _ in ACCOUNTS}


def acct(full: str) -> str:
    """The name as QuickBooks shows it in reports with account numbers on."""
    parts = full.split(":")
    out = []
    for i in range(len(parts)):
        name = ":".join(parts[:i + 1])
        out.append(f"{NUMBER[name]} · {parts[i]}" if NUMBER.get(name) else parts[i])
    return ":".join(out)


CUSTOMERS = [  # name, company, contact, phone, address, terms, tax code, TRN (in RESALENUM), hidden
    ("Cash Customer", "", "", "", "", "Due on receipt", "Tax", "", False),
    ("Blue Lagoon Villas", "Blue Lagoon Villas Ltd", "Marcia Brown", "876-993-1111", "Blue Lagoon\nPortland",
     "Net 30", "Tax", "123-456-789", False),
    ("Errol Flynn Marina", "Errol Flynn Marina", "Devon Allen", "876-715-2222", "West Harbour\nPort Antonio",
     "Net 30", "Tax", "", False),
    ("Folly Point Builders", "Folly Point Builders", "Paul Grant", "876-993-3333", "Folly Road\nPort Antonio",
     "Net 15", "Tax", "234567890", False),
    ("Rio Grande Rafting", "Rio Grande Rafting Co", "Ann Clarke", "876-993-4444", "Berrydale\nPortland",
     "Net 30", "Non", "", False),
    ("Navy Island Resort", "", "", "", "", "Net 30", "Tax", "", True),
]
JOBS = [("Errol Flynn Marina:Dock Repairs", "In progress", "Dock decking and rails")]
VENDORS = [  # name, print as, contact, phone, address, terms, TAXID
    ("Caribbean Cement Co", "Caribbean Cement Company Ltd", "Sales desk", "876-928-7231", "Rockfort\nKingston 2",
     "Net 30", "000-111-222"),
    ("Island Paints Ltd", "", "Orders", "876-923-5555", "Spanish Town Road\nKingston 11", "Net 30", ""),
    ("JPS", "Jamaica Public Service Co", "", "", "", "Due on receipt", ""),
    ("NWC", "National Water Commission", "", "", "", "Due on receipt", ""),
    ("Kingston Hardware Supply", "", "Lorna", "876-922-6666", "Harbour St\nKingston", "Net 15", ""),
]
ITEMS = [  # name, type, desc, income acct, cogs, asset, price, cost, tax, pref vendor, reorder
    ("Cement 42.5kg", "INVENTORY", "Portland cement 42.5kg bag", "Sales", "Cost of Goods Sold", "Inventory Asset",
     "1450", "1100", "Tax", "Caribbean Cement Co", "100"),
    ("Paint", "INVENTORY", "Paint", "Sales", "Cost of Goods Sold", "Inventory Asset", "0", "0", "Tax", "", ""),
    ("Paint:Exterior 5 gal", "INVENTORY", "Exterior paint 5 gallon", "Sales", "Cost of Goods Sold", "Inventory Asset",
     "14500", "9800", "Tax", "Island Paints Ltd", "10"),
    ("Rebar 1/2in", "INVENTORY", "Rebar 1/2 inch x 20ft", "Sales", "Cost of Goods Sold", "Inventory Asset",
     "1650", "1200", "Tax", "Kingston Hardware Supply", "50"),
    ("Installation", "SERV", "Installation labour per hour", "Installation Income", "", "", "3500", "", "Tax", "", ""),
    ("Delivery", "OTHC", "Delivery charge", "Sales", "", "", "2500", "", "Tax", "", ""),
    ("Special Order", "PART", "Special order item", "Sales", "", "", "0", "0", "Tax", "", ""),
    ("GCT", "COMPTAX", "General Consumption Tax", "Sales Tax Payable", "", "", "15%", "", "", "", ""),
    ("Subtotal", "SUBT", "Subtotal", "", "", "", "", "", "", "", ""),
    ("Discount", "DISC", "Discount", "Sales", "", "", "-10%", "", "Tax", "", ""),
]
PRICES = {i[0]: D(i[6]) for i in ITEMS if i[1] in ("INVENTORY", "SERV", "OTHC")}
COSTS = {i[0]: D(i[7]) for i in ITEMS if i[1] == "INVENTORY"}
TERMS = {"Net 30": 30, "Net 15": 15, "Due on receipt": 0}
CUST_TERMS = {c[0]: c[5] for c in CUSTOMERS}
CUST_TAX = {c[0]: c[6] for c in CUSTOMERS}
VEND_TERMS = {v[0]: v[5] for v in VENDORS}


# -- the transactions ---------------------------------------------------------------------------

@dataclass
class Txn:
    no: int
    type: str
    date: date
    num: str
    lines: list = field(default_factory=list)  # (account full name, name, memo, debit, credit)


@dataclass
class OpenDoc:
    name: str
    type: str
    date: date
    num: str
    due: date
    terms: str
    total: Decimal
    paid: Decimal = D("0")
    po: str = ""

    @property
    def open(self) -> Decimal:
        return self.total - self.paid


class Company:
    def __init__(self):
        self.txns: list[Txn] = []
        self.stock = {k: [D("0"), D("0")] for k in COSTS}  # qty, value
        self.invoices: list[OpenDoc] = []
        self.bills: list[OpenDoc] = []
        self.nums = defaultdict(int)

    def add(self, type_, on, num, lines) -> Txn:
        t = Txn(len(self.txns) + 1, type_, on, num, lines)
        dr = sum(l[3] for l in lines)
        cr = sum(l[4] for l in lines)
        assert dr == cr, (type_, num, dr, cr)
        self.txns.append(t)
        return t

    def next(self, kind, start):
        self.nums[kind] += 1
        return str(start + self.nums[kind])

    # documents
    def bill(self, on, vendor, lines, ref):
        """lines: (item or None, account, qty, unit cost, memo)"""
        jl, sub = [], D("0")
        for item, account, q, cost, memo in lines:
            amt = money(D(q) * D(cost))
            sub += amt
            if item in self.stock:
                self.stock[item][0] += D(q)
                self.stock[item][1] += amt
                jl.append(("Inventory Asset", vendor, memo or item, amt, D("0")))
            else:
                jl.append((account, vendor, memo, amt, D("0")))
        gct = money(sub * D("0.15"))
        jl.append(("GCT Input Tax", vendor, "GCT", gct, D("0")))
        total = sub + gct
        jl.insert(0, ("Accounts Payable", vendor, ref, D("0"), total))
        self.add("Bill", on, ref, jl)
        due = on + timedelta(days=TERMS[VEND_TERMS[vendor]])
        self.bills.append(OpenDoc(vendor, "Bill", on, ref, due, VEND_TERMS[vendor], total))
        return self.bills[-1]

    def invoice(self, on, customer, lines, po=""):
        """lines: (item, qty, price or None)"""
        num = self.next("inv", 1000)
        cust = customer.split(":")[0]
        taxable = CUST_TAX[cust] == "Tax"
        jl, sub, cogs = [], D("0"), D("0")
        for item, q, price in lines:
            price = D(price) if price is not None else PRICES[item]
            amt = money(D(q) * price)
            sub += amt
            account = "Installation Income" if item == "Installation" else "Sales"
            jl.append((account, customer, item, D("0"), amt))
            if item in self.stock:
                qty, value = self.stock[item]
                avg = value / qty
                c = money(avg * D(q))
                self.stock[item] = [qty - D(q), value - c]
                jl.append(("Cost of Goods Sold", customer, item, c, D("0")))
                jl.append(("Inventory Asset", customer, item, D("0"), c))
        gct = money(sub * D("0.15")) if taxable else D("0")
        if gct:
            jl.append(("Sales Tax Payable", "", "GCT", D("0"), gct))
        total = sub + gct
        jl.insert(0, ("Accounts Receivable", customer, "", total, D("0")))
        self.add("Invoice", on, num, jl)
        terms = CUST_TERMS[cust]
        doc = OpenDoc(customer, "Invoice", on, num, on + timedelta(days=TERMS[terms]), terms, total, po=po)
        self.invoices.append(doc)
        return doc

    def payment(self, on, doc, amount, ref):
        amount = D(amount)
        doc.paid += amount
        self.add("Payment", on, ref, [("Undeposited Funds", doc.name, "", amount, D("0")),
                                      ("Accounts Receivable", doc.name, "", D("0"), amount)])

    def deposit(self, on, amount, memo="Deposit"):
        self.add("Deposit", on, "", [("NCB Chequing", "", memo, D(amount), D("0")),
                                     ("Undeposited Funds", "", memo, D("0"), D(amount))])

    def credit_memo(self, on, customer, item, q):
        num = self.next("inv", 1000)
        amt = money(D(q) * PRICES[item])
        gct = money(amt * D("0.15"))
        c = money(self.stock[item][1] / self.stock[item][0] * D(q))
        self.stock[item][0] += D(q)
        self.stock[item][1] += c
        self.add("Credit Memo", on, num, [
            ("Accounts Receivable", customer, "", D("0"), amt + gct),
            ("Sales", customer, item, amt, D("0")), ("Sales Tax Payable", "", "GCT", gct, D("0")),
            ("Inventory Asset", customer, item, c, D("0")), ("Cost of Goods Sold", customer, item, D("0"), c)])
        self.invoices.append(OpenDoc(customer, "Credit Memo", on, num, on, "", -(amt + gct)))

    def pay_bill(self, on, doc, amount):
        amount = D(amount)
        doc.paid += amount
        chq = self.next("chq", 4000)
        self.add("Bill Pmt -Check", on, chq, [("NCB Chequing", doc.name, "", D("0"), amount),
                                              ("Accounts Payable", doc.name, doc.num, amount, D("0"))])

    def vendor_credit(self, on, vendor, item, q, ref):
        amt = money(D(q) * COSTS[item])
        avg = self.stock[item][1] / self.stock[item][0]
        self.stock[item][0] -= D(q)
        self.stock[item][1] -= amt  # QuickBooks takes the credit at the amount on the credit
        gct = money(amt * D("0.15"))
        self.add("Credit", on, ref, [("Accounts Payable", vendor, ref, amt + gct, D("0")),
                                     ("Inventory Asset", vendor, item, D("0"), amt),
                                     ("GCT Input Tax", vendor, "GCT", D("0"), gct)])
        self.bills.append(OpenDoc(vendor, "Credit", on, ref, on, "", -(amt + gct)))
        del avg

    def cheque(self, on, payee, account, amount, memo):
        chq = self.next("chq", 4000)
        self.add("Check", on, chq, [("NCB Chequing", payee, memo, D("0"), D(amount)),
                                    (account, payee, memo, D(amount), D("0"))])


def build(extra_sales: int = 0) -> Company:
    c = Company()
    z = D("0")
    c.add("General Journal", date(2026, 1, 1), "OB1", [
        ("Equipment", "", "Opening balances", D("850000"), z),
        ("Equipment:Accumulated Depreciation", "", "Opening balances", z, D("170000")),
        ("NCB Chequing", "", "Opening balances", D("2600000"), z),
        ("Scotiabank Savings", "", "Opening balances", D("400000"), z),
        ("Petty Cash", "", "Opening balances", D("15000"), z),
        ("Bank Loan", "", "Opening balances", z, D("1200000")),
        ("Retained Earnings", "", "Opening balances", z, D("320000")),
        ("Owner's Equity", "", "Opening balances", z, D("2175000")),
    ])
    months = [date(2026, m, 1) for m in range(1, 12)]
    cement = c.bill(date(2026, 1, 5), "Caribbean Cement Co", [("Cement 42.5kg", None, 600, 1100, "")], "CC-5501")
    paint = c.bill(date(2026, 1, 8), "Island Paints Ltd", [("Paint:Exterior 5 gal", None, 40, 9800, "")], "IP-301")
    rebar = c.bill(date(2026, 1, 9), "Kingston Hardware Supply", [("Rebar 1/2in", None, 300, 1200, "")], "KHS-77")
    for b in (cement, paint, rebar):
        c.pay_bill(b.date + timedelta(days=20), b, b.total)
    customers = ["Blue Lagoon Villas", "Folly Point Builders", "Errol Flynn Marina", "Rio Grande Rafting"]
    for i, m in enumerate(months):
        c.cheque(m + timedelta(days=1), "Folly Mansion Properties", "Rent Expense", "85000", f"Rent {m:%B}")
        c.cheque(m + timedelta(days=14), "JPS", "Utilities:Electricity", str(24000 + i * 650), f"Electricity {m:%b}")
        c.cheque(m + timedelta(days=15), "NWC", "Utilities:Water", str(6200 + i * 90), f"Water {m:%b}")
        c.add("Check", m + timedelta(days=27), "", [("NCB Chequing", "", "Service charge", z, D("950")),
                                                    ("Bank Service Charges", "", "Service charge", D("950"), z)])
        cust = customers[i % 4]
        inv = c.invoice(m + timedelta(days=3), cust, [("Cement 42.5kg", 30 + i * 2, None), ("Rebar 1/2in", 15, None),
                                                      ("Delivery", 1, None)], po=f"PO-{200 + i}")
        if m < date(2026, 10, 1):
            c.payment(inv.date + timedelta(days=12), inv, inv.total, f"CHQ {7100 + i}")
            c.deposit(inv.date + timedelta(days=13), inv.total)
        cash = c.invoice(m + timedelta(days=9), "Cash Customer", [("Paint:Exterior 5 gal", 2, None)])
        c.payment(cash.date, cash, cash.total, "Cash")
        if m.month % 3 == 0:
            c.deposit(cash.date + timedelta(days=1), cash.total, "Cash sales")
        else:
            c.deposit(cash.date + timedelta(days=1), cash.total, "Cash sales")
        if m.month in (3, 6, 9):
            b = c.bill(m + timedelta(days=4), "Caribbean Cement Co", [("Cement 42.5kg", None, 120, 1100, "")],
                       f"CC-{5501 + m.month}")
            c.pay_bill(b.date + timedelta(days=25), b, b.total)
    for n in range(extra_sales):  # a busier shop: more cash sales of labour (3 transactions each)
        on = date(2026, 1, 2) + timedelta(days=n * 300 // max(extra_sales, 1))
        sale = c.invoice(on, "Cash Customer", [("Installation", 1 + n % 4, None)])
        c.payment(on, sale, sale.total, "Cash")
        c.deposit(on, sale.total, "Cash sales")
    # Open at the cutover:
    dock = c.invoice(date(2026, 11, 6), "Errol Flynn Marina:Dock Repairs",
                     [("Installation", 24, None), ("Rebar 1/2in", 40, None)], po="EFM-88")
    c.payment(date(2026, 11, 20), dock, "50000", "TRF 3391")  # part paid
    c.deposit(date(2026, 11, 21), "50000")
    c.invoice(date(2026, 11, 18), "Folly Point Builders", [("Cement 42.5kg", 60, None), ("Paint:Exterior 5 gal", 3, None)])
    c.credit_memo(date(2026, 11, 25), "Blue Lagoon Villas", "Cement 42.5kg", 4)
    paid_not_deposited = c.invoice(date(2026, 11, 27), "Cash Customer", [("Rebar 1/2in", 10, None)])
    c.payment(date(2026, 11, 28), paid_not_deposited, paid_not_deposited.total, "Cash")  # in Undeposited Funds
    b1 = c.bill(date(2026, 11, 10), "Island Paints Ltd", [("Paint:Exterior 5 gal", None, 12, 9800, "")], "IP-388")
    c.pay_bill(date(2026, 11, 26), b1, "50000")  # part paid
    c.bill(date(2026, 11, 22), "Kingston Hardware Supply", [("Rebar 1/2in", None, 100, 1200, "")], "KHS-104")
    c.bill(date(2026, 11, 28), "JPS", [(None, "Utilities:Electricity", 1, 31250, "November bill")], "JPS-1126")
    c.vendor_credit(date(2026, 11, 24), "Kingston Hardware Supply", "Rebar 1/2in", 5, "KHS-CR9")
    c.add("General Journal", date(2026, 11, 30), "ADJ11", [
        ("Interest Income", "", "Savings interest", z, D("4120")),
        ("Scotiabank Savings", "", "Savings interest", D("4120"), z)])
    return c


# -- writing the files ----------------------------------------------------------------------------

def iif_lists() -> bytes:
    rows = [["!HDR", "PROD", "VER", "REL", "IIFVER", "DATE", "TIME", "ACCNTNT", "ACCNTNTSPLITTIME"],
            ["HDR", "QuickBooks Pro", "Version 34.0D", "Release R6P", "1", "2026-12-01", "1764590000", "N", "0"],
            ["!ACCNT", "NAME", "REFNUM", "TIMESTAMP", "ACCNTTYPE", "OBAMOUNT", "DESC", "ACCNUM", "SCD", "BANKNUM",
             "EXTRA", "HIDDEN", "DELCOUNT", "USEID"]]
    extra = {"Accounts Receivable": "", "Inventory Asset": "INVENTORYASSET", "Undeposited Funds": "UNDEPOSIT",
             "Sales Tax Payable": "SALESTAX", "Opening Balance Equity": "OPENBAL", "Retained Earnings": "RETEARNINGS",
             "Cost of Goods Sold": "COGS"}
    for i, (num, name, t, desc) in enumerate(ACCOUNTS, start=1):
        rows.append(["ACCNT", name, str(i), "1764590000", t, "0.00", desc, num, "0", "", extra.get(name, ""), "N", "0", "N"])
    rows.append(["!TERMS", "NAME", "REFNUM", "TIMESTAMP", "DUEDAYS", "BASEDAYS", "DISCPER", "DISCDAYS", "TERMSTYPE",
                 "HIDDEN", "DELCOUNT"])
    for i, (n, d) in enumerate(TERMS.items(), start=1):
        rows.append(["TERMS", n, str(i), "1764590000", str(d), "0", "0.00%", "0", "0", "N", "0"])
    cols = ["NAME", "REFNUM", "TIMESTAMP", "BADDR1", "BADDR2", "BADDR3", "BADDR4", "BADDR5", "SADDR1", "SADDR2",
            "SADDR3", "SADDR4", "SADDR5", "PHONE1", "PHONE2", "FAXNUM", "EMAIL", "NOTE", "CONT1", "CONT2", "CTYPE",
            "TERMS", "TAXABLE", "SALESTAXCODE", "LIMIT", "RESALENUM", "REP", "TAXITEM", "NOTEPAD", "SALUTATION",
            "COMPANYNAME", "FIRSTNAME", "MIDINIT", "LASTNAME"] + [f"CUSTFLD{i}" for i in range(1, 16)] + \
           ["JOBDESC", "JOBTYPE", "JOBSTATUS", "JOBSTART", "JOBPROJEND", "JOBEND", "HIDDEN", "DELCOUNT", "PRICELEVEL"]
    rows.append(["!CUST"] + cols)
    for i, (name, company, contact, phone, addr, terms, tax, trn, hidden) in enumerate(CUSTOMERS, start=1):
        r = dict.fromkeys(cols, "")
        a = addr.split("\n") if addr else []
        r.update(NAME=name, REFNUM=str(i), TIMESTAMP="1764590000", PHONE1=phone, CONT1=contact, TERMS=terms,
                 TAXABLE="Y" if tax == "Tax" else "N", SALESTAXCODE=tax, RESALENUM=trn, COMPANYNAME=company,
                 HIDDEN="Y" if hidden else "N", DELCOUNT="0", TAXITEM="GCT",
                 EMAIL=f"accounts@{name.split()[0].lower()}.com.jm" if company else "")
        for j, line in enumerate(([company] if company else []) + a, start=1):
            r[f"BADDR{j}"] = line
        rows.append(["CUST"] + [r[c] for c in cols])
    for name, status, desc in JOBS:
        r = dict.fromkeys(cols, "")
        r.update(NAME=name, REFNUM="99", TIMESTAMP="1764590000", JOBSTATUS=status, JOBDESC=desc, TERMS="Net 30",
                 SALESTAXCODE="Tax", TAXABLE="Y", HIDDEN="N", DELCOUNT="0")
        rows.append(["CUST"] + [r[c] for c in cols])
    vcols = ["NAME", "REFNUM", "TIMESTAMP", "PRINTAS", "ADDR1", "ADDR2", "ADDR3", "ADDR4", "ADDR5", "VTYPE", "CONT1",
             "CONT2", "PHONE1", "PHONE2", "FAXNUM", "EMAIL", "NOTE", "TAXID", "LIMIT", "TERMS", "NOTEPAD",
             "SALUTATION", "COMPANYNAME", "FIRSTNAME", "MIDINIT", "LASTNAME"] + \
            [f"CUSTFLD{i}" for i in range(1, 16)] + ["1099", "HIDDEN", "DELCOUNT"]
    rows.append(["!VEND"] + vcols)
    for i, (name, printas, contact, phone, addr, terms, taxid) in enumerate(VENDORS, start=1):
        r = dict.fromkeys(vcols, "")
        r.update(NAME=name, REFNUM=str(i), TIMESTAMP="1764590000", PRINTAS=printas, CONT1=contact, PHONE1=phone,
                 TERMS=terms, TAXID=taxid, HIDDEN="N", DELCOUNT="0", **{"1099": "N"})
        for j, line in enumerate(addr.split("\n") if addr else [], start=1):
            r[f"ADDR{j}"] = line
        rows.append(["VEND"] + [r[c] for c in vcols])
    icols = ["NAME", "REFNUM", "TIMESTAMP", "INVITEMTYPE", "DESC", "PURCHASEDESC", "ACCNT", "ASSETACCNT", "COGSACCNT",
             "QNTY", "QNTY", "PRICE", "COST", "TAXABLE", "SALESTAXCODE", "PAYMETH", "TAXVEND", "PREFVEND",
             "REORDERPOINT", "EXTRA", "CUSTFLD1", "CUSTFLD2", "CUSTFLD3", "CUSTFLD4", "CUSTFLD5", "DEP_TYPE",
             "ISPASSEDTHRU", "HIDDEN", "DELCOUNT", "USEID", "ISNEW", "PO_NUM", "SERIALNUM", "WARRANTY", "LOCATION",
             "VENDOR", "ASSEMBLYITEM", "UNITOFMEASURE", "UNITOFMEASURESET"]
    rows.append(["!INVITEM"] + icols)
    for i, (name, t, desc, inc, cogs, asset, price, cost, tax, pref, reorder) in enumerate(ITEMS, start=1):
        r = dict.fromkeys(icols, "")
        r.update(NAME=name, REFNUM=str(i), TIMESTAMP="1764590000", INVITEMTYPE=t, DESC=desc,
                 PURCHASEDESC=desc if t == "INVENTORY" else "", ACCNT=acct(inc) if inc else "",
                 ASSETACCNT=acct(asset) if asset else "", COGSACCNT=acct(cogs) if cogs else "", PRICE=price,
                 COST=cost, TAXABLE="Y" if tax == "Tax" else "N", SALESTAXCODE=tax, PREFVEND=pref,
                 REORDERPOINT=reorder, HIDDEN="N", DELCOUNT="0", TAXVEND="Tax Administration Jamaica" if t == "COMPTAX" else "")
        rows.append(["INVITEM"] + [r[c] for c in icols])
    return ("\r\n".join("\t".join(r) for r in rows) + "\r\n").encode("cp1252")


def _xlsx(rows: list[list]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for r in rows:
        ws.append(r)
    tips = wb.create_sheet("QuickBooks Export Tips")
    tips.append(["QuickBooks Export Tips"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _csv(rows: list[list], dates: str = "dmy") -> bytes:
    def cell(v):
        if isinstance(v, date):
            return f"{v:%d/%m/%Y}" if dates == "dmy" else f"{v:%m/%d/%Y}"
        if isinstance(v, Decimal):
            return f"{v:,.2f}"
        return "" if v is None else str(v)

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    for r in rows:
        w.writerow([cell(v) for v in r])
    return out.getvalue().encode("cp1252")


def _heading(title: str, line: str) -> list[list]:
    return [[None, COMPANY], [None, title], [None, line], []]


def trial_balance_rows(c: Company, heading=True) -> list[list]:
    bal = defaultdict(lambda: D("0"))
    for t in c.txns:
        if t.date <= CUTOVER:
            for a, _, _, d, cr in t.lines:
                bal[a] += d - cr
    rows = _heading("Trial Balance", "As of November 30, 2026") if heading else []
    rows += [[None, None, f"{CUTOVER:%b %d, %y}", None], [None, None, "Debit", "Credit"]]
    td = tc = D("0")
    for num, name, t, _ in ACCOUNTS:
        v = bal.get(name, D("0"))
        if v == 0:
            continue
        d, cr = (v, None) if v > 0 else (None, -v)
        td += d or 0
        tc += cr or 0
        rows.append([None, acct(name), float(d) if d else None, float(cr) if cr else None])
    rows.append([None, "TOTAL", float(td), float(tc)])
    return rows


def journal_rows(c: Company, heading=True) -> list[list]:
    rows = _heading("Journal", "January 1 through November 30, 2026") if heading else []
    rows.append([None, "Trans #", "Type", "Date", "Num", "Adj", "Name", "Memo", "Account", "Debit", "Credit"])
    td = tc = D("0")
    for t in c.txns:
        first = True
        for a, name, memo, d, cr in t.lines:
            rows.append([None, t.no if first else None, t.type if first else None, t.date if first else None,
                         t.num if first else None, None, name or None, memo or None, acct(a),
                         d if d else None, cr if cr else None])
            first = False
        dsum = sum(l[3] for l in t.lines)
        rows.append([None] * 9 + [dsum, dsum])
        rows.append([])
        td += dsum
        tc += dsum
    rows.append([None, "TOTAL"] + [None] * 7 + [td, tc])
    return rows


def open_invoices_rows(c: Company) -> list[list]:
    rows = _heading("Open Invoices", "As of November 30, 2026")
    rows.append([None, None, "Type", "Date", "Num", "P. O. #", "Terms", "Due Date", "Aging", "Open Balance"])
    by = defaultdict(list)
    for d in c.invoices:
        if d.open != 0:
            by[d.name].append(d)
    grand = D("0")
    for cust in sorted({n.split(":")[0] for n in by}):
        rows.append([cust])
        total = D("0")
        for d in by.get(cust, []):
            aging = max((CUTOVER - d.due).days, 0) or None
            rows.append([None, None, d.type, d.date, d.num, d.po or None, d.terms or None, d.due, aging, float(d.open)])
            total += d.open
        for job in sorted(n for n in by if n.startswith(cust + ":")):
            rows.append([None, job.split(":")[1]])
            jt = D("0")
            for d in by[job]:
                aging = max((CUTOVER - d.due).days, 0) or None
                rows.append([None, None, d.type, d.date, d.num, d.po or None, d.terms or None, d.due, aging, float(d.open)])
                jt += d.open
            rows.append([None, f"Total {job.split(':')[1]}", None, None, None, None, None, None, None, float(jt)])
            total += jt
        rows.append([f"Total {cust}", None, None, None, None, None, None, None, None, float(total)])
        grand += total
    rows.append(["TOTAL", None, None, None, None, None, None, None, None, float(grand)])
    return rows


def unpaid_bills_rows(c: Company) -> list[list]:
    rows = [[None, "Type", "Date", "Num", "Due Date", "Aging", "Open Balance"]]  # no heading block (CSV)
    by = defaultdict(list)
    for d in c.bills:
        if d.open != 0:
            by[d.name].append(d)
    grand = D("0")
    for v in sorted(by):
        rows.append([v])
        total = D("0")
        for d in by[v]:
            aging = max((CUTOVER - d.due).days, 0) or ""
            rows.append([None, d.type, d.date, d.num, d.due, aging, d.open])
            total += d.open
        rows.append([f"Total {v}", None, None, None, None, None, total])
        grand += total
    rows.append(["TOTAL", None, None, None, None, None, grand])
    return rows


def inventory_rows(c: Company) -> list[list]:
    rows = _heading("Inventory Valuation Summary", "As of November 30, 2026")
    rows.append([None, None, None, "On Hand", "Avg Cost", "Asset Value", "% of Tot Asset", "Sales Price",
                 "Retail Value", "% of Tot Retail"])
    rows.append(["Inventory"])
    total = sum(v for _, v in c.stock.values())

    def line(level, name, item):
        q, v = c.stock[item]
        avg = money(v / q) if q else D("0")
        r = [None] * 3 + [float(q), float(avg), float(money(v)), None, float(PRICES[item]), float(q * PRICES[item]), None]
        r[level] = name
        return r

    rows.append(line(1, "Cement 42.5kg", "Cement 42.5kg"))
    rows.append([None, "Paint"])
    rows.append(line(2, "Exterior 5 gal", "Paint:Exterior 5 gal"))
    rows.append([None, "Total Paint", None, float(c.stock["Paint:Exterior 5 gal"][0]), None,
                 float(money(c.stock["Paint:Exterior 5 gal"][1]))])
    rows.append(line(1, "Rebar 1/2in", "Rebar 1/2in"))
    rows.append(["Total Inventory", None, None, None, None, float(money(total))])
    rows.append(["TOTAL", None, None, None, None, float(money(total))])
    return rows


def files(csv_journal: bool = False, extra_sales: int = 0) -> dict[str, bytes]:
    """The exports, keyed by file name, as someone would save them from QuickBooks."""
    c = build(extra_sales)
    out = {
        "Port Antonio Hardware lists.IIF": iif_lists(),
        "Trial Balance Nov 2026.xlsx": _xlsx(trial_balance_rows(c)),
        "Open Invoices.xlsx": _xlsx(open_invoices_rows(c)),
        "Unpaid Bills Detail.CSV": _csv(unpaid_bills_rows(c)),
        "Inventory Valuation Summary.xlsx": _xlsx(inventory_rows(c)),
    }
    if csv_journal:
        out["Journal 2026.CSV"] = _csv(journal_rows(c, heading=False))
    else:
        out["Journal 2026.xlsx"] = _xlsx(journal_rows(c))
    return out


def expected() -> dict:
    """What the new books should show at the cutover, worked out independently of the import."""
    c = build()
    bal = defaultdict(lambda: D("0"))
    cust = defaultdict(lambda: D("0"))
    vend = defaultdict(lambda: D("0"))
    for t in c.txns:
        for a, name, _, d, cr in t.lines:
            bal[a] += d - cr
            if a == "Accounts Receivable":
                cust[name.split(":")[0]] += d - cr
            if a == "Accounts Payable":
                vend[name] += cr - d
    return {"balances": dict(bal), "customers": {k: v for k, v in cust.items() if v},
            "vendors": {k: v for k, v in vend.items() if v},
            "stock": {k: (q, money(v)) for k, (q, v) in c.stock.items()}, "transactions": len(c.txns),
            "open_invoices": [d for d in c.invoices if d.open], "open_bills": [d for d in c.bills if d.open]}
