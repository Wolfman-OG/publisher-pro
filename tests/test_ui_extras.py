"""Stage 14c screens: mileage, intercompany and the accountant's copy, with screenshots."""

from __future__ import annotations

import os
import shutil
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def _other(live, company_id):
    from client.api_client import ApiClient

    api = ApiClient(live)
    api.company_id = company_id
    api.login("admin", "Dominique8488")
    return api


def test_extras_screens(qapp, ui_api, live_server, monkeypatch, tmp_path):  # noqa: F811
    from client.ui.extras import (AccountantCopyDialog, IntercompanyDialog, IntercompanyPanel, InvoiceMileageDialog,
                                  MileageRatesDialog, TripDialog, VehicleDialog, open_client_copy)
    from client.ui.main_window import MainWindow

    api = ui_api
    today = date.today()
    start = today.replace(day=1) - timedelta(days=25)
    acc = {a["code"]: a["id"] for a in api.get("/api/accounts")}
    exempt = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "E")

    # --- mileage ---
    v = VehicleDialog(api)
    v.name.setText("Toyota Hiace van")
    v.plate.setText("PD 4471")
    v.save()
    api.post("/api/vehicles", {"name": "Isuzu D-Max pickup", "plate": "PH 2093"})
    rates = MileageRatesDialog(api)
    rates.on.setDate(date(start.year, 1, 1))   # in force for the trips, even just after New Year
    rates.cost.setValue(68)
    rates.bill.setValue(95)
    rates.save()
    snap(qapp, rates, "mileage_rates")
    hotel = api.post("/api/customers", {"name": "Half Moon Resort", "tax_code_id": exempt})
    trip = TripDialog(api)
    trip.vehicle.setCurrentIndex(trip.vehicle.findData(v.saved["id"]))
    trip.date.setDate(start + timedelta(days=3))
    trip.driver.setText("Andre Campbell")
    trip.start.setValue(45210)
    trip.end.setValue(45298.5)
    trip.purpose.setText("Site visit and measurements, Rose Hall")
    trip.customer.setCurrentIndex(trip.customer.findData(hotel["id"]))
    trip.billable.setChecked(True)
    snap(qapp, trip, "mileage_trip")
    trip.save()
    pickup = next(x["id"] for x in api.get("/api/vehicles") if x["name"].startswith("Isuzu"))
    assert trip.saved["vehicle_id"] == v.saved["id"]
    for d, veh, dist, purpose, cust, bill in (
            (5, pickup, "64", "Deliver tiles to Half Moon", hotel["id"], True),
            (6, pickup, "22", "Collect cement, Kingston Hardware", None, False),
            (9, None, "18.5", "Bank and post office", None, False),
            (12, pickup, "71", "Install supervision, Half Moon", hotel["id"], True)):
        body = {"trip_date": (start + timedelta(days=d)).isoformat(), "vehicle_id": veh or trip.saved["vehicle_id"],
                "distance": dist, "purpose": purpose, "customer_id": cust, "billable": bill, "driver": "Marlon Reid"}
        api.post("/api/mileage/trips", body)
    inv = InvoiceMileageDialog(api, hotel["id"])
    inv.date.setDate(start + timedelta(days=14))
    snap(qapp, inv, "mileage_invoice")
    inv.save()
    assert inv.saved["number"].startswith("INV-")

    # --- intercompany: a second company with the same administrator ---
    other = api.post("/api/companies", {"name": "Negril Property Holdings"})
    api2 = _other(live_server, other["id"])
    try:
        dlg = IntercompanyDialog(api)
        dlg.company.setCurrentIndex(dlg.company.findData(other["id"]))
        dlg.kind.setCurrentIndex(dlg.kind.findData("charge"))
        dlg.date.setDate(start + timedelta(days=10))
        dlg.amount.setValue(150000)
        dlg.memo.setText("Management fee")
        snap(qapp, dlg, "intercompany_new")
        dlg.save()
        assert dlg.saved["number"] == "IC-00001"
        api.post("/api/intercompany", {"company_id": other["id"], "kind": "send",
                                       "entry_date": (start + timedelta(days=15)).isoformat(), "amount": "500000",
                                       "my_account_id": acc["1010"],
                                       "their_account_id": next(a["id"] for a in api2.get("/api/accounts")
                                                                if a["code"] == "1010"),
                                       "memo": "Loan for roof repairs"})
        panel = IntercompanyPanel(api)
        panel.resize(1100, 560)
        snap(qapp, panel, "intercompany", (1100, 560))

        # --- accountant's copy ---
        if shutil.which("pg_dump"):
            api.post("/api/journal", {"entry_date": (start + timedelta(days=2)).isoformat(), "memo": "Rent misposted",
                                      "lines": [{"account_id": acc["6100"], "debit": "45000"},
                                                {"account_id": acc["1010"], "credit": "45000"}]})
            cd = AccountantCopyDialog(api)
            cd.dividing.setDate(today.replace(day=1) - timedelta(days=1))
            snap(qapp, cd, "accountant_copy_new", (760, 520))
            copy_file = str(tmp_path / "copy.acopy")
            cd.create(save_to=copy_file)
            snap(qapp, cd, "accountant_copy_out", (760, 520))
            made = open_client_copy(None, api, copy_file)
            api3 = _other(live_server, made["id"])
            try:
                acc3 = {a["code"]: a for a in api3.get("/api/accounts")}
                api3.post("/api/accounts", {"code": "6960", "name": "Audit and Accounting Fees", "type": "expense",
                                            "subtype": "expense"})
                api3.post("/api/journal", {"entry_date": (today.replace(day=1) - timedelta(days=1)).isoformat(),
                                           "memo": "Year-end audit fee accrual", "lines": [
                                               {"account_id": next(a["id"] for a in api3.get("/api/accounts")
                                                                   if a["code"] == "6960"), "debit": "85000"},
                                               {"account_id": acc3["2300"]["id"], "credit": "85000"}]})
                rent = next(e for e in api3.get("/api/journal") if e.get("memo") == "Rent misposted")
                api3.post(f"/api/journal/{rent['id']}/void", {"reason": "Should have gone to rent"})
                ad = AccountantCopyDialog(api3)
                snap(qapp, ad, "accountant_copy_accountant", (760, 520))
                changes = str(tmp_path / "changes.achanges")
                ad.export(save_to=changes)
                cd = AccountantCopyDialog(api)
                cd.import_changes(changes, confirm=False)
                assert cd.st is None
                cd2 = AccountantCopyDialog(api)  # show the preview screen for the guide
            finally:
                api3._request("DELETE", "/api/companies/current", params={"confirm_name": made["name"]})

        monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)
        win = MainWindow(api)
        win.resize(1240, 700)
        win.show()
        win.show_panel("mileage")
        qapp.processEvents()
        snap(qapp, win, "mileage_list")
        win.open_report("mileage_by_vehicle", {"date_from": start.isoformat(), "date_to": today.isoformat()})
        qapp.processEvents()
        snap(qapp, win, "report_mileage_by_vehicle")
        win.close()
    finally:
        api2._request("DELETE", "/api/companies/current", params={"confirm_name": "Negril Property Holdings"})
