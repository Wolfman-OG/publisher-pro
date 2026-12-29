"""Units, lot / serial numbers and barcode scanning on document lines (Stage 14d),
shared by the sales lines (LinesEditor) and the purchase lines (PurchaseLines)."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit, QTableWidgetItem

from client.ui.common import fmt_money, to_decimal

LOTS_HINT = "Lots: L123:10:2027-06-30, L124:5   Serial numbers: SN1, SN2"


def find_barcode(items: list[dict], code: str) -> tuple[Optional[dict], Optional[dict]]:
    code = code.strip()
    for i in items:
        if i.get("barcode") and i["barcode"] == code:
            return i, None
        for u in i.get("units", []):
            if u.get("barcode") == code:
                return i, u
    return None, None


class StockColumnsMixin:
    """Needs: self.table, self.items_by_id, self.read_only, self._loading, self.UNIT_COL, self.LOTS_COL,
    self.PRICE_COL, self.QTY_COL, self.ITEM_COL, self.update_totals(), self.add_line(...), self.base_price(item)."""

    def setup_stock_columns(self) -> None:
        any_units = any(i.get("units") for i in self.items_by_id.values())
        any_lots = any(i.get("tracking") in ("lot", "serial") for i in self.items_by_id.values())
        self.table.setColumnHidden(self.UNIT_COL, not any_units)
        self.table.setColumnHidden(self.LOTS_COL, not any_lots)
        self.scan = QLineEdit()
        self.scan.setPlaceholderText("Scan a barcode…")
        self.scan.setMaximumWidth(200)
        self.scan.returnPressed.connect(self.scanned)
        self.scan.setVisible(not self.read_only and any(i.get("barcode") or any(u.get("barcode") for u in
                                                                                 i.get("units", []))
                                                        for i in self.items_by_id.values()))

    def stock_cells(self, r: int, item: Optional[dict], unit_id=None, lots: str = "") -> None:
        box = QComboBox()
        self._fill_units(box, item, unit_id)
        box.setEnabled(not self.read_only)
        box.currentIndexChanged.connect(lambda _i, b=box: self._unit_picked(b))
        self.table.setCellWidget(r, self.UNIT_COL, box)
        cell = QTableWidgetItem(lots or "")
        cell.setToolTip(LOTS_HINT)
        if self.read_only or not item or item.get("tracking") in (None, "none"):
            cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, self.LOTS_COL, cell)

    def _fill_units(self, box: QComboBox, item: Optional[dict], unit_id=None) -> None:
        box.blockSignals(True)
        box.clear()
        box.addItem(item["unit"] if item else "", None)
        for u in (item or {}).get("units", []):
            box.addItem(f"{u['name']} ({to_decimal(u['factor']).normalize():f})", u["id"])
        box.setCurrentIndex(max(0, box.findData(unit_id)))
        box.blockSignals(False)

    def refresh_stock_cells(self, r: int, item: Optional[dict]) -> None:
        self._fill_units(self.table.cellWidget(r, self.UNIT_COL), item)
        cell = self.table.item(r, self.LOTS_COL)
        if cell is not None:
            tracked = item and item.get("tracking") in ("lot", "serial") and not self.read_only
            cell.setFlags((cell.flags() | Qt.ItemIsEditable) if tracked else (cell.flags() & ~Qt.ItemIsEditable))
            if not tracked:
                cell.setText("")

    def unit_price_for(self, item: dict, unit: Optional[dict]):
        if unit is None:
            return self.base_price(item)
        own = unit.get(self.UNIT_PRICE_KEY)
        if own not in (None, ""):
            return own
        return to_decimal(self.base_price(item)) * to_decimal(unit["factor"])

    def _unit_picked(self, box: QComboBox) -> None:
        r = next((i for i in range(self.table.rowCount()) if self.table.cellWidget(i, self.UNIT_COL) is box), -1)
        item = self.items_by_id.get(self.table.cellWidget(r, self.ITEM_COL).currentData()) if r >= 0 else None
        if item is None:
            return
        unit = next((u for u in item.get("units", []) if u["id"] == box.currentData()), None)
        self._loading = True
        self.table.item(r, self.PRICE_COL).setText(fmt_money(self.unit_price_for(item, unit)))
        self._loading = False
        self.update_totals()

    def stock_values(self, r: int) -> dict:
        box = self.table.cellWidget(r, self.UNIT_COL)
        cell = self.table.item(r, self.LOTS_COL)
        return {"unit_id": box.currentData() if box else None,
                "lots": (cell.text().strip() or None) if cell else None}

    def scanned(self) -> None:
        code = self.scan.text().strip()
        self.scan.clear()
        if not code:
            return
        item, unit = find_barcode(list(self.items_by_id.values()), code)
        if item is None:
            self.scan.setPlaceholderText(f"{code}: not found")
            return
        self.scan.setPlaceholderText("Scan a barcode…")
        uid = unit["id"] if unit else None
        last = self.table.rowCount() - 1
        for r in range(self.table.rowCount() - 1, -1, -1):  # the same item and unit again: one more
            box = self.table.cellWidget(r, self.ITEM_COL)
            if box.currentData() == item["id"] and self.table.cellWidget(r, self.UNIT_COL).currentData() == uid:
                q = self.table.item(r, self.QTY_COL)
                q.setText(f"{(to_decimal(q.text()) + 1).normalize():f}")
                self.update_totals()
                return
        empty = [r for r in range(self.table.rowCount()) if self.table.cellWidget(r, self.ITEM_COL).currentData()
                 is None and not self.table.item(r, self.DESC_COL).text().strip()]
        r = empty[0] if empty else None
        if r is None:
            r = self.add_line(item["id"])
        else:
            self.table.cellWidget(r, self.ITEM_COL).setCurrentIndex(
                self.table.cellWidget(r, self.ITEM_COL).findData(item["id"]))
        if uid:
            box = self.table.cellWidget(r, self.UNIT_COL)
            box.setCurrentIndex(box.findData(uid))
        self.update_totals()
