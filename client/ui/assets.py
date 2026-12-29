"""Stage 14b-1 screens: Accounting > Fixed Assets (with depreciation and disposal)
and Accounting > Loans (with the schedule and payments)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREY, RIGHT, Column, ListPanel, account_label, can, date_edit, fill_combo, fmt_date,
                              fmt_money, get_date, rich, set_date, show_error, to_decimal)


def money_spin(value=0, maximum=9_999_999_999.0) -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(0, maximum)
    w.setDecimals(2)
    w.setGroupSeparatorShown(True)
    w.setValue(float(value or 0))
    return w


def table(headers: list[str], stretch: int = -1) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    for i in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t


def cell(text, right=False, grey=False) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    if right:
        it.setTextAlignment(RIGHT)
    if grey:
        it.setForeground(QColor(GREY))
    return it


# -- fixed assets ---------------------------------------------------------------------------------

class AssetDialog(QDialog):
    def __init__(self, api: ApiClient, asset: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.asset = asset
        self.saved: Optional[dict] = None
        self.editable = can(api, "journal.post") and (asset is None or asset["status"] == "active")
        self.setWindowTitle(f"Fixed asset {asset['number']}" if asset else "New fixed asset")
        self.resize(820, 600)
        a = asset or {}
        accounts = api.get("/api/accounts")
        fixed = [x for x in accounts if x["subtype"] == "fixed_asset"]
        expense = [x for x in accounts if x["type"] == "expense"]
        dep_default = next((x["id"] for x in fixed if "depreciation" in x["name"].lower()), None)
        exp_default = next((x["id"] for x in expense if x["name"].lower().startswith("depreciation")), None)
        self.name = QLineEdit(a.get("name") or "")
        self.name.setPlaceholderText("For example: Toyota Hiace van")
        self.category = QComboBox()
        self.category.setEditable(True)
        cats = sorted({x.get("category") for x in api.get("/api/fixed-assets") if x.get("category")} |
                      {"Motor vehicles", "Furniture and equipment", "Computers", "Buildings", "Machinery"})
        self.category.addItems(cats)
        self.category.setCurrentText(a.get("category") or "")
        self.serial = QLineEdit(a.get("serial_number") or "")
        self.location = QLineEdit(a.get("location") or "")
        self.asset_account = QComboBox()
        fill_combo(self.asset_account, [x for x in fixed if "depreciation" not in x["name"].lower()], account_label,
                   selected=a.get("asset_account_id"))
        self.dep_account = QComboBox()
        fill_combo(self.dep_account, fixed, account_label, selected=a.get("depreciation_account_id") or dep_default)
        self.exp_account = QComboBox()
        fill_combo(self.exp_account, expense, account_label, selected=a.get("expense_account_id") or exp_default)
        self.purchased = date_edit()
        self.start = date_edit()
        if a:
            set_date(self.purchased, a["purchase_date"])
            set_date(self.start, a["depreciation_start"])
        self.purchased.dateChanged.connect(lambda d: None if asset else self.start.setDate(d))
        self.cost = money_spin(a.get("cost"))
        self.salvage = money_spin(a.get("salvage_value"))
        self.method = QComboBox()
        self.method.addItem("Straight line (the same each month)", "straight_line")
        self.method.addItem("Reducing balance (a % of what's left each year)", "reducing_balance")
        self.method.setCurrentIndex(max(self.method.findData(a.get("method") or "straight_line"), 0))
        self.life = QSpinBox()
        self.life.setRange(1, 1200)
        self.life.setSuffix(" months")
        self.life.setValue(int(a.get("life_months") or 60))
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0.01, 100)
        self.rate.setSuffix(" % a year")
        self.rate.setValue(float(a.get("rate_percent") or 25))
        self.opening = money_spin(a.get("opening_depreciation"))
        self.notes = QPlainTextEdit(a.get("notes") or "")
        self.notes.setFixedHeight(50)
        self.method.currentIndexChanged.connect(self._method)

        details = QWidget()
        form = QFormLayout(details)
        for label, w in (("Name *", self.name), ("Category", self.category), ("Serial number", self.serial),
                         ("Location", self.location), ("Bought on", self.purchased), ("Cost *", self.cost),
                         ("Asset account", self.asset_account), ("Depreciation method", self.method),
                         ("Useful life", self.life), ("Rate", self.rate), ("Salvage value at the end", self.salvage),
                         ("Depreciate from", self.start),
                         ("Depreciation already taken (bought before this app)", self.opening),
                         ("Accumulated depreciation account", self.dep_account),
                         ("Depreciation expense account", self.exp_account), ("Notes", self.notes)):
            form.addRow(label, w)
        self.tabs = QTabWidget()
        self.tabs.addTab(details, "Details")
        self.sched = table(["Month", "Depreciation", "Accumulated", "Book value", ""], stretch=4)
        self.tabs.addTab(self.sched, "Depreciation schedule")
        self.summary = rich("")
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setEnabled(can(api, "journal.post"))
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.summary)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(box)
        self._method()
        if asset:
            self.show_asset(asset)

    def _method(self, *_):
        sl = self.method.currentData() == "straight_line"
        self.life.setEnabled(sl)
        self.rate.setEnabled(not sl)

    def show_asset(self, a: dict) -> None:
        self.summary.setText(f"<b>{a['number']} {a['name']}</b> &nbsp; Cost {fmt_money(a['cost'])} &nbsp; "
                             f"Depreciation so far {fmt_money(a['accumulated'])} &nbsp; Book value "
                             f"<b>{fmt_money(a['book_value'])}</b>"
                             + (f" &nbsp; <span style='color:{GREY}'>Disposed of {fmt_date(a['disposal_date'])} for "
                                f"{fmt_money(a['disposal_proceeds'])}</span>" if a["status"] == "disposed" else ""))
        self.sched.setRowCount(0)
        for r in a.get("schedule", []):
            n = self.sched.rowCount()
            self.sched.insertRow(n)
            grey = not r["posted"]
            for c, v in enumerate((fmt_date(r["period_end"]), fmt_money(r["amount"]), fmt_money(r["accumulated"]),
                                   fmt_money(r["book_value"]), "Posted" if r["posted"] else "")):
                self.sched.setItem(n, c, cell(v, right=0 < c < 4, grey=grey))

    def body(self) -> dict:
        sl = self.method.currentData() == "straight_line"
        return {"name": self.name.text().strip(), "category": self.category.currentText().strip() or None,
                "serial_number": self.serial.text().strip() or None, "location": self.location.text().strip() or None,
                "asset_account_id": self.asset_account.currentData(), "depreciation_account_id": self.dep_account.currentData(),
                "expense_account_id": self.exp_account.currentData(), "purchase_date": get_date(self.purchased).isoformat(),
                "cost": f"{self.cost.value():.2f}", "salvage_value": f"{self.salvage.value():.2f}",
                "method": self.method.currentData(), "life_months": self.life.value() if sl else None,
                "rate_percent": None if sl else f"{self.rate.value():.3f}",
                "depreciation_start": get_date(self.start).isoformat(),
                "opening_depreciation": f"{self.opening.value():.2f}", "notes": self.notes.toPlainText().strip() or None}

    def save(self) -> None:
        try:
            if self.asset:
                self.saved = self.api.put(f"/api/fixed-assets/{self.asset['id']}", self.body())
            else:
                self.saved = self.api.post("/api/fixed-assets", self.body())
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class RunDepreciationDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.result_info: Optional[dict] = None
        self.setWindowTitle("Run depreciation")
        self.resize(640, 440)
        today = date.today()
        last_month_end = date(today.year, today.month, 1).toordinal() - 1
        self.through = date_edit(date.fromordinal(last_month_end))
        self.through.dateChanged.connect(self.preview)
        self.lines = table(["Month", "Asset", "Depreciation"], stretch=1)
        self.info = rich("")
        self.info.setWordWrap(True)
        undo = QPushButton("Undo the last run…")
        undo.clicked.connect(self.undo)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Post depreciation", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.run)
        box.rejected.connect(self.reject)
        top = QHBoxLayout()
        top.addWidget(QLabel("Post depreciation up to the end of"))
        top.addWidget(self.through)
        top.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.lines, 1)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        row.addWidget(undo)
        row.addStretch(1)
        row.addWidget(box)
        lay.addLayout(row)
        self.preview()

    def preview(self, *_):
        try:
            d = self.api.get("/api/depreciation/due", through=get_date(self.through).isoformat())
        except ApiError as exc:
            show_error(self, exc)
            return
        self.lines.setRowCount(0)
        for l in d["lines"]:
            r = self.lines.rowCount()
            self.lines.insertRow(r)
            for c, v in enumerate((fmt_date(l["period_end"]), f"{l['asset']} {l['name']}", fmt_money(l["amount"]))):
                self.lines.setItem(r, c, cell(v, right=c == 2))
        self.post.setEnabled(bool(d["lines"]))
        self.info.setText(f"<b>{fmt_money(d['total'])}</b> of depreciation for {d['assets']} asset(s) over "
                          f"{d['months']} month(s), up to {fmt_date(d['through'])}. Each month is posted as one journal "
                          "entry dated its last day." if d["lines"] else
                          f"Depreciation is up to date to {fmt_date(d['through'])}.")

    def run(self) -> None:
        try:
            self.result_info = self.api.post("/api/depreciation/run", {"through": get_date(self.through).isoformat()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def undo(self) -> None:
        if QMessageBox.question(self, "Undo", "Undo the most recent month of depreciation? Its journal entry is "
                                              "voided and can be posted again.") != QMessageBox.Yes:
            return
        try:
            self.api.post("/api/depreciation/undo")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.preview()


class DisposeDialog(QDialog):
    def __init__(self, api: ApiClient, asset: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.asset = asset
        self.saved = None
        self.setWindowTitle(f"Sell or scrap {asset['number']}")
        self.when = date_edit()
        self.proceeds = money_spin()
        self.account = QComboBox()
        fill_combo(self.account, [a for a in api.get("/api/accounts") if a["subtype"] in ("bank", "cash")],
                   account_label, blank="(nothing received)")
        form = QFormLayout(self)
        form.addRow(rich(f"<b>{asset['number']} {asset['name']}</b>: book value {fmt_money(asset['book_value'])}. "
                         "Post depreciation up to the month before first. The difference between what it fetched "
                         "and its book value is recorded as a gain or loss."))
        form.addRow("Date", self.when)
        form.addRow("Sold for", self.proceeds)
        form.addRow("Paid into", self.account)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        box.addButton("Record disposal", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self) -> None:
        try:
            self.saved = self.api.post(f"/api/fixed-assets/{self.asset['id']}/dispose",
                                       {"disposal_date": get_date(self.when).isoformat(),
                                        "proceeds": f"{self.proceeds.value():.2f}", "account_id": self.account.currentData()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class FixedAssetsPanel(ListPanel):
    title = "Fixed Assets"
    new_label = "New asset"
    new_permission = "journal.post"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Asset", lambda r: r["name"], stretch=True),
                Column("Category", lambda r: r.get("category") or ""), Column("Bought", lambda r: fmt_date(r["purchase_date"])),
                Column("Cost", lambda r: fmt_money(r["cost"]), RIGHT),
                Column("Depreciation", lambda r: fmt_money(r["accumulated"]), RIGHT),
                Column("Book value", lambda r: fmt_money(r["book_value"]), RIGHT),
                Column("Status", lambda r: r["status"].capitalize(), color=lambda r: GREY if r["status"] != "active" else None)]

    def load(self):
        return self.api.get("/api/fixed-assets")

    def add_buttons(self, layout):
        for label, slot in (("Run depreciation…", self.run_depreciation), ("Sell or scrap…", self.dispose)):
            b = QPushButton(label)
            b.setEnabled(can(self.api, "journal.post"))
            b.clicked.connect(slot)
            layout.addWidget(b)

    def _selected(self):
        item = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        return item.data(Qt.UserRole) if item else None

    def run_depreciation(self):
        if RunDepreciationDialog(self.api, self).exec():
            self.refresh()

    def dispose(self):
        row = self._selected()
        if row and row["status"] == "active" and DisposeDialog(self.api, row, self).exec():
            self.refresh()

    def on_new(self):
        if AssetDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if AssetDialog(self.api, self.api.get(f"/api/fixed-assets/{row['id']}"), self).exec():
            self.refresh()


# -- loans ------------------------------------------------------------------------------------------

class LoanDialog(QDialog):
    def __init__(self, api: ApiClient, loan: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.loan = loan
        self.saved: Optional[dict] = None
        self.setWindowTitle(f"Loan {loan['number']}" if loan else "New loan")
        self.resize(860, 620)
        l = loan or {}
        accounts = api.get("/api/accounts")
        self.name = QLineEdit(l.get("name") or "")
        self.name.setPlaceholderText("For example: NCB business loan")
        self.lender = QLineEdit(l.get("lender") or "")
        self.liability = QComboBox()
        liab = [a for a in accounts if a["type"] == "liability" and a["subtype"] in ("long_term_liability", "current_liability")]
        fill_combo(self.liability, liab, account_label, selected=l.get("liability_account_id") or
                   next((a["id"] for a in liab if a["code"] == "2700"), None))
        self.interest_acc = QComboBox()
        exp = [a for a in accounts if a["type"] == "expense"]
        fill_combo(self.interest_acc, exp, account_label, selected=l.get("interest_account_id") or
                   next((a["id"] for a in exp if a.get("system_key") == "interest_expense"), None))
        self.principal = money_spin(l.get("principal"))
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0, 100)
        self.rate.setDecimals(3)
        self.rate.setSuffix(" % a year")
        self.rate.setValue(float(l.get("annual_rate") or 12))
        self.start = date_edit()
        self.first = date_edit()
        if l:
            set_date(self.start, l["start_date"])
            set_date(self.first, l["first_payment_date"])
        else:
            self.first.setDate(self.start.date().addMonths(1))
        self.term = QSpinBox()
        self.term.setRange(1, 600)
        self.term.setSuffix(" months")
        self.term.setValue(int(l.get("term_months") or 36))
        self.payment = money_spin(l.get("payment_amount"))
        self.payment.setSpecialValueText("Worked out for you")
        self.opening = money_spin(l.get("opening_balance"))
        self.opening.setSpecialValueText("New loan")
        self.received = QComboBox()
        fill_combo(self.received, [a for a in accounts if a["subtype"] in ("bank", "cash")], account_label,
                   blank="Already in the books (don't record it)")
        widgets = (self.name, self.lender, self.liability, self.interest_acc, self.principal, self.rate, self.start,
                   self.first, self.term, self.payment, self.opening, self.received)
        for w in widgets:
            w.setEnabled(loan is None)
        details = QWidget()
        form = QFormLayout(details)
        for label, w in (("Name *", self.name), ("Lender", self.lender), ("Amount borrowed *", self.principal),
                         ("Interest rate", self.rate), ("Started on", self.start), ("First payment on", self.first),
                         ("Term", self.term), ("Monthly payment", self.payment),
                         ("Still owed when entered here (for an older loan)", self.opening),
                         ("Money received into", self.received), ("Loan account", self.liability),
                         ("Interest expense account", self.interest_acc)):
            form.addRow(label, w)
        self.tabs = QTabWidget()
        self.tabs.addTab(details, "Details")
        self.sched = table(["No.", "Date", "Payment", "Interest", "Principal", "Owed after", ""], stretch=6)
        self.tabs.addTab(self.sched, "Schedule")
        self.summary = rich("")
        self.pay_button = QPushButton("Record a payment…")
        self.pay_button.clicked.connect(self.record_payment)
        self.pay_button.setVisible(loan is not None)
        self.pay_button.setEnabled(bool(loan) and loan["status"] == "active" and can(api, "journal.post"))
        box = QDialogButtonBox(QDialogButtonBox.Close if loan else QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.pay_button)
        row.addStretch(1)
        row.addWidget(box)
        lay = QVBoxLayout(self)
        lay.addWidget(self.summary)
        lay.addWidget(self.tabs, 1)
        lay.addLayout(row)
        if loan:
            self.show_loan(loan)

    def show_loan(self, l: dict) -> None:
        self.loan = l
        self.summary.setText(f"<b>{l['number']} {l['name']}</b> ({l.get('lender') or ''}) &nbsp; Owed "
                             f"<b>{fmt_money(l['balance'])}</b> &nbsp; Payment {fmt_money(l['payment_amount'])} a month"
                             + (f" &nbsp; Next payment {fmt_date(l['next_payment'])}" if l.get("next_payment") else
                                " &nbsp; <b>Paid off</b>") + f" &nbsp; Interest paid {fmt_money(l['paid_interest'])}")
        self.sched.setRowCount(0)
        for r in l.get("schedule", []):
            n = self.sched.rowCount()
            self.sched.insertRow(n)
            for c, v in enumerate((r["no"], fmt_date(r["date"]), fmt_money(r["payment"]), fmt_money(r["interest"]),
                                   fmt_money(r["principal"]), fmt_money(r["balance"]), "Paid" if r["paid"] else "")):
                self.sched.setItem(n, c, cell(v, right=1 < c < 6, grey=not r["paid"]))
        if l.get("schedule"):
            self.tabs.setCurrentIndex(1)

    def save(self) -> None:
        if self.loan:
            self.accept()
            return
        body = {"name": self.name.text().strip(), "lender": self.lender.text().strip() or None,
                "liability_account_id": self.liability.currentData(), "interest_account_id": self.interest_acc.currentData(),
                "principal": f"{self.principal.value():.2f}", "annual_rate": f"{self.rate.value():.3f}",
                "start_date": get_date(self.start).isoformat(), "first_payment_date": get_date(self.first).isoformat(),
                "term_months": self.term.value(),
                "payment_amount": f"{self.payment.value():.2f}" if self.payment.value() else None,
                "opening_balance": f"{self.opening.value():.2f}" if self.opening.value() else None,
                "received_into_account_id": self.received.currentData()}
        try:
            self.saved = self.api.post("/api/loans", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def record_payment(self) -> None:
        dlg = LoanPaymentDialog(self.api, self.loan, self)
        if dlg.exec() and dlg.saved:
            self.show_loan(dlg.saved)


class LoanPaymentDialog(QDialog):
    def __init__(self, api: ApiClient, loan: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.loan = loan
        self.saved = None
        self.setWindowTitle(f"Payment on {loan['number']}")
        nxt = next((r for r in loan.get("schedule", []) if not r["paid"]), None)
        self.when = date_edit()
        if nxt:
            set_date(self.when, nxt["date"])
        self.amount = money_spin(nxt["payment"] if nxt else loan["payment_amount"])
        self.interest = money_spin(nxt["interest"] if nxt else loan["interest_due"])
        self.account = QComboBox()
        fill_combo(self.account, [a for a in api.get("/api/accounts") if a["subtype"] in ("bank", "cash")], account_label)
        self.reference = QLineEdit()
        self.split = rich("")
        for w in (self.amount, self.interest):
            w.valueChanged.connect(self._split)
        form = QFormLayout(self)
        form.addRow("Date", self.when)
        form.addRow("Amount paid", self.amount)
        form.addRow("Of which interest", self.interest)
        form.addRow("", self.split)
        form.addRow("Paid from", self.account)
        form.addRow("Reference", self.reference)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        box.addButton("Record payment", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._split()

    def _split(self, *_):
        self.split.setText(f"<span style='color:{GREY}'>Principal (reduces the loan): "
                           f"{fmt_money(self.amount.value() - self.interest.value())}. The interest is worked out on what's "
                           "owed; change it to match the lender's statement if needed.</span>")

    def save(self) -> None:
        try:
            self.saved = self.api.post(f"/api/loans/{self.loan['id']}/payments", {
                "payment_date": get_date(self.when).isoformat(), "account_id": self.account.currentData(),
                "amount": f"{self.amount.value():.2f}", "interest": f"{self.interest.value():.2f}",
                "reference": self.reference.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class LoansPanel(ListPanel):
    title = "Loans"
    new_label = "New loan"
    new_permission = "journal.post"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Loan", lambda r: r["name"], stretch=True),
                Column("Lender", lambda r: r.get("lender") or ""),
                Column("Rate", lambda r: f"{to_decimal(r['annual_rate']).normalize():f}%", RIGHT),
                Column("Owed", lambda r: fmt_money(r["balance"]), RIGHT),
                Column("Payment", lambda r: fmt_money(r["payment_amount"]), RIGHT),
                Column("Next payment", lambda r: fmt_date(r["next_payment"]) if r.get("next_payment") else "Paid off")]

    def load(self):
        return self.api.get("/api/loans")

    def on_new(self):
        dlg = LoanDialog(self.api, None, self)
        if dlg.exec() and dlg.saved:
            self.refresh()
            LoanDialog(self.api, dlg.saved, self).exec()
            self.refresh()

    def on_edit(self, row):
        LoanDialog(self.api, self.api.get(f"/api/loans/{row['id']}"), self).exec()
        self.refresh()
