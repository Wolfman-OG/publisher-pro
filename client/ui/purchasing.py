"""Stage 8 screens (payables): suppliers, purchase orders, bills, paying bills,
expenses and cheques, unpaid bills."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.stock_columns import StockColumnsMixin
from client.ui.common import (
    GREEN,
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    account_label,
    can,
    confirm,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    fmt_qty,
    get_date,
    money,
    set_date,
    show_error,
    tax_label,
    to_decimal,
    AMBER,
    BLUE,
)
from client.ui.lines_editor import short_tax_label

METHODS = [("cheque", "Cheque"), ("bank_transfer", "Bank transfer"), ("cash", "Cash"), ("card", "Card"),
           ("other", "Other")]
STATUS_COLOURS = {"open": BLUE, "partial": AMBER, "closed": GREEN, "cancelled": GREY, "paid": GREEN,
                  "posted": GREEN, "void": RED}


def purchase_accounts(accounts: list[dict]) -> list[dict]:
    return [a for a in accounts if a["is_active"] and a["subtype"] not in
            ("bank", "cash", "accounts_receivable", "accounts_payable")]


def money_accounts(accounts: list[dict]) -> list[dict]:
    return [a for a in accounts if a["is_active"] and (a["subtype"] in ("bank", "cash")
                                                       or "card" in a["name"].lower())]


# -- line grid -------------------------------------------------------------------------------

class PurchaseLines(QWidget, StockColumnsMixin):
    """Item, account, description, quantity, cost, GCT, amount."""

    ITEM, ACCOUNT, DESC, QTY, PRICE, TAX, AMOUNT, JOB, UNIT, LOTS = range(10)
    ITEM_COL, DESC_COL, QTY_COL, PRICE_COL, UNIT_COL, LOTS_COL = ITEM, DESC, QTY, PRICE, UNIT, LOTS
    UNIT_PRICE_KEY = "cost"
    changed = Signal()

    def __init__(self, items: list[dict], accounts: list[dict], tax_codes: list[dict], read_only: bool = False,
                 parent=None, jobs: Optional[list[dict]] = None) -> None:
        super().__init__(parent)
        self.jobs = [j for j in (jobs or []) if j.get("status") != "closed"]
        self.items = items
        self.items_by_id = {i["id"]: i for i in items}
        self.accounts = purchase_accounts(accounts)
        self.cost_of_sales = next((a["id"] for a in accounts if a.get("system_key") == "cost_of_sales"), None)
        self.tax_codes = tax_codes
        self.rates = {t["id"]: to_decimal(t.get("current_rate")) for t in tax_codes}
        self.standard = next((t["id"] for t in tax_codes if t["code"] == "S"), None)
        self.vendor: Optional[dict] = None
        self.read_only = read_only
        self._loading = False
        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(["Item", "Account", "Description", "Qty", "Cost", _w("GCT"), "Amount", "Job",
                                              "Unit", "Lot / serial nos."])
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        for c in (self.ITEM, self.ACCOUNT, self.TAX, self.JOB):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(self.DESC, QHeaderView.Stretch)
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

    def base_price(self, item: dict):
        return item.get("cost") or 0

    def set_vendor(self, vendor: Optional[dict]) -> None:
        self.vendor = vendor
        if vendor:
            for r in range(self.table.rowCount()):
                acc: QComboBox = self.table.cellWidget(r, self.ACCOUNT)
                if acc.currentData() is None and vendor.get("default_account_id"):
                    acc.setCurrentIndex(acc.findData(vendor["default_account_id"]))
                if vendor.get("tax_code_id"):
                    tax: QComboBox = self.table.cellWidget(r, self.TAX)
                    tax.setCurrentIndex(tax.findData(vendor["tax_code_id"]))

    def add_line(self, item_id=None, account_id=None, description="", quantity="1", unit_price=None,
                 tax_code_id=None, job_id=None, unit_id=None, lots: str = "") -> int:
        self._loading = True
        r = self.table.rowCount()
        self.table.insertRow(r)
        item_box = QComboBox()
        fill_combo(item_box, self.items, lambda i: i["code"], selected=item_id, blank="(none)")
        item_box.currentIndexChanged.connect(lambda _i, box=item_box: self._item_picked(box))
        acc_box = QComboBox()
        fill_combo(acc_box, self.accounts, account_label,
                   selected=account_id or (self.vendor or {}).get("default_account_id"), blank="Choose…")
        acc_box.setMinimumWidth(190)
        tax_box = QComboBox()
        fill_combo(tax_box, self.tax_codes, short_tax_label,
                   selected=tax_code_id or (self.vendor or {}).get("tax_code_id") or self.standard)
        tax_box.currentIndexChanged.connect(self.update_totals)
        job_box = QComboBox()
        job_rows = self.jobs + ([{"id": job_id, "name": "(closed job)", "customer_name": ""}]
                                if job_id and job_id not in {j["id"] for j in self.jobs} else [])
        fill_combo(job_box, job_rows, lambda j: f"{j['name']} ({j.get('customer_name', '')})".replace(" ()", ""),
                   selected=job_id, blank="(no job)")
        for col, w in ((self.ITEM, item_box), (self.ACCOUNT, acc_box), (self.TAX, tax_box), (self.JOB, job_box)):
            w.setEnabled(not self.read_only)
            self.table.setCellWidget(r, col, w)
        item = self.items_by_id.get(item_id)
        if unit_price is None and item:
            unit_price = item.get("cost") or 0
        for col, text in {self.DESC: description or (item["name"] if item else ""), self.QTY: fmt_qty(quantity),
                          self.PRICE: fmt_money(unit_price or 0), self.AMOUNT: ""}.items():
            cell = QTableWidgetItem(text)
            if col in (self.QTY, self.PRICE, self.AMOUNT):
                cell.setTextAlignment(RIGHT)
            if self.read_only or col == self.AMOUNT:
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

    def _item_picked(self, box: QComboBox) -> None:
        r = next((i for i in range(self.table.rowCount()) if self.table.cellWidget(i, self.ITEM) is box), -1)
        item = self.items_by_id.get(box.currentData())
        if r < 0 or item is None:
            return
        self._loading = True
        self.refresh_stock_cells(r, item)
        self.table.item(r, self.DESC).setText(item["name"])
        self.table.item(r, self.PRICE).setText(fmt_money(item.get("cost") or 0))
        acc: QComboBox = self.table.cellWidget(r, self.ACCOUNT)
        acc.setCurrentIndex(max(0, acc.findData(item.get("expense_account_id") or self.cost_of_sales)))
        tax: QComboBox = self.table.cellWidget(r, self.TAX)
        tax.setCurrentIndex(tax.findData((self.vendor or {}).get("tax_code_id") or item["tax_code_id"]))
        self._loading = False
        self.update_totals()

    def _cell_changed(self, cell) -> None:
        if not self._loading and cell.column() in (self.QTY, self.PRICE):
            self.update_totals()

    def lines(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            desc = self.table.item(r, self.DESC).text().strip()
            item_id = self.table.cellWidget(r, self.ITEM).currentData()
            price = to_decimal(self.table.item(r, self.PRICE).text())
            if not desc and item_id is None and price == 0:
                continue
            out.append({"item_id": item_id, "account_id": self.table.cellWidget(r, self.ACCOUNT).currentData(),
                        "description": desc, "quantity": str(to_decimal(self.table.item(r, self.QTY).text())),
                        "unit_price": str(price), "tax_code_id": self.table.cellWidget(r, self.TAX).currentData(),
                        "job_id": self.table.cellWidget(r, self.JOB).currentData(), **self.stock_values(r)})
        return out

    def update_totals(self, *_args) -> None:
        if self._loading:
            return
        sub = tax = Decimal("0")
        self._loading = True
        for r in range(self.table.rowCount()):
            if self.table.item(r, self.QTY) is None:
                continue
            amount = money(to_decimal(self.table.item(r, self.QTY).text()) *
                           to_decimal(self.table.item(r, self.PRICE).text()))
            self.table.item(r, self.AMOUNT).setText(fmt_money(amount))
            sub += amount
            tax += money(amount * self.rates.get(self.table.cellWidget(r, self.TAX).currentData(), Decimal("0")) / 100)
        self._loading = False
        self.total_value = sub + tax
        self.totals.setText(f"Subtotal <b>{fmt_money(sub)}</b> &nbsp; {_w('GCT')} <b>{fmt_money(tax)}</b> &nbsp; "
                            f"Total <b>{fmt_money(sub + tax)}</b>")
        self.changed.emit()


# -- suppliers ---------------------------------------------------------------------------------

class VendorDialog(QDialog):
    def __init__(self, api: ApiClient, vendor: Optional[dict] = None, parent=None, name: str = "") -> None:
        super().__init__(parent)
        self.api = api
        self.vendor = vendor
        self.saved: Optional[dict] = None
        self.setWindowTitle("Edit supplier" if vendor else "New supplier")
        self.setMinimumWidth(480)
        v = vendor or {}
        self.name = QLineEdit(v.get("name", name))
        self.print_name = QLineEdit(v.get("print_name") or "")
        self.print_name.setPlaceholderText("Name to print on cheques, if different")
        self.contact = QLineEdit(v.get("contact_name") or "")
        self.email = QLineEdit(v.get("email") or "")
        self.phone = QLineEdit(v.get("phone") or "")
        self.address = QPlainTextEdit(v.get("address") or "")
        self.address.setFixedHeight(60)
        self.trn = QLineEdit(v.get("trn") or "")
        self.trn.setPlaceholderText("123-456-789 (optional)")
        self.terms = QSpinBox()
        self.terms.setRange(0, 365)
        self.terms.setSuffix(" days")
        self.terms.setValue(v.get("terms_days", 30))
        self.account = QComboBox()
        fill_combo(self.account, purchase_accounts(api.get("/api/accounts")), account_label,
                   selected=v.get("default_account_id"), blank="(choose on each bill)")
        self.tax = QComboBox()
        fill_combo(self.tax, api.get("/api/tax-codes"), tax_label, selected=v.get("tax_code_id"),
                   blank="Use each line's tax code")
        self.notes = QPlainTextEdit(v.get("notes") or "")
        self.notes.setFixedHeight(50)
        self.active = QCheckBox("Active")
        self.active.setChecked(v.get("is_active", True))
        from client.ui.currency import currency_combo

        self.currency = currency_combo(api, v.get("currency"))
        from client.ui.suppliers import add_type, type_combo

        self.vtype = type_combo(api, v.get("vendor_type_id"))
        new_type = QPushButton("New type…")
        new_type.setEnabled(can(api, "lists.edit"))
        new_type.clicked.connect(lambda: add_type(self, api, self.vtype))
        type_row = QHBoxLayout()
        type_row.addWidget(self.vtype, 1)
        type_row.addWidget(new_type)
        form = QFormLayout()
        for label, w in (("Name *", self.name), ("Cheque name", self.print_name), ("Contact person", self.contact),
                         ("Email", self.email), ("Phone", self.phone), ("Address", self.address), (_w("TRN"), self.trn),
                         ("Payment terms", self.terms), ("Usual account", self.account), ("Tax code", self.tax),
                         ("Currency", self.currency), ("Notes", self.notes)):
            form.addRow(label, w)
        from client.ui.custom_fields import CustomFieldsEditor

        form.insertRow(1, "Supplier type", type_row)
        self.custom = CustomFieldsEditor(api, "vendor", form, v.get("custom"))
        form.addRow("", self.active)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        if vendor:
            from client.ui.attachments import attachments_button

            box.addButton(attachments_button(api, "vendor", vendor["id"], vendor["name"], self),
                          QDialogButtonBox.ResetRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(box)

    def save(self) -> None:
        def opt(t: str):
            return t.strip() or None

        body = {"name": self.name.text().strip(), "print_name": opt(self.print_name.text()),
                "contact_name": opt(self.contact.text()), "email": opt(self.email.text()),
                "phone": opt(self.phone.text()), "address": opt(self.address.toPlainText()),
                "trn": opt(self.trn.text()), "terms_days": self.terms.value(),
                "default_account_id": self.account.currentData(), "tax_code_id": self.tax.currentData(),
                "currency": self.currency.currentData(), "vendor_type_id": self.vtype.currentData(),
                "notes": opt(self.notes.toPlainText()), "custom": self.custom.values(),
                "is_active": self.active.isChecked()}
        try:
            self.saved = (self.api.put(f"/api/vendors/{self.vendor['id']}", body) if self.vendor
                          else self.api.post("/api/vendors", body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class VendorsPanel(ListPanel):
    title = "Suppliers"
    new_label = "New supplier"
    new_permission = "lists.edit"

    def columns(self):
        return [Column("Name", lambda r: r["name"], stretch=True), Column("Type", lambda r: r.get("vendor_type") or ""),
                Column("Contact", lambda r: r.get("contact_name") or ""),
                Column("Phone", lambda r: r.get("phone") or ""), Column("Currency", lambda r: r.get("currency") or ""),
                Column("We owe (own currency)", lambda r: fmt_money(r.get("foreign_balance"), blank_zero=True)
                       if r.get("currency") else "", RIGHT),
                Column("We owe", lambda r: fmt_money(r["balance"], blank_zero=True), RIGHT),
                Column("They owe us", lambda r: fmt_money(r.get("owes_us"), blank_zero=True), RIGHT)]

    def add_filters(self, layout):
        self.type_filter = QComboBox()
        self.type_filter.addItem("All types", None)
        try:
            for t in self.api.get("/api/vendor-types"):
                self.type_filter.addItem(t["name"], t["id"])
        except ApiError:
            pass
        self.type_filter.addItem("(no type)", 0)
        self.type_filter.currentIndexChanged.connect(self.refresh)
        self.group = QCheckBox("Group by type")
        self.group.toggled.connect(self.apply_filter)
        layout.addWidget(QLabel("Type"))
        layout.addWidget(self.type_filter)
        layout.addWidget(self.group)

    def load(self):
        return self.api.get("/api/vendors", include_inactive=self.show_inactive.isChecked() or None,
                            vendor_type_id=self.type_filter.currentData())

    def apply_filter(self, *_a):
        grouped = getattr(self, "group", None) is not None and self.group.isChecked()
        if grouped:
            self.rows.sort(key=lambda r: ((r.get("vendor_type") or "~").lower(), r["name"].lower()))
        else:
            self.rows.sort(key=lambda r: r["name"].lower())
        super().apply_filter()
        self.table.clearSpans()
        if not grouped:
            return
        from PySide6.QtGui import QFont

        r, last = 0, object()
        while r < self.table.rowCount():
            item = self.table.item(r, 0)
            row = item.data(Qt.UserRole) if item else None
            if row is not None and row.get("vendor_type") != last:
                last = row.get("vendor_type")
                self.table.insertRow(r)
                head = QTableWidgetItem(last or "No type")
                f = QFont()
                f.setBold(True)
                head.setFont(f)
                self.table.setItem(r, 0, head)
                self.table.setSpan(r, 0, 1, self.table.columnCount())
                r += 1
            r += 1

    def summary(self, rows):
        owe = sum((money(r['balance']) for r in rows), Decimal('0'))
        owed = sum((money(r.get('owes_us') or 0) for r in rows), Decimal('0'))
        return f"{len(rows)} shown · we owe {fmt_money(owe)}" + (f" · they owe us {fmt_money(owed)}" if owed else "")

    def add_buttons(self, layout):
        bill = QPushButton("Enter bill…")
        bill.setEnabled(can(self.api, "purchases.post"))
        bill.clicked.connect(self.enter_bill)
        pay = QPushButton("Pay bills…")
        pay.setEnabled(can(self.api, "purchases.post"))
        pay.clicked.connect(self.pay)
        layout.addWidget(bill)
        layout.addWidget(pay)
        inv = QPushButton("Invoice supplier…")
        inv.setEnabled(can(self.api, "invoices.post"))
        inv.clicked.connect(self.invoice)
        off = QPushButton("Offset…")
        off.setEnabled(can(self.api, "purchases.post"))
        off.clicked.connect(self.offset)
        layout.addWidget(inv)
        layout.addWidget(off)

    def invoice(self):
        from client.ui.suppliers import invoice_supplier

        row = self.selected()
        if invoice_supplier(self, self.api, row["id"] if row else None):
            self.refresh()

    def offset(self):
        from client.ui.suppliers import ChooseSupplierDialog, OffsetDialog

        row = self.selected()
        vid = row["id"] if row else None
        if vid is None:
            pick = ChooseSupplierDialog(self.api, self)
            pick.setWindowTitle("Offset - choose the supplier")
            if not pick.exec():
                return
            vid = pick.vendor_id
        if OffsetDialog(self.api, vid, self).exec():
            self.refresh()

    def on_new(self):
        if VendorDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "lists.edit") and VendorDialog(self.api, row, self).exec():
            self.refresh()

    def enter_bill(self):
        row = self.selected()
        dlg = BillDialog(self.api, None, self, vendor_id=row["id"] if row else None)
        if dlg.exec():
            self.refresh()

    def pay(self):
        row = self.selected()
        if PayBillsDialog(self.api, row["id"] if row else None, parent=self).exec():
            self.refresh()


# -- shared purchase document dialog ------------------------------------------------------------------

class PurchaseDocDialog(QDialog):
    has_rate = False  # bills and expenses can be in another currency
    word = ""
    endpoint = ""
    date_key = ""
    vendor_required = True
    printable = False
    attach_type = ""

    def __init__(self, api: ApiClient, doc: Optional[dict] = None, parent=None, vendor_id: Optional[int] = None) -> None:
        super().__init__(parent)
        self.api = api
        self.doc = doc
        self.saved: Optional[dict] = None
        self.changed = False
        self.bill: Optional[dict] = None
        self.editable = self.can_edit(doc)
        self.setWindowTitle(f"{self.word} {doc['number']}" if doc else f"New {self.word.lower()}")
        self.resize(1000, 620)
        accounts = api.get("/api/accounts")
        self.accounts = accounts
        self.vendors = api.get("/api/vendors")
        self.vendor = QComboBox()
        fill_combo(self.vendor, self.vendors, lambda v: v["name"],
                   selected=(doc or {}).get("vendor_id") or vendor_id,
                   blank="Choose a supplier…" if self.vendor_required else "(not a saved supplier)")
        self.vendor.currentIndexChanged.connect(self._vendor_changed)
        new_vendor = QPushButton("New…")
        new_vendor.setVisible(self.editable and can(api, "lists.edit"))
        new_vendor.clicked.connect(self._new_vendor)
        vrow = QHBoxLayout()
        vrow.addWidget(self.vendor, 1)
        vrow.addWidget(new_vendor)
        self.date = date_edit()
        self.memo = QLineEdit()
        self.form = QFormLayout()
        self.form.addRow("Supplier *" if self.vendor_required else "Supplier", vrow)
        self.top_row = QHBoxLayout()
        self.top_row.addWidget(QLabel("Date"))
        self.top_row.addWidget(self.date)
        self.warehouse = None
        if self.has_rate:  # bills and expenses bring stock into a warehouse
            from client.ui.inventory2 import warehouse_combo

            self.warehouse = warehouse_combo(api, (doc or {}).get("warehouse_id"))
            if self.warehouse.count() > 1:
                self.top_row.addWidget(QLabel("Into"))
                self.top_row.addWidget(self.warehouse)
        self.extra_fields()
        self.top_row.addStretch(1)
        self.form.addRow(self.top_row)
        self.form.addRow("Memo", self.memo)
        self.lines = PurchaseLines(api.get("/api/items"), accounts, api.get("/api/tax-codes"),
                                   read_only=not self.editable, jobs=api.get("/api/jobs"))
        if self.has_rate:
            from client.ui.currency import RateRow

            self.rate_row = RateRow(api, lambda: getattr(self.lines, "total_value", 0), editable=self.editable)
            self.form.addRow("", self.rate_row)
            self.lines.changed.connect(self.rate_row.refresh)
            self.date.dateChanged.connect(lambda *_: self.rate_row.set_date(get_date(self.date)))
        self.status = QLabel()
        self.status.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        if doc:
            from client.ui.attachments import attachments_button

            buttons.addWidget(attachments_button(api, self.attach_type, doc["id"], f"{self.word} {doc['number']}", self))
            if self.printable:
                view = QPushButton("View / Print")
                view.clicked.connect(self.view)
                buttons.addWidget(view)
                email_type = {"sales_receipt": "sales_receipt", "credit_note": "credit_note",
                              "purchase_order": "purchase_order"}.get(self.attach_type)
                if email_type and doc.get("status") != "void":
                    from client.ui.online import email_button

                    buttons.addWidget(email_button(api, email_type, doc["id"], self))
            self.add_buttons(buttons)
        if self.editable:
            save = QPushButton(self.save_label())
            save.setDefault(True)
            save.clicked.connect(self.save)
            buttons.addWidget(save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(self.lines, 1)
        layout.addLayout(buttons)
        if doc:
            set_date(self.date, doc[self.date_key])
            self.memo.setText(doc.get("memo") or "")
            for l in doc["lines"]:
                self.lines.add_line(l["item_id"], l["account_id"], l["description"], l["quantity"], l["unit_price"],
                                    l["tax_code_id"], l.get("job_id"), unit_id=l.get("unit_id"))
            self.load_extra(doc)
            if self.has_rate:
                self.rate_row.set_currency(doc.get("currency"), get_date(self.date), doc.get("exchange_rate"))
            self.show_status(doc)
            if not self.editable:
                for kind in (QComboBox, QLineEdit, QCheckBox):
                    for w in self.findChildren(kind):
                        if not self.lines.isAncestorOf(w):
                            w.setEnabled(False)
                self.date.setEnabled(False)
        else:
            self._vendor_changed()
            for _ in range(3):
                self.lines.add_line()

    # hooks
    def can_edit(self, doc):
        return doc is None

    def save_label(self):
        return "Save and post"

    def extra_fields(self):
        pass

    def extra_body(self) -> dict:
        return {}

    def load_extra(self, doc):
        pass

    def add_buttons(self, layout):
        pass

    def vendor_changed(self, vendor: Optional[dict]):
        pass

    def doc_currency(self) -> Optional[str]:
        v = self._vendor()
        return v.get("currency") if v else None

    def update_currency(self, *_a) -> None:
        if self.has_rate and hasattr(self, "rate_row") and self.doc is None:
            self.rate_row.set_currency(self.doc_currency(), get_date(self.date))

    def show_status(self, doc):
        colour = STATUS_COLOURS.get(doc["status"], GREY)
        self.status.setText(f"<b style='color:{colour}'>{doc['status'].upper()}</b> &nbsp; Total {fmt_money(doc['total'])}")

    # -------------------------------------------------------------------------------------------
    def _vendor(self) -> Optional[dict]:
        return next((v for v in self.vendors if v["id"] == self.vendor.currentData()), None)

    def _vendor_changed(self, *_a) -> None:
        v = self._vendor()
        self.lines.set_vendor(v)
        self.vendor_changed(v)
        self.update_currency()

    def _new_vendor(self) -> None:
        dlg = VendorDialog(self.api, None, self)
        if dlg.exec() and dlg.saved:
            self.vendors.append(dlg.saved)
            self.vendor.addItem(dlg.saved["name"], dlg.saved["id"])
            self.vendor.setCurrentIndex(self.vendor.count() - 1)

    def body(self) -> dict:
        body = {"vendor_id": self.vendor.currentData(), self.date_key: get_date(self.date).isoformat(),
                "memo": self.memo.text().strip() or None, "lines": self.lines.lines()}
        body.update(self.extra_body())
        if self.has_rate:
            body.update(self.rate_row.body())
            body["warehouse_id"] = self.warehouse.currentData() if self.warehouse is not None else None
        return body

    def validate(self, body) -> Optional[str]:
        if self.vendor_required and body["vendor_id"] is None:
            return "Choose a supplier."
        if not body["lines"]:
            return "Add at least one line."
        missing = [str(i + 1) for i, l in enumerate(body["lines"]) if l["account_id"] is None and l["item_id"] is None]
        if missing:
            return f"Choose the account for line {', '.join(missing)}."
        return None

    def save(self) -> None:
        body = self.body()
        problem = self.validate(body)
        if problem:
            show_error(self, ValueError(problem))
            return
        try:
            self.saved = (self.api.put(f"{self.endpoint}/{self.doc['id']}", body) if self.doc
                          else self.api.post(self.endpoint, body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.changed = True
        self.after_save()
        self.accept()

    def after_save(self) -> None:
        pass

    def view(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, f"{self.endpoint}/{self.doc['id']}/pdf", f"{self.word} {self.doc['number']}",
                 f"{self.doc['number']}.pdf")

    def void(self) -> None:
        reason, ok = QInputDialog.getText(self, f"Void {self.word.lower()}",
                                          f"Void {self.word.lower()} {self.doc['number']}? Its posting is cancelled."
                                          "\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"{self.endpoint}/{self.doc['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
            return
        self.changed = True
        self.accept()


# -- purchase orders --------------------------------------------------------------------------------------

class PurchaseOrderDialog(PurchaseDocDialog):
    word = "Purchase order"
    attach_type = "purchase_order"
    endpoint = "/api/purchase-orders"
    date_key = "order_date"
    printable = True

    def can_edit(self, doc):
        return doc is None or (doc["status"] == "open" and can(self.api, "purchases.post")
                               and not any(to_decimal(l.get("quantity_billed")) for l in doc["lines"]))

    def save_label(self):
        return "Save"

    def extra_fields(self):
        self.has_expected = QCheckBox("Needed by")
        self.expected = date_edit(date.today() + timedelta(days=7))
        self.expected.setEnabled(False)
        self.has_expected.toggled.connect(self.expected.setEnabled)
        self.reference = QLineEdit()
        self.ship_to = QLineEdit()
        self.ship_to.setPlaceholderText("Deliver to (leave blank for our address)")
        for w in (self.has_expected, self.expected, QLabel("Reference"), self.reference):
            self.top_row.addWidget(w)
        self.form.addRow("Deliver to", self.ship_to)

    def extra_body(self):
        return {"expected_date": get_date(self.expected).isoformat() if self.has_expected.isChecked() else None,
                "reference": self.reference.text().strip() or None, "ship_to": self.ship_to.text().strip() or None}

    def load_extra(self, doc):
        if doc.get("expected_date"):
            self.has_expected.setChecked(True)
            set_date(self.expected, doc["expected_date"])
        self.reference.setText(doc.get("reference") or "")
        self.ship_to.setText(doc.get("ship_to") or "")

    def show_status(self, doc):
        super().show_status(doc)
        self.status.setText(self.status.text() + " &nbsp; Orders don't post to the accounts until billed.")

    def add_buttons(self, layout):
        if self.doc["status"] in ("open", "partial"):
            bill = QPushButton("Create bill…")
            bill.setEnabled(can(self.api, "purchases.post"))
            bill.clicked.connect(self.make_bill)
            cancel = QPushButton("Cancel order")
            cancel.setEnabled(can(self.api, "purchases.post"))
            cancel.clicked.connect(self.cancel_order)
            layout.addWidget(bill)
            layout.addWidget(cancel)

    def make_bill(self):
        dlg = BillFromOrderDialog(self.api, self.doc, self)
        if dlg.exec():
            self.bill = dlg.bill
            self.changed = True
            self.accept()

    def cancel_order(self):
        if not confirm(self, "Cancel order", f"Cancel purchase order {self.doc['number']}?"):
            return
        try:
            self.api.post(f"{self.endpoint}/{self.doc['id']}/cancel")
        except ApiError as exc:
            show_error(self, exc, "Could not cancel")
            return
        self.changed = True
        self.accept()


class BillFromOrderDialog(QDialog):
    DESC, ORDERED, DONE, LEFT, NOW = range(5)

    def __init__(self, api: ApiClient, order: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.order = order
        self.bill: Optional[dict] = None
        self.setWindowTitle(f"Bill purchase order {order['number']}")
        self.resize(760, 420)
        self.rows = api.get(f"/api/purchase-orders/{order['id']}/remaining")
        self.date = date_edit()
        self.vendor_ref = QLineEdit()
        self.vendor_ref.setPlaceholderText("The supplier's invoice number")
        self.table = QTableWidget(len(self.rows), 5)
        self.table.setHorizontalHeaderLabels(["Description", "Ordered", "Already billed", "Left", "Bill now"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(self.DESC, QHeaderView.Stretch)
        for r, row in enumerate(self.rows):
            for c, text in enumerate((row["description"], fmt_qty(row["quantity"]), fmt_qty(row["billed"]),
                                      fmt_qty(row["remaining"]), fmt_qty(row["remaining"]))):
                cell = QTableWidgetItem(text)
                if c:
                    cell.setTextAlignment(RIGHT)
                if c != self.NOW:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, cell)
        form = QFormLayout()
        form.addRow("Bill date", self.date)
        form.addRow("Supplier's invoice no.", self.vendor_ref)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        ok = box.addButton("Enter bill", QDialogButtonBox.AcceptRole)
        ok.setDefault(True)
        box.accepted.connect(self.create)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("What arrived (change 'Bill now' if only part of the order came):"))
        layout.addWidget(self.table, 1)
        layout.addWidget(box)

    def create(self) -> None:
        body = {"purchase_order_id": self.order["id"], "bill_date": get_date(self.date).isoformat(),
                "vendor_ref": self.vendor_ref.text().strip() or None,
                "lines": [{"line_id": row["line_id"], "quantity": str(to_decimal(self.table.item(r, self.NOW).text()))}
                          for r, row in enumerate(self.rows)]}
        try:
            self.bill = self.api.post("/api/bills/from-order", body)
        except ApiError as exc:
            show_error(self, exc, "Could not enter the bill")
            return
        self.accept()


# -- bills ---------------------------------------------------------------------------------------------------

class BillDialog(PurchaseDocDialog):
    has_rate = True
    word = "Bill"
    attach_type = "bill"
    endpoint = "/api/bills"
    date_key = "bill_date"

    def extra_fields(self):
        self.vendor_ref = QLineEdit()
        self.vendor_ref.setPlaceholderText("Their invoice no.")
        self.due = date_edit()
        self.due_auto = True
        self.due.dateChanged.connect(lambda *_: setattr(self, "due_auto", False))
        self.date.dateChanged.connect(self._set_due)
        for w in (QLabel("Due"), self.due, QLabel("Supplier's invoice no."), self.vendor_ref):
            self.top_row.addWidget(w)

    def vendor_changed(self, vendor):
        self.due_auto = True
        self._set_due()

    def _set_due(self, *_a):
        if self.doc or not self.due_auto:
            return
        v = self._vendor()
        self.due.blockSignals(True)
        set_date(self.due, get_date(self.date) + timedelta(days=v["terms_days"] if v else 30))
        self.due.blockSignals(False)

    def extra_body(self):
        return {"vendor_ref": self.vendor_ref.text().strip() or None, "due_date": get_date(self.due).isoformat()}

    def load_extra(self, doc):
        self.vendor_ref.setText(doc.get("vendor_ref") or "")
        set_date(self.due, doc["due_date"])

    def show_status(self, doc):
        colour = STATUS_COLOURS.get(doc["status"], GREY)
        cur = f"{doc['currency']} " if doc.get("currency") else ""
        parts = [f"<b style='color:{colour}'>{doc['status'].upper()}</b>", f"Total {cur}{fmt_money(doc['total'])}",
                 f"Paid {cur}{fmt_money(doc['amount_paid'])}", f"<b>Left to pay {cur}{fmt_money(doc['balance'])}</b>"]
        if cur:
            parts.append(f"booked at {fmt_money(doc['home_total'])} in the home currency")
        if doc.get("purchase_order_number"):
            parts.append(f"from {esc(doc['purchase_order_number'])}")
        if doc.get("payments"):
            parts.append("paid by " + ", ".join(
                (f"cheque {esc(p['cheque_number'])}" if p.get("cheque_number") else esc(p["number"]))
                + f" ({fmt_money(p['amount'])})" for p in doc["payments"]))
        self.status.setText(" &nbsp; ".join(parts))

    def add_buttons(self, layout):
        if self.doc["status"] == "open" and can(self.api, "purchases.post"):
            pay = QPushButton("Pay bill…")
            pay.clicked.connect(self.pay)
            layout.addWidget(pay)
        if self.doc["status"] != "void" and can(self.api, "purchases.post"):
            void = QPushButton("Void…")
            void.clicked.connect(self.void)
            layout.addWidget(void)

    def pay(self):
        if PayBillsDialog(self.api, self.doc["vendor_id"], bill_id=self.doc["id"], parent=self).exec():
            self.changed = True
            self.accept()


# -- paying bills ----------------------------------------------------------------------------------------------

def print_cheque(parent, api, kind: str, doc: dict) -> None:
    from client.ui.pdf_viewer import show_pdf

    show_pdf(parent, api, f"/api/cheques/{kind}/{doc['id']}/pdf", f"Cheque {doc['cheque_number']}",
             f"Cheque {doc['cheque_number']}.pdf")


class PaymentFields:
    """Method, paid-from account and cheque number, shared by Pay Bills and expenses."""

    def build_payment_fields(self, api: ApiClient, accounts: list[dict]) -> QHBoxLayout:
        self.method = QComboBox()
        for key, label in METHODS:
            self.method.addItem(label, key)
        self.money_accounts = money_accounts(accounts)
        self.pay_from = QComboBox()
        fill_combo(self.pay_from, self.money_accounts, account_label)
        self.cheque_no = QLineEdit()
        self.cheque_no.setMaximumWidth(90)
        self.cheque_label = QLabel("Cheque no.")
        self.method.currentIndexChanged.connect(self._method_changed)
        self.pay_from.currentIndexChanged.connect(self._suggest_cheque)
        row = QHBoxLayout()
        for w in (self.method, QLabel("Paid from"), self.pay_from, self.cheque_label, self.cheque_no):
            row.addWidget(w)
        self._method_changed()
        return row

    def _method_changed(self, *_a) -> None:
        want = "cash" if self.method.currentData() == "cash" else "bank"
        acc = next((a for a in self.money_accounts if a.get("system_key") == want), None)
        if acc and self.method.currentData() != "card":
            self.pay_from.setCurrentIndex(self.pay_from.findData(acc["id"]))
        cheque = self.method.currentData() == "cheque"
        self.cheque_label.setVisible(cheque)
        self.cheque_no.setVisible(cheque)
        self._suggest_cheque()

    def _suggest_cheque(self, *_a) -> None:
        if self.method.currentData() != "cheque" or self.pay_from.currentData() is None:
            return
        try:
            self.cheque_no.setText(self.api.get("/api/cheques/next-number",
                                                account_id=self.pay_from.currentData())["next_number"])
        except ApiError:
            self.cheque_no.clear()

    def payment_body(self) -> dict:
        return {"method": self.method.currentData(), "account_id": self.pay_from.currentData(),
                "cheque_number": self.cheque_no.text().strip() or None if self.method.currentData() == "cheque" else None}


class PayBillsDialog(QDialog, PaymentFields):
    NUM, REF, DUE, BAL, PAY = range(5)

    def __init__(self, api: ApiClient, vendor_id: Optional[int] = None, bill_id: Optional[int] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.focus_bill = bill_id
        self.saved: Optional[dict] = None
        self.bills: list[dict] = []
        self.setWindowTitle("Pay bills")
        self.resize(860, 520)
        self.vendor = QComboBox()
        fill_combo(self.vendor, api.get("/api/vendors"), lambda v: f"{v['name']}  (owe {fmt_money(v['balance'])})",
                   selected=vendor_id, blank="Choose a supplier…")
        self.vendor.currentIndexChanged.connect(self.load_bills)
        self.date = date_edit()
        self.memo = QLineEdit()
        form = QFormLayout()
        form.addRow("Supplier *", self.vendor)
        row = QHBoxLayout()
        row.addWidget(self.date)
        row.addLayout(self.build_payment_fields(api, api.get("/api/accounts")))
        row.addStretch(1)
        form.addRow("Date", row)
        from client.ui.currency import RateRow

        self.rate_row = RateRow(api, self._paying)
        form.addRow("", self.rate_row)
        self.date.dateChanged.connect(lambda *_: self.rate_row.set_date(get_date(self.date)))
        form.addRow("Memo", self.memo)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Bill", "Their invoice", "Due", "Left to pay", "Pay"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(self.REF, QHeaderView.Stretch)
        self.table.itemChanged.connect(self.update_total)
        self.total = QLabel()
        pay_all = QPushButton("Pay all")
        pay_all.clicked.connect(self.pay_all)
        self.print_after = QCheckBox("Print the cheque after saving")
        self.print_after.setChecked(True)
        save = QPushButton("Save payment")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(pay_all)
        bottom.addWidget(self.total, 1)
        bottom.addWidget(self.print_after)
        bottom.addWidget(save)
        bottom.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Unpaid bills (oldest due first). Type the amount to pay on each."))
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.method.currentIndexChanged.connect(lambda *_: self.print_after.setVisible(
            self.method.currentData() == "cheque"))
        self.load_bills()

    def _paying(self):
        return sum((money(a["amount"]) for a in self.allocations()), Decimal("0")) if hasattr(self, "bills") else 0

    def load_bills(self, *_a) -> None:
        vid = self.vendor.currentData()
        try:
            v = self.api.get(f"/api/vendors/{vid}") if vid else None
        except ApiError:
            v = None
        if hasattr(self, "rate_row"):
            self.rate_row.set_currency(v.get("currency") if v else None, get_date(self.date))
        self.bills = sorted(self.api.get("/api/bills", status="open", vendor_id=vid) if vid else [],
                            key=lambda b: (b["due_date"], b["id"]))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.bills))
        for r, b in enumerate(self.bills):
            pay = b["balance"] if self.focus_bill == b["id"] else ""
            vals = (b["number"], b.get("vendor_ref") or "", fmt_date(b["due_date"]) +
                    (" (overdue)" if b.get("days_overdue") else ""), fmt_money(b["balance"]),
                    fmt_money(pay) if pay else "")
            for c, text in enumerate(vals):
                cell = QTableWidgetItem(text)
                if c >= self.BAL:
                    cell.setTextAlignment(RIGHT)
                if c != self.PAY:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                if c == self.DUE and b.get("days_overdue"):
                    from PySide6.QtGui import QColor
                    cell.setForeground(QColor(RED))
                self.table.setItem(r, c, cell)
        self.table.blockSignals(False)
        self.update_total()

    def pay_all(self) -> None:
        self.table.blockSignals(True)
        for r, b in enumerate(self.bills):
            self.table.item(r, self.PAY).setText(fmt_money(b["balance"]))
        self.table.blockSignals(False)
        self.update_total()

    def allocations(self) -> list[dict]:
        out = []
        for r, b in enumerate(self.bills):
            amt = money(self.table.item(r, self.PAY).text())
            if amt > 0:
                out.append({"bill_id": b["id"], "amount": str(amt)})
        return out

    def update_total(self, *_a) -> None:
        total = sum((money(a["amount"]) for a in self.allocations()), Decimal("0"))
        if hasattr(self, "rate_row"):
            self.rate_row.refresh()
        self.total.setText(f"Paying <b>{fmt_money(total)}</b>" if self.bills
                           else ("No unpaid bills for this supplier." if self.vendor.currentData() else ""))

    def save(self) -> None:
        if self.vendor.currentData() is None:
            show_error(self, ValueError("Choose a supplier."))
            return
        allocs = self.allocations()
        if not allocs:
            show_error(self, ValueError("Type the amount to pay on at least one bill."))
            return
        body = {"vendor_id": self.vendor.currentData(), "payment_date": get_date(self.date).isoformat(),
                "memo": self.memo.text().strip() or None, "allocations": allocs, **self.payment_body(),
                **self.rate_row.body()}
        try:
            self.saved = self.api.post("/api/bill-payments", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        if self.saved["method"] == "cheque" and self.print_after.isChecked():
            print_cheque(self, self.api, "bill-payment", self.saved)
        self.accept()


# -- expenses and cheques -----------------------------------------------------------------------------------------

class ExpenseDialog(PurchaseDocDialog, PaymentFields):
    has_rate = True
    word = "Expense"
    attach_type = "expense"
    endpoint = "/api/expenses"
    date_key = "expense_date"
    vendor_required = False

    def __init__(self, api, doc=None, parent=None, vendor_id=None, cheque: bool = False) -> None:
        self.start_as_cheque = cheque
        super().__init__(api, doc, parent, vendor_id)
        if doc is None:
            self.setWindowTitle("Write cheque" if cheque else "New expense")

    def extra_fields(self):
        self.payee = QLineEdit()
        self.payee.setPlaceholderText("Or type who was paid")
        self.form.addRow("Paid to", self.payee)
        self.form.addRow("Paid by", self.build_payment_fields(self.api, self.accounts))
        if not getattr(self, "start_as_cheque", False):
            self.method.setCurrentIndex(self.method.findData("bank_transfer"))
        self.print_after = QCheckBox("Print the cheque after saving")
        self.print_after.setChecked(True)
        self.form.addRow("", self.print_after)
        self.method.currentIndexChanged.connect(lambda *_: self.print_after.setVisible(
            self.method.currentData() == "cheque" and self.doc is None))
        self.print_after.setVisible(self.method.currentData() == "cheque")
        self.pay_from.currentIndexChanged.connect(self.update_currency)

    def doc_currency(self):
        acc = next((a for a in self.money_accounts if a["id"] == self.pay_from.currentData()), None)
        if acc and acc.get("currency"):
            return acc["currency"]
        return super().doc_currency()

    def vendor_changed(self, vendor):
        self.payee.setEnabled(vendor is None and self.editable)

    def extra_body(self):
        return {"payee_name": None if self.vendor.currentData() else (self.payee.text().strip() or None),
                "reference": None, **self.payment_body()}

    def validate(self, body):
        if body["vendor_id"] is None and not body["payee_name"]:
            return "Choose a supplier or type who was paid."
        return super().validate({**body, "vendor_id": body["vendor_id"] or 0})

    def load_extra(self, doc):
        self.payee.setText(doc.get("payee_name") or "")
        self.method.blockSignals(True)
        self.method.setCurrentIndex(self.method.findData(doc["method"]))
        self.method.blockSignals(False)
        self.pay_from.setCurrentIndex(self.pay_from.findData(doc["account_id"]))
        cheque = doc["method"] == "cheque"
        self.cheque_label.setVisible(cheque)
        self.cheque_no.setVisible(cheque)
        self.cheque_no.setText(doc.get("cheque_number") or "")
        self.print_after.hide()

    def show_status(self, doc):
        super().show_status(doc)
        if doc.get("cheque_number") and doc["method"] == "cheque":
            self.status.setText(self.status.text() + f" &nbsp; Cheque {esc(doc['cheque_number'])}")

    def add_buttons(self, layout):
        if self.doc["method"] == "cheque":
            pr = QPushButton("Print cheque")
            pr.clicked.connect(lambda: print_cheque(self, self.api, "expense", self.doc))
            layout.addWidget(pr)
        if self.doc["status"] != "void" and can(self.api, "purchases.post"):
            void = QPushButton("Void…")
            void.clicked.connect(self.void)
            layout.addWidget(void)

    def after_save(self):
        if self.saved and self.saved["method"] == "cheque" and self.print_after.isChecked():
            print_cheque(self, self.api, "expense", self.saved)


# -- panels -------------------------------------------------------------------------------------------------------

def status_column() -> Column:
    return Column("Status", lambda r: r["status"].capitalize(), color=lambda r: STATUS_COLOURS.get(r["status"]))


class DocPanel(ListPanel):
    dialog = PurchaseDocDialog
    inactive_toggle = False
    new_permission = "purchases.post"

    def load(self):
        return self.api.get(self.dialog.endpoint)

    def _run(self, doc):
        dlg = self.dialog(self.api, doc, self)
        dlg.exec()
        if dlg.changed:
            self.refresh()

    def on_new(self):
        self._run(None)

    def on_edit(self, row):
        try:
            doc = self.api.get(f"{self.dialog.endpoint}/{row['id']}")
        except ApiError as exc:
            show_error(self, exc, "Could not open")
            return
        self._run(doc)


class PurchaseOrdersPanel(DocPanel):
    dialog = PurchaseOrderDialog
    title = "Purchase Orders"
    new_label = "New purchase order"

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["order_date"])),
                Column("Supplier", lambda r: r["vendor_name"], stretch=True),
                Column("Needed by", lambda r: fmt_date(r.get("expected_date"))),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT), status_column()]


class BillsPanel(DocPanel):
    dialog = BillDialog
    title = "Bills"
    new_label = "Enter bill"

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["bill_date"])),
                Column("Supplier", lambda r: r["vendor_name"], stretch=True),
                Column("Their invoice", lambda r: r.get("vendor_ref") or ""),
                Column("Due", lambda r: fmt_date(r["due_date"])),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT),
                Column("Left to pay", lambda r: fmt_money(r["balance"], blank_zero=True), RIGHT),
                Column("Status", lambda r: r["status"].capitalize() + (" (overdue)" if r.get("days_overdue") else ""),
                       color=lambda r: RED if r.get("days_overdue") else STATUS_COLOURS.get(r["status"]))]

    def summary(self, rows):
        owing = sum((money(r["balance"]) for r in rows if r["status"] == "open"), Decimal("0"))
        return f"{len(rows)} shown · {fmt_money(owing)} to pay"

    def add_buttons(self, layout):
        pay = QPushButton("Pay bills…")
        pay.setEnabled(can(self.api, "purchases.post"))
        pay.clicked.connect(self.pay)
        layout.addWidget(pay)

    def pay(self):
        row = self.selected()
        if PayBillsDialog(self.api, row["vendor_id"] if row else None, parent=self).exec():
            self.refresh()


class BillPaymentsPanel(ListPanel):
    title = "Bill Payments"
    new_label = "Pay bills"
    new_permission = "purchases.post"
    inactive_toggle = False

    def columns(self):
        methods = dict(METHODS)
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["payment_date"])),
                Column("Supplier", lambda r: r["vendor_name"], stretch=True),
                Column("Paid by", lambda r: methods.get(r["method"], r["method"])
                       + (f" {r['cheque_number']}" if r.get("cheque_number") and r["method"] == "cheque" else "")),
                Column("Bills", lambda r: ", ".join(a["bill_number"] for a in r["allocations"])),
                Column("Amount", lambda r: fmt_money(r["amount"]), RIGHT), status_column()]

    def load(self):
        return self.api.get("/api/bill-payments")

    def add_buttons(self, layout):
        pr = QPushButton("Print cheque")
        pr.clicked.connect(self.print_selected)
        void = QPushButton("Void…")
        void.setEnabled(can(self.api, "purchases.post"))
        void.clicked.connect(self.void_selected)
        layout.addWidget(pr)
        layout.addWidget(void)

    def on_new(self):
        if PayBillsDialog(self.api, parent=self).exec():
            self.refresh()

    def on_edit(self, row):
        if row["method"] == "cheque":
            print_cheque(self, self.api, "bill-payment", row)

    def print_selected(self):
        row = self.selected()
        if row and row["method"] == "cheque":
            print_cheque(self, self.api, "bill-payment", row)

    def void_selected(self):
        row = self.selected()
        if not row or row["status"] == "void":
            return
        reason, ok = QInputDialog.getText(self, "Void payment", f"Void {row['number']} of {fmt_money(row['amount'])}? "
                                          "The bills it paid become unpaid again.\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"/api/bill-payments/{row['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
        self.refresh()


class ExpensesPanel(DocPanel):
    dialog = ExpenseDialog
    title = "Expenses and Cheques"
    new_label = "New expense"

    def columns(self):
        methods = dict(METHODS)
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["expense_date"])),
                Column("Paid to", lambda r: r["payee"], stretch=True),
                Column("Paid by", lambda r: methods.get(r["method"], r["method"])
                       + (f" {r['cheque_number']}" if r.get("cheque_number") and r["method"] == "cheque" else "")),
                Column("From", lambda r: r["account_name"]),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT), status_column()]

    def add_buttons(self, layout):
        cheque = QPushButton("Write cheque…")
        cheque.setEnabled(can(self.api, "purchases.post"))
        cheque.clicked.connect(self.write_cheque)
        layout.addWidget(cheque)

    def write_cheque(self):
        dlg = ExpenseDialog(self.api, None, self, cheque=True)
        dlg.exec()
        if dlg.changed:
            self.refresh()


class UnpaidBillsPanel(QWidget):
    """Unpaid bills by supplier and how overdue they are."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.as_of = date_edit()
        self.as_of.dateChanged.connect(self.refresh)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Supplier / bill", "Due", "Current", "1-30 days", "31-60 days",
                                              "61-90 days", "Over 90 days"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Unpaid Bills</h2>"))
        top.addStretch(1)
        top.addWidget(QLabel("As of"))
        top.addWidget(self.as_of)
        top.addWidget(refresh)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        self.refresh()

    def refresh(self, *_a) -> None:
        from PySide6.QtGui import QFont

        try:
            data = self.api.get("/api/reports/unpaid-bills", as_of=get_date(self.as_of).isoformat())
        except ApiError as exc:
            show_error(self, exc, "Could not load")
            return
        buckets = ("current", "1-30", "31-60", "61-90", "over 90")
        rows = []
        for v in data["vendors"]:
            rows.append(([v["vendor_name"], ""] + [fmt_money(v[b], blank_zero=True) for b in buckets], True))
            for b in v["bills"]:
                cells = [f"    {b['number']}" + (f"  ({b['vendor_ref']})" if b.get("vendor_ref") else ""),
                         fmt_date(b["due_date"])] + ["" for _ in buckets]
                cells[2 + buckets.index(b["bucket"])] = fmt_money(b["balance"])
                rows.append((cells, False))
        t = data["totals"]
        rows.append((["Total", fmt_money(t["total"])] + [fmt_money(t[b], blank_zero=True) for b in buckets], True))
        self.table.setRowCount(len(rows))
        bold = QFont()
        bold.setBold(True)
        for r, (cells, strong) in enumerate(rows):
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c >= 1:
                    item.setTextAlignment(RIGHT)
                if strong:
                    item.setFont(bold)
                self.table.setItem(r, c, item)
