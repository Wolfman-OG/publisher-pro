"""Shared parsing: reading report exports into rows, and QuickBooks' ways of
writing names, amounts and dates."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

ZERO = Decimal("0.00")


class ReadError(ValueError):
    """A file that can't be read, with a message for the person importing."""


# -- text and tables --------------------------------------------------------------------------

def decode(data: bytes) -> str:
    """QuickBooks writes IIF and CSV in the Windows code page; newer files may be UTF-8."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ReadError("The file isn't text")


def is_xlsx(data: bytes) -> bool:
    return data[:2] == b"PK"


def load_rows(filename: str, data: bytes) -> list[list[Any]]:
    """Every row of a report export as a list of cells (text, numbers or dates)."""
    name = filename.lower()
    if name.endswith(".xls") and not is_xlsx(data):
        raise ReadError(f"{filename} is an old Excel 97-2003 file. In QuickBooks, export the report again as an "
                        "Excel workbook (.xlsx) or a CSV file.")
    if is_xlsx(data):
        try:
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ReadError(f"{filename} couldn't be opened as an Excel workbook: {exc}") from exc
        best: list[list[Any]] = []
        for ws in wb.worksheets:
            if "tips" in ws.title.lower() or "guide" in ws.title.lower():
                continue  # QuickBooks adds an "Export Tips" sheet
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if len(rows) > len(best):
                best = rows
        wb.close()
        return [[_cell(v) for v in r] for r in best]
    text = decode(data)
    sample = text[:4096]
    delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
    return [[_cell(v) for v in r] for r in csv.reader(io.StringIO(text), delimiter=delimiter)]


def _cell(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip().replace("\xa0", " ")
        return v or None
    if isinstance(v, datetime):
        return v.date()
    return v


def norm(v: Any) -> str:
    """A header, compared loosely: 'P. O. #' -> 'p o #'."""
    return re.sub(r"\s+", " ", str(v or "").replace(".", " ").replace("_", " ")).strip().lower()


def find_header(rows: list[list[Any]], required: Iterable[str], optional: Iterable[str] = (),
                search: int = 40) -> tuple[int, dict[str, int]]:
    """The header row (the first with every required column) and where each column is."""
    required = [norm(r) for r in required]
    wanted = required + [norm(o) for o in optional]
    for i, row in enumerate(rows[:search]):
        cols = {}
        for j, cell in enumerate(row):
            n = norm(cell)
            if n in wanted and n not in cols:
                cols[n] = j
        if all(r in cols for r in required):
            return i, cols
    raise ReadError("missing columns: " + ", ".join(required))


def title_lines(rows: list[list[Any]], header_row: int) -> list[str]:
    """The text above the column headings: company name, report title, date."""
    out = []
    for row in rows[:header_row]:
        for c in row:
            if isinstance(c, str) and c.strip():
                out.append(c.strip())
    return out


# -- names --------------------------------------------------------------------------------------

_NUMBERED = re.compile(r"^\s*([0-9][0-9A-Za-z.\-]*)\s*·\s*(.+)$")


def split_number(part: str) -> tuple[Optional[str], str]:
    """'6100 · Utilities' -> ('6100', 'Utilities'). QuickBooks puts the account number
    in front of the name, joined by a middle dot, when account numbers are on."""
    part = part.strip()
    m = _NUMBERED.match(part)
    if m:
        return m.group(1), m.group(2).strip()
    return None, part


def clean_name(full: str) -> tuple[str, Optional[str]]:
    """A QuickBooks full name ('Parent:Child', perhaps with numbers) without the numbers,
    and the number of the last part."""
    parts = [split_number(p) for p in str(full).split(":")]
    return ":".join(p[1] for p in parts), parts[-1][0]


def leaf(full: str) -> str:
    return str(full).split(":")[-1].strip()


# -- amounts and dates ------------------------------------------------------------------------

def amount(v: Any) -> Decimal:
    """'1,234.50', '(1,234.50)', '-1234.5', a number, or blank."""
    if v is None or v == "":
        return ZERO
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = str(v).strip().replace(",", "").replace("$", "").replace("J", "").replace(" ", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if s.endswith("-"):
        neg, s = True, s[:-1]
    try:
        d = Decimal(s)
    except InvalidOperation as exc:
        raise ReadError(f"'{v}' isn't an amount") from exc
    return (-d if neg else d).quantize(Decimal("0.01"))


def qty(v: Any) -> Decimal:
    if v is None or v == "":
        return Decimal("0")
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    return Decimal(str(v).replace(",", "").strip("()") or "0") * (-1 if str(v).strip().startswith("(") else 1)


def is_number(v: Any) -> bool:
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return True
    if isinstance(v, str):
        return bool(re.fullmatch(r"\(?-?[\d,]*\.?\d+\)?-?", v.strip().replace("$", "")))
    return False


_DATE = re.compile(r"^(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{2,4})$")


def date_order(values: Iterable[Any]) -> str:
    """'dmy' or 'mdy', worked out from text dates (Excel cells are already dates).
    A first number above 12 means day first; a second above 12 means month first.
    QuickBooks follows Windows' regional setting; Jamaica's is day/month/year."""
    dmy = mdy = 0
    for v in values:
        if not isinstance(v, str):
            continue
        m = _DATE.match(v.strip())
        if not m or len(m.group(1)) == 4:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 >= b:
            dmy += 1
        elif b > 12 >= a:
            mdy += 1
    if mdy > dmy:
        return "mdy"
    return "dmy" if dmy else "unknown"


def to_date(v: Any, order: str = "dmy") -> Optional[date]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)):  # an Excel serial number
        from datetime import timedelta

        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v).strip()
    m = _DATE.match(s)
    if not m:
        for fmt in ("%b %d, %y", "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        raise ReadError(f"'{v}' isn't a date")
    a, b, c = m.groups()
    if len(a) == 4:
        y, mo, d = int(a), int(b), int(c)
    else:
        y = int(c) + (2000 if len(c) == 2 else 0)
        d, mo = (int(a), int(b)) if order != "mdy" else (int(b), int(a))
    try:
        return date(y, mo, d)
    except ValueError as exc:
        raise ReadError(f"'{v}' isn't a date (dates were read as "
                        f"{'month/day/year' if order == 'mdy' else 'day/month/year'})") from exc


_AS_OF = re.compile(r"(?:as of\s+)?([A-Z][a-z]{2,8}\.? \d{1,2}, \d{2,4})", re.I)


def date_in_title(lines: list[str]) -> Optional[date]:
    """The date in a report heading: 'As of November 30, 2026', or the end of
    'January 1 through November 30, 2026'."""
    for line in lines:
        found = _AS_OF.findall(line)
        if found:
            try:
                return to_date(found[-1].replace(".", ""))
            except ReadError:
                continue
    return None
