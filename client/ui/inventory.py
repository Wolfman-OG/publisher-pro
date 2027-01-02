"""Stage 9 screens: stock on hand and value, item stock history, stock
adjustments and counts, reorder list, and the low-stock warning when selling."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import (
    GREEN,
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    account_label,
    can,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    fmt_qty,
    get_date,
    money,
    show_error,
    to_decimal,
)


def short_stock(api: ApiClient, lines: list[dict]) -> list[str]:
    """Lines selling more of a tracked item than is on hand."""
    wanted: dict[int, Decimal] = {}
    for l in lines:
        if l.get("item_id"):
            wanted[l["item_id"]] = wanted.get(l["item_id"], Decimal("0")) + to_decimal(l["quantity"])
    if not wanted:
        return []
    items = {i["id"]: i for i in api.get("/api/items")}
    out = []
    for item_id, qty in wanted.items():
        item = items.get(item_id)
        if item and item.get("track_stock") and qty > to_decimal(item.get("quantity_on_hand")):
            out.append(f"{item['code']} {item['name']}: selling {fmt_qty(qty)}, only "
                       f"{fmt_qty(item['quantity_on_hand'])} in stock")
    return out


def confirm_stock(parent, api: ApiClient, lines: list[dict]) -> bool:
    """Ask before selling more than is in stock (it's allowed: stock goes below zero)."""
    short = short_stock(api, lines)
    if not short:
        return True
    return QMessageBox.question(
        parent, "Not enough in stock",
        "\n".join(short) + "\n\nSave anyway? The stock will show below zero until more is bought or counted.",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


# -- stock on hand ---------------------------------------------------------------------------

class StockPanel(QWidget):
    CODE, NAME, ON_HAND, ON_ORDER, AVG, VALUE, REORDER = range(7)

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.rows: list[dict] = []
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        self.hide_zero = QCheckBox("Hide items with none in stock")
        self.hide_zero.toggled.connect(self.fill)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Code", "Item", "On hand", "On order", "Average cost", "Value",
                                              "Reorder at"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.doubleClicked.connect(self.history)
        h = self.table.horizontalHeader()
        for c in range(7):
            h.setSectionResizeMode(c, QHeaderView.Stretch if c == self.NAME else QHeaderView.ResizeToContents)
        self.footer = QLabel()
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Stock on Hand</h2>"))
        top.addStretch(1)
        top.addWidget(self.search)
        top.addWidget(self.hide_zero)
        buttons = QHBoxLayout()
        hist = QPushButton("History…")
        hist.clicked.connect(self.history)
        adjust = QPushButton("Adjust / count…")
        adjust.setEnabled(can(api, "inventory.adjust"))
        adjust.clicked.connect(self.adjust)
        reorder = QPushButton("Reorder list…")
        reorder.clicked.connect(self.reorder)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        for b in (hist, adjust, reorder):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.footer)
        buttons.addWidget(refresh)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self, *_a) -> None:
        try:
            self.data = self.api.get("/api/inventory/stock")
        except ApiError as exc:
            show_error(self, exc, "Could not load")
            return
        self.rows = self.data["rows"]
        self.fill()

    def fill(self, *_a) -> None:
        needle = self.search.text().strip().lower()
        rows = [r for r in self.rows if (not needle or needle in f"{r['code']} {r['name']}".lower())
                and not (self.hide_zero.isChecked() and to_decimal(r["on_hand"]) == 0)]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["code"], r["name"], fmt_qty(r["on_hand"]), fmt_qty(r["on_order"]) if to_decimal(r["on_order"]) else "",
                    fmt_money(r["average_cost"]), fmt_money(r["value"]),
                    fmt_qty(r["reorder_point"]) if r.get("reorder_point") is not None else ""]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= self.ON_HAND:
                    item.setTextAlignment(RIGHT)
                if c == 0:
                    item.setData(Qt.UserRole, r)
                if to_decimal(r["on_hand"]) < 0 and c == self.ON_HAND:
                    item.setForeground(QColor(RED))
                if r["low"] and c in (self.ON_HAND, self.REORDER):
                    item.setForeground(QColor(RED))
                    item.setToolTip("Low: at or below the reorder point")
                if not r.get("is_active", True):
                    item.setForeground(QColor(GREY))
                self.table.setItem(i, c, item)
        total, ledger = to_decimal(self.data["total_value"]), to_decimal(self.data["ledger_balance"])
        low = sum(1 for r in self.rows if r["low"])
        text = f"{len(rows)} items · stock value <b>{fmt_money(total)}</b>"
        if low:
            text += f" · <span style='color:{RED}'>{low} low</span>"
        if total != ledger:
            text += f" · <span style='color:{RED}'>Inventory account shows {fmt_money(ledger)}</span>"
        self.footer.setText(text)

    def selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        item = self.table.item(r, 0) if r >= 0 else None
        return item.data(Qt.UserRole) if item else None

    def history(self, *_a) -> None:
        row = self.selected()
        if row:
            ItemHistoryDialog(self.api, row["item_id"], self).exec()

    def adjust(self) -> None:
        row = self.selected()
        if AdjustmentDialog(self.api, self, item_id=row["item_id"] if row else None).exec():
            self.refresh()

    def reorder(self) -> None:
        if ReorderDialog(self.api, self).exec():
            self.refresh()


class ItemHistoryDialog(QDialog):
    def __init__(self, api: ApiClient, item_id: int, parent=None) -> None:
        super().__init__(parent)
        data = api.get(f"/api/inventory/items/{item_id}/moves")
        self.setWindowTitle(f"Stock history: {data['code']} {data['name']}")
        self.resize(860, 480)
        self.table = QTableWidget(len(data["moves"]), 7)
        self.table.setHorizontalHeaderLabels(["Date", "Document", "In / out", "Unit cost", "Value", "On hand after",
                                              "Value after"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for r, m in enumerate(data["moves"]):
            qty = to_decimal(m["quantity"])
            for c, v in enumerate((fmt_date(m["date"]), f"{m['type']} {m['number']}",
                                   ("+" if qty > 0 else "") + fmt_qty(qty), fmt_money(m["unit_cost"]),
                                   fmt_money(m["value"]), fmt_qty(m["qty_after"]), fmt_money(m["value_after"]))):
                item = QTableWidgetItem(v)
                if c >= 2:
                    item.setTextAlignment(RIGHT)
                if c == 2:
                    item.setForeground(QColor(GREEN if qty > 0 else RED))
                self.table.setItem(r, c, item)
        summary = QLabel(f"On hand <b>{fmt_qty(data['on_hand'])}</b> &nbsp; Value <b>{fmt_money(data['value'])}</b>"
                         f" &nbsp; Average cost <b>{fmt_money(data['average_cost'])}</b>")
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(summary, 1)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)


# -- adjustments ----------------------------------------------------------------------------------

REASONS = ["Stock count", "Damaged", "Theft or loss", "Opening stock", "Own use", "Correction"]


class AdjustmentDialog(QDialog):
    """Enter counts (or changes) for one or more items."""

    CODE, NAME, ON_HAND, COUNTED, CHANGE, COST, LOTS = range(7)

    def __init__(self, api: ApiClient, parent=None, item_id: Optional[int] = None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved: Optional[dict] = None
        self.setWindowTitle("Adjust stock")
        self.resize(900, 560)
        self.items = [i for i in api.get("/api/items") if i.get("track_stock")]
        accounts = api.get("/api/accounts")
        self.date = date_edit()
        self.reason = QComboBox()
        self.reason.setEditable(True)
        self.reason.addItems(REASONS)
        self.account = QComboBox()
        default = next((a["id"] for a in accounts if a.get("system_key") == "inventory_adjustment"), None)
        fill_combo(self.account, [a for a in accounts if a["is_active"] and a["type"] in ("expense", "equity", "income")],
                   account_label, selected=default)
        self.reason.currentTextChanged.connect(self._reason_changed)
        self.accounts = accounts
        self.memo = QLineEdit()
        self.only = item_id
        self.show_all = QCheckBox("Show every stock item (for a full count)")
        self.show_all.setChecked(item_id is None)
        self.show_all.toggled.connect(self.fill)
        from client.ui.inventory2 import warehouse_combo

        self.warehouse = warehouse_combo(api)
        self.warehouse.currentIndexChanged.connect(self.fill)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Code", "Item", "In the books", "Counted", "Change", "Unit cost (if more)",
                                              "Lot / serial nos."])
        self.table.setColumnHidden(self.LOTS, not any(i.get("tracking") in ("lot", "serial") for i in self.items))
        self.table.verticalHeader().setVisible(False)
        for c in (self.CODE, self.ON_HAND, self.COUNTED, self.CHANGE, self.COST):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(self.NAME, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._edited)
        self.total = QLabel()
        form = QFormLayout()
        row = QHBoxLayout()
        for w in (self.date, QLabel("Reason"), self.reason, QLabel("Other account"), self.account):
            row.addWidget(w)
        if self.warehouse.count() > 1:
            row.addWidget(QLabel("Warehouse"))
            row.addWidget(self.warehouse)
        form.addRow("Date", row)
        form.addRow("Memo", self.memo)
        form.addRow("", QLabel(f"<span style='color:{GREY}'>Type what you counted, or the change (−3 for 3 damaged)."
                               " For opening stock choose Owner's Capital as the other account and enter each "
                               "item's cost.</span>"))
        save = QPushButton("Save adjustment")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.show_all)
        bottom.addWidget(self.total, 1)
        bottom.addWidget(save)
        bottom.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.fill()

    def _reason_changed(self, text: str) -> None:
        if text == "Opening stock":
            capital = next((a["id"] for a in self.accounts if a["code"] == "3000"), None)
            if capital:
                self.account.setCurrentIndex(self.account.findData(capital))

    def shown_items(self) -> list[dict]:
        if self.show_all.isChecked() or self.only is None:
            return self.items
        return [i for i in self.items if i["id"] == self.only]

    def _here(self, item: dict):
        """On hand in the chosen warehouse."""
        return self.wh_qty.get(item["id"], to_decimal(0))

    def fill(self, *_a) -> None:
        try:
            self.wh_qty = {x["item_id"]: to_decimal(x["quantity"]) for x in
                           self.api.get("/api/warehouses/stock", warehouse_id=self.warehouse.currentData())}
        except ApiError:
            self.wh_qty = {i["id"]: to_decimal(i["quantity_on_hand"]) for i in self.items}
        self.rows = self.shown_items()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for r, i in enumerate(self.rows):
            for c, v in enumerate((i["code"], i["name"], fmt_qty(self._here(i)), "", "", "", "")):
                cell = QTableWidgetItem(v)
                if self.ON_HAND <= c <= self.COST:
                    cell.setTextAlignment(RIGHT)
                if c < self.COUNTED or (c == self.LOTS and i.get("tracking") in (None, "none")):
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, cell)
        self.table.blockSignals(False)
        self.update_total()

    def _edited(self, cell: QTableWidgetItem) -> None:
        """Typing a count fills in the change, and the other way round."""
        r, c = cell.row(), cell.column()
        on_hand = self._here(self.rows[r])
        self.table.blockSignals(True)
        text = cell.text().strip()
        if c == self.COUNTED:
            self.table.item(r, self.CHANGE).setText(fmt_qty(to_decimal(text) - on_hand) if text else "")
        elif c == self.CHANGE:
            self.table.item(r, self.COUNTED).setText(fmt_qty(on_hand + to_decimal(text)) if text else "")
        self.table.blockSignals(False)
        self.update_total()

    def lines(self) -> list[dict]:
        out = []
        for r, i in enumerate(self.rows):
            change = self.table.item(r, self.CHANGE).text().strip()
            if not change or to_decimal(change) == 0:
                continue
            line = {"item_id": i["id"], "change": str(to_decimal(change))}
            cost = self.table.item(r, self.COST).text().strip()
            if cost:
                line["unit_cost"] = str(to_decimal(cost))
            lots = self.table.item(r, self.LOTS).text().strip()
            if lots:
                line["lots"] = lots
            out.append(line)
        return out

    def update_total(self, *_a) -> None:
        n = len(self.lines())
        self.total.setText(f"{n} item(s) to adjust" if n else "")

    def save(self) -> None:
        lines = self.lines()
        if not lines:
            show_error(self, ValueError("Type a count or a change for at least one item."))
            return
        try:
            self.saved = self.api.post("/api/inventory/adjustments", {
                "adjustment_date": get_date(self.date).isoformat(), "account_id": self.account.currentData(),
                "reason": self.reason.currentText().strip() or None, "memo": self.memo.text().strip() or None,
                "warehouse_id": self.warehouse.currentData(), "lines": lines})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class AdjustmentsPanel(ListPanel):
    title = "Stock Adjustments"
    new_label = "Adjust / count…"
    new_permission = "inventory.adjust"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["adjustment_date"])),
                Column("Reason", lambda r: r.get("reason") or ""),
                Column("Items", lambda r: ", ".join(f"{l['code']} {to_decimal(l['qty_change']).normalize():+f}"
                                                    for l in r["lines"]), stretch=True),
                Column("Value", lambda r: fmt_money(r["total_value"]), RIGHT),
                Column("Status", lambda r: r["status"].capitalize(), color=lambda r: RED if r["status"] == "void" else None)]

    def load(self):
        return self.api.get("/api/inventory/adjustments")

    def add_buttons(self, layout):
        void = QPushButton("Void…")
        void.setEnabled(can(self.api, "inventory.adjust"))
        void.clicked.connect(self.void_selected)
        layout.addWidget(void)

    def on_new(self):
        if AdjustmentDialog(self.api, self).exec():
            self.refresh()

    def void_selected(self):
        row = self.selected()
        if not row or row["status"] == "void":
            return
        reason, ok = QInputDialog.getText(self, "Void adjustment", f"Void {row['number']}? The stock goes back to "
                                          "what it was.\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"/api/inventory/adjustments/{row['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
        self.refresh()


# -- reorder ---------------------------------------------------------------------------------------------

class ReorderDialog(QDialog):
    CODE, NAME, ON_HAND, ON_ORDER, POINT, QTY, VENDOR = range(7)

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.orders: list[dict] = []
        self.setWindowTitle("Reorder list")
        self.resize(940, 460)
        self.rows = api.get("/api/inventory/reorder")
        self.vendors = api.get("/api/vendors")
        self.table = QTableWidget(len(self.rows), 7)
        self.table.setHorizontalHeaderLabels(["Code", "Item", "On hand", "On order", "Reorder at", "Order",
                                              "Supplier"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(self.NAME, QHeaderView.Stretch)
        self.table.setColumnWidth(self.VENDOR, 220)
        for r, row in enumerate(self.rows):
            for c, v in enumerate((row["code"], row["name"], fmt_qty(row["on_hand"]), fmt_qty(row["on_order"]),
                                   fmt_qty(row["reorder_point"]), fmt_qty(row["suggested"]))):
                cell = QTableWidgetItem(v)
                if c >= self.ON_HAND:
                    cell.setTextAlignment(RIGHT)
                if c != self.QTY:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, cell)
            box = QComboBox()
            fill_combo(box, self.vendors, lambda v: v["name"], selected=row.get("vendor_id"), blank="Choose…")
            self.table.setCellWidget(r, self.VENDOR, box)
        note = QLabel("Items at or below their reorder point, counting what's already on order. "
                      "Set to 0 to skip an item." if self.rows else "Nothing needs reordering.")
        create = QPushButton("Create purchase orders")
        create.setDefault(True)
        create.setEnabled(bool(self.rows) and can(api, "purchases.post"))
        create.clicked.connect(self.create)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(note, 1)
        bottom.addWidget(create)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)

    def create(self) -> None:
        lines = []
        for r, row in enumerate(self.rows):
            qty = to_decimal(self.table.item(r, self.QTY).text())
            if qty > 0:
                lines.append({"item_id": row["item_id"], "quantity": str(qty),
                              "vendor_id": self.table.cellWidget(r, self.VENDOR).currentData()})
        try:
            self.orders = self.api.post("/api/inventory/reorder", {"order_date": date.today().isoformat(),
                                                                   "lines": lines})
        except ApiError as exc:
            show_error(self, exc, "Could not create the orders")
            return
        QMessageBox.information(self, "Purchase orders created", "Created " + ", ".join(
            f"{o['number']} to {o['vendor_name']}" for o in self.orders) + ".\nSee Purchases > Purchase Orders.")
        self.accept()
