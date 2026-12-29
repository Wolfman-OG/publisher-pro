"""A stand-in for QuickBooks Desktop's SDK request processor, answering qbXML from the sample
company in qb2024.py (Port Antonio Hardware Ltd), laid out the way QuickBooks answers.

    rp = FakeRequestProcessor()          # what win32com.client.Dispatch("QBXMLRP2.RequestProcessor") gives
    Connection(dispatch=lambda _: rp)
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from xml.sax.saxutils import escape, quoteattr

from tests.samples import qb2024 as qb

TYPES = {"BANK": "Bank", "AR": "AccountsReceivable", "OCASSET": "OtherCurrentAsset", "FIXASSET": "FixedAsset",
         "AP": "AccountsPayable", "OCLIAB": "OtherCurrentLiability", "LTLIAB": "LongTermLiability",
         "EQUITY": "Equity", "INC": "Income", "EXINC": "OtherIncome", "COGS": "CostOfGoodsSold", "EXP": "Expense",
         "EXEXP": "OtherExpense", "NONPOSTING": "NonPosting"}
SPECIAL = {"Inventory Asset": "InventoryAssets", "Undeposited Funds": "UndepositedFunds",
           "Sales Tax Payable": "SalesTaxPayable", "Opening Balance Equity": "OpeningBalanceEquity",
           "Retained Earnings": "RetainedEarnings", "Cost of Goods Sold": "CostOfGoodsSold",
           "Accounts Receivable": "AccountsReceivable", "Accounts Payable": "AccountsPayable"}
ITEM_TAGS = {"INVENTORY": "ItemInventoryRet", "SERV": "ItemServiceRet", "OTHC": "ItemOtherChargeRet",
             "PART": "ItemNonInventoryRet", "COMPTAX": "ItemSalesTaxRet", "SUBT": "ItemSubtotalRet",
             "DISC": "ItemDiscountRet"}


def el(tag: str, value) -> str:
    return f"<{tag}>{escape(str(value))}</{tag}>" if value not in (None, "") else ""


def refx(tag: str, name: str) -> str:
    return f"<{tag}><ListID>X</ListID><FullName>{escape(name)}</FullName></{tag}>" if name else ""


def addr(tag: str, lines: list[str]) -> str:
    return f"<{tag}>" + "".join(el(f"Addr{i}", l) for i, l in enumerate(lines[:5], start=1)) + f"</{tag}>" \
        if lines else ""


def money(v) -> str:
    return f"{D(str(v)):.2f}" if v not in (None, "") else ""


class FakeRequestProcessor:
    """Implements the QBXMLRP2 methods Publisher Pro calls, and records the requests."""

    def __init__(self, page_limit: int = 7, fail: str = "") -> None:
        self.company = qb.build()
        self.page_limit = page_limit
        self.fail = fail
        self.requests: list[str] = []
        self.open = False
        self.session = False
        self.iterators: dict[str, list[str]] = {}

    # -- the COM methods ----------------------------------------------------------------------
    def OpenConnection2(self, app_id, app_name, conn_type):  # noqa: N802
        if self.fail == "not_running":
            raise Exception("(-2147220472, 'Could not start QuickBooks.', 0x80040408)")
        self.open = True

    def BeginSession(self, path, mode):  # noqa: N802
        if self.fail == "denied":
            raise Exception("This application has not accessed this QuickBooks company data file before. "
                            "0x8004041D")
        self.session = True
        return "TICKET-1"

    def EndSession(self, ticket):  # noqa: N802
        self.session = False

    def CloseConnection(self):  # noqa: N802
        self.open = False

    def ProcessRequest(self, ticket, xml):  # noqa: N802
        assert ticket == "TICKET-1" and self.session
        self.requests.append(xml)
        root = ET.fromstring(xml)
        rq = root.find("QBXMLMsgsRq")[0]
        assert not rq.tag.endswith(("AddRq", "ModRq", "DelRq")), "only queries may be sent"
        name = rq.tag[:-2]  # ...QueryRq -> ...Query
        body = getattr(self, "q_" + name)(rq)
        return (f'<?xml version="1.0" ?><QBXML><QBXMLMsgsRs>{body}</QBXMLMsgsRs></QBXML>')

    # -- lists --------------------------------------------------------------------------------
    def _paged(self, tag: str, rq: ET.Element, records: list[str]) -> str:
        rid = rq.get("requestID", "1")
        it = rq.get("iterator")
        if it == "Continue":
            iid = rq.get("iteratorID")
            records = self.iterators[iid]
        else:
            iid = f"{{{tag}-{len(self.iterators)}}}"
        limit = int(rq.findtext("MaxReturned") or len(records) or 1)
        limit = min(limit, self.page_limit) if it else len(records)
        page, rest = records[:limit], records[limit:]
        attrs = f'requestID="{rid}" statusCode="0" statusSeverity="Info" statusMessage="Status OK"'
        if it:
            self.iterators[iid] = rest
            attrs += f' iteratorRemainingCount="{len(rest)}" iteratorID="{iid}"'
        return f"<{tag}Rs {attrs}>{''.join(page)}</{tag}Rs>"

    def q_CompanyQuery(self, rq):  # noqa: N802
        return (f'<CompanyQueryRs requestID="1" statusCode="0"><CompanyRet>{el("CompanyName", qb.COMPANY)}'
                f"</CompanyRet></CompanyQueryRs>")

    def q_AccountQuery(self, rq):  # noqa: N802
        recs = []
        for num, name, t, desc in qb.ACCOUNTS:
            parent = name.rsplit(":", 1)[0] if ":" in name else ""
            recs.append("<AccountRet><ListID>A</ListID>" + el("Name", name.split(":")[-1]) + el("FullName", name)
                        + "<IsActive>true</IsActive>" + refx("ParentRef", parent) + el("AccountType", TYPES[t])
                        + el("SpecialAccountType", SPECIAL.get(name, "")) + el("AccountNumber", num)
                        + el("Desc", desc) + "<Balance>0.00</Balance></AccountRet>")
        return self._paged("AccountQuery", rq, recs)

    def q_TermsQuery(self, rq):  # noqa: N802
        recs = [f"<StandardTermsRet><ListID>T</ListID>{el('Name', n)}<IsActive>true</IsActive>"
                f"<StdDueDays>{d}</StdDueDays></StandardTermsRet>" for n, d in qb.TERMS.items()]
        return self._paged("TermsQuery", rq, recs)

    def q_SalesTaxCodeQuery(self, rq):  # noqa: N802
        recs = ["<SalesTaxCodeRet><ListID>S</ListID><Name>Tax</Name><IsActive>true</IsActive>"
                "<IsTaxable>true</IsTaxable><Desc>Taxable Sales</Desc></SalesTaxCodeRet>",
                "<SalesTaxCodeRet><ListID>S</ListID><Name>Non</Name><IsActive>true</IsActive>"
                "<IsTaxable>false</IsTaxable><Desc>Non-Taxable Sales</Desc></SalesTaxCodeRet>"]
        return self._paged("SalesTaxCodeQuery", rq, recs)

    def q_CustomerQuery(self, rq):  # noqa: N802
        recs = []
        for name, company, contact, phone, address, terms, tax, trn, hidden in qb.CUSTOMERS:
            lines = ([company] if company else []) + (address.split("\n") if address else [])
            email = f"accounts@{name.split()[0].lower()}.com.jm" if company else ""
            recs.append("<CustomerRet><ListID>C</ListID>" + el("Name", name) + el("FullName", name)
                        + f"<IsActive>{'false' if hidden else 'true'}</IsActive><Sublevel>0</Sublevel>"
                        + el("CompanyName", company) + addr("BillAddress", lines) + el("Phone", phone)
                        + el("Email", email) + el("Contact", contact) + refx("TermsRef", terms)
                        + refx("SalesTaxCodeRef", tax) + el("ResaleNumber", trn) + "</CustomerRet>")
        for name, status, desc in qb.JOBS:
            recs.append("<CustomerRet><ListID>J</ListID>" + el("Name", name.split(":")[-1]) + el("FullName", name)
                        + "<IsActive>true</IsActive>" + refx("ParentRef", name.split(":")[0])
                        + "<Sublevel>1</Sublevel>" + refx("TermsRef", "Net 30") + refx("SalesTaxCodeRef", "Tax")
                        + el("JobStatus", status.title().replace(" ", "")) + el("JobDesc", desc) + "</CustomerRet>")
        return self._paged("CustomerQuery", rq, recs)

    def q_VendorQuery(self, rq):  # noqa: N802
        recs = []
        for name, printas, contact, phone, address, terms, taxid in qb.VENDORS:
            recs.append("<VendorRet><ListID>V</ListID>" + el("Name", name) + "<IsActive>true</IsActive>"
                        + addr("VendorAddress", address.split("\n") if address else []) + el("Phone", phone)
                        + el("Contact", contact) + el("NameOnCheck", printas) + el("VendorTaxIdent", taxid)
                        + refx("TermsRef", terms) + "</VendorRet>")
        return self._paged("VendorQuery", rq, recs)

    def q_ItemQuery(self, rq):  # noqa: N802
        recs = []
        for name, t, desc, inc, cogs, asset, price, cost, tax, pref, reorder in qb.ITEMS:
            tag = ITEM_TAGS[t]
            head = (f"<{tag}><ListID>I</ListID>" + el("Name", name.split(":")[-1]) + el("FullName", name)
                    + "<IsActive>true</IsActive>" + refx("ParentRef", name.rsplit(":", 1)[0] if ":" in name else ""))
            if t == "INVENTORY":
                qty = self.company.stock.get(name, [D("0")])[0]
                body = (refx("SalesTaxCodeRef", tax) + el("SalesDesc", desc) + el("SalesPrice", money(price))
                        + refx("IncomeAccountRef", inc) + el("PurchaseDesc", desc) + el("PurchaseCost", money(cost))
                        + refx("COGSAccountRef", cogs) + refx("PrefVendorRef", pref) + refx("AssetAccountRef", asset)
                        + el("ReorderPoint", reorder) + el("QuantityOnHand", qty))
            elif t == "COMPTAX":
                body = (el("ItemDesc", desc) + el("TaxRate", price.rstrip("%"))
                        + refx("TaxVendorRef", "Tax Administration Jamaica"))
            elif t == "SUBT":
                body = el("ItemDesc", desc)
            elif t == "DISC":
                body = (refx("SalesTaxCodeRef", tax) + el("ItemDesc", desc)
                        + el("DiscountRatePercent", price.strip("-%")) + refx("AccountRef", inc))
            else:
                body = (refx("SalesTaxCodeRef", tax) + "<SalesOrPurchase>" + el("Desc", desc)
                        + el("Price", money(price)) + refx("AccountRef", inc) + "</SalesOrPurchase>")
            recs.append(head + body + f"</{tag}>")
        return self._paged("ItemQuery", rq, recs)

    # -- reports ------------------------------------------------------------------------------
    @staticmethod
    def _report(tag: str, title: str, cols: list[tuple[str, str]], rows: list[str]) -> str:
        """cols: (title, type) after the label column."""
        desc = '<ColDesc colID="1" dataType="STRTYPE"><ColTitle titleRow="1" value="" /><ColType>Label</ColType></ColDesc>'
        for i, (t, ct) in enumerate(cols, start=2):
            desc += (f'<ColDesc colID="{i}" dataType="STRTYPE"><ColTitle titleRow="1" value={quoteattr(t)} />'
                     f"<ColType>{ct}</ColType></ColDesc>")
        return (f'<{tag} requestID="1" statusCode="0"><ReportRet><ReportTitle>{escape(title)}</ReportTitle>'
                f"<ReportSubtitle></ReportSubtitle><ReportBasis>Accrual</ReportBasis>"
                f'<NumRows>{len(rows)}</NumRows><NumColumns>{len(cols) + 1}</NumColumns>{desc}'
                f"<ReportData>{''.join(rows)}</ReportData></ReportRet></{tag}>")

    @staticmethod
    def _cols(values: dict) -> str:
        return "".join(f'<ColData colID="{k}" value={quoteattr(str(v))} />' for k, v in values.items()
                       if v not in (None, ""))

    def _to_date(self, rq) -> date:
        return date.fromisoformat(rq.findtext("ReportPeriod/ToReportDate"))

    def q_GeneralSummaryReportQuery(self, rq):  # noqa: N802
        kind = rq.findtext("GeneralSummaryReportType")
        assert self._to_date(rq) == qb.CUTOVER
        c = self.company
        if kind == "TrialBalance":
            bal = defaultdict(lambda: D("0"))
            for t in c.txns:
                if t.date <= qb.CUTOVER:
                    for a, _, _, d, cr in t.lines:
                        bal[a] += d - cr
            rows, td, tc = [], D("0"), D("0")
            for num, name, t, _ in qb.ACCOUNTS:
                v = bal.get(name, D("0"))
                if v == 0:
                    continue
                d, cr = (v, None) if v > 0 else (None, -v)
                td += d or 0
                tc += cr or 0
                label = qb.acct(name)
                rows.append(f'<DataRow rowNumber="{len(rows) + 1}"><RowData rowType="account" value={quoteattr(label)} />'
                            + self._cols({1: label, 2: money(d) if d else "", 3: money(cr) if cr else ""}) + "</DataRow>")
            rows.append(f'<TotalRow rowNumber="{len(rows) + 1}">' + self._cols({1: "TOTAL", 2: money(td), 3: money(tc)})
                        + "</TotalRow>")
            return self._report("GeneralSummaryReportQueryRs", "Trial Balance",
                                [("Debit", "Amount"), ("Credit", "Amount")], rows)
        if kind == "InventoryValuationSummary":
            cols = [("On Hand", "Quantity"), ("Avg Cost", "Amount"), ("Asset Value", "Amount"),
                    ("% of Tot Asset", "Percent"), ("Sales Price", "Amount"), ("Retail Value", "Amount"),
                    ("% of Tot Retail", "Percent")]
            rows: list[str] = []

            def data(label, item):
                q, v = c.stock[item]
                avg = qb.money(v / q) if q else D("0")
                rows.append(f'<DataRow><RowData rowType="item" value={quoteattr(label)} />'
                            + self._cols({1: label, 2: q, 3: money(avg), 4: money(qb.money(v)),
                                          6: money(qb.PRICES[item]), 7: money(q * qb.PRICES[item])}) + "</DataRow>")

            total = sum(v for _, v in c.stock.values())
            rows.append('<TextRow value="Inventory" />')
            data("Cement 42.5kg", "Cement 42.5kg")
            rows.append('<TextRow value="Paint" />')
            data("Exterior 5 gal", "Paint:Exterior 5 gal")
            q, v = c.stock["Paint:Exterior 5 gal"]
            rows.append("<SubtotalRow>" + self._cols({1: "Total Paint", 2: q, 4: money(qb.money(v))}) + "</SubtotalRow>")
            data("Rebar 1/2in", "Rebar 1/2in")
            rows.append("<SubtotalRow>" + self._cols({1: "Total Inventory", 4: money(qb.money(total))}) + "</SubtotalRow>")
            rows.append("<TotalRow>" + self._cols({1: "TOTAL", 4: money(qb.money(total))}) + "</TotalRow>")
            return self._report("GeneralSummaryReportQueryRs", "Inventory Valuation Summary", cols, rows)
        raise AssertionError(kind)

    def q_GeneralDetailReportQuery(self, rq):  # noqa: N802
        kind = rq.findtext("GeneralDetailReportType")
        assert self._to_date(rq) == qb.CUTOVER
        c = self.company
        if kind == "Journal":
            start = date.fromisoformat(rq.findtext("ReportPeriod/FromReportDate"))
            cols = [("Trans #", "TxnNumber"), ("Type", "TxnType"), ("Date", "Date"), ("Num", "RefNumber"),
                    ("Name", "Name"), ("Memo", "Memo"), ("Account", "Account"), ("Debit", "Amount"),
                    ("Credit", "Amount")]
            rows, td = [], D("0")
            for t in c.txns:
                if not start <= t.date <= qb.CUTOVER:
                    continue
                first = True
                for a, name, memo, d, cr in t.lines:
                    v = {2: t.no, 3: t.type, 4: t.date.isoformat(), 5: t.num} if first else {}
                    v.update({6: name, 7: memo, 8: qb.acct(a), 9: money(d) if d else "", 10: money(cr) if cr else ""})
                    rows.append("<DataRow>" + self._cols(v) + "</DataRow>")
                    first = False
                s = sum(l[3] for l in t.lines)
                td += s
                rows.append("<SubtotalRow>" + self._cols({9: money(s), 10: money(s)}) + "</SubtotalRow>")
            rows.append("<TotalRow>" + self._cols({1: "TOTAL", 9: money(td), 10: money(td)}) + "</TotalRow>")
            return self._report("GeneralDetailReportQueryRs", "Journal", cols, rows)
        if kind in ("OpenInvoices", "UnpaidBillsDetail"):
            invoices = kind == "OpenInvoices"
            cols = ([("Type", "TxnType"), ("Date", "Date"), ("Num", "RefNumber"), ("P. O. #", "PONumber"),
                     ("Terms", "Terms"), ("Due Date", "DueDate"), ("Aging", "Aging"), ("Open Balance", "Amount")]
                    if invoices else
                    [("Type", "TxnType"), ("Date", "Date"), ("Num", "RefNumber"), ("Due Date", "DueDate"),
                     ("Aging", "Aging"), ("Open Balance", "Amount")])
            ids = {t: i for i, (t, _) in enumerate(cols, start=2)}
            docs = c.invoices if invoices else c.bills
            by = defaultdict(list)
            for d in docs:
                if d.open != 0:
                    by[d.name].append(d)
            rows, grand = [], D("0")

            def line(d):
                aging = max((qb.CUTOVER - d.due).days, 0)
                v = {ids["Type"]: d.type, ids["Date"]: d.date.isoformat(), ids["Num"]: d.num,
                     ids["Due Date"]: d.due.isoformat(), ids["Aging"]: aging or "",
                     ids["Open Balance"]: money(d.open)}
                if invoices:
                    v.update({ids["P. O. #"]: d.po, ids["Terms"]: d.terms})
                rows.append("<DataRow>" + self._cols(v) + "</DataRow>")
                return d.open

            for top in sorted({n.split(":")[0] for n in by}):
                rows.append(f"<TextRow value={quoteattr(top)} />")
                total = sum((line(d) for d in by.get(top, [])), D("0"))
                for job in sorted(n for n in by if n.startswith(top + ":")):
                    rows.append(f"<TextRow value={quoteattr(job.split(':')[1])} />")
                    jt = sum((line(d) for d in by[job]), D("0"))
                    rows.append("<SubtotalRow>" + self._cols({1: f"Total {job.split(':')[1]}",
                                                              ids["Open Balance"]: money(jt)}) + "</SubtotalRow>")
                    total += jt
                rows.append("<SubtotalRow>" + self._cols({1: f"Total {top}", ids["Open Balance"]: money(total)})
                            + "</SubtotalRow>")
                grand += total
            rows.append("<TotalRow>" + self._cols({1: "TOTAL", ids["Open Balance"]: money(grand)}) + "</TotalRow>")
            return self._report("GeneralDetailReportQueryRs", "Open Invoices" if invoices else "Unpaid Bills Detail",
                                cols, rows)
        raise AssertionError(kind)


def dispatch(rp: FakeRequestProcessor):
    def make(progid: str):
        assert progid == "QBXMLRP2.RequestProcessor"
        return rp
    return make


__all__ = ["FakeRequestProcessor", "dispatch", "re"]
