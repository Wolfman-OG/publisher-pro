"""Stage 3: matching quote lines to items and customers."""

from decimal import Decimal

from server.pdf.item_matcher import match_customer, match_item

ITEMS = [
    {"id": 1, "code": "CEM-42", "name": "Cement 42.5kg bag", "price": Decimal("1850")},
    {"id": 2, "code": "RB-12", "name": "Rebar 12mm x 6m length", "price": Decimal("1420")},
    {"id": 3, "code": "RB-10", "name": "Rebar 10mm x 6m length", "price": Decimal("1100")},
    {"id": 4, "code": "ZINC-10", "name": "Zinc sheet corrugated 10 ft", "price": Decimal("4250")},
]


def test_exact_code_wins():
    m, _ = match_item("cem-42", "something else entirely", None, ITEMS)
    assert (m.id, m.reason, m.score) == (1, "code", 1.0)


def test_description_match_without_code():
    m, candidates = match_item(None, "Zinc sheet 10ft corrugated", Decimal("4250.00"), ITEMS)
    assert m.id == 4 and m.reason == "description"
    assert candidates[0].id == 4


def test_price_breaks_a_tie():
    m, _ = match_item(None, "Rebar 6m length", Decimal("1100.00"), ITEMS)
    assert m.id == 3


def test_no_match_for_unknown_item():
    m, _ = match_item(None, "Labour - roof installation", Decimal("65000"), ITEMS)
    assert m.id is None and m.reason == "none"


def test_customer_matching():
    customers = [{"id": 1, "name": "Blue Mountain Hardware Ltd"}, {"id": 2, "name": "Kingston Bakery"}]
    assert match_customer("BLUE MOUNTAIN HARDWARE LIMITED", customers).id == 1
    assert match_customer("Blue Mountain Hardware", customers).id == 1
    assert match_customer("Montego Bay Fisheries", customers).id is None
    assert match_customer(None, customers).id is None
