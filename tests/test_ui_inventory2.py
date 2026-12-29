"""Stage 14d screens: units, barcodes, lots and serials, warehouses, assemblies,
FIFO and labels, with screenshots for the guide and the delivery."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_inventory2_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui.inventory2 import (BuildDialog, CostingDialog, LabelsDialog, LotsPanel, TransferDialog,
                                      WarehouseDialog)
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.items import ItemDialog
    from client.ui.main_window import MainWindow
    from client.ui.purchasing import BillDialog

    api = ui_api
    start = date.today().replace(day=1) - timedelta(days=20)
    exempt = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "E")
    # A tile sold singly and by the box, with barcodes.
    dlg = ItemDialog(api)
    dlg.code.setText("TILE-60")
    dlg.name.setText("Porcelain floor tile 60x60, grey")
    dlg.unit.setText("tile")
    dlg.price.setValue(950)
    dlg.cost.setValue(480)
    dlg.barcode.setText("8901234500011")
    dlg.track.setChecked(True)
    dlg.units.add({"name": "box", "factor": "4", "barcode": "8901234500028", "price": "3600"})
    dlg.units.add({"name": "pallet", "factor": "160", "price": "136000", "cost": "72000"})
    dlg.tabs.setCurrentIndex(1)
    snap(qapp, dlg, "item_units", (720, 560))
    dlg.save()
    tile = dlg.saved
    adhesive = api.post("/api/items", {"code": "ADH-20", "name": "Tile adhesive 20kg", "unit": "bag",
                                       "price": "2400", "cost": "1500", "track_stock": True, "tracking": "lot",
                                       "barcode": "8901234500035"})
    saw = api.post("/api/items", {"code": "SAW-7", "name": "Wet tile saw 7in", "price": "85000", "cost": "58000",
                                  "track_stock": True, "tracking": "serial"})
    grout = api.post("/api/items", {"code": "GRT-5", "name": "Grout 5kg", "unit": "bag", "price": "1800",
                                    "cost": "900", "track_stock": True})
    # The Montego Bay store.
    w = WarehouseDialog(api)
    w.name.setText("Montego Bay store")
    w.code.setText("MBY")
    w.address.setText("12 Fort Street, Montego Bay")
    w.save()
    mobay = w.saved
    # Buy stock: boxes of tile, adhesive in lots, saws by serial number.
    vend = api.post("/api/vendors", {"name": "Carib Tiles Supply"})
    bill = BillDialog(api)
    bill.vendor.setCurrentIndex(bill.vendor.findData(vend["id"]))
    bill.date.setDate(start)
    bill.lines.table.setRowCount(0)
    box = tile["units"][0]["id"]
    bill.lines.add_line(tile["id"], None, "", "100", "1920", exempt, unit_id=box)
    bill.lines.add_line(adhesive["id"], None, "", "60", "1500", exempt,
                        lots=f"A-2611:40:{date.today().year + 1}-03-31, A-2612:20:{date.today().year + 1}-06-30")
    bill.lines.add_line(saw["id"], None, "", "3", "58000", exempt, lots="SW7-10441, SW7-10442, SW7-10443")
    bill.lines.add_line(grout["id"], None, "", "50", "900", exempt)
    bill.lines.update_totals()
    snap(qapp, bill, "bill_lots_units", (1180, 560))
    bill.save()
    assert bill.saved, "bill not saved"
    # An assembly: a tiling starter kit.
    kit = ItemDialog(api)
    kit.code.setText("KIT-BATH")
    kit.name.setText("Bathroom tiling kit (adhesive, grout, 2 boxes of tile)")
    kit.kind.setCurrentIndex(kit.kind.findData("assembly"))
    kit.price.setValue(15500)
    kit.components.add(adhesive["id"], "1")
    kit.components.add(grout["id"], "2")
    kit.components.add(tile["id"], "8")
    kit.tabs.setCurrentIndex(kit.comp_index)
    kit.show()
    snap(qapp, kit, "item_components", (720, 520))
    kit.save()
    b = BuildDialog(api, kit.saved["id"])
    b.qty.setValue(5)
    b.date.setDate(start + timedelta(days=2))
    snap(qapp, b, "build_assembly", (760, 480))
    b.save()
    assert b.saved["number"] == "BLD-00001"
    # Move stock to Montego Bay.
    t = TransferDialog(api)
    t.dst.setCurrentIndex(t.dst.findData(mobay["id"]))
    t.date.setDate(start + timedelta(days=3))
    for r, x in enumerate(t.rows):
        if x["code"] in ("TILE-60", "GRT-5"):
            t.table.item(r, t.QTY).setText("80" if x["code"] == "TILE-60" else "15")
        if x["code"] == "SAW-7":
            t.table.item(r, t.QTY).setText("1")
            t.table.item(r, t.LOTS).setText("SW7-10443")
    snap(qapp, t, "stock_transfer", (780, 460))
    t.save()
    assert t.saved["number"] == "ST-00001"
    # Sell by the box (scanned), with the serial number of the saw.
    cust = api.post("/api/customers", {"name": "Rose Hall Villas", "tax_code_id": exempt})
    inv = InvoiceDialog(api)
    inv.customer.setCurrentIndex(inv.customer.findData(cust["id"]))
    inv.date.setDate(start + timedelta(days=5))
    inv.lines.table.setRowCount(0)
    for code in ("8901234500028", "8901234500028", "8901234500028", "8901234500035"):
        inv.lines.scan.setText(code)
        inv.lines.scanned()
    r = inv.lines.add_line(saw["id"], "", "1", None, exempt, lots="SW7-10441")
    inv.lines.update_totals()
    snap(qapp, inv, "invoice_scan_units", (1100, 560))
    inv.save()
    assert inv.saved["lines"][0]["unit_factor"] == "4.0000"

    lots = LotsPanel(api)
    lots.resize(1000, 600)
    sn = next(i for i, x in enumerate(lots.rows) if x["lot_number"] == "A-2611")
    lots.table.selectRow(sn)
    lots.history()
    snap(qapp, lots, "lots_serials", (1000, 600))
    snap(qapp, CostingDialog(api), "costing_method", (660, 220))
    labels = LabelsDialog(api, [tile["id"], adhesive["id"]])
    snap(qapp, labels, "barcode_labels", (560, 420))

    monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)
    win = MainWindow(api)
    win.resize(1240, 700)
    win.show()
    win.show_panel("warehouses")
    qapp.processEvents()
    snap(qapp, win, "warehouses_list")
    win.open_report("stock_by_warehouse")
    qapp.processEvents()
    snap(qapp, win, "report_stock_by_warehouse")
    win.close()
