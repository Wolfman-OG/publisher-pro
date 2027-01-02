"""Stage 14b-1 screens: fixed assets, depreciation, disposal and loans, with
screenshots for the user guide and the stage delivery."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_asset_and_loan_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui.assets import (AssetDialog, DisposeDialog, LoanDialog, LoanPaymentDialog, RunDepreciationDialog)
    from client.ui.main_window import MainWindow

    api = ui_api
    accts = {a["code"]: a["id"] for a in api.get("/api/accounts")}
    # The year of last month: depreciation runs to its end, so in January the assets are bought last year.
    y = (date.today().replace(day=1) - timedelta(days=1)).year
    # The van and computers were bought this year (entered as usual), and a truck years ago.
    api.post("/api/journal", {"entry_date": f"{y}-01-15", "memo": "Assets brought in", "lines": [
        {"account_id": accts["1510"], "debit": "4800000"}, {"account_id": accts["1500"], "debit": "620000"},
        {"account_id": accts["3000"], "credit": "5420000"}]})
    dlg = AssetDialog(api)
    dlg.name.setText("Toyota Hiace van")
    dlg.category.setCurrentText("Motor vehicles")
    dlg.serial.setText("5602-KJ")
    dlg.asset_account.setCurrentIndex(dlg.asset_account.findData(accts["1510"]))
    dlg.purchased.setDate(date(y, 1, 15))
    dlg.cost.setValue(4_800_000)
    dlg.life.setValue(60)
    dlg.salvage.setValue(600_000)
    snap(qapp, dlg, "asset_new")
    dlg.save()
    van = dlg.saved
    assert van["number"] == "FA-00001" and van["schedule"][0]["amount"] == "70000.00"
    pc = AssetDialog(api)
    pc.name.setText("Office computers (3)")
    pc.category.setCurrentText("Computers")
    pc.asset_account.setCurrentIndex(pc.asset_account.findData(accts["1500"]))
    pc.purchased.setDate(date(y, 2, 1))
    pc.cost.setValue(620_000)
    pc.method.setCurrentIndex(pc.method.findData("reducing_balance"))
    pc.rate.setValue(33.33)
    pc.save()
    # Depreciation up to the end of last month.
    run = RunDepreciationDialog(api)
    assert run.post.isEnabled()
    snap(qapp, run, "depreciation_run", (700, 480))
    run.run()
    assert run.result_info["runs"] >= 1
    van = api.get(f"/api/fixed-assets/{van['id']}")
    view = AssetDialog(api, van)
    snap(qapp, view, "asset_schedule")
    dispose = DisposeDialog(api, api.get(f"/api/fixed-assets/{pc.saved['id']}"))
    dispose.proceeds.setValue(250_000)
    snap(qapp, dispose, "asset_dispose")

    # A loan received into the bank, then a payment.
    ld = LoanDialog(api)
    ld.name.setText("NCB business loan")
    ld.lender.setText("National Commercial Bank")
    ld.principal.setValue(3_500_000)
    ld.rate.setValue(11.5)
    ld.start.setDate(date(y, 3, 1))
    ld.first.setDate(date(y, 4, 1))
    ld.term.setValue(36)
    ld.received.setCurrentIndex(ld.received.findData(accts["1010"]))
    snap(qapp, ld, "loan_new")
    ld.save()
    loan = ld.saved
    pay = LoanPaymentDialog(api, loan)
    pay.account.setCurrentIndex(pay.account.findData(accts["1010"]))
    snap(qapp, pay, "loan_payment")
    pay.save()
    loan = pay.saved
    assert loan["payments"] and loan["schedule"][0]["paid"]
    shown = LoanDialog(api, loan)
    snap(qapp, shown, "loan_schedule")

    monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)
    win = MainWindow(api)
    win.resize(1240, 700)
    win.show()
    win.show_panel("fixed_assets")
    qapp.processEvents()
    snap(qapp, win, "fixed_assets_list")
    win.show_panel("loans")
    qapp.processEvents()
    snap(qapp, win, "loans_list")
    win.open_report("fixed_asset_register")
    qapp.processEvents()
    snap(qapp, win, "report_fixed_asset_register")
    win.open_report("loans_summary")
    qapp.processEvents()
    snap(qapp, win, "report_loans")
    win.close()
