"""Supplier types, invoicing a supplier, and offsetting what a supplier owes us
against what we owe them."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, RIGHT, Column, ListPanel, can, date_edit, esc, fill_combo, fmt_date,
                              fmt_money, get_date, money, rich, show_error)


# -- supplier types -----------------------------------------------------------------------------

class VendorTypeDialog(QDialog):
    def __init__(self, api: ApiClient, vt: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.vt, self.saved = api, vt, None
        self.setWindowTitle("Edit supplier type" if vt else "New supplier type")
        self.setMinimumWidth(380)
        self.name = QLineEdit((vt or {}).get("name", ""))
        self.name.setPlaceholderText("For example: Subcontractor")
        self.active = QCheckBox("Active")
        self.active.setChecked((vt or {}).get("is_active", True))
        form = QFormLayout(self)
        form.addRow("Name *", self.name)
        form.addRow("", self.active)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        if vt and not vt.get("suppliers"):
            delete = box.addButton("Delete", QDialogButtonBox.DestructiveRole)
            delete.clicked.connect(self.delete)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self) -> None:
        body = {"name": self.name.text().strip(), "is_active": self.active.isChecked()}
        try:
            self.saved = (self.api.put(f"/api/vendor-types/{self.vt['id']}", body) if self.vt
                          else self.api.post("/api/vendor-types", body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def delete(self) -> None:
        try:
            self.api.delete(f"/api/vendor-types/{self.vt['id']}")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class VendorTypesPanel(ListPanel):
    title = "Supplier Types"
    new_label = "New type"
    new_permission = "lists.edit"

    def columns(self):
        return [Column("Type", lambda r: r["name"], stretch=True),
                Column("Suppliers", lambda r: r["suppliers"], RIGHT)]

    def load(self):
        return self.api.get("/api/vendor-types", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if VendorTypeDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "lists.edit") and VendorTypeDialog(self.api, row, self).exec():
            self.refresh()


def type_combo(api: ApiClient, selected: Optional[int] = None) -> QComboBox:
    combo = QComboBox()
    combo.addItem("(no type)", None)
    for t in api.get("/api/vendor-types", include_inactive=True):
        if t["is_active"] or t["id"] == selected:
            combo.addItem(t["name"], t["id"])
    combo.setCurrentIndex(max(0, combo.findData(selected)))
    return combo


def add_type(parent, api: ApiClient, combo: QComboBox) -> None:
    dlg = VendorTypeDialog(api, None, parent)
    if dlg.exec() and dlg.saved:
        combo.addItem(dlg.saved["name"], dlg.saved["id"])
        combo.setCurrentIndex(combo.count() - 1)


# -- invoicing a supplier -----------------------------------------------------------------------

def customer_for_supplier(parent, api: ApiClient, vendor_id: int) -> Optional[dict]:
    """The supplier's customer record (set up the first time)."""
    try:
        return api.post(f"/api/vendors/{vendor_id}/customer")
    except ApiError as exc:
        show_error(parent, exc)
        return None


class ChooseSupplierDialog(QDialog):
    """Pick the supplier to invoice, or add a new one."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.vendor_id: Optional[int] = None
        self.setWindowTitle("Invoice a supplier")
        self.setMinimumWidth(480)
        self.vendors = api.get("/api/vendors")
        self.combo = QComboBox()
        fill_combo(self.combo, self.vendors, lambda v: v["name"] + (f"  ({v['vendor_type']})" if v.get("vendor_type")
                                                                    else ""), blank="Choose a supplier…")
        new = QPushButton("New supplier…")
        new.setEnabled(can(api, "lists.edit"))
        new.clicked.connect(self.new_supplier)
        row = QHBoxLayout()
        row.addWidget(self.combo, 1)
        row.addWidget(new)
        note = rich(f"<span style='color:{GREY}'>For work you do for a supplier. The first time, the supplier is "
                    "set up as a customer too (same name and details), so the invoice, payments and statements "
                    "work as usual. What they owe you can later be offset against what you owe them.</span>")
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.ok)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Supplier"))
        lay.addLayout(row)
        lay.addWidget(note)
        lay.addWidget(box)

    def new_supplier(self) -> None:
        from client.ui.purchasing import VendorDialog

        dlg = VendorDialog(self.api, None, self)
        if dlg.exec() and dlg.saved:
            self.combo.addItem(dlg.saved["name"], dlg.saved["id"])
            self.combo.setCurrentIndex(self.combo.count() - 1)

    def ok(self) -> None:
        if self.combo.currentData() is None:
            show_error(self, ValueError("Choose a supplier, or add a new one."))
            return
        self.vendor_id = self.combo.currentData()
        self.accept()


def invoice_supplier(parent, api: ApiClient, vendor_id: Optional[int] = None) -> bool:
    """Open a new invoice to a supplier (asking which, if not given)."""
    if vendor_id is None:
        pick = ChooseSupplierDialog(api, parent)
        if not pick.exec():
            return False
        vendor_id = pick.vendor_id
    c = customer_for_supplier(parent, api, vendor_id)
    if c is None:
        return False
    from client.ui.invoice_form import InvoiceDialog

    dlg = InvoiceDialog(api, None, parent, customer_id=c["customer_id"])
    return bool(dlg.exec())


# -- offsetting ---------------------------------------------------------------------------------

class OffsetDialog(QDialog):
    NUM, REF, DATE, BAL, AMT = range(5)

    def __init__(self, api: ApiClient, vendor_id: int, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved: Optional[dict] = None
        self.data = api.get(f"/api/vendors/{vendor_id}/offset-documents")
        self.setWindowTitle(f"Offset - {self.data['vendor_name']}")
        self.resize(900, 560)
        self.date = date_edit()
        self.memo = QLineEdit()
        self.inv = self._table(["Invoice", "", "Date", "They owe", "Offset"], self.data["invoices"])
        self.bill = self._table(["Bill", "Their invoice", "Date", "We owe", "Offset"], self.data["bills"])
        self.status = rich("")
        self.status.setWordWrap(True)
        intro = rich(f"Settle what <b>{esc(self.data['vendor_name'])}</b> owes you against what you owe them, "
                     "without money changing hands. The amounts offset on each side must be the same. Anything left "
                     "stays open to be paid as usual.")
        intro.setWordWrap(True)
        form = QFormLayout()
        row = QHBoxLayout()
        row.addWidget(self.date)
        row.addWidget(QLabel("Memo"))
        row.addWidget(self.memo, 1)
        form.addRow("Date", row)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Record offset", QDialogButtonBox.AcceptRole)
        self.post.setEnabled(can(api, "purchases.post"))
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addLayout(form)
        lay.addWidget(rich("<b>Invoices to this supplier (they owe you)</b>"))
        lay.addWidget(self.inv, 1)
        lay.addWidget(rich("<b>Bills from this supplier (you owe them)</b>"))
        lay.addWidget(self.bill, 1)
        lay.addWidget(self.status)
        lay.addWidget(box)
        self.auto_fill()

    def _table(self, headers, docs) -> QTableWidget:
        t = QTableWidget(len(docs), 5)
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.horizontalHeader().setSectionResizeMode(self.REF, QHeaderView.Stretch)
        for r, d in enumerate(docs):
            for c, text in enumerate((d["number"], d.get("vendor_ref") or "", fmt_date(d["date"]),
                                      fmt_money(d["balance"]), "")):
                it = QTableWidgetItem(text)
                if c >= self.BAL:
                    it.setTextAlignment(RIGHT)
                if c != self.AMT:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(r, c, it)
        t.itemChanged.connect(self.update_status)
        return t

    def auto_fill(self) -> None:
        """Offset as much as both sides allow, oldest first."""
        owe_us = sum((money(d["balance"]) for d in self.data["invoices"]), Decimal("0"))
        we_owe = sum((money(d["balance"]) for d in self.data["bills"]), Decimal("0"))
        amount = min(owe_us, we_owe)
        for table, docs in ((self.inv, self.data["invoices"]), (self.bill, self.data["bills"])):
            left = amount
            table.blockSignals(True)
            for r, d in enumerate(docs):
                part = min(left, money(d["balance"]))
                table.item(r, self.AMT).setText(fmt_money(part, blank_zero=True))
                left -= part
            table.blockSignals(False)
        self.update_status()

    def _amounts(self, table, docs, key) -> list[dict]:
        out = []
        for r, d in enumerate(docs):
            amt = money(table.item(r, self.AMT).text())
            if amt > 0:
                out.append({key: d["id"], "amount": str(amt)})
        return out

    def update_status(self, *_a) -> None:
        a = sum((money(x["amount"]) for x in self._amounts(self.inv, self.data["invoices"], "invoice_id")), Decimal(0))
        b = sum((money(x["amount"]) for x in self._amounts(self.bill, self.data["bills"], "bill_id")), Decimal(0))
        if not self.data["invoices"] or not self.data["bills"]:
            text, colour = ("Nothing to offset: this supplier needs an open invoice from you and an open bill to "
                            "you."), GREY
        elif a == b and a > 0:
            text, colour = f"Offsetting <b>{fmt_money(a)}</b> on each side.", GREEN
        else:
            text, colour = f"Invoices {fmt_money(a)} and bills {fmt_money(b)} must be the same.", RED
        self.status.setText(f"<span style='color:{colour}'>{text}</span>")
        self.post.setEnabled(a == b and a > 0 and can(self.api, "purchases.post"))

    def save(self) -> None:
        body = {"offset_date": get_date(self.date).isoformat(), "memo": self.memo.text().strip() or None,
                "invoices": self._amounts(self.inv, self.data["invoices"], "invoice_id"),
                "bills": self._amounts(self.bill, self.data["bills"], "bill_id")}
        try:
            self.saved = self.api.post(f"/api/vendors/{self.data['vendor_id']}/offsets", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class OffsetsPanel(ListPanel):
    title = "Offsets"
    new_label = "New offset…"
    new_permission = "purchases.post"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["offset_date"])),
                Column("Supplier", lambda r: r["vendor_name"], stretch=True),
                Column("Invoices and bills", lambda r: ", ".join(l["number"] for l in r["lines"])),
                Column("Amount", lambda r: fmt_money(r["amount"]), RIGHT),
                Column("Status", lambda r: r["status"].capitalize())]

    def load(self):
        return self.api.get("/api/offsets")

    def on_new(self):
        pick = ChooseSupplierDialog(self.api, self)
        pick.setWindowTitle("Offset - choose the supplier")
        if pick.exec() and OffsetDialog(self.api, pick.vendor_id, self).exec():
            self.refresh()

    def on_edit(self, row):
        if row["status"] != "posted" or not can(self.api, "purchases.post"):
            return
        reason, ok = QInputDialog.getText(self, "Void offset", f"Void {row['number']}? The invoices and bills "
                                                               "become open again.\n\nReason:")
        if ok:
            try:
                self.api.post(f"/api/offsets/{row['id']}/void", {"reason": reason})
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()
