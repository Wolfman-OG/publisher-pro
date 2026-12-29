"""Tax filing packs and the filing calendar (Stages 15a and 15b).

Each country's returns are filed in its tax office's online portal (TAJ's RAIS
eServices, the BIR's e-Tax, the BRA's TAMIS, GRA eServices). For each return
the app lays out the figures in the order the form asks for them, with the
employee detail for payroll returns, as a spreadsheet and a PDF worksheet, and
keeps a record of when each return was filed and its confirmation number.

The returns and their due dates for each country are in server/countries/profile.py,
for example in Jamaica:
    GCT (Form 4A)   monthly; due the last working day of the following month
    S01             monthly payroll deductions; due the 14th of the following month
    S02             annual payroll return; due 31 March of the following year
"""

from __future__ import annotations

import calendar
import io
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.countries import profile
from server.models import AppSetting, Company, TaxCode, TaxFiling
from server.services import ZERO, BusinessError

SETTINGS_KEY = "tax_filing"
# Jamaica's returns, kept for older imports; every country's are in profile.COUNTRIES
RETURNS = {r.key: {"name": r.name, "frequency": r.frequency} for r in profile.COUNTRIES["JM"].returns}


def _country(db) -> profile.Country:
    return profile.of(db) if hasattr(db, "scalar") else profile.COUNTRIES["JM"]


def _return(country: profile.Country, kind: str) -> profile.Return:
    for r in country.returns:
        if r.key == kind:
            return r
    raise BusinessError("Unknown return")


def next_working_day(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def last_working_day(y: int, m: int) -> date:
    d = date(y, m, calendar.monthrange(y, m)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def due_date(kind: str, period: str, country: Optional[str] = None) -> date:
    c = profile.get(country) if country else next(
        (x for x in profile.COUNTRIES.values() if any(r.key == kind for r in x.returns)), profile.COUNTRIES["JM"])
    ret = _return(c, kind)
    rule = ret.due
    if ret.frequency == "yearly":
        return next_working_day(date(int(period) + 1, rule[1], rule[2]))
    y, m = (int(x) for x in period.split("-"))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    if rule[0] == "last_working_day":
        return last_working_day(ny, nm)
    return next_working_day(date(ny, nm, rule[1]))


def period_bounds(frequency: str, period: str) -> tuple[date, date]:
    if frequency == "yearly":
        return date(int(period), 1, 1), date(int(period), 12, 31)
    y, m = (int(x) for x in period.split("-"))
    end = date(y, m, calendar.monthrange(y, m)[1])
    if frequency == "bimonthly":
        py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
        return date(py, pm, 1), end
    return date(y, m, 1), end


def _check(ret: profile.Return, period: str) -> None:
    try:
        if ret.frequency == "yearly":
            assert len(period) == 4 and int(period) > 1990
        else:
            y, m = (int(x) for x in period.split("-"))
            assert 1990 < y and 1 <= m <= 12 and len(period) == 7
    except (ValueError, AssertionError):
        raise BusinessError("Give the period as YYYY-MM (or YYYY for an annual return)") from None


def filing_settings(db: Session) -> dict:
    row = db.get(AppSetting, SETTINGS_KEY)
    return {"vat_category": "B", **(row.value if row else {})}


def save_filing_settings(db: Session, values: dict) -> dict:
    cat = (values.get("vat_category") or "B").upper()
    if cat not in ("A", "B"):
        raise BusinessError("Choose category A or B")
    row = db.get(AppSetting, SETTINGS_KEY)
    new = {**filing_settings(db), "vat_category": cat}
    if row is None:
        db.add(AppSetting(key=SETTINGS_KEY, value=new))
    else:
        row.value = new
    db.flush()
    return new


# -- figures ------------------------------------------------------------------------------------------

def sales_tax(db: Session, start: date, end: date, country: profile.Country) -> tuple[list, Decimal]:
    from server.reports.tax import _by_code, _purchase_docs, _sales_docs

    w = country.tax_word
    codes = {t.id: t for t in db.scalars(select(TaxCode))}
    sales, purchases = _by_code(_sales_docs(db, start, end)), _by_code(_purchase_docs(db, start, end))
    by_kind = defaultdict(lambda: [ZERO, ZERO])
    by_rate = defaultdict(lambda: [ZERO, ZERO])
    for cid, (net, tax) in sales.items():
        k = codes[cid].kind
        by_kind[k][0] += net
        by_kind[k][1] += tax
        if k == "taxable":
            by_rate[codes[cid].name][0] += net
            by_rate[codes[cid].name][1] += tax
    in_net = sum((n for n, _ in purchases.values()), ZERO)
    in_tax = sum((t for _, t in purchases.values()), ZERO)
    total_sales = sum((v[0] for v in by_kind.values()), ZERO)
    out_tax = by_kind["taxable"][1]
    lines = [
        ("Supplies", None, None),
        (f"Total supplies (sales) before {w}", total_sales, None),
        ("Zero-rated supplies", by_kind["zero"][0], None),
        ("Exempt supplies", by_kind["exempt"][0], None),
        ("Taxable (standard and other rated) supplies", by_kind["taxable"][0], None),
    ]
    lines += [(f"  {name}", n, t) for name, (n, t) in sorted(by_rate.items())]
    lines += [
        ("Output tax", None, None),
        ("Output tax on taxable supplies", None, out_tax),
        ("Input tax", None, None),
        (f"Purchases and expenses before {w} (with {w} claimed)", in_net, None),
        ("Input tax claimed", None, in_tax),
        ("Result", None, None),
        (f"{w} payable" if out_tax >= in_tax else f"{w} refund (credit) due", None, abs(out_tax - in_tax)),
    ]
    return [{"label": a, "amount": b, "tax": c} for a, b, c in lines], out_tax - in_tax


def gct(db: Session, period: str) -> dict:
    """Jamaica's GCT return for a month (kept for older callers)."""
    start, end = period_bounds("monthly", period)
    summary, amount = sales_tax(db, start, end, profile.COUNTRIES["JM"])
    return {"kind": "gct", "period": period, "start": start, "end": end, "summary": summary, "amount": amount,
            "detail": [], "detail_columns": []}


def _employee_rows(db: Session, start: date, end: date, keys: tuple, with_periods: bool) -> list[dict]:
    from server.payroll.returns import runs_between

    per: dict[int, dict] = {}
    for run in runs_between(db, start, end):
        for l in run.lines:
            e = per.setdefault(l.employee_id, {"name": l.employee.name, "trn": l.employee.trn or "",
                                               "nis_number": l.employee.nis_number or "", "gross": ZERO,
                                               "non_taxable": ZERO, "pension": ZERO, "periods": 0,
                                               **{f"{k}_ee": ZERO for k in keys}, **{f"{k}_er": ZERO for k in keys}})
            e["gross"] += l.gross
            e["non_taxable"] += l.non_taxable
            e["periods"] += 1
            for d in l.deductions:
                if d["key"] in keys:
                    e[f"{d['key']}_ee"] += Decimal(d["amount"])
                elif d["key"] == "pension":
                    e["pension"] += Decimal(d["amount"])
            for d in l.employer:
                if d["key"] in keys:
                    e[f"{d['key']}_er"] += Decimal(d["amount"])
    return sorted(per.values(), key=lambda e: e["name"].lower())


def _columns(pack, keys: tuple, country: profile.Country, yearly: bool) -> list:
    cols = [("name", "Employee"), ("trn", country.tax_id), ("nis_number", country.social_id.replace(" number", " no."))]
    if yearly:
        cols.append(("periods", "Pay periods"))
    cols.append(("gross", "Gross emoluments"))
    if yearly:
        cols.append(("pension", "Pension"))
    for k in keys:
        if k in pack.EMPLOYEE_KEYS:
            cols.append((f"{k}_ee", f"{pack.LABELS[k]} (employee)"))
        if k in pack.EMPLOYER_KEYS:
            cols.append((f"{k}_er", f"{pack.LABELS[k]} (employer)"))
    return cols


def payroll_month(db: Session, ret: profile.Return, period: str, country: profile.Country) -> dict:
    from server.countries import get_pack
    from server.payroll.returns import monthly

    pack = get_pack(country.code)
    totals = monthly(db, period, ret.keys)
    start, end = totals["start"], totals["end"]
    summary = [{"label": "Statutory deductions", "amount": None, "tax": None}]
    for r in totals["rows"]:
        if r["key"] in pack.EMPLOYEE_KEYS:
            summary.append({"label": f"{r['label']}: employees' share", "amount": r["employee"], "tax": None})
        if r["key"] in pack.EMPLOYER_KEYS:
            summary.append({"label": f"{r['label']}: employer's share", "amount": r["employer"], "tax": None})
    summary += [{"label": "Totals", "amount": None, "tax": None},
                {"label": "Number of employees", "amount": Decimal(totals["employees"]), "tax": None},
                {"label": "Gross emoluments paid", "amount": totals["gross"], "tax": None},
                {"label": f"Total to remit to the {ret.authority or country.authority}"
                 if country.code != "JM" else "Total to remit to TAJ", "amount": totals["total"], "tax": None},
                {"label": "Already paid (Pay Statutory Deductions)",
                 "amount": sum((r["paid"] for r in totals["rows"]), ZERO), "tax": None}]
    return {"start": start, "end": end, "summary": summary, "amount": totals["total"],
            "detail_columns": _columns(pack, ret.keys, country, False),
            "detail": _employee_rows(db, start, end, ret.keys, False)}


def payroll_year(db: Session, ret: profile.Return, period: str, country: profile.Country) -> dict:
    from server.countries import get_pack

    pack = get_pack(country.code)
    year = int(period)
    start, end = date(year, 1, 1), date(year, 12, 31)
    rows = _employee_rows(db, start, end, ret.keys, True)
    tot = defaultdict(lambda: ZERO)
    for e in rows:
        for k, v in e.items():
            if isinstance(v, Decimal):
                tot[k] += v
    summary = [{"label": "Year totals", "amount": None, "tax": None},
               {"label": "Number of employees", "amount": Decimal(len(rows)), "tax": None},
               {"label": "Gross emoluments", "amount": tot["gross"], "tax": None},
               {"label": "Approved pension contributions", "amount": tot["pension"], "tax": None}]
    for k in ret.keys:
        if k in pack.EMPLOYEE_KEYS:
            summary.append({"label": f"{pack.LABELS[k]}: employees' share", "amount": tot[f"{k}_ee"], "tax": None})
        if k in pack.EMPLOYER_KEYS:
            summary.append({"label": f"{pack.LABELS[k]}: employer's share", "amount": tot[f"{k}_er"], "tax": None})
    total = sum((tot[f"{k}_ee"] + tot[f"{k}_er"] for k in ret.keys), ZERO)
    summary.append({"label": "Total statutory deductions for the year", "amount": total, "tax": None})
    return {"start": start, "end": end, "summary": summary, "amount": total,
            "detail_columns": _columns(pack, ret.keys, country, True), "detail": rows}


def s01(db: Session, period: str) -> dict:
    c = profile.COUNTRIES["JM"]
    return {"kind": "s01", "period": period, **payroll_month(db, _return(c, "s01"), period, c)}


def s02(db: Session, period: str) -> dict:
    c = profile.COUNTRIES["JM"]
    return {"kind": "s02", "period": period, **payroll_year(db, _return(c, "s02"), period, c)}


def figures(db: Session, kind: str, period: str) -> dict:
    country = _country(db)
    ret = _return(country, kind)
    _check(ret, period)
    if ret.kind == "tax":
        start, end = period_bounds(ret.frequency, period)
        summary, amount = sales_tax(db, start, end, country)
        data = {"start": start, "end": end, "summary": summary, "amount": amount, "detail": [],
                "detail_columns": []}
    elif ret.kind == "payroll":
        data = payroll_month(db, ret, period, country)
    else:
        data = payroll_year(db, ret, period, country)
    f = db.scalar(select(TaxFiling).where(TaxFiling.return_type == kind, TaxFiling.period == period))
    data.update(kind=kind, period=period, name=ret.name, frequency=ret.frequency, return_kind=ret.kind,
                tax_word=country.tax_word, authority=ret.authority or country.authority,
                portal=ret.portal or country.portal, due_date=due_date(kind, period, country.code),
                filed=None if f is None else {"filed_on": f.filed_on, "reference": f.reference, "amount": f.amount,
                                              "notes": f.notes, "filed_by": f.filed_by})
    return data


# -- the calendar and filing records ---------------------------------------------------------------------

def _starts(db: Session) -> dict:
    """The first month the books (and payroll) have anything in, so the calendar doesn't list
    returns for months before the company used the app."""
    from sqlalchemy import func

    from server.models import JournalEntry, PayRun

    first = db.scalar(select(func.min(JournalEntry.entry_date)).where(JournalEntry.status == "posted"))
    pay = db.scalar(select(func.min(PayRun.period_start)).where(PayRun.status != "void"))
    return {"tax": first, "payroll": pay, "payroll_year": pay}


def _periods(ret: profile.Return, year: int, category: str) -> list[str]:
    if ret.frequency == "yearly":
        return [str(year - 1)]
    if ret.frequency == "bimonthly":
        ends = range(1, 13, 2) if category == "A" else range(2, 13, 2)
        return [f"{year}-{m:02d}" for m in ends]
    return [f"{year}-{m:02d}" for m in range(1, 13)]


def calendar_for(db: Session, year: int, kinds=None, today: Optional[date] = None) -> list[dict]:
    today = today or date.today()
    country = _country(db)
    live = hasattr(db, "execute")
    filed = {(f.return_type, f.period): f for f in db.scalars(select(TaxFiling))}
    starts = _starts(db) if live else {}
    category = filing_settings(db)["vat_category"] if live else "B"
    out = []
    for ret in country.returns:
        if kinds is not None and ret.key not in kinds:
            continue
        begin = starts.get(ret.kind, date(1990, 1, 1)) if starts else date(1990, 1, 1)
        for p in _periods(ret, year, category):
            start, period_end = period_bounds(ret.frequency, p)
            if (ret.key, p) not in filed:
                if begin is None:
                    continue  # nothing recorded yet (e.g. no payroll)
                if period_end < begin:
                    continue
            due = due_date(ret.key, p, country.code)
            f = filed.get((ret.key, p))
            if f is not None:
                status = "filed"
            elif period_end >= today:
                status = "not yet due" if period_end > today else "period ends today"
            elif due < today:
                status = "overdue"
            elif (due - today).days <= 7:
                status = "due soon"
            else:
                status = "to file"
            out.append({"kind": ret.key, "name": ret.name, "period": p, "frequency": ret.frequency,
                        "start": start, "due_date": due, "status": status,
                        "filed_on": f.filed_on if f else None, "reference": f.reference if f else None})
    return sorted(out, key=lambda r: (r["due_date"], r["kind"]), reverse=True)


def mark_filed(db: Session, kind: str, period: str, filed_on: date, reference: Optional[str], notes: Optional[str],
               username: str) -> TaxFiling:
    _check(_return(_country(db), kind), period)
    f = db.scalar(select(TaxFiling).where(TaxFiling.return_type == kind, TaxFiling.period == period))
    amount = figures(db, kind, period)["amount"]
    if f is None:
        f = TaxFiling(return_type=kind, period=period)
        db.add(f)
    f.filed_on, f.reference, f.notes, f.amount, f.filed_by = filed_on, (reference or "").strip() or None, \
        (notes or "").strip() or None, amount, username
    db.flush()
    return f


def unmark(db: Session, kind: str, period: str) -> None:
    f = db.scalar(select(TaxFiling).where(TaxFiling.return_type == kind, TaxFiling.period == period))
    if f is None:
        raise BusinessError("That return isn't marked as filed")
    db.delete(f)
    db.flush()


# -- the filing pack ----------------------------------------------------------------------------------------

def _period_label(data: dict) -> str:
    freq = data.get("frequency") or ("yearly" if data["kind"] == "s02" else "monthly")
    if freq == "yearly":
        return data["period"]
    if freq == "bimonthly":
        return f"{data['start']:%B} to {data['end']:%B %Y}"
    return f"{data['start']:%B %Y}"


def _is_tax(data: dict) -> bool:
    return data.get("return_kind", "tax" if data["kind"] == "gct" else "") == "tax"


def xlsx(db: Session, data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    wb = Workbook()
    ws = wb.active
    ws.title = "Return"
    ws.append([data["name"]])
    ws["A1"].font = Font(bold=True, size=14)
    tax_id = profile.of(db).tax_id
    ws.append([company.name if company else "", f"{tax_id} {company.trn}" if company and company.trn else ""])
    ws.append([f"Period: {_period_label(data)}", f"Due: {data['due_date']:%d %B %Y}"])
    ws.append([])
    ws.append(["", "Amount", data.get("tax_word", "GCT")] if _is_tax(data) else ["", "Amount"])
    for c in ws[5]:
        c.font = Font(bold=True)
    for r in data["summary"]:
        row = [r["label"], float(r["amount"]) if r["amount"] is not None else None]
        if _is_tax(data):
            row.append(float(r["tax"]) if r["tax"] is not None else None)
        ws.append(row)
        if r["amount"] is None and r["tax"] is None:
            ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.column_dimensions["A"].width = 58
    for col in ("B", "C"):
        ws.column_dimensions[col].width = 18
    for row in ws.iter_rows(min_row=6, min_col=2, max_col=3):
        for c in row:
            c.number_format = "#,##0.00"
    if data["detail_columns"]:
        d = wb.create_sheet("Employees")
        d.append([label for _, label in data["detail_columns"]])
        for c in d[1]:
            c.font = Font(bold=True)
        for e in data["detail"]:
            d.append([float(e[k]) if isinstance(e[k], Decimal) else e[k] for k, _ in data["detail_columns"]])
        for i, (k, _) in enumerate(data["detail_columns"], start=1):
            d.column_dimensions[d.cell(1, i).column_letter].width = 28 if k == "name" else 16
            if k not in ("name", "trn", "nis_number", "periods"):
                for c in d.iter_rows(min_row=2, min_col=i, max_col=i):
                    c[0].number_format = "#,##0.00"
    wb.properties.creator = "Publisher Pro"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def pdf(db: Session, data: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    buf = io.BytesIO()
    wide = bool(data["detail_columns"]) and len(data["detail_columns"]) > 8
    doc = SimpleDocTemplate(buf, pagesize=landscape(LETTER) if wide else LETTER, leftMargin=0.6 * inch,
                            rightMargin=0.6 * inch, topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                            title=f"{data['name']} {_period_label(data)}")
    st = getSampleStyleSheet()
    story = [Paragraph(f"<b>{data['name']}</b>", st["Title"]),
             Paragraph(f"{company.name if company else ''}"
                       + (f" &nbsp; {profile.of(db).tax_id} {company.trn}" if company and company.trn else ""),
                       st["Normal"]),
             Paragraph(f"Period: <b>{_period_label(data)}</b> &nbsp; Due: <b>{data['due_date']:%d %B %Y}</b>",
                       st["Normal"]), Spacer(1, 10)]
    gct_cols = _is_tax(data)
    rows = [["", "Amount", data.get("tax_word", "GCT")] if gct_cols else ["", "Amount"]]
    heads = []
    for r in data["summary"]:
        cells = [r["label"], f"{r['amount']:,.2f}" if r["amount"] is not None and data["kind"] != "s01"
                 or (r["amount"] is not None and r["label"] != "Number of employees") else
                 (f"{r['amount']:.0f}" if r["amount"] is not None else "")]
        if r["label"] == "Number of employees" and r["amount"] is not None:
            cells[1] = f"{r['amount']:.0f}"
        if gct_cols:
            cells.append(f"{r['tax']:,.2f}" if r["tax"] is not None else "")
        if r["amount"] is None and r["tax"] is None:
            heads.append(len(rows))
        rows.append(cells)
    t = Table(rows, colWidths=[4.3 * inch] + [1.4 * inch] * (len(rows[0]) - 1), hAlign="LEFT")
    style = [("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
             ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 9)]
    for h in heads:
        style += [("FONTNAME", (0, h), (0, h), "Helvetica-Bold"), ("BACKGROUND", (0, h), (-1, h), colors.HexColor("#eef4f2"))]
    t.setStyle(TableStyle(style))
    story += [t, Spacer(1, 12)]
    if data["detail_columns"]:
        story.append(Paragraph("<b>Employees</b>", st["Heading3"]))
        drows = [[label for _, label in data["detail_columns"]]]
        for e in data["detail"]:
            drows.append([f"{e[k]:,.2f}" if isinstance(e[k], Decimal) else str(e[k]) for k, _ in data["detail_columns"]])
        dt = Table(drows, repeatRows=1, hAlign="LEFT")
        dt.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 6.5),
                                ("ALIGN", (3, 1), (-1, -1), "RIGHT"), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)]))
        story.append(dt)
    where = data.get("portal") or "RAIS eServices"
    office = data.get("authority") or "TAJ"
    story += [Spacer(1, 12), Paragraph(f"Prepared by Publisher Pro for entering on the {office}'s portal ({where}). "
                                       "Check each figure against the current form before submitting.", st["Italic"])]
    if data.get("filed"):
        f = data["filed"]
        story.append(Paragraph(f"Filed on {f['filed_on']:%d %B %Y}" + (f", confirmation {f['reference']}"
                                                                        if f.get("reference") else ""), st["Normal"]))
    doc.build(story)
    return buf.getvalue()
