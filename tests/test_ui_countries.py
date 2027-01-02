"""Stage 15b screens: choosing a country, and a Trinidad and Tobago company's screens, with screenshots."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_country_screens(qapp, ui_api, live_server, quiet_messages, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QTableWidget

    from client.api_client import ApiClient
    from client.ui import online
    from client.ui.companies import NewCompanyDialog
    from client.ui.country import profile, tax_word
    from client.ui.country_ui import CountryDialog
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.main_window import MainWindow
    from client.ui.payroll import EmployeeDialog, PayRunDialog, PayrollSettingsDialog
    from client.ui.setup_wizard import CompanyPage

    # --- choosing the country when setting up ---
    page = CompanyPage()
    page.name.setText("Port of Spain Traders Ltd")
    page.country.setCurrentIndex(page.country.findData("TT"))
    assert page.currency.currentText() == "TTD" and page.trn_label.text() == "BIR file number"
    snap(qapp, page, "setup_country", (560, 420))
    assert page.values()["country"] == "TT"

    dlg = NewCompanyDialog(ui_api)
    dlg.name.setText("Port of Spain Traders Ltd")
    dlg.country.setCurrentIndex(dlg.country.findData("TT"))
    dlg.create()
    made = dlg.created
    assert made and made["name"] == "Port of Spain Traders Ltd"
    api = ApiClient(live_server)
    api.company_id = made["id"]
    api.login("admin", "Dominique8488")
    p = profile(api, refresh=True)
    assert p["code"] == "TT" and tax_word() == "VAT"

    # --- the country window ---
    cd = CountryDialog(api)
    assert cd.country.isEnabled()
    snap(qapp, cd, "country_dialog", (640, 520))
    cd.close()

    # --- payroll for Trinidad and Tobago ---
    ed = EmployeeDialog(api)
    ed.first.setText("Kavita")
    ed.last.setText("Ramdial")
    ed.trn.setText("100200300")
    ed.nis.setText("123456")
    keys = set(ed.exempt)
    assert keys == {"nis", "health_surcharge", "threshold"}
    labels = [ed.findChildren(type(ed.trn))]
    assert labels
    ed.close()
    api.post("/api/payroll/employees", {"first_name": "Kavita", "last_name": "Ramdial", "trn": "100200300",
                                        "nis_number": "123456", "pay_frequency": "monthly", "pay_type": "salary",
                                        "annual_salary": "144000", "email": "kavita@example.tt"})
    api.post("/api/payroll/employees", {"first_name": "Marlon", "last_name": "Baptiste", "trn": "200300400",
                                        "nis_number": "654321", "pay_frequency": "monthly", "pay_type": "salary",
                                        "annual_salary": "84000"})
    last = date.today().replace(day=1) - timedelta(days=1)
    run = api.post("/api/payroll/runs", {"frequency": "monthly", "period_start": last.replace(day=1).isoformat(),
                                         "period_end": last.isoformat(), "pay_date": last.isoformat()})
    pr = PayRunDialog(api, run)
    heads = [pr.table.horizontalHeaderItem(i).text() for i in range(pr.table.columnCount())]
    assert heads[4:7] == ["NIS", "Health Sur.", "PAYE"]
    snap(qapp, pr, "tt_pay_run", (1000, 420))
    pr.close()
    api.post(f"/api/payroll/runs/{run['id']}/approve", {"reviewed_by": "R. Singh, CA"})
    ps = PayrollSettingsDialog(api)
    assert ps.heart.isHidden()
    ps.tabs.setCurrentIndex(1)
    assert ps.rates_table.rowCount() >= 6
    snap(qapp, ps, "tt_payroll_rates", (900, 560))
    ps.close()

    # --- VAT on an invoice, and the tax filing calendar ---
    std = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "S")
    cust = api.post("/api/customers", {"name": "Chaguanas Builders Ltd", "email": "accounts@chagbuild.tt"})
    inv = api.post("/api/invoices", {"customer_id": cust["id"], "invoice_date": last.replace(day=10).isoformat(),
                                     "lines": [{"description": "Marine plywood 3/4in", "quantity": "40",
                                                "unit_price": "385", "tax_code_id": std},
                                               {"description": "Delivery", "quantity": "1", "unit_price": "450",
                                                "tax_code_id": std}]})
    form = InvoiceDialog(api, api.get(f"/api/invoices/{inv['id']}"))
    lines_table = form.findChild(QTableWidget)
    assert lines_table.horizontalHeaderItem(4).text() == "VAT"
    snap(qapp, form, "tt_invoice", (1000, 620))
    form.close()
    tp = online.TaxFilingPanel(api)
    assert tp.category is not None and tp.category.currentData() == "B"
    assert {r["kind"] for r in tp.rows} >= {"paye", "nis"}
    snap(qapp, tp, "tt_tax_filing", (1100, 460))
    vat_row = next((r for r in tp.rows if r["kind"] == "vat"), None)
    if vat_row:
        fv = online.FilingDialog(api, "vat", vat_row["period"])
        assert fv.is_tax and fv.summary.horizontalHeaderItem(2).text() == "VAT"
        snap(qapp, fv, "tt_vat_return", (900, 620))
        fv.close()
    fn = online.FilingDialog(api, "nis", last.strftime("%Y-%m"))
    fn.tabs.setCurrentIndex(1)
    assert fn.detail.rowCount() == 2
    snap(qapp, fn, "tt_nis_return", (1000, 480))
    fn.close()

    # --- menus ---
    win = MainWindow(api)
    labels = {a.text() for m in win.menuBar().actions() if m.menu() for a in m.menu().actions()}
    assert "&VAT Codes" in labels and "&Tax Filing (VAT, PAYE, NIS)" in labels
    assert "Countr&y and Tax Office…" in labels and "Pay &Statutory Deductions…" in labels
    win.show_panel("tax_codes")
    snap(qapp, win, "tt_vat_codes", (1100, 520))
    win.close()
    # the country is fixed once there are transactions
    cd = CountryDialog(api)
    assert not cd.country.isEnabled()
    cd.close()
    from client.api_client import ApiError

    api.login("admin", "Dominique8488")   # closing the main window signed out
    try:   # no test database left behind (deleting it also ends this session)
        api._request("DELETE", "/api/companies/current", params={"confirm_name": made["name"]})
    except ApiError:
        pass
    assert made["id"] not in {c["id"] for c in ui_api.get("/api/companies")}
    api.close()
    profile(ui_api, refresh=True)   # back to the Jamaican company for other tests
    assert tax_word() == "GCT"
