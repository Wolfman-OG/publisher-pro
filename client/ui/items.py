"""Items: products and services."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QVBoxLayout,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (
    RIGHT,
    Column,
    ListPanel,
    account_label,
    fill_combo,
    fmt_money,
    show_error,
    tax_label,
    to_decimal,
)


class ItemDialog(QDialog):
    def __init__(self, api: ApiClient, item: Optional[dict] = None, parent=None,
                 code: str = "", name: str = "", price=None) -> None:
        super().__init__(parent)
        self.api = api
        self.item = item
        self.saved: Optional[dict] = None
        self.setWindowTitle("Edit item" if item else "New item")
        self.setMinimumWidth(460)

        self.code = QLineEdit(code)
        self.name = QLineEdit(name)
        self.kind = QComboBox()
        self.kind.addItem("Product", "product")
        self.kind.addItem("Service", "service")
        self.kind.addItem("Assembly (made from other items)", "assembly")
        self.unit = QLineEdit("each")
        self.barcode = QLineEdit()
        self.barcode.setPlaceholderText("Scan or type the barcode (optional)")
        self.tracking = QComboBox()
        self.tracking.addItem("No lots or serial numbers", "none")
        self.tracking.addItem("By lot (batches, with expiry dates)", "lot")
        self.tracking.addItem("By serial number (each unit)", "serial")
        self.price = QDoubleSpinBox()
        self.price.setRange(0, 999_999_999)
        self.price.setDecimals(2)
        self.price.setGroupSeparatorShown(True)
        if price is not None:
            self.price.setValue(float(to_decimal(price)))
        all_accounts = api.get("/api/accounts")
        accounts = [a for a in all_accounts if a["type"] == "income"]
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0, 999_999_999)
        self.cost.setDecimals(2)
        self.cost.setGroupSeparatorShown(True)
        self.purchase_account = QComboBox()
        fill_combo(self.purchase_account,
                   [a for a in all_accounts if a["is_active"] and a["type"] in ("expense", "asset")
                    and a["subtype"] not in ("bank", "cash", "accounts_receivable")],
                   account_label, blank="Cost of Goods Sold (default)")
        self.account = QComboBox()
        sales = next((a["id"] for a in accounts if a.get("system_key") == "sales"), None)
        fill_combo(self.account, accounts, account_label, selected=sales)
        taxes = api.get("/api/tax-codes")
        self.tax = QComboBox()
        standard = next((t["id"] for t in taxes if t["code"] == "S"), None)
        fill_combo(self.tax, taxes, tax_label, selected=standard)
        self.active = QCheckBox("Active")
        self.active.setChecked(True)
        # Stage 9: stock
        self.track = QCheckBox("Track stock (quantity on hand and average cost)")
        self.track.toggled.connect(self._track_changed)
        self.kind.currentIndexChanged.connect(self._track_changed)
        self.stock_account = QComboBox()
        fill_combo(self.stock_account, [a for a in all_accounts if a["subtype"] == "inventory" and a["is_active"]],
                   account_label)
        from PySide6.QtWidgets import QLabel

        self.on_hand = QLabel("")
        self.reorder_point = QLineEdit()
        self.reorder_point.setPlaceholderText("blank: no alert")
        self.reorder_qty = QLineEdit()
        self.reorder_qty.setPlaceholderText("blank: suggest")
        self.vendor = QComboBox()
        fill_combo(self.vendor, api.get("/api/vendors"), lambda v: v["name"], blank="(none)")
        self.purchase_label = QLabel("Purchases go to")

        form = QFormLayout()
        form.addRow("Code *", self.code)
        form.addRow("Description *", self.name)
        form.addRow("Kind", self.kind)
        form.addRow("Unit", self.unit)
        form.addRow("Barcode", self.barcode)
        form.addRow(_w("Selling price (before GCT)"), self.price)
        form.addRow("Income account", self.account)
        form.addRow(_w("GCT code"), self.tax)
        form.addRow("Usual cost (when buying)", self.cost)
        form.addRow(self.purchase_label, self.purchase_account)
        form.addRow("", self.track)
        self.stock_rows = [("Stock account", self.stock_account), ("Lots / serials", self.tracking),
                           ("On hand", self.on_hand),
                           ("Reorder when down to", self.reorder_point), ("Reorder quantity", self.reorder_qty),
                           ("Usual supplier", self.vendor)]
        for label, w in self.stock_rows:
            form.addRow(label, w)
        self.form = form
        from client.ui.custom_fields import CustomFieldsEditor

        self.custom = CustomFieldsEditor(api, "item", form, (item or {}).get("custom"))
        form.addRow("", self.active)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        from PySide6.QtWidgets import QTabWidget, QWidget

        details = QWidget()
        details.setLayout(form)
        self.tabs = QTabWidget()
        self.tabs.addTab(details, "Details")
        self.units = UnitsTable(item)
        self.tabs.addTab(self.units, "Units and barcodes")
        self.components = ComponentsTable(api, item)
        self.comp_index = self.tabs.addTab(self.components, "Components")
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

        if item:
            self.code.setText(item["code"])
            self.name.setText(item["name"])
            self.kind.setCurrentIndex(self.kind.findData(item["kind"]))
            self.unit.setText(item["unit"])
            self.price.setValue(float(to_decimal(item["price"])))
            self.account.setCurrentIndex(self.account.findData(item["income_account_id"]))
            self.tax.setCurrentIndex(self.tax.findData(item["tax_code_id"]))
            self.cost.setValue(float(to_decimal(item.get("cost"))))
            self.purchase_account.setCurrentIndex(max(0, self.purchase_account.findData(item.get("expense_account_id"))))
            self.track.setChecked(bool(item.get("track_stock")))
            if item.get("asset_account_id"):
                self.stock_account.setCurrentIndex(self.stock_account.findData(item["asset_account_id"]))
            self.on_hand.setText(f"{to_decimal(item.get('quantity_on_hand')).normalize():f} "
                                 f"(value {fmt_money(item.get('stock_value'))})")
            for w, key in ((self.reorder_point, "reorder_point"), (self.reorder_qty, "reorder_qty")):
                if item.get(key) is not None:
                    w.setText(f"{to_decimal(item[key]).normalize():f}")
            self.vendor.setCurrentIndex(max(0, self.vendor.findData(item.get("preferred_vendor_id"))))
            self.active.setChecked(item["is_active"])
            self.barcode.setText(item.get("barcode") or "")
            self.tracking.setCurrentIndex(max(0, self.tracking.findData(item.get("tracking") or "none")))

    def _track_changed(self, *_a) -> None:
        assembly = self.kind.currentData() == "assembly"
        product = self.kind.currentData() in ("product", "assembly")
        if assembly:
            self.track.setChecked(True)
        self.track.setEnabled(product and not assembly)
        self.tabs.setTabVisible(self.comp_index, assembly)
        on = product and self.track.isChecked()
        for label, w in self.stock_rows:
            w.setVisible(on)
            lab = self.form.labelForField(w)
            if lab is not None:
                lab.setVisible(on)
        self.purchase_label.setText("When sold, cost goes to" if on else "Purchases go to")
        self.purchase_account.setItemText(0, "Cost of Goods Sold (default)")
        if not self.item:
            self.on_hand.setText("0 (add opening stock with Inventory > Adjust Stock)")

    def showEvent(self, event) -> None:
        self._track_changed()
        super().showEvent(event)

    def save(self) -> None:
        body = {
            "code": self.code.text().strip(),
            "name": self.name.text().strip(),
            "kind": self.kind.currentData(),
            "unit": self.unit.text().strip() or "each",
            "price": f"{self.price.value():.2f}",
            "income_account_id": self.account.currentData(),
            "tax_code_id": self.tax.currentData(),
            "cost": f"{self.cost.value():.2f}",
            "expense_account_id": self.purchase_account.currentData(),
            "track_stock": self.track.isChecked() and self.kind.currentData() in ("product", "assembly"),
            "barcode": self.barcode.text().strip() or None,
            "tracking": self.tracking.currentData() if self.track.isChecked() else "none",
            "units": self.units.values(),
            "components": self.components.values() if self.kind.currentData() == "assembly" else [],
            "asset_account_id": self.stock_account.currentData() if self.track.isChecked() else None,
            "reorder_point": self.reorder_point.text().strip().replace(",", "") or None,
            "reorder_qty": self.reorder_qty.text().strip().replace(",", "") or None,
            "preferred_vendor_id": self.vendor.currentData(),
            "custom": self.custom.values(),
            "is_active": self.active.isChecked(),
        }
        try:
            if self.item:
                self.saved = self.api.put(f"/api/items/{self.item['id']}", body)
            else:
                self.saved = self.api.post("/api/items", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class ItemsPanel(ListPanel):
    new_permission = "lists.edit"
    title = "Items"
    new_label = "New item"

    def columns(self):
        return [
            Column("Code", lambda r: r["code"]),
            Column("Description", lambda r: r["name"], stretch=True),
            Column("Kind", lambda r: r["kind"].capitalize()),
            Column("Unit", lambda r: r["unit"] + (f" (+{len(r['units'])})" if r.get("units") else "")),
            Column("Barcode", lambda r: r.get("barcode") or ""),
            Column("Tracking", lambda r: {"lot": "Lots", "serial": "Serial nos."}.get(r.get("tracking"), "")),
            Column("Price", lambda r: fmt_money(r["price"]), RIGHT),
        ]

    def add_buttons(self, layout):
        from PySide6.QtWidgets import QPushButton

        labels = QPushButton("Print barcode labels…")
        labels.clicked.connect(self.labels)
        layout.addWidget(labels)

    def labels(self):
        from client.ui.inventory2 import LabelsDialog

        row = self.selected()
        LabelsDialog(self.api, [row["id"]] if row else [], self).exec()

    def load(self):
        return self.api.get("/api/items", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if ItemDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if ItemDialog(self.api, row, self).exec():
            self.refresh()


class UnitsTable(QWidget):
    """Other units the item is bought or sold in (a box of 12), each with its own barcode and price."""

    def __init__(self, item: Optional[dict]) -> None:
        super().__init__()
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Unit", "Holds (base units)", "Barcode", "Price", "Cost"])
        self.table.verticalHeader().setVisible(False)
        from PySide6.QtWidgets import QHeaderView

        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        add = QPushButton("Add unit")
        add.clicked.connect(lambda: self.add())
        rem = QPushButton("Remove")
        rem.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()) if self.table.currentRow() >= 0
                            else None)
        note = QLabel("For example a <b>box</b> that holds 12, or a <b>case</b> of 24. Stock is always counted in "
                      "the item's own unit; a box sold takes 12 out. Leave the price blank to use the item's price "
                      "times what it holds.")
        note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        self.ids: dict[int, int] = {}
        for u in (item or {}).get("units", []):
            self.add(u)

    def add(self, u: Optional[dict] = None) -> None:
        from PySide6.QtWidgets import QTableWidgetItem

        r = self.table.rowCount()
        self.table.insertRow(r)
        u = u or {}
        vals = (u.get("name", ""), f"{to_decimal(u['factor']).normalize():f}" if u.get("factor") else "",
                u.get("barcode") or "", f"{to_decimal(u['price']):.2f}" if u.get("price") else "",
                f"{to_decimal(u['cost']):.2f}" if u.get("cost") else "")
        for c, v in enumerate(vals):
            it = QTableWidgetItem(v)
            if c == 0 and u.get("id"):
                it.setData(Qt.UserRole, u["id"])
            self.table.setItem(r, c, it)

    def values(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            get = lambda c: (self.table.item(r, c).text().strip() if self.table.item(r, c) else "")  # noqa: E731
            if not get(0):
                continue
            out.append({"id": self.table.item(r, 0).data(Qt.UserRole), "name": get(0),
                        "factor": get(1).replace(",", "") or "1", "barcode": get(2) or None,
                        "price": get(3).replace(",", "") or None, "cost": get(4).replace(",", "") or None})
        return out


class ComponentsTable(QWidget):
    """What one assembly is made of."""

    def __init__(self, api: ApiClient, item: Optional[dict]) -> None:
        super().__init__()
        from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget

        self.stock_items = [i for i in api.get("/api/items") if i.get("track_stock")
                            and (not item or i["id"] != item["id"])]
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Component", "Quantity", "Cost"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.itemChanged.connect(self.update_cost)
        add = QPushButton("Add component")
        add.clicked.connect(lambda: self.add())
        rem = QPushButton("Remove")
        rem.clicked.connect(self.remove)
        self.cost = QLabel()
        note = QLabel("The stock items that go into one of these. Inventory > Build Assemblies uses them up and "
                      "adds the finished item at their cost.")
        note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        row.addWidget(self.cost)
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        for c in (item or {}).get("components", []):
            self.add(c["component_id"], c["quantity"])
        self.update_cost()

    def add(self, component_id=None, qty="1") -> None:
        from PySide6.QtWidgets import QTableWidgetItem

        r = self.table.rowCount()
        self.table.insertRow(r)
        combo = QComboBox()
        fill_combo(combo, self.stock_items, lambda i: f"{i['code']}  {i['name']}", selected=component_id,
                   blank="Choose…")
        combo.currentIndexChanged.connect(self.update_cost)
        self.table.setCellWidget(r, 0, combo)
        self.table.setItem(r, 1, QTableWidgetItem(f"{to_decimal(qty).normalize():f}"))
        cost = QTableWidgetItem("")
        cost.setFlags(cost.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, 2, cost)
        self.update_cost()

    def remove(self) -> None:
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())
            self.update_cost()

    def update_cost(self, *_a) -> None:
        total = to_decimal(0)
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, 0)
            item = next((i for i in self.stock_items if combo and i["id"] == combo.currentData()), None)
            qty = to_decimal(self.table.item(r, 1).text() if self.table.item(r, 1) else 0)
            c = to_decimal(item.get("average_cost") or item.get("cost") or 0) * qty if item else to_decimal(0)
            if self.table.item(r, 2):
                self.table.item(r, 2).setText(fmt_money(c) if item else "")
            total += c
        self.table.blockSignals(False)
        self.cost.setText(f"Cost of one: <b>{fmt_money(total)}</b>")

    def values(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, 0)
            if combo and combo.currentData():
                out.append({"component_id": combo.currentData(),
                            "quantity": str(to_decimal(self.table.item(r, 1).text()))})
        return out
