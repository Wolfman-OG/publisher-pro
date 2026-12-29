"""Supplier types, invoicing a supplier and offsets: screens and screenshots."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_supplier_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.main_window import MainWindow
    from client.ui.purchasing import VendorDialog
    from client.ui.suppliers import ChooseSupplierDialog, OffsetDialog, customer_for_supplier

    api = ui_api
    start = date.today().replace(day=1) - timedelta(days=20)
    types = {t["name"]: t["id"] for t in api.get("/api/vendor-types")}
    exempt = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "E")
    exp = next(a["id"] for a in api.get("/api/accounts") if a["code"] == "6100")

    dlg = VendorDialog(api)
    dlg.name.setText("Montego Bay Builders Ltd")
    dlg.contact.setText("Andre Campbell")
    dlg.phone.setText("876-555-0144")
    dlg.vtype.setCurrentIndex(dlg.vtype.findData(types["Subcontractor"]))
    snap(qapp, dlg, "supplier_type")
    dlg.save()
    builder = dlg.saved
    for name, t in (("JPS", "Utilities"), ("Caribbean Cement Co", "Materials and stock"),
                    ("Kingston Hardware Ltd", "Materials and stock"), ("Harbour Freight JA", "Transport and freight"),
                    ("Grant & Co Attorneys", "Professional services")):
        api.post("/api/vendors", {"name": name, "vendor_type_id": types[t]})
    for vname, amt in (("Caribbean Cement Co", "85000"), ("Kingston Hardware Ltd", "42500"), ("JPS", "31200"),
                       ("Harbour Freight JA", "18000")):
        vid = next(v["id"] for v in api.get("/api/vendors") if v["name"] == vname)
        api.post("/api/bills", {"vendor_id": vid, "bill_date": (start + timedelta(days=2)).isoformat(), "lines": [
            {"description": "Supplies", "quantity": "1", "unit_price": amt, "account_id": exp, "tax_code_id": exempt}]})
    for amt, d in (("60000", 3), ("25000", 6)):
        api.post("/api/bills", {"vendor_id": builder["id"], "bill_date": (start + timedelta(days=d)).isoformat(),
                                "lines": [{"description": "Subcontract labour", "quantity": "1", "unit_price": amt,
                                           "account_id": exp, "tax_code_id": exempt}]})

    pick = ChooseSupplierDialog(api)
    pick.combo.setCurrentIndex(pick.combo.findData(builder["id"]))
    snap(qapp, pick, "invoice_supplier_choose")
    c = customer_for_supplier(None, api, builder["id"])
    inv = InvoiceDialog(api, None, None, customer_id=c["customer_id"])
    inv.date.setDate(start + timedelta(days=8))
    inv.lines.table.setRowCount(0)
    inv.lines.add_line(None, "Tile supply and install, Ironshore lobby", "1", "88000", exempt)
    inv.lines.add_line(None, "Equipment hire (tile saw), days", "3", "4000", exempt)
    inv.lines.update_totals()
    snap(qapp, inv, "invoice_supplier")
    inv.save()
    assert inv.saved["customer_id"] == c["customer_id"]

    off = OffsetDialog(api, builder["id"])
    off.date.setDate(start + timedelta(days=12))
    snap(qapp, off, "offset", (900, 560))
    off.save()
    assert off.saved["amount"] == "85000.00"

    monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)
    win = MainWindow(api)
    win.resize(1240, 700)
    win.show()
    win.show_panel("vendors")
    qapp.processEvents()
    panel = win.tabs.currentWidget() if hasattr(win, "tabs") else None
    from client.ui.purchasing import VendorsPanel

    panel = next(w for w in win.findChildren(VendorsPanel))
    panel.group.setChecked(True)
    qapp.processEvents()
    snap(qapp, win, "suppliers_by_type")
    win.show_panel("offsets")
    qapp.processEvents()
    snap(qapp, win, "offsets_list")
    win.open_report("purchases_by_vendor", {"date_from": start.replace(day=1).isoformat(),
                                            "date_to": date.today().isoformat()})
    qapp.processEvents()
    snap(qapp, win, "report_purchases_by_type")
    win.close()
