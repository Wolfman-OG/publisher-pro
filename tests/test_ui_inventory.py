"""Stage 9 through the real screens: a stock item, opening stock, the
not-enough-stock warning, stock list and history, count, reorder."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QMessageBox  # noqa: E402

from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_inventory_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui.inventory import AdjustmentDialog, ItemHistoryDialog, ReorderDialog, StockPanel
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.items import ItemDialog
    from client.ui.lines_editor import ITEM, QTY
    from client.ui.main_window import MainWindow

    api = ui_api
    vendor = api.post("/api/vendors", {"name": "Tile Importers Ltd"})
    dlg = ItemDialog(api)
    dlg.code.setText("TILE")
    dlg.name.setText("Floor tile 12x12")
    dlg.price.setValue(450)
    dlg.cost.setValue(200)
    dlg.track.setChecked(True)
    dlg.reorder_point.setText("50")
    dlg.vendor.setCurrentIndex(dlg.vendor.findData(vendor["id"]))
    dlg.show()
    qapp.processEvents()
    assert dlg.purchase_label.text() == "When sold, cost goes to" and dlg.reorder_point.isVisible()
    shot(dlg, "91_stock_item")
    dlg.save()
    item = dlg.saved
    assert item["track_stock"] and float(item["reorder_point"]) == 50

    # Opening stock: 120 tiles at 200.
    adj = AdjustmentDialog(api, item_id=item["id"])
    adj.reason.setCurrentText("Opening stock")
    assert adj.account.currentText().startswith("3000")
    adj.table.item(0, adj.CHANGE).setText("120")
    assert adj.table.item(0, adj.COUNTED).text() == "120"
    adj.table.item(0, adj.COST).setText("200")
    shot(adj, "92_adjust_stock")
    adj.save()
    assert adj.saved["total_value"] == "24000.00"

    # Selling 150 warns; answering No doesn't save, Yes does.
    cust = api.post("/api/customers", {"name": "Tile Shop"})
    inv = InvoiceDialog(api)
    inv.customer.setCurrentIndex(inv.customer.findData(cust["id"]))
    box = inv.lines.table.cellWidget(0, ITEM)
    box.setCurrentIndex(box.findData(item["id"]))
    inv.lines.table.item(0, QTY).setText("150")
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.No)
    inv.save()
    assert inv.saved is None and "only 120 in stock" in asked[0]
    inv.lines.table.item(0, QTY).setText("80")
    inv.save()
    assert inv.saved is not None and len(asked) == 1  # enough stock now: no question

    panel = StockPanel(api)
    assert panel.table.item(0, panel.ON_HAND).text() == "40"
    assert "1 low" in panel.footer.text()
    shot(panel, "93_stock_on_hand")
    hist = ItemHistoryDialog(api, item["id"])
    assert hist.table.rowCount() == 2
    shot(hist, "94_stock_history")

    win = MainWindow(api)
    win.show()
    assert "1 item(s) need reordering" in win.reorder_label.text()
    rd = ReorderDialog(api)
    assert rd.table.item(0, rd.QTY).text() == "60"   # back up to twice the reorder point
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    shot(rd, "95_reorder")
    rd.create()
    assert rd.orders and rd.orders[0]["vendor_name"] == "Tile Importers Ltd"
    win.check_reorder()
    assert win.reorder_label.text() == ""
    for key in ("stock", "adjustments"):
        win.show_panel(key)
        qapp.processEvents()
    win.close()
