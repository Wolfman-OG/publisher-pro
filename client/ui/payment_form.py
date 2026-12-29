"""Receive a customer payment and apply it to their open invoices."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import (
    GREEN,
    RED,
    RIGHT,
    Column,
    ListPanel,
    account_label,
    confirm,
    date_edit,
    fill_combo,
    fmt_date,
    fmt_money,
    get_date,
    money,
    show_error,
)

METHODS = [("cash", "Cash"), ("cheque", "Cheque"), ("bank_transfer", "Bank transfer"), ("card", "Card"),
           ("other", "Other")]
NUM, DATE, DUE, TOTAL, BALANCE, APPLY = range(6)


class ReceivePaymentDialog(QDialog):
    def __init__(self, api: ApiClient, customer_id: Optional[int] = None, invoice_id: Optional[int] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.focus_invoice = invoice_id
        self.saved: Optional[dict] = None
        self.invoices: list[dict] = []
        self.setWindowTitle("Receive payment")
        self.resize(820, 520)

        self.customer = QComboBox()
        fill_combo(self.customer, api.get("/api/customers"), lambda c: c["name"], selected=customer_id,
                   blank="Choose a customer…")
        self.customer.currentIndexChanged.connect(self.load_invoices)
        self.date = date_edit()
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 999_999_999)
        self.amount.setDecimals(2)
        self.amount.setGroupSeparatorShown(True)
        self.amount.valueChanged.connect(self.auto_apply)
        self.method = QComboBox()
        for key, label in METHODS:
            self.method.addItem(label, key)
        self.method.currentIndexChanged.connect(self._default_account)
        self.accounts = [a for a in api.get("/api/accounts") if a["subtype"] in ("bank", "cash")]
        self.deposit = QComboBox()
        fill_combo(self.deposit, self.accounts, account_label)
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Cheque or transfer number")
        self.memo = QLineEdit()

        form = QFormLayout()
        form.addRow("Customer *", self.customer)
        row = QHBoxLayout()
        for label, w in (("Date", self.date), ("Amount received", self.amount), ("Method", self.method)):
            row.addWidget(QLabel(label))
            row.addWidget(w)
        form.addRow(row)
        form.addRow("Deposit to", self.deposit)
        from client.ui.currency import RateRow

        self.customers = {c["id"]: c for c in api.get("/api/customers")}
        self.rate_row = RateRow(api, lambda: self.amount.value())
        self.amount.valueChanged.connect(self.rate_row.refresh)
        self.date.dateChanged.connect(lambda *_: self.rate_row.set_date(get_date(self.date)))
        form.addRow("", self.rate_row)
        form.addRow("Reference", self.reference)
        form.addRow("Memo", self.memo)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Invoice", "Date", "Due", "Total", "Balance", "Apply"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(NUM, QHeaderView.Stretch)
        self.table.itemChanged.connect(self.update_status)

        self.status = QLabel()
        save = QPushButton("Save payment")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(save)
        bottom.addWidget(cancel)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Open invoices (oldest first). The payment is applied to the oldest first; "
                                "change the Apply column if needed."))
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self._default_account()
        self.load_invoices()

    def _default_account(self) -> None:
        want = "cash" if self.method.currentData() == "cash" else "bank"
        acc = next((a for a in self.accounts if a.get("system_key") == want), None)
        if acc:
            self.deposit.setCurrentIndex(self.deposit.findData(acc["id"]))

    def load_invoices(self) -> None:
        cid = self.customer.currentData()
        if hasattr(self, "rate_row"):
            cur = (self.customers.get(cid) or {}).get("currency")
            self.rate_row.set_currency(cur, get_date(self.date))
            if cur:  # a foreign account in that currency, if there is one
                acc = next((a for a in self.accounts if a.get("currency") == cur), None)
                if acc:
                    self.deposit.setCurrentIndex(self.deposit.findData(acc["id"]))
        self.invoices = self.api.get("/api/invoices", status="open", customer_id=cid) if cid else []
        if self.focus_invoice:
            self.invoices.sort(key=lambda i: i["id"] != self.focus_invoice)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.invoices))
        for r, inv in enumerate(self.invoices):
            for c, text in ((NUM, inv["number"]), (DATE, fmt_date(inv["invoice_date"])),
                            (DUE, fmt_date(inv["due_date"])), (TOTAL, fmt_money(inv["total"])),
                            (BALANCE, fmt_money(inv["balance"])), (APPLY, "")):
                item = QTableWidgetItem(text)
                if c >= TOTAL:
                    item.setTextAlignment(RIGHT)
                if c != APPLY:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)
        if self.focus_invoice and self.invoices and self.amount.value() == 0:
            self.amount.setValue(float(self.invoices[0]["balance"]))
        self.auto_apply()

    def auto_apply(self, *_args) -> None:
        remaining = money(self.amount.value())
        self.table.blockSignals(True)
        for r, inv in enumerate(self.invoices):
            part = min(remaining, money(inv["balance"]))
            self.table.item(r, APPLY).setText(fmt_money(part, blank_zero=True))
            remaining -= part
        self.table.blockSignals(False)
        self.update_status()

    def allocations(self) -> list[dict]:
        out = []
        for r, inv in enumerate(self.invoices):
            part = money(self.table.item(r, APPLY).text())
            if part > 0:
                out.append({"invoice_id": inv["id"], "amount": str(part)})
        return out

    def update_status(self, *_args) -> None:
        applied = sum((money(a["amount"]) for a in self.allocations()), Decimal("0"))
        amount = money(self.amount.value())
        owing = sum((money(i["balance"]) for i in self.invoices), Decimal("0"))
        if amount == 0:
            text, colour = (f"Customer owes {fmt_money(owing)}." if self.invoices
                            else "This customer has no open invoices."), "#444"
        elif applied > amount:
            text, colour = f"Applied {fmt_money(applied)} but only received {fmt_money(amount)}.", RED
        elif applied == amount:
            text, colour = f"Applying {fmt_money(applied)} of {fmt_money(owing)} owing.", GREEN
        else:
            text, colour = (f"Applying {fmt_money(applied)}. The other {fmt_money(amount - applied)} stays on the "
                            "customer's account as a credit for later invoices or a refund."), GREEN
        self.status.setText(f"<span style='color:{colour}'>{text}</span>")

    def save(self) -> None:
        body = {
            "customer_id": self.customer.currentData(),
            "payment_date": get_date(self.date).isoformat(),
            "amount": str(money(self.amount.value())),
            "method": self.method.currentData(),
            "reference": self.reference.text().strip() or None,
            "memo": self.memo.text().strip() or None,
            "deposit_account_id": self.deposit.currentData(),
            "allocations": self.allocations(),
            **self.rate_row.body(),
        }
        if body["customer_id"] is None:
            show_error(self, ValueError("Choose a customer."))
            return
        if money(self.amount.value()) <= 0:
            show_error(self, ValueError("Enter the amount received."))
            return
        try:
            self.saved = self.api.post("/api/payments", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class PaymentsPanel(ListPanel):
    new_permission = "payments.post"
    title = "Payments Received"
    new_label = "Receive payment"
    inactive_toggle = False

    def columns(self):
        methods = dict(METHODS)
        return [
            Column("Number", lambda r: r["number"]),
            Column("Date", lambda r: fmt_date(r["payment_date"])),
            Column("Customer", lambda r: r["customer_name"], stretch=True),
            Column("Method", lambda r: methods.get(r["method"], r["method"])),
            Column("Reference", lambda r: r.get("reference") or ""),
            Column("Invoices", lambda r: ", ".join(a["invoice_number"] for a in r["allocations"])),
            Column("Amount", lambda r: fmt_money(r["amount"]), RIGHT),
            Column("Status", lambda r: r["status"].capitalize(), color=lambda r: RED if r["status"] == "void" else None),
        ]

    def load(self):
        return self.api.get("/api/payments")

    def on_new(self):
        if ReceivePaymentDialog(self.api, parent=self).exec():
            self.refresh()

    def on_edit(self, row):
        if row["status"] == "void":
            return
        if confirm(self, "Void payment",
                   f"Void payment {row['number']} of {fmt_money(row['amount'])}?\n"
                   "The invoices it paid become unpaid again (for example, a bounced cheque)."):
            try:
                self.api.post(f"/api/payments/{row['id']}/void", {"reason": "Voided by user"})
            except ApiError as exc:
                show_error(self, exc, "Could not void")
            self.refresh()
