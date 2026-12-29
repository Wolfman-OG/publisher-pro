"""qbXML: the requests Publisher Pro sends to QuickBooks Desktop, and reading the answers.

Only queries are sent (lists and reports); nothing in QuickBooks is changed.
Lists are read in pages (qbXML iterators), so large company files work.
qbXML 13.0 is used: QuickBooks Desktop 2014 and later (including 2024) understand it.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date
from typing import Callable, Iterator, Optional
from xml.sax.saxutils import escape

QBXML_VERSION = "13.0"
PAGE = 500


class QBXMLError(RuntimeError):
    pass


def envelope(body: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><?qbxml version="{QBXML_VERSION}"?>'
            f'<QBXML><QBXMLMsgsRq onError="stopOnError">{body}</QBXMLMsgsRq></QBXML>')


def list_request(kind: str, iterator: str = "Start", iterator_id: Optional[str] = None, request_id: int = 1,
                 active_all: bool = True, page: int = PAGE) -> str:
    """kind: Account, Customer, Vendor, Item, Terms, SalesTaxCode."""
    attrs = f'requestID="{request_id}" iterator="{iterator}"'
    if iterator_id:
        attrs += f' iteratorID="{escape(iterator_id)}"'
    inner = f"<MaxReturned>{page}</MaxReturned>"
    if active_all:
        inner += "<ActiveStatus>All</ActiveStatus>"
    return envelope(f"<{kind}QueryRq {attrs}>{inner}</{kind}QueryRq>")


def plain_list_request(kind: str, request_id: int = 1) -> str:
    """Lists without iterators (Terms, SalesTaxCode are short)."""
    return envelope(f'<{kind}QueryRq requestID="{request_id}"><ActiveStatus>All</ActiveStatus></{kind}QueryRq>')


def report_request(kind: str, report_type: str, to_date: date, from_date: Optional[date] = None,
                   columns: tuple = (), request_id: int = 1) -> str:
    """kind: GeneralSummary or GeneralDetail."""
    period = f"<FromReportDate>{from_date.isoformat()}</FromReportDate>" if from_date else ""
    period += f"<ToReportDate>{to_date.isoformat()}</ToReportDate>"
    cols = "".join(f"<IncludeColumn>{c}</IncludeColumn>" for c in columns)
    tag = f"{kind}ReportQueryRq"
    body = (f'<{tag} requestID="{request_id}"><{kind}ReportType>{report_type}</{kind}ReportType>'
            f"<ReportPeriod>{period}</ReportPeriod><ReportBasis>Accrual</ReportBasis>{cols}</{tag}>")
    return envelope(body)


def _response(xml: str) -> ET.Element:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise QBXMLError(f"QuickBooks sent an answer that couldn't be read ({exc})") from exc
    msgs = root.find("QBXMLMsgsRs")
    if msgs is None or len(msgs) == 0:
        raise QBXMLError("QuickBooks sent an empty answer")
    rs = msgs[0]
    code = int(rs.get("statusCode", "0"))
    if code not in (0, 1):   # 1: nothing found
        raise QBXMLError(f"QuickBooks: {rs.get('statusMessage', 'error')} (code {code})")
    return rs


def records(send: Callable[[str], str], kind: str, page: int = PAGE) -> Iterator[ET.Element]:
    """Every record of a list, page by page (CustomerRet, AccountRet, ItemServiceRet, ...)."""
    rs = _response(send(list_request(kind, page=page)))
    while True:
        for child in rs:
            if child.tag.endswith("Ret"):
                yield child
        remaining = int(rs.get("iteratorRemainingCount", "0") or 0)
        iterator_id = rs.get("iteratorID")
        if remaining <= 0 or not iterator_id:
            return
        rs = _response(send(list_request(kind, "Continue", iterator_id, page=page)))


def plain_records(send: Callable[[str], str], kind: str) -> list[ET.Element]:
    rs = _response(send(plain_list_request(kind)))
    return [c for c in rs if c.tag.endswith("Ret")]


def text(el: Optional[ET.Element], path: str, default: str = "") -> str:
    if el is None:
        return default
    found = el.find(path)
    return (found.text or "").strip() if found is not None and found.text is not None else default


def ref(el: ET.Element, name: str) -> str:
    return text(el, f"{name}/FullName")


def address(el: ET.Element, name: str) -> list[str]:
    a = el.find(name)
    if a is None:
        return []
    return [t for t in (text(a, f"Addr{i}") for i in range(1, 6)) if t] or \
        [t for t in (text(a, k) for k in ("City", "State", "PostalCode", "Country")) if t]


# -- reports --------------------------------------------------------------------------------------

def report(send: Callable[[str], str], kind: str, report_type: str, to_date: date,
           from_date: Optional[date] = None, columns: tuple = ()) -> dict:
    """A report as {title, subtitle, columns: [(id, title, type)], rows: [(row type, depth, {colID: value})]}.

    Grouping is kept: a TextRow (a customer's name, an item group) starts a group and its
    SubtotalRow ends it, so each row knows how deep it sits, as on the printed report."""
    rs = _response(send(report_request(kind, report_type, to_date, from_date, columns)))
    ret = rs.find("ReportRet")
    if ret is None:
        raise QBXMLError(f"QuickBooks sent no {report_type} report")
    cols = []
    for cd in ret.findall("ColDesc"):
        titles = [t.get("value", "") for t in cd.findall("ColTitle")]
        cols.append((cd.get("colID"), " ".join(t for t in titles if t), text(cd, "ColType")))
    rows: list[tuple[str, int, dict]] = []
    depth = 0
    data = ret.find("ReportData")
    for row in (list(data) if data is not None else []):
        values = {c.get("colID"): c.get("value", "") for c in row.findall("ColData")}
        if row.tag == "TextRow":
            rows.append(("text", depth, {"label": row.get("value", "")}))
            depth += 1
        elif row.tag == "SubtotalRow":
            depth = max(0, depth - 1)
            rows.append(("subtotal", depth, values))
        elif row.tag == "TotalRow":
            rows.append(("total", 0, values))
        elif row.tag == "DataRow":
            label = row.find("RowData")
            if label is not None and label.get("value"):
                values = {**values, "__label__": label.get("value")}
            rows.append(("data", depth, values))
    return {"title": text(ret, "ReportTitle"), "subtitle": text(ret, "ReportSubtitle"), "columns": cols,
            "rows": rows}
