"""Stage 2: the ledger must always balance."""

import random
from datetime import date, timedelta
from decimal import Decimal

import pytest

from server.models import Account, JournalEntry
from server.services import BusinessError
from server.services.posting import LineIn, balances, post_entry, reverse_entry, trial_balance, void_entry
from sqlalchemy import select


@pytest.fixture()
def db(database):
    with database.session_factory() as session:
        yield session


def acct(db, code):
    return db.scalar(select(Account).where(Account.code == code))


def test_random_postings_always_balance(db):
    """Done-when check for stage 2: hundreds of random entries, ledger stays balanced."""
    rng = random.Random(20261214)
    accounts = list(db.scalars(select(Account)))
    start = date(2026, 1, 1)
    posted = 0
    for _ in range(300):
        n = rng.randint(2, 6)
        amounts = [Decimal(rng.randint(1, 10_000_000)) / 100 for _ in range(n - 1)]
        lines = [LineIn(rng.choice(accounts).id, debit=a) for a in amounts]
        # One or more credit lines that exactly cover the debits.
        remaining = sum(amounts)
        while remaining > 0:
            part = min(remaining, Decimal(rng.randint(1, 10_000_000)) / 100)
            lines.append(LineIn(rng.choice(accounts).id, credit=part))
            remaining -= part
        rng.shuffle(lines)
        entry = post_entry(db, start + timedelta(days=rng.randint(0, 364)), lines)
        posted += 1
        if rng.random() < 0.1:
            void_entry(db, entry, "test")
        elif rng.random() < 0.1:
            reverse_entry(db, entry, entry.entry_date + timedelta(days=1))
    db.commit()
    assert posted == 300

    for as_of in (date(2026, 3, 31), date(2026, 6, 30), date(2027, 1, 2)):
        rows = balances(db, as_of)
        assert sum(r.debit for r in rows) == sum(r.credit for r in rows)
        tb = trial_balance(db, as_of)
        assert sum(dr for _, dr, _ in tb) == sum(cr for _, _, cr in tb)


@pytest.mark.parametrize(
    "lines, message",
    [
        ([("1010", "100.00", "0")], "at least two lines"),
        ([("1010", "100.00", "0"), ("4000", "0", "99.99")], "must be equal"),
        ([("1010", "100.00", "100.00"), ("4000", "0", "0")], "either a debit or a credit"),
        ([("1010", "-5", "0"), ("4000", "0", "-5")], "cannot be negative"),
        ([("1010", "0", "0"), ("4000", "0", "0")], "either a debit or a credit"),
    ],
)
def test_bad_entries_are_refused(db, lines, message):
    with pytest.raises(BusinessError, match=message):
        post_entry(db, date(2026, 5, 1), [LineIn(acct(db, c).id, Decimal(d), Decimal(cr)) for c, d, cr in lines])


def test_amounts_round_to_cents(db):
    e = post_entry(db, date(2026, 5, 1), [LineIn(acct(db, "1010").id, debit=Decimal("10.005")),
                                          LineIn(acct(db, "4000").id, credit=Decimal("10.005"))])
    assert e.lines[0].debit == Decimal("10.01")


def test_inactive_account_refused(db):
    a = acct(db, "6990")
    a.is_active = False
    with pytest.raises(BusinessError, match="inactive"):
        post_entry(db, date(2026, 5, 1), [LineIn(a.id, debit=Decimal(1)), LineIn(acct(db, "1010").id, credit=Decimal(1))])


def test_void_removes_from_balances(db):
    bank, sales = acct(db, "1010"), acct(db, "4000")
    e = post_entry(db, date(2026, 5, 1), [LineIn(bank.id, debit=Decimal(500)), LineIn(sales.id, credit=Decimal(500))])
    assert {r.account.code: r.balance for r in balances(db, date(2026, 5, 31))}["1010"] == Decimal("500.00")
    void_entry(db, e, "entered twice")
    assert "1010" not in {r.account.code for r in balances(db, date(2026, 5, 31))}
    with pytest.raises(BusinessError, match="already void"):
        void_entry(db, e, "again")


def test_reversal_nets_to_zero_and_only_once(db):
    bank, rent = acct(db, "1010"), acct(db, "6100")
    e = post_entry(db, date(2026, 5, 1), [LineIn(rent.id, debit=Decimal(80000)), LineIn(bank.id, credit=Decimal(80000))])
    r = reverse_entry(db, e, date(2026, 5, 2))
    assert r.reverses_id == e.id
    assert [(l.debit, l.credit) for l in r.lines] == [(Decimal("0.00"), Decimal("80000.00")), (Decimal("80000.00"), Decimal("0.00"))]
    assert balances(db, date(2026, 5, 31)) == []
    with pytest.raises(BusinessError, match="already been reversed"):
        reverse_entry(db, e, date(2026, 5, 3))
    with pytest.raises(BusinessError, match="void the reversal first"):
        void_entry(db, e, "x")
    with pytest.raises(BusinessError, match="before the original"):
        e2 = post_entry(db, date(2026, 5, 10), [LineIn(rent.id, debit=Decimal(1)), LineIn(bank.id, credit=Decimal(1))])
        reverse_entry(db, e2, date(2026, 5, 9))


def test_numbers_are_sequential(db):
    bank, sales = acct(db, "1010"), acct(db, "4000")
    nums = [post_entry(db, date(2026, 5, 1), [LineIn(bank.id, debit=Decimal(1)), LineIn(sales.id, credit=Decimal(1))]).number
            for _ in range(3)]
    assert nums == ["JE-00001", "JE-00002", "JE-00003"]


def test_entries_from_documents_cannot_be_voided_directly(db):
    bank, sales = acct(db, "1010"), acct(db, "4000")
    e = post_entry(db, date(2026, 5, 1), [LineIn(bank.id, debit=Decimal(1)), LineIn(sales.id, credit=Decimal(1))],
                   source_type="invoice", source_id=1)
    with pytest.raises(BusinessError, match="void the invoice instead"):
        void_entry(db, e, "x")


def test_journal_api(api):
    from tests.conftest import account_id

    bank, capital = account_id(api, "1010"), account_id(api, "3000")
    r = api.post("/api/journal", json={"entry_date": "2026-01-02", "memo": "Opening capital", "lines": [
        {"account_id": bank, "debit": "250000.00"}, {"account_id": capital, "credit": "250000"}]})
    assert r.status_code == 201, r.text
    entry = r.json()
    assert entry["number"] == "JE-00001" and entry["total"] == "250000.00"
    assert entry["lines"][0]["account_code"] == "1010"

    bad = api.post("/api/journal", json={"entry_date": "2026-01-02", "lines": [
        {"account_id": bank, "debit": "10"}, {"account_id": capital, "credit": "9"}]})
    assert bad.status_code == 400 and "must be equal" in bad.json()["detail"]

    tb = api.get("/api/reports/trial-balance", params={"as_of": "2026-01-31"}).json()
    assert tb["total_debit"] == tb["total_credit"] == "250000.00"

    rev = api.post(f"/api/journal/{entry['id']}/reverse", json={"reverse_date": "2026-01-03"})
    assert rev.status_code == 201
    assert api.get(f"/api/journal/{entry['id']}").json()["reversed_by"] == rev.json()["number"]
    assert api.get("/api/reports/trial-balance", params={"as_of": "2026-01-31"}).json()["rows"] == []

    assert api.post(f"/api/journal/{rev.json()['id']}/void", json={"reason": "oops"}).json()["status"] == "void"


def test_ledger_requires_login(client):
    assert client.get("/api/accounts").status_code == 401
    assert client.get("/api/reports/trial-balance").status_code == 401
