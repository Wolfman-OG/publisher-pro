"""The line grid used on estimates and invoices: item, description, qty, price, GCT, amount."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.ui.stock_columns import StockColumnsMixin
from client.ui.common import RIGHT, fill_combo, fmt_money, fmt_qty, fmt_rate, money, to_decimal

ITEM, DESC, QTY, PRICE, TAX, AMOUNT, UNIT, LOTS = range(8)


def short_tax_label(t: dict) -> str:
    """'S 15%', 'E exempt', 'Z 0%' - fits the narrow column."""
    if t["kind"] == "exempt":
        return f"{t['code']} exempt"
    rate = t.get("current_rate")
    return f"{t['code']} {fmt_rate(rate)}" if rate is not None else t["code"]


class LinesEditor(QWidget, StockColumnsMixin):
    """Totals are a preview using today's GCT rates; the server works out the final
    figures with the rate in force on the document date."""

    changed = Signal()
    ITEM_COL, DESC_COL, QTY_COL, PRICE_COL, UNIT_COL, LOTS_COL = ITEM, DESC, QTY, PRICE, UNIT, LOTS
    UNIT_PRICE_KEY = "price"

    def __init__(self, items: list[dict], tax_codes: list[dict], read_only: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.items = items
        self.items_by_id = {i["id"]: i for i in items}
        self.tax_codes = tax_codes
        self.rates = {t["id"]: to_decimal(t.get("current_rate")) for t in tax_codes}
        self.standard = next((t["id"] for t in tax_codes if t["code"] == "S"), None)
        self.customer_tax_code: Optional[int] = None
        self.prices: dict[int, str] = {}  # the customer's price level, item id -> price
        self.read_only = read_only
        self._loading = False

        self.table = QTableWidget(0, 8)
        from client.ui.country import tax_word

        self.tax_word = tax_word()
        self.table.setHorizontalHeaderLabels(["Item", "Description", "Qty", "Unit price", self.tax_word, "Amount", "Unit",
                                              "Lot / serial nos."])
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(ITEM, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(DESC, QHeaderView.Stretch)
        h.setSectionResizeMode(TAX, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._cell_changed)

        self.totals = QLabel()
        buttons = QHBoxLayout()
        if not read_only:
            add = QPushButton("Add line")
            add.clicked.connect(lambda: self.add_line())
            remove = QPushButton("Remove line")
            remove.clicked.connect(self.remove_line)
            buttons.addWidget(add)
            buttons.addWidget(remove)
        self.setup_stock_columns()
        buttons.addWidget(self.scan)
        buttons.addStretch(1)
        buttons.addWidget(self.totals)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        self.update_totals()

    # -- rows -----------------------------------------------------------------
    def base_price(self, item: dict):
        return self.price_of(item)

    def add_line(self, item_id=None, description: str = "", quantity="1", unit_price=None,
                 tax_code_id=None, unit_id=None, lots: str = "") -> int:
        self._loading = True
        r = self.table.rowCount()
        self.table.insertRow(r)
        item_box = QComboBox()
        fill_combo(item_box, self.items, lambda i: i["code"], selected=item_id, blank="(none)")
        item_box.setEnabled(not self.read_only)
        item_box.currentIndexChanged.connect(lambda _i, box=item_box: self._item_picked(box))
        self.table.setCellWidget(r, ITEM, item_box)
        tax_box = QComboBox()
        fill_combo(tax_box, self.tax_codes, short_tax_label,
                   selected=tax_code_id or self.customer_tax_code or self.standard)
        for i, t in enumerate(self.tax_codes):
            tax_box.setItemData(i, t["name"], Qt.ToolTipRole)
        tax_box.setEnabled(not self.read_only)
        tax_box.currentIndexChanged.connect(self.update_totals)
        self.table.setCellWidget(r, TAX, tax_box)
        item = self.items_by_id.get(item_id)
        if unit_price is None and item:
            unit_price = self.price_of(item)
        values = {DESC: description or (item["name"] if item else ""),
                  QTY: fmt_qty(quantity), PRICE: fmt_money(unit_price or 0), AMOUNT: ""}
        for col, text in values.items():
            cell = QTableWidgetItem(text)
            if col in (QTY, PRICE, AMOUNT):
                cell.setTextAlignment(RIGHT)
            if self.read_only or col == AMOUNT:
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, col, cell)
        self.stock_cells(r, item, unit_id, lots)
        self._loading = False
        self.update_totals()
        return r

    def remove_line(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            self.update_totals()

    def _row_for(self, widget) -> int:
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, ITEM) is widget:
                return r
        return -1

    def _item_picked(self, box: QComboBox) -> None:
        r = self._row_for(box)
        item = self.items_by_id.get(box.currentData())
        if r < 0 or item is None:
            self.update_totals()
            return
        self._loading = True
        self.refresh_stock_cells(r, item)
        self.table.item(r, DESC).setText(item["name"])
        self.table.item(r, PRICE).setText(fmt_money(self.price_of(item)))
        tax_box: QComboBox = self.table.cellWidget(r, TAX)
        tax_box.setCurrentIndex(tax_box.findData(self.customer_tax_code or item["tax_code_id"]))
        self._loading = False
        self.update_totals()

    def _cell_changed(self, cell: QTableWidgetItem) -> None:
        if not self._loading and cell.column() in (QTY, PRICE, DESC):
            self.update_totals()

    def price_of(self, item: dict):
        return self.prices.get(item["id"], item["price"])

    def set_customer_prices(self, prices: dict) -> None:
        """Use this customer's price level for items picked from now on."""
        self.prices = {int(k): v for k, v in (prices or {}).items()}

    def set_customer_tax_code(self, tax_code_id: Optional[int]) -> None:
        self.customer_tax_code = tax_code_id
        if tax_code_id:
            for r in range(self.table.rowCount()):
                box: QComboBox = self.table.cellWidget(r, TAX)
                box.setCurrentIndex(box.findData(tax_code_id))

    # -- values ---------------------------------------------------------------
    def lines(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            desc = (self.table.item(r, DESC).text() if self.table.item(r, DESC) else "").strip()
            item_id = self.table.cellWidget(r, ITEM).currentData()
            qty = to_decimal(self.table.item(r, QTY).text())
            price = to_decimal(self.table.item(r, PRICE).text())
            if not desc and item_id is None and price == 0:
                continue
            out.append({"item_id": item_id, "description": desc, "quantity": str(qty),
                        "unit_price": str(price), "tax_code_id": self.table.cellWidget(r, TAX).currentData(),
                        **self.stock_values(r)})
        return out

    def update_totals(self, *_args) -> None:
        if self._loading:
            return
        subtotal = tax = Decimal("0")
        self._loading = True
        for r in range(self.table.rowCount()):
            if self.table.item(r, QTY) is None:
                continue
            amount = money(to_decimal(self.table.item(r, QTY).text()) * to_decimal(self.table.item(r, PRICE).text()))
            self.table.item(r, AMOUNT).setText(fmt_money(amount))
            rate = self.rates.get(self.table.cellWidget(r, TAX).currentData(), Decimal("0"))
            subtotal += amount
            tax += money(amount * rate / 100)
        self._loading = False
        self.total_value = subtotal + tax
        self.totals.setText(f"Subtotal <b>{fmt_money(subtotal)}</b> &nbsp; {self.tax_word} <b>{fmt_money(tax)}</b> &nbsp; "
                            f"Total <b>{fmt_money(subtotal + tax)}</b>")
        self.changed.emit()
