"""Stage 14d screens: warehouses and transfers, assembly builds, lots and serial
numbers, the costing method, and barcode labels."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREY, RED, RIGHT, Column, ListPanel, can, date_edit, esc, fill_combo, fmt_date,
                              fmt_money, get_date, rich, show_error, to_decimal)


def qty(v) -> str:
    return f"{to_decimal(v or 0).normalize():f}"


def _table(headers, stretch) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    for i in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t


def _cell(text, right=False, editable=False, colour=None) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    if right:
        it.setTextAlignment(RIGHT)
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    if colour:
        it.setForeground(QColor(colour))
    return it


def warehouse_combo(api: ApiClient, selected: Optional[int] = None) -> QComboBox:
    """Hidden (with only the default in it) when there's just one warehouse."""
    combo = QComboBox()
    try:
        rows = api.get("/api/warehouses")
    except ApiError:
        rows = []
    fill_combo(combo, rows, lambda w: w["name"] + ("  (default)" if w["is_default"] else ""),
               selected=selected or next((w["id"] for w in rows if w["is_default"]), None))
    combo.setVisible(len(rows) > 1)
    return combo


# -- warehouses -----------------------------------------------------------------------------------

class WarehouseDialog(QDialog):
    def __init__(self, api: ApiClient, w: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.w, self.saved = api, w, None
        self.setWindowTitle("Edit warehouse" if w else "New warehouse")
        self.setMinimumWidth(420)
        w = w or {}
        self.name = QLineEdit(w.get("name", ""))
        self.name.setPlaceholderText("For example: Montego Bay store")
        self.code = QLineEdit(w.get("code") or "")
        self.address = QLineEdit(w.get("address") or "")
        self.default = QCheckBox("Use this warehouse unless another is chosen")
        self.default.setChecked(w.get("is_default", False))
        self.active = QCheckBox("Active")
        self.active.setChecked(w.get("is_active", True))
        form = QFormLayout(self)
        for label, x in (("Name *", self.name), ("Short code", self.code), ("Address", self.address),
                         ("", self.default), ("", self.active)):
            form.addRow(label, x)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self):
        body = {"name": self.name.text().strip(), "code": self.code.text().strip() or None,
                "address": self.address.text().strip() or None, "is_default": self.default.isChecked(),
                "is_active": self.active.isChecked()}
        try:
            self.saved = (self.api.put(f"/api/warehouses/{self.w['id']}", body) if self.w
                          else self.api.post("/api/warehouses", body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class WarehousesPanel(ListPanel):
    title = "Warehouses"
    new_label = "New warehouse"
    new_permission = "inventory.adjust"

    def columns(self):
        return [Column("Warehouse", lambda r: r["name"] + ("  (default)" if r["is_default"] else ""), stretch=True),
                Column("Code", lambda r: r.get("code") or ""), Column("Items in stock", lambda r: r["items"], RIGHT),
                Column("Units in stock", lambda r: qty(r["units"]), RIGHT)]

    def load(self):
        return self.api.get("/api/warehouses", include_inactive=self.show_inactive.isChecked() or None)

    def add_buttons(self, layout):
        t = QPushButton("Transfer stock…")
        t.setEnabled(can(self.api, "inventory.adjust"))
        t.clicked.connect(self.transfer)
        layout.addWidget(t)

    def transfer(self):
        row = self.selected()
        if TransferDialog(self.api, row["id"] if row else None, self).exec():
            self.refresh()

    def on_new(self):
        if WarehouseDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "inventory.adjust") and WarehouseDialog(self.api, row, self).exec():
            self.refresh()


class TransferDialog(QDialog):
    ITEM, HAVE, QTY, LOTS = range(4)

    def __init__(self, api: ApiClient, from_id: Optional[int] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("Transfer stock between warehouses")
        self.resize(780, 460)
        self.warehouses = api.get("/api/warehouses")
        self.src = QComboBox()
        fill_combo(self.src, self.warehouses, lambda w: w["name"], selected=from_id)
        self.dst = QComboBox()
        fill_combo(self.dst, self.warehouses, lambda w: w["name"])
        if self.dst.currentData() == self.src.currentData() and self.dst.count() > 1:
            self.dst.setCurrentIndex(1)
        self.src.currentIndexChanged.connect(self.load)
        self.date = date_edit()
        self.memo = QLineEdit()
        self.items = {i["id"]: i for i in api.get("/api/items") if i.get("track_stock")}
        self.table = _table(["Item", "In that warehouse", "Move", "Lot / serial nos."], 0)
        form = QFormLayout()
        row = QHBoxLayout()
        for label, w in (("From", self.src), ("To", self.dst), ("Date", self.date)):
            row.addWidget(QLabel(label))
            row.addWidget(w)
        form.addRow(row)
        form.addRow("Memo", self.memo)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        box.addButton("Transfer", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(rich(f"<span style='color:{GREY}'>Type how many to move on each line. For lot or serial items, "
                           "name them, or leave it blank to move the earliest-expiring first.</span>"))
        lay.addWidget(self.table, 1)
        lay.addWidget(box)
        self.load()

    def load(self, *_a):
        rows = self.api.get("/api/warehouses/stock", warehouse_id=self.src.currentData())
        self.rows = rows
        self.table.setRowCount(len(rows))
        for r, x in enumerate(rows):
            self.table.setItem(r, self.ITEM, _cell(f"{x['code']}  {x['name']}"))
            self.table.setItem(r, self.HAVE, _cell(f"{qty(x['quantity'])} {x['unit']}", right=True))
            self.table.setItem(r, self.QTY, _cell("", right=True, editable=True))
            tracked = self.items.get(x["item_id"], {}).get("tracking") in ("lot", "serial")
            self.table.setItem(r, self.LOTS, _cell("", editable=tracked))

    def save(self):
        lines = []
        for r, x in enumerate(self.rows):
            q = to_decimal(self.table.item(r, self.QTY).text())
            if q > 0:
                lines.append({"item_id": x["item_id"], "quantity": str(q),
                              "lots": self.table.item(r, self.LOTS).text().strip() or None})
        if not lines:
            show_error(self, ValueError("Type how many to move on at least one line."))
            return
        try:
            self.saved = self.api.post("/api/stock-transfers", {
                "transfer_date": get_date(self.date).isoformat(), "from_warehouse_id": self.src.currentData(),
                "to_warehouse_id": self.dst.currentData(), "memo": self.memo.text().strip() or None, "lines": lines})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class TransfersPanel(ListPanel):
    title = "Stock Transfers"
    new_label = "New transfer…"
    new_permission = "inventory.adjust"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["transfer_date"])),
                Column("From", lambda r: r["from_warehouse"]), Column("To", lambda r: r["to_warehouse"]),
                Column("Items", lambda r: ", ".join(f"{qty(l['quantity'])} x {l['code']}" for l in r["lines"]),
                       stretch=True),
                Column("Status", lambda r: r["status"].capitalize())]

    def load(self):
        return self.api.get("/api/stock-transfers")

    def on_new(self):
        if TransferDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if row["status"] == "posted" and can(self.api, "inventory.adjust") and QMessageBox.question(
                self, "Void", f"Void transfer {row['number']}? The stock goes back.") == QMessageBox.Yes:
            try:
                self.api.post(f"/api/stock-transfers/{row['id']}/void", {"reason": ""})
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()


# -- assemblies -------------------------------------------------------------------------------------

class BuildDialog(QDialog):
    def __init__(self, api: ApiClient, item_id: Optional[int] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("Build assemblies")
        self.resize(760, 480)
        self.assemblies = [i for i in api.get("/api/items") if i["kind"] == "assembly"]
        self.item = QComboBox()
        fill_combo(self.item, self.assemblies, lambda i: f"{i['code']}  {i['name']}", selected=item_id,
                   blank="Choose an assembly…")
        self.item.currentIndexChanged.connect(self.load)
        self.warehouse = warehouse_combo(api)
        self.warehouse.currentIndexChanged.connect(self.load)
        self.date = date_edit()
        self.qty = QSpinBox()
        self.qty.setRange(1, 1_000_000)
        self.qty.valueChanged.connect(self.update_info)
        self.lots = QLineEdit()
        self.lots.setPlaceholderText("Lot or serial numbers for the finished items")
        self.memo = QLineEdit()
        self.table = _table(["Component", "Per assembly", "Needed", "In stock", "Unit cost"], 0)
        self.info = rich("")
        form = QFormLayout()
        form.addRow("Assembly", self.item)
        row = QHBoxLayout()
        for label, w in (("Build", self.qty), ("Date", self.date)):
            row.addWidget(QLabel(label))
            row.addWidget(w)
        if self.warehouse.isVisible() or self.warehouse.count() > 1:
            row.addWidget(QLabel("in"))
            row.addWidget(self.warehouse)
        row.addStretch(1)
        form.addRow(row)
        form.addRow("Lots / serials", self.lots)
        self.lots_label = form.labelForField(self.lots)
        form.addRow("Memo", self.memo)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Build", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.info)
        lay.addWidget(box)
        self.load()

    def load(self, *_a):
        iid = self.item.currentData()
        item = next((i for i in self.assemblies if i["id"] == iid), None)
        tracked = bool(item and item.get("tracking") in ("lot", "serial"))
        self.lots.setVisible(tracked)
        if getattr(self, "lots_label", None) is not None:
            self.lots_label.setVisible(tracked)
        self.data = self.api.get(f"/api/assemblies/{iid}/can-build", warehouse_id=self.warehouse.currentData()) \
            if iid else {"components": [], "can_build": "0", "unit_cost": "0"}
        self.update_info()

    def update_info(self, *_a):
        n = Decimal(self.qty.value())
        rows = self.data["components"]
        self.table.setRowCount(len(rows))
        short = False
        for r, c in enumerate(rows):
            need = to_decimal(c["per_unit"]) * n
            low = need > to_decimal(c["on_hand"])
            short |= low
            for col, (text, right) in enumerate(((f"{c['code']}  {c['name']}", False), (qty(c["per_unit"]), True),
                                                  (qty(need), True), (qty(c["on_hand"]), True),
                                                  (fmt_money(c["unit_cost"]), True))):
                self.table.setItem(r, col, _cell(text, right, colour=RED if low and col == 3 else None))
        cost = to_decimal(self.data["unit_cost"]) * n
        self.info.setText((f"<span style='color:{RED}'>Not enough components for {n} (enough for "
                           f"{qty(self.data['can_build'])}).</span>" if short else
                           f"Enough components for <b>{qty(self.data['can_build'])}</b>. ")
                          + (f" Cost of {n}: <b>{fmt_money(cost)}</b>" if rows else ""))
        self.post.setEnabled(bool(rows) and not short and can(self.api, "inventory.adjust"))

    def save(self):
        try:
            self.saved = self.api.post("/api/builds", {
                "item_id": self.item.currentData(), "quantity": str(self.qty.value()),
                "build_date": get_date(self.date).isoformat(), "warehouse_id": self.warehouse.currentData(),
                "memo": self.memo.text().strip() or None, "lots": self.lots.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class BuildsPanel(ListPanel):
    title = "Assembly Builds"
    new_label = "Build…"
    new_permission = "inventory.adjust"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["build_date"])),
                Column("Assembly", lambda r: f"{r['code']}  {r['name']}", stretch=True),
                Column("Quantity", lambda r: qty(r["quantity"]), RIGHT), Column("Warehouse", lambda r: r["warehouse"]),
                Column("Unit cost", lambda r: fmt_money(r["unit_cost"]), RIGHT),
                Column("Total cost", lambda r: fmt_money(r["total_cost"]), RIGHT),
                Column("Status", lambda r: r["status"].capitalize())]

    def load(self):
        return self.api.get("/api/builds")

    def on_new(self):
        if BuildDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if row["status"] == "posted" and can(self.api, "inventory.adjust") and QMessageBox.question(
                self, "Void", f"Void {row['number']}? The components go back into stock.") == QMessageBox.Yes:
            try:
                self.api.post(f"/api/builds/{row['id']}/void", {"reason": ""})
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()


# -- lots and serial numbers --------------------------------------------------------------------------

SOURCES = {"bill": "Bill", "expense": "Expense", "invoice": "Invoice", "sales_receipt": "Sales receipt",
           "credit_note": "Credit note", "adjustment": "Adjustment", "build": "Build", "stock_transfer": "Transfer"}


class LotsPanel(QWidget):
    title = "Lots and Serial Numbers"

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a lot or serial number…")
        self.search.returnPressed.connect(self.refresh)
        self.all = QCheckBox("Include ones no longer in stock")
        self.all.toggled.connect(self.refresh)
        self.table = _table(["Item", "Lot / serial no.", "Warehouse", "Expires", "On hand"], 0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.itemSelectionChanged.connect(self.history)
        self.hist = _table(["Date", "In / out", "Warehouse", "Document"], 3)
        self.title_label = rich("")
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Lots and Serial Numbers</h2>"))
        top.addStretch(1)
        top.addWidget(self.search)
        top.addWidget(self.all)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table, 3)
        lay.addWidget(self.title_label)
        lay.addWidget(self.hist, 2)
        self.refresh()

    def refresh(self, *_a):
        self.rows = self.api.get("/api/lots", in_stock=not self.all.isChecked(), search=self.search.text().strip())
        self.table.setRowCount(len(self.rows))
        for r, x in enumerate(self.rows):
            colour = RED if x["expired"] else None
            for c, (text, right) in enumerate(((f"{x['code']}  {x['name']}", False), (x["lot_number"], False),
                                               (x["warehouse"], False),
                                               (fmt_date(x["expiry_date"]) if x["expiry_date"] else "", False),
                                               (qty(x["quantity"]), True))):
                self.table.setItem(r, c, _cell(text, right, colour=colour if c == 3 else None))

    def history(self):
        r = self.table.currentRow()
        if r < 0:
            return
        h = self.api.get(f"/api/lots/{self.rows[r]['lot_id']}/history")
        self.title_label.setText(f"<b>History of {esc(h['lot_number'])}</b> ({esc(h['item'])})")
        self.hist.setRowCount(len(h["moves"]))
        for i, m in enumerate(h["moves"]):
            grey = GREY if m["status"] == "void" else None
            for c, (text, right) in enumerate(((fmt_date(m["date"]), False), (qty(m["quantity"]), True),
                                               (m["warehouse"], False),
                                               (f"{SOURCES.get(m['source_type'], m['source_type'])}: {m.get('memo') or ''}"
                                                + (" (void)" if m["status"] == "void" else ""), False))):
                self.hist.setItem(i, c, _cell(text, right, colour=grey))


# -- costing method and labels -------------------------------------------------------------------------

class CostingDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Inventory costing method")
        self.setMinimumWidth(640)
        now = api.get("/api/inventory/costing")["method"]
        self.average = QRadioButton("Average cost (the usual choice): each unit costs the average of what's in stock")
        self.fifo = QRadioButton("FIFO (first in, first out): what goes out is costed from the oldest purchases first")
        (self.fifo if now == "fifo" else self.average).setChecked(True)
        for b in (self.average, self.fifo):
            b.setStyleSheet("QRadioButton { padding: 4px; }")
        note = rich(f"<span style='color:{GREY}'>Changing the method affects stock from now on; what's on hand "
                    "keeps its current value. Check with your accountant before changing it in the middle of a "
                    "year.</span>")
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setEnabled(can(api, "settings.manage"))
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.average)
        lay.addWidget(self.fifo)
        lay.addWidget(note)
        lay.addWidget(box)

    def save(self):
        try:
            self.api.put("/api/inventory/costing", {"method": "fifo" if self.fifo.isChecked() else "average"})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class LabelsDialog(QDialog):
    def __init__(self, api: ApiClient, item_ids: list[int], parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Print barcode labels")
        self.resize(560, 460)
        self.items = [i for i in api.get("/api/items") if i.get("barcode")]
        self.table = _table(["Print", "Item", "Barcode", "Price"], 1)
        self.table.setRowCount(len(self.items))
        for r, i in enumerate(self.items):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            tick.setCheckState(Qt.Checked if i["id"] in item_ids or not item_ids else Qt.Unchecked)
            self.table.setItem(r, 0, tick)
            for c, text in enumerate((f"{i['code']}  {i['name']}", i["barcode"], fmt_money(i["price"])), start=1):
                self.table.setItem(r, c, _cell(text, right=c == 3))
        self.copies = QSpinBox()
        self.copies.setRange(1, 200)
        self.price = QCheckBox("Show the price")
        self.price.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(QLabel("Labels of each"))
        row.addWidget(self.copies)
        row.addWidget(self.price)
        row.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        view = box.addButton("View / Print…", QDialogButtonBox.AcceptRole)
        view.clicked.connect(self.view)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(rich(f"<span style='color:{GREY}'>Items with a barcode (set it on the item). A4 sheets, "
                           "3 across and 8 down.</span>"))
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        lay.addWidget(box)

    def ids(self) -> list[int]:
        return [i["id"] for r, i in enumerate(self.items) if self.table.item(r, 0).checkState() == Qt.Checked]

    def view(self):
        if not self.ids():
            show_error(self, ValueError("Tick at least one item."))
            return
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, "/api/items/labels.pdf", "Barcode labels", "Barcode labels.pdf",
                 ids=",".join(map(str, self.ids())), copies=self.copies.value(),
                 price="true" if self.price.isChecked() else "false")
