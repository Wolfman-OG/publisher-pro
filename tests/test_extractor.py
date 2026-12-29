"""Stage 3: reading quote PDFs."""

from decimal import Decimal

import pytest

from server.pdf.pdf_extractor import ExtractionError, extract, extract_with, load_layouts
from tests.samples.make_quotes import code_first_quote, description_first_quote


def test_code_first_layout():
    q = extract(code_first_quote())
    assert q.layout == "Code-first quotation"
    assert q.quote_number == "Q-2026-0145"
    assert q.quote_date.isoformat() == "2026-12-12"
    assert q.customer_name == "Blue Mountain Hardware Ltd"
    assert [l.code for l in q.lines] == ["CEM-42", "RB-12", "BLK-6", "SAND-T"]
    assert q.lines[0].description == "Cement 42.5kg bag"
    assert q.lines[2].quantity == Decimal("300")
    assert q.lines_total == q.subtotal == Decimal("242000.00")
    assert q.tax == Decimal("36300.00") and q.total == Decimal("278300.00")
    assert q.warnings == []


def test_description_first_layout():
    q = extract(description_first_quote())
    assert q.layout == "Description-first estimate"
    assert q.quote_number == "1043"
    assert q.customer_name == "Mandeville Roofing Co"
    assert all(l.code is None for l in q.lines)
    assert q.lines[1].unit_price == Decimal("1180.50")
    assert q.subtotal == q.lines_total == Decimal("199583.00")
    assert q.tax == Decimal("29937.45")
    assert q.warnings == []


def test_bad_arithmetic_is_flagged():
    profile = next(p for p in load_layouts() if p["id"] == "code_first")
    text = ["QUOTATION", "Quote No: 9", "Item Code Description Qty Unit Price Amount",
            "X-1 Widget 3 10.00 31.00", "Subtotal 30.00", "GCT 15% 4.50", "Total 35.00"]
    q = extract_with(profile, text)
    assert any("3 x 10.00 is not 31.00" in w for w in q.warnings)
    assert any("PDF subtotal is 30.00" in w for w in q.warnings)
    assert any("does not equal the PDF total" in w for w in q.warnings)


def test_not_a_pdf():
    with pytest.raises(ExtractionError):
        extract(b"%PDF-1.4 broken")


def test_layout_profiles_load():
    names = {p["name"] for p in load_layouts()}
    assert {"Code-first quotation", "Description-first estimate"} <= names
