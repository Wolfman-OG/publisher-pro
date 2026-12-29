"""Read a quote PDF into structured data using editable layout profiles.

Each profile in server/pdf/layouts/*.json describes one quote layout with
regular expressions: how to recognise it, where the header fields are, what a
line looks like, and where the totals are. To support a new supplier layout,
copy a profile and adjust the patterns; no code changes are needed.

The extractor only reads text. Scanned (image-only) PDFs have no text and are
reported as such.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

LAYOUT_DIR = Path(__file__).resolve().parent / "layouts"


@dataclass
class ExtractedLine:
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    code: Optional[str] = None

    @property
    def amount_checks(self) -> bool:
        return abs((self.quantity * self.unit_price).quantize(Decimal("0.01")) - self.amount) <= Decimal("0.01")


@dataclass
class ExtractedQuote:
    layout: str
    quote_number: Optional[str] = None
    quote_date: Optional[date] = None
    customer_name: Optional[str] = None
    lines: list[ExtractedLine] = field(default_factory=list)
    subtotal: Optional[Decimal] = None
    tax: Optional[Decimal] = None
    total: Optional[Decimal] = None
    warnings: list[str] = field(default_factory=list)

    @property
    def lines_total(self) -> Decimal:
        return sum((l.amount for l in self.lines), Decimal("0.00"))


class ExtractionError(Exception):
    pass


def load_layouts(directory: Path = LAYOUT_DIR) -> list[dict]:
    layouts = []
    for path in sorted(directory.glob("*.json")):
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile.setdefault("id", path.stem)
        layouts.append(profile)
    return layouts


def pdf_text_lines(pdf_bytes: bytes) -> list[str]:
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception as exc:  # noqa: BLE001 - pdfminer raises many types
        raise ExtractionError(f"This file could not be read as a PDF ({exc.__class__.__name__}).") from exc
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    if not lines:
        raise ExtractionError("The PDF has no readable text. It may be a scanned image, "
                              "which needs to be typed in by hand.")
    return lines


def parse_number(text: str) -> Decimal:
    try:
        return Decimal(text.replace(",", "").replace("$", "").replace("J", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {text!r}") from exc


def parse_date(text: str, formats: list[str]) -> Optional[date]:
    cleaned = re.sub(r"\s+", " ", text.replace(".", "")).strip()
    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt.replace(".", "")).date()
        except ValueError:
            continue
    return None


def detect_score(profile: dict, text: str) -> int:
    return sum(1 for pattern in profile.get("detect", []) if re.search(pattern, text, re.M))


def extract_with(profile: dict, lines: list[str]) -> ExtractedQuote:
    q = ExtractedQuote(layout=profile.get("name", profile["id"]))
    fields = profile.get("fields", {})

    def first(pattern: Optional[str]) -> Optional[str]:
        if not pattern:
            return None
        for line in lines:
            m = re.search(pattern, line)
            if m:
                return m.group(1).strip()
        return None

    q.quote_number = first(fields.get("quote_number"))
    raw_date = first(fields.get("date"))
    if raw_date:
        q.quote_date = parse_date(raw_date, profile.get("date_formats", []))
        if q.quote_date is None:
            q.warnings.append(f"Could not understand the date '{raw_date}'")
    q.customer_name = first(fields.get("customer"))

    start = 0
    if profile.get("start_after"):
        for i, line in enumerate(lines):
            if re.search(profile["start_after"], line):
                start = i + 1
                break
    stop = re.compile(profile["stop_at"]) if profile.get("stop_at") else None
    line_re = re.compile(profile["line"])
    for line in lines[start:]:
        if stop and stop.search(line):
            break
        m = line_re.match(line)
        if not m:
            continue
        g = m.groupdict()
        try:
            item = ExtractedLine(
                description=g["description"].strip(),
                quantity=parse_number(g["quantity"]),
                unit_price=parse_number(g["unit_price"]),
                amount=parse_number(g["amount"]),
                code=(g.get("code") or None),
            )
        except ValueError:
            continue
        if not item.amount_checks:
            q.warnings.append(
                f"'{item.description}': {item.quantity} x {item.unit_price} is not {item.amount}"
            )
        q.lines.append(item)

    totals = profile.get("totals", {})
    for key in ("subtotal", "tax", "total"):
        value = first(totals.get(key))
        if value is not None:
            setattr(q, key, parse_number(value))

    if q.subtotal is not None and q.lines and q.lines_total != q.subtotal:
        q.warnings.append(f"The lines add up to {q.lines_total:,.2f} but the PDF subtotal is {q.subtotal:,.2f}")
    if q.subtotal is not None and q.tax is not None and q.total is not None \
            and q.subtotal + q.tax != q.total:
        q.warnings.append(f"Subtotal + tax ({q.subtotal + q.tax:,.2f}) does not equal the PDF total {q.total:,.2f}")
    return q


def extract(pdf_bytes: bytes, layouts: Optional[list[dict]] = None) -> ExtractedQuote:
    lines = pdf_text_lines(pdf_bytes)
    text = "\n".join(lines)
    layouts = layouts if layouts is not None else load_layouts()
    if not layouts:
        raise ExtractionError("No layout profiles are installed")
    # Try layouts from the best header match down; keep the one that finds most lines.
    ranked = sorted(layouts, key=lambda p: detect_score(p, text), reverse=True)
    best: Optional[ExtractedQuote] = None
    for profile in ranked:
        result = extract_with(profile, lines)
        if best is None or (len(result.lines), -len(result.warnings)) > (len(best.lines), -len(best.warnings)):
            best = result
    assert best is not None
    if not best.lines:
        best.warnings.append("No item lines were recognised. A new layout profile may be needed for this supplier.")
    return best
