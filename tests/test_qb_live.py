"""Stage 5: reading straight from QuickBooks Desktop through qbXML.

A stand-in request processor answers from the sample company (tests/samples/qb2024.py); what
Publisher Pro writes from the answers must read exactly as QuickBooks' own export files do."""

from decimal import Decimal

import pytest

from client.quickbooks import connection, exporter, qbxml
from server.migration.readers import read
from tests.samples import qb2024 as qb
from tests.samples.qb_fake import FakeRequestProcessor, dispatch


def _live_files(page_limit=7):
    rp = FakeRequestProcessor(page_limit=page_limit)
    with connection.Connection(dispatch=dispatch(rp)) as conn:
        files = exporter.read_company(conn.request, qb.CUTOVER)
    assert not rp.session and not rp.open      # the session is closed afterwards
    return files, rp


def _parsed(files):
    return dict(read(name, data) for name, data in files.items())


def test_reads_every_list_and_report_with_queries_only():
    files, rp = _live_files()
    assert set(files) == set(exporter.FILES.values())
    kinds = {k for k, _ in (read(n, d) for n, d in files.items())}
    assert kinds == {"iif", "trial_balance", "journal", "open_invoices", "unpaid_bills", "inventory_valuation"}
    # lists come back in pages: more than one request per long list
    assert sum("<AccountQueryRq" in r for r in rp.requests) > 1
    assert any('iterator="Continue"' in r for r in rp.requests)
    assert all("Query" in r for r in rp.requests)


def test_lists_read_the_same_as_the_iif_export():
    live = _parsed(_live_files()[0])["iif"]
    exported = read("lists.IIF", qb.iif_lists())[1]
    for key in ("accounts", "customers", "jobs", "vendors", "terms", "tax_items", "items_skipped"):
        assert live[key] == exported[key], key
    strip = lambda items: [{k: v for k, v in i.items() if k != "quantity"} for i in items]  # noqa: E731
    assert strip(live["items"]) == strip(exported["items"])
    stock = {i["name"]: i["quantity"] for i in live["items"] if i["track_stock"]}
    assert stock["Cement 42.5kg"] == qb.build().stock["Cement 42.5kg"][0]
    assert [c["name"] for c in live["sales_tax_codes"]] == ["Tax", "Non"]


@pytest.mark.parametrize("kind", ["trial_balance", "journal", "open_invoices", "unpaid_bills", "inventory_valuation"])
def test_reports_read_the_same_as_the_exports(kind):
    live = _parsed(_live_files()[0])[kind]
    exported = _parsed(qb.files())[kind]
    drop = {"titles", "date_order"}
    if kind == "journal":
        drop |= {"period", "from", "to", "start", "end"}
    if kind == "unpaid_bills":   # the sample CSV was saved without its heading; the live one has its date
        assert live["as_of"] == qb.CUTOVER
        drop.add("as_of")
    assert {k: v for k, v in live.items() if k not in drop} == {k: v for k, v in exported.items() if k not in drop}


def test_one_page_at_a_time_or_all_at_once_reads_the_same():
    a = _parsed(_live_files(page_limit=1)[0])
    b = _parsed(_live_files(page_limit=1000)[0])
    assert a == b


def test_errors_are_explained():
    for fail, words in (("not_running", "isn't open"), ("denied", "Integrated Applications")):
        rp = FakeRequestProcessor(fail=fail)
        with pytest.raises(connection.QuickBooksError) as e:
            connection.Connection(dispatch=dispatch(rp)).open()
        assert words in str(e.value)
    assert "isn't open" in connection.explain(Exception(-2147220472, "x"))
    with pytest.raises(connection.QuickBooksError):
        connection.Connection(dispatch=lambda _: (_ for _ in ()).throw(OSError("no class"))).open()


def test_bad_answers():
    with pytest.raises(qbxml.QBXMLError):
        qbxml._response("<QBXML><QBXMLMsgsRs><AccountQueryRs statusCode='3100' statusMessage='bad'/>"
                        "</QBXMLMsgsRs></QBXML>")
    with pytest.raises(qbxml.QBXMLError):
        qbxml._response("not xml")
    assert qbxml._response("<QBXML><QBXMLMsgsRs><AccountQueryRs statusCode='1'/></QBXMLMsgsRs></QBXML>") is not None


def test_not_on_windows_says_so(monkeypatch):
    monkeypatch.setattr(connection.sys, "platform", "linux")
    with pytest.raises(connection.QuickBooksError) as e:
        connection.Connection().open()
    assert "Windows" in str(e.value)
