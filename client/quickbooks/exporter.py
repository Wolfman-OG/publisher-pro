"""Reading a company from QuickBooks Desktop and writing it out as the usual export files.

The import (Stage 12) already knows QuickBooks' IIF list file and its report exports, and checks,
maps, loads and compares from them. Reading live, Publisher Pro asks QuickBooks for the same
lists and reports through qbXML and writes them in those formats, so everything after that is
the same, tested path: the same checks, the same mapping screens, the same comparison.

    files = read_company(send, cutover, history_from)   # {file name: bytes}
"""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Callable, Optional
import xml.etree.ElementTree as ET

from client.quickbooks import qbxml
from client.quickbooks.qbxml import address, ref, text

Send = Callable[[str], str]
Progress = Optional[Callable[[str], None]]

# qbXML AccountType -> IIF ACCNTTYPE
ACCOUNT_TYPES = {
    "Bank": "BANK", "AccountsReceivable": "AR", "OtherCurrentAsset": "OCASSET", "FixedAsset": "FIXASSET",
    "OtherAsset": "OASSET", "AccountsPayable": "AP", "CreditCard": "CCARD", "OtherCurrentLiability": "OCLIAB",
    "LongTermLiability": "LTLIAB", "Equity": "EQUITY", "Income": "INC", "OtherIncome": "EXINC",
    "CostOfGoodsSold": "COGS", "Expense": "EXP", "OtherExpense": "EXEXP", "NonPosting": "NONPOSTING",
}
# QuickBooks' special accounts (qbXML SpecialAccountType -> IIF EXTRA)
SPECIAL = {"InventoryAssets": "INVENTORYASSET", "UndepositedFunds": "UNDEPOSIT", "SalesTaxPayable": "SALESTAX",
           "OpeningBalanceEquity": "OPENBAL", "RetainedEarnings": "RETEARNINGS", "CostOfGoodsSold": "COGS"}
# the item record tag -> IIF INVITEMTYPE
ITEM_TYPES = {
    "ItemServiceRet": "SERV", "ItemInventoryRet": "INVENTORY", "ItemNonInventoryRet": "PART",
    "ItemOtherChargeRet": "OTHC", "ItemSalesTaxRet": "COMPTAX", "ItemDiscountRet": "DISC",
    "ItemSubtotalRet": "SUBT", "ItemPaymentRet": "PMT", "ItemGroupRet": "GRP",
    "ItemInventoryAssemblyRet": "INVENTORYASSEMBLY", "ItemSalesTaxGroupRet": "GRP", "ItemFixedAssetRet": "PART",
}

FILES = {
    "lists": "QuickBooks lists.IIF",
    "trial_balance": "Trial Balance.CSV",
    "journal": "Journal.CSV",
    "open_invoices": "Open Invoices.CSV",
    "unpaid_bills": "Unpaid Bills Detail.CSV",
    "inventory_valuation": "Inventory Valuation Summary.CSV",
}


def _yn(flag: str) -> str:
    return "Y" if flag.lower() == "true" else "N"


def _row(tag: str, cols: list[str], values: dict) -> list[str]:
    return [tag] + [str(values.get(c, "") or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")
                    for c in cols]


# -- lists -> IIF ---------------------------------------------------------------------------------

ACCNT_COLS = ["NAME", "ACCNTTYPE", "DESC", "ACCNUM", "EXTRA", "HIDDEN"]
TERMS_COLS = ["NAME", "DUEDAYS", "HIDDEN"]
CUST_COLS = ["NAME", "BADDR1", "BADDR2", "BADDR3", "BADDR4", "BADDR5", "PHONE1", "PHONE2", "FAXNUM", "EMAIL",
             "NOTE", "CONT1", "TERMS", "TAXABLE", "SALESTAXCODE", "LIMIT", "RESALENUM", "COMPANYNAME", "JOBDESC",
             "JOBSTATUS", "HIDDEN", "PRICELEVEL"]
VEND_COLS = ["NAME", "PRINTAS", "ADDR1", "ADDR2", "ADDR3", "ADDR4", "ADDR5", "CONT1", "PHONE1", "PHONE2", "FAXNUM",
             "EMAIL", "NOTE", "TAXID", "TERMS", "COMPANYNAME", "HIDDEN"]
ITEM_COLS = ["NAME", "INVITEMTYPE", "DESC", "PURCHASEDESC", "ACCNT", "ASSETACCNT", "COGSACCNT", "QNTY", "PRICE",
             "COST", "TAXABLE", "SALESTAXCODE", "PREFVEND", "REORDERPOINT", "HIDDEN"]

JOB_STATUS = {"Awarded": "Awarded", "Closed": "Closed", "InProgress": "In progress", "None": "",
              "NotAwarded": "Not awarded", "Pending": "Pending"}


def account_rows(accounts: list[ET.Element]) -> list[list[str]]:
    rows = [["!ACCNT"] + ACCNT_COLS]
    for a in accounts:
        rows.append(_row("ACCNT", ACCNT_COLS, {
            "NAME": text(a, "FullName"), "ACCNTTYPE": ACCOUNT_TYPES.get(text(a, "AccountType"), "OASSET"),
            "DESC": text(a, "Desc"), "ACCNUM": text(a, "AccountNumber"),
            "EXTRA": SPECIAL.get(text(a, "SpecialAccountType"), ""), "HIDDEN": "N" if _yn(text(a, "IsActive", "true")) == "Y" else "Y"}))
    return rows


def terms_rows(terms: list[ET.Element]) -> list[list[str]]:
    rows = [["!TERMS"] + TERMS_COLS]
    for t in terms:
        if t.tag != "StandardTermsRet":
            continue
        rows.append(_row("TERMS", TERMS_COLS, {"NAME": text(t, "Name"), "DUEDAYS": text(t, "StdDueDays", "0"),
                                               "HIDDEN": "N" if _yn(text(t, "IsActive", "true")) == "Y" else "Y"}))
    return rows


def customer_rows(customers: list[ET.Element]) -> list[list[str]]:
    rows = [["!CUST"] + CUST_COLS]
    for c in customers:
        bill = address(c, "BillAddress")
        v = {"NAME": text(c, "FullName"), "PHONE1": text(c, "Phone"), "PHONE2": text(c, "AltPhone"),
             "FAXNUM": text(c, "Fax"), "EMAIL": text(c, "Email"), "NOTE": text(c, "Notes"),
             "CONT1": text(c, "Contact"), "TERMS": ref(c, "TermsRef"), "SALESTAXCODE": ref(c, "SalesTaxCodeRef"),
             "TAXABLE": "Y" if ref(c, "SalesTaxCodeRef") not in ("", "Non") else "N",
             "LIMIT": text(c, "CreditLimit"), "RESALENUM": text(c, "ResaleNumber"),
             "COMPANYNAME": text(c, "CompanyName"), "JOBDESC": text(c, "JobDesc"),
             "JOBSTATUS": JOB_STATUS.get(text(c, "JobStatus"), text(c, "JobStatus")),
             "HIDDEN": "N" if _yn(text(c, "IsActive", "true")) == "Y" else "Y", "PRICELEVEL": ref(c, "PriceLevelRef")}
        for i, line in enumerate(bill[:5], start=1):
            v[f"BADDR{i}"] = line
        rows.append(_row("CUST", CUST_COLS, v))
    return rows


def vendor_rows(vendors: list[ET.Element]) -> list[list[str]]:
    rows = [["!VEND"] + VEND_COLS]
    for c in vendors:
        v = {"NAME": text(c, "Name"), "PRINTAS": text(c, "NameOnCheck"), "CONT1": text(c, "Contact"),
             "PHONE1": text(c, "Phone"), "PHONE2": text(c, "AltPhone"), "FAXNUM": text(c, "Fax"),
             "EMAIL": text(c, "Email"), "NOTE": text(c, "Notes"), "TAXID": text(c, "VendorTaxIdent"),
             "TERMS": ref(c, "TermsRef"), "COMPANYNAME": text(c, "CompanyName"),
             "HIDDEN": "N" if _yn(text(c, "IsActive", "true")) == "Y" else "Y"}
        for i, line in enumerate(address(c, "VendorAddress")[:5], start=1):
            v[f"ADDR{i}"] = line
        rows.append(_row("VEND", VEND_COLS, v))
    return rows


def _item_values(it: ET.Element) -> dict:
    kind = ITEM_TYPES.get(it.tag, "PART")
    v = {"NAME": text(it, "FullName") or text(it, "Name"), "INVITEMTYPE": kind,
         "SALESTAXCODE": ref(it, "SalesTaxCodeRef"), "PREFVEND": ref(it, "PrefVendorRef"),
         "HIDDEN": "N" if _yn(text(it, "IsActive", "true")) == "Y" else "Y"}
    v["TAXABLE"] = "Y" if v["SALESTAXCODE"] not in ("", "Non") else "N"
    if kind == "INVENTORY" or kind == "INVENTORYASSEMBLY":
        v.update(DESC=text(it, "SalesDesc"), PURCHASEDESC=text(it, "PurchaseDesc"), PRICE=text(it, "SalesPrice"),
                 COST=text(it, "PurchaseCost"), ACCNT=ref(it, "IncomeAccountRef"), COGSACCNT=ref(it, "COGSAccountRef"),
                 ASSETACCNT=ref(it, "AssetAccountRef"), REORDERPOINT=text(it, "ReorderPoint"),
                 QNTY=text(it, "QuantityOnHand"))
    elif kind == "COMPTAX":
        rate = text(it, "TaxRate")
        v.update(DESC=text(it, "ItemDesc"), PRICE=f"{rate}%" if rate and not rate.endswith("%") else rate,
                 ACCNT="", PREFVEND=ref(it, "TaxVendorRef"))
    elif kind == "DISC":
        pct = text(it, "DiscountRatePercent")
        v.update(DESC=text(it, "ItemDesc"), PRICE=f"-{pct}%" if pct else text(it, "DiscountRate"),
                 ACCNT=ref(it, "AccountRef"))
    elif kind in ("SUBT", "PMT", "GRP"):
        v.update(DESC=text(it, "ItemDesc"))
    else:  # SERV, PART, OTHC: one set of details, or separate sales and purchase details
        sp = it.find("SalesOrPurchase")
        sr = it.find("SalesAndPurchase")
        if sr is not None:
            v.update(DESC=text(sr, "SalesDesc"), PURCHASEDESC=text(sr, "PurchaseDesc"), PRICE=text(sr, "SalesPrice"),
                     COST=text(sr, "PurchaseCost"), ACCNT=ref(sr, "IncomeAccountRef"), PREFVEND=ref(sr, "PrefVendorRef"))
        elif sp is not None:
            pct = text(sp, "PricePercent")
            v.update(DESC=text(sp, "Desc"), PRICE=text(sp, "Price") or (f"{pct}%" if pct else ""),
                     ACCNT=ref(sp, "AccountRef"))
    return v


def item_rows(items: list[ET.Element], accounts: list[ET.Element]) -> list[list[str]]:
    # QuickBooks' IIF export names accounts with their numbers; qbXML gives the bare full name.
    numbers = {text(a, "FullName"): text(a, "AccountNumber") for a in accounts}

    def numbered(full: str) -> str:
        if not full:
            return ""
        parts = full.split(":")
        out = []
        for i, p in enumerate(parts):
            n = numbers.get(":".join(parts[:i + 1]))
            out.append(f"{n} · {p}" if n else p)
        return ":".join(out)

    rows = [["!INVITEM"] + ITEM_COLS]
    for it in items:
        v = _item_values(it)
        for k in ("ACCNT", "ASSETACCNT", "COGSACCNT"):
            v[k] = numbered(v.get(k, ""))
        rows.append(_row("INVITEM", ITEM_COLS, v))
    return rows


def tax_code_rows(codes: list[ET.Element]) -> list[list[str]]:
    rows = [["!SALESTAXCODE", "NAME", "DESC", "TAXABLE", "HIDDEN"]]
    for c in codes:
        rows.append(_row("SALESTAXCODE", ["NAME", "DESC", "TAXABLE", "HIDDEN"], {
            "NAME": text(c, "Name"), "DESC": text(c, "Desc"), "TAXABLE": _yn(text(c, "IsTaxable", "false")),
            "HIDDEN": "N" if _yn(text(c, "IsActive", "true")) == "Y" else "Y"}))
    return rows


def iif(lists: dict) -> bytes:
    rows = [["!HDR", "PROD", "VER", "REL", "IIFVER"], ["HDR", "QuickBooks (read by Publisher Pro)", "", "", "1"]]
    rows += account_rows(lists["accounts"]) + terms_rows(lists["terms"]) + customer_rows(lists["customers"])
    rows += vendor_rows(lists["vendors"]) + item_rows(lists["items"], lists["accounts"])
    if lists.get("tax_codes"):
        rows += tax_code_rows(lists["tax_codes"])
    return ("\r\n".join("\t".join(r) for r in rows) + "\r\n").encode("cp1252", errors="replace")


def read_lists(send: Send, progress: Progress = None) -> dict:
    out = {}
    for key, kind in (("accounts", "Account"), ("customers", "Customer"), ("vendors", "Vendor"), ("items", "Item")):
        if progress:
            progress(f"Reading the {key} list…")
        out[key] = list(qbxml.records(send, kind))
    if progress:
        progress("Reading the terms…")
    out["terms"] = qbxml.plain_records(send, "Terms")
    out["tax_codes"] = qbxml.plain_records(send, "SalesTaxCode")
    return out


# -- reports -> CSV -------------------------------------------------------------------------------

REPORTS = {
    # key: (summary/detail, qbXML report type, title, include columns, needs a start date)
    "trial_balance": ("GeneralSummary", "TrialBalance", "Trial Balance", (), False),
    "inventory_valuation": ("GeneralSummary", "InventoryValuationSummary", "Inventory Valuation Summary", (), False),
    "journal": ("GeneralDetail", "Journal", "Journal",
                ("TxnNumber", "TxnType", "Date", "RefNumber", "Name", "Memo", "Account", "Debit", "Credit"), True),
    "open_invoices": ("GeneralDetail", "OpenInvoices", "Open Invoices",
                      ("TxnType", "Date", "RefNumber", "PONumber", "Terms", "DueDate", "Aging", "OpenBalance"), False),
    "unpaid_bills": ("GeneralDetail", "UnpaidBillsDetail", "Unpaid Bills Detail",
                     ("TxnType", "Date", "RefNumber", "DueDate", "Aging", "OpenBalance"), False),
}


def report_rows(rep: dict, company: str, title: str, period: str) -> list[list[str]]:
    """A report laid out as QuickBooks lays it out when saved to a spreadsheet: names indented
    into the columns on the left, one column further for each group, then the data columns."""
    label_ids = [cid for cid, _, ctype in rep["columns"] if ctype == "Label"]
    data_cols = [(cid, title_) for cid, title_, ctype in rep["columns"] if ctype != "Label"]
    depth = max([d for _, d, _ in rep["rows"]] + [0]) + 1
    out = [["", company], ["", title], ["", period], []]
    out.append([""] * depth + [t for _, t in data_cols])
    for kind, level, values in rep["rows"]:
        label = values.get("label") or values.get("__label__") or ""
        if not label:
            for cid in label_ids:
                if values.get(cid):
                    label = values[cid]
                    break
        if kind == "total" and not label:
            label = "TOTAL"
        names = [""] * depth
        if label:
            names[min(level, depth - 1)] = label
        out.append(names + [values.get(cid, "") for cid, _ in data_cols])
    return out


def to_csv(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerows(rows)
    return buf.getvalue().encode("cp1252", errors="replace")


def company_name(send: Send) -> str:
    try:
        rs = qbxml._response(send(qbxml.envelope('<CompanyQueryRq requestID="1"/>')))
        return text(rs.find("CompanyRet"), "CompanyName") or "QuickBooks company"
    except qbxml.QBXMLError:
        return "QuickBooks company"


def read_reports(send: Send, cutover: date, history_from: date, company: str, progress: Progress = None,
                 which: tuple = tuple(REPORTS)) -> dict[str, bytes]:
    out = {}
    for key in which:
        kind, rtype, title, cols, ranged = REPORTS[key]
        if progress:
            progress(f"Reading the {title} report…")
        rep = qbxml.report(send, kind, rtype, cutover, history_from if ranged else None, cols)
        period = (f"{history_from:%B} {history_from.day}, {history_from.year} through "
                  f"{cutover:%B} {cutover.day}, {cutover.year}") if ranged else \
            f"As of {cutover:%B} {cutover.day}, {cutover.year}"
        out[FILES[key]] = to_csv(report_rows(rep, company, title, period))
    return out


def read_company(send: Send, cutover: date, history_from: Optional[date] = None,
                 progress: Progress = None) -> dict[str, bytes]:
    """Everything the import needs, as {file name: bytes}."""
    history_from = history_from or date(cutover.year, 1, 1)
    company = company_name(send)
    lists = read_lists(send, progress)
    files = {FILES["lists"]: iif(lists)}
    files.update(read_reports(send, cutover, history_from, company, progress))
    return files
