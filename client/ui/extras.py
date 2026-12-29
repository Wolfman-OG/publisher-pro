"""Stage 14c screens: vehicles and mileage, intercompany transactions, and the
accountant's copy."""

from __future__ import annotations

import base64
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, RIGHT, Column, ListPanel, account_label, can, date_edit, esc,
                              fill_combo, fmt_date, fmt_money, get_date, money, rich, set_date, show_error)


def _table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    for i in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t


def _cell(text, right=False, colour=None) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    if right:
        it.setTextAlignment(RIGHT)
    if colour:
        it.setForeground(QColor(colour))
    return it


def _spin(decimals=1, maximum=9_999_999.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(decimals)
    s.setRange(0, maximum)
    s.setGroupSeparatorShown(True)
    return s


def km(value) -> str:
    return f"{Decimal(str(value or 0)).normalize():f}"


# -- vehicles and mileage ------------------------------------------------------------------------

class VehicleDialog(QDialog):
    def __init__(self, api: ApiClient, v: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.v, self.saved = api, v, None
        self.setWindowTitle("Edit vehicle" if v else "New vehicle")
        self.setMinimumWidth(420)
        v = v or {}
        self.name = QLineEdit(v.get("name", ""))
        self.name.setPlaceholderText("For example: Toyota Hiace van")
        self.plate = QLineEdit(v.get("plate") or "")
        self.notes = QPlainTextEdit(v.get("notes") or "")
        self.notes.setFixedHeight(50)
        self.active = QCheckBox("Active")
        self.active.setChecked(v.get("is_active", True))
        form = QFormLayout(self)
        for label, w in (("Name *", self.name), ("Licence plate", self.plate), ("Notes", self.notes), ("", self.active)):
            form.addRow(label, w)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self) -> None:
        body = {"name": self.name.text().strip(), "plate": self.plate.text().strip() or None,
                "notes": self.notes.toPlainText().strip() or None, "is_active": self.active.isChecked()}
        try:
            self.saved = (self.api.put(f"/api/vehicles/{self.v['id']}", body) if self.v
                          else self.api.post("/api/vehicles", body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class VehiclesPanel(ListPanel):
    title = "Vehicles"
    new_label = "New vehicle"
    new_permission = "lists.edit"

    def columns(self):
        return [Column("Vehicle", lambda r: r["name"], stretch=True), Column("Plate", lambda r: r.get("plate") or ""),
                Column("Trips", lambda r: r["trips"], RIGHT), Column("Km", lambda r: km(r["distance"]), RIGHT),
                Column("Last odometer", lambda r: km(r["last_odometer"]) if r.get("last_odometer") else "", RIGHT)]

    def load(self):
        return self.api.get("/api/vehicles", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if VehicleDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "lists.edit") and VehicleDialog(self.api, row, self).exec():
            self.refresh()


class TripDialog(QDialog):
    def __init__(self, api: ApiClient, trip: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.trip, self.saved = api, trip, None
        self.setWindowTitle("Edit trip" if trip else "Record a trip")
        self.setMinimumWidth(560)
        t = trip or {}
        self.vehicles = api.get("/api/vehicles", include_inactive=bool(trip))
        self.date = date_edit()
        self.vehicle = QComboBox()
        fill_combo(self.vehicle, self.vehicles, lambda v: v["name"] + (f"  ({v['plate']})" if v.get("plate") else ""),
                   selected=t.get("vehicle_id"))
        self.vehicle.currentIndexChanged.connect(self._vehicle_changed)
        self.driver = QLineEdit(t.get("driver") or "")
        self.start = _spin()
        self.end = _spin()
        self.distance = _spin()
        self.distance.setSuffix(" km")
        for s in (self.start, self.end):
            s.valueChanged.connect(self._odometer)
        self.purpose = QLineEdit(t.get("purpose") or "")
        self.purpose.setPlaceholderText("For example: Site visit, Rose Hall")
        self.customer = QComboBox()
        fill_combo(self.customer, api.get("/api/customers"), lambda c: c["name"], selected=t.get("customer_id"),
                   blank="(no customer)")
        self.customer.currentIndexChanged.connect(self._customer_changed)
        self.job = QComboBox()
        self.billable = QCheckBox("Bill this trip to the customer")
        self.billable.setChecked(t.get("billable", False))
        self.notes = QLineEdit(t.get("notes") or "")
        self.info = rich("")
        odo = QHBoxLayout()
        for w in (QLabel("Start"), self.start, QLabel("End"), self.end):
            odo.addWidget(w)
        form = QFormLayout(self)
        for label, w in (("Date", self.date), ("Vehicle *", self.vehicle), ("Driver", self.driver)):
            form.addRow(label, w)
        form.addRow("Odometer", odo)
        for label, w in (("Distance *", self.distance), ("Purpose *", self.purpose), ("Customer", self.customer),
                         ("Job", self.job), ("", self.billable), ("Notes", self.notes), ("", self.info)):
            form.addRow(label, w)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setEnabled(not t.get("invoice_id"))
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._customer_changed()
        if trip:
            set_date(self.date, t["trip_date"])
            self.start.setValue(float(t.get("start_odometer") or 0))
            self.end.setValue(float(t.get("end_odometer") or 0))
            self.distance.setValue(float(t["distance"]))
            self.job.setCurrentIndex(max(0, self.job.findData(t.get("job_id"))))
            if t.get("invoice_id"):
                self.info.setText(f"<span style='color:{GREY}'>Invoiced on {esc(t['invoice_number'])}; void the "
                                  "invoice to change this trip.</span>")
        else:
            self._vehicle_changed()

    def _vehicle_changed(self, *_a):
        v = next((x for x in self.vehicles if x["id"] == self.vehicle.currentData()), None)
        if v and v.get("last_odometer") and not self.trip:
            self.start.setValue(float(v["last_odometer"]))

    def _odometer(self, *_a):
        if self.end.value() > self.start.value() > 0 or (self.start.value() == 0 and self.end.value() > 0):
            if self.start.value():
                self.distance.setValue(self.end.value() - self.start.value())

    def _customer_changed(self, *_a):
        from client.ui.sales2 import fill_jobs

        fill_jobs(self.job, self.api, self.customer.currentData())

    def save(self) -> None:
        odo = self.start.value() > 0 and self.end.value() > 0
        body = {"trip_date": get_date(self.date).isoformat(), "vehicle_id": self.vehicle.currentData(),
                "driver": self.driver.text().strip() or None,
                "start_odometer": f"{self.start.value():.1f}" if odo else None,
                "end_odometer": f"{self.end.value():.1f}" if odo else None,
                "distance": f"{self.distance.value():.1f}", "purpose": self.purpose.text().strip(),
                "customer_id": self.customer.currentData(), "job_id": self.job.currentData(),
                "billable": self.billable.isChecked(), "notes": self.notes.text().strip() or None}
        if body["vehicle_id"] is None:
            show_error(self, ValueError("Add a vehicle first (Lists > Vehicles)."))
            return
        try:
            self.saved = (self.api.put(f"/api/mileage/trips/{self.trip['id']}", body) if self.trip
                          else self.api.post("/api/mileage/trips", body))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class MileageRatesDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Mileage rates")
        self.resize(560, 400)
        self.table = _table(["From", "Cost per km", "Billing rate per km"], 0)
        self.on = date_edit(date(date.today().year, 1, 1))
        self.cost = _spin(2, 100000)
        self.bill = _spin(2, 100000)
        add = QPushButton("Save rates")
        add.setEnabled(can(api, "lists.edit"))
        add.clicked.connect(self.save)
        note = rich(f"<span style='color:{GREY}'>The <b>cost</b> per km values trips in the mileage reports (fuel, "
                    "wear and insurance). The <b>billing rate</b> is what a customer is charged for a billable trip. "
                    "Each trip uses the rates in force on its date.</span>")
        note.setWordWrap(True)
        row = QHBoxLayout()
        for w in (QLabel("From"), self.on, QLabel("Cost"), self.cost, QLabel("Billing"), self.bill, add):
            row.addWidget(w)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        lay.addWidget(box)
        self.refresh()

    def refresh(self):
        rows = self.api.get("/api/mileage/rates")
        self.table.setRowCount(len(rows))
        for r, x in enumerate(rows):
            for c, text in enumerate((fmt_date(x["effective_from"]), fmt_money(x["cost_rate"]),
                                      fmt_money(x["billing_rate"]))):
                self.table.setItem(r, c, _cell(text, right=c > 0))
        if rows:
            self.cost.setValue(float(rows[0]["cost_rate"]))
            self.bill.setValue(float(rows[0]["billing_rate"]))

    def save(self):
        try:
            self.api.post("/api/mileage/rates", {"effective_from": get_date(self.on).isoformat(),
                                                 "cost_rate": f"{self.cost.value():.2f}",
                                                 "billing_rate": f"{self.bill.value():.2f}"})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.refresh()


class InvoiceMileageDialog(QDialog):
    def __init__(self, api: ApiClient, customer_id: Optional[int] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("Invoice billable mileage")
        self.resize(820, 460)
        self.all = api.get("/api/mileage/trips", unbilled=True)
        ids = {t["customer_id"] for t in self.all}
        self.customer = QComboBox()
        fill_combo(self.customer, [c for c in api.get("/api/customers") if c["id"] in ids], lambda c: c["name"],
                   selected=customer_id, blank="Choose a customer…")
        self.customer.currentIndexChanged.connect(self.load)
        self.date = date_edit()
        self.table = _table(["Bill", "Date", "Vehicle", "Purpose", "Km", "Amount"], 3)
        self.table.itemChanged.connect(self.update_total)
        self.total = rich("")
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Create invoice", QDialogButtonBox.AcceptRole)
        self.post.setEnabled(can(api, "invoices.post"))
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow("Customer", self.customer)
        form.addRow("Invoice date", self.date)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.total)
        lay.addWidget(box)
        self.load()

    def load(self, *_a):
        cid = self.customer.currentData()
        self.trips = [t for t in self.all if t["customer_id"] == cid]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.trips))
        for r, t in enumerate(self.trips):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            tick.setCheckState(Qt.Checked)
            self.table.setItem(r, 0, tick)
            for c, text in enumerate((fmt_date(t["trip_date"]), t["vehicle"], t["purpose"], km(t["distance"]),
                                      fmt_money(t["billing"]) if t["billing"] else "no rate"), start=1):
                self.table.setItem(r, c, _cell(text, right=c >= 4))
        self.table.blockSignals(False)
        self.update_total()

    def chosen(self) -> list[dict]:
        return [t for r, t in enumerate(self.trips) if self.table.item(r, 0).checkState() == Qt.Checked]

    def update_total(self, *_a):
        trips = self.chosen()
        total = sum((money(t["billing"] or 0) for t in trips), Decimal("0"))
        self.total.setText(f"{len(trips)} trip(s), {km(sum((Decimal(t['distance']) for t in trips), Decimal(0)))} km: "
                           f"<b>{fmt_money(total)}</b> before GCT. One invoice line per trip.")
        self.post.setEnabled(bool(trips) and can(self.api, "invoices.post"))

    def save(self):
        try:
            self.saved = self.api.post("/api/mileage/invoice", {
                "customer_id": self.customer.currentData(), "trip_ids": [t["id"] for t in self.chosen()],
                "invoice_date": get_date(self.date).isoformat()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class MileagePanel(ListPanel):
    title = "Mileage"
    new_label = "Record trip"
    new_permission = "lists.edit"
    inactive_toggle = False

    def columns(self):
        return [Column("Date", lambda r: fmt_date(r["trip_date"])), Column("Vehicle", lambda r: r["vehicle"]),
                Column("Driver", lambda r: r.get("driver") or ""), Column("Purpose", lambda r: r["purpose"], stretch=True),
                Column("Customer", lambda r: r.get("customer_name") or ""), Column("Km", lambda r: km(r["distance"]), RIGHT),
                Column("Cost", lambda r: fmt_money(r["cost"]) if r.get("cost") else "", RIGHT),
                Column("Billable", lambda r: fmt_money(r["billing"]) if r.get("billing") else "", RIGHT),
                Column("Invoice", lambda r: r.get("invoice_number") or ("to bill" if r["billable"] else ""),
                       color=lambda r: RED if r["billable"] and not r.get("invoice_id") else None)]

    def load(self):
        return self.api.get("/api/mileage/trips")

    def summary(self, rows):
        return f"{len(rows)} trips · {km(sum((Decimal(r['distance']) for r in rows), Decimal(0)))} km"

    def add_buttons(self, layout):
        rates = QPushButton("Rates…")
        rates.clicked.connect(lambda: MileageRatesDialog(self.api, self).exec() and None or self.refresh())
        inv = QPushButton("Invoice mileage…")
        inv.setEnabled(can(self.api, "invoices.post"))
        inv.clicked.connect(self.invoice)
        layout.addWidget(rates)
        layout.addWidget(inv)

    def invoice(self):
        if InvoiceMileageDialog(self.api, None, self).exec():
            self.refresh()

    def on_new(self):
        if TripDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if TripDialog(self.api, row, self).exec():
            self.refresh()


# -- intercompany --------------------------------------------------------------------------------

KINDS = [("charge", "We charge them (a fee or a recharge)"), ("send", "We send them money (a loan or repayment)"),
         ("charged", "They charge us"), ("receive", "They send us money")]


class IntercompanyDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("New intercompany transaction")
        self.setMinimumWidth(640)
        self.companies = [c for c in api.get("/api/intercompany/companies") if c["can_post"]]
        self.company = QComboBox()
        fill_combo(self.company, self.companies, lambda c: c["name"], blank="Choose the other company…")
        self.company.currentIndexChanged.connect(self._load_theirs)
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(label, k)
        self.kind.currentIndexChanged.connect(self._defaults)
        self.date = date_edit()
        self.amount = _spin(2, 9_999_999_999)
        self.memo = QLineEdit()
        self.mine_all = [a for a in api.get("/api/accounts") if a.get("system_key") != "intercompany"
                         and a["subtype"] not in ("accounts_receivable", "accounts_payable") and not a.get("currency")]
        self.theirs_all: list[dict] = []
        self.mine = QComboBox()
        self.theirs = QComboBox()
        self.explain = rich("")
        self.explain.setWordWrap(True)
        form = QFormLayout(self)
        for label, w in (("Other company *", self.company), ("What happened", self.kind), ("Date", self.date),
                         ("Amount *", self.amount), ("Our account", self.mine), ("Their account", self.theirs),
                         ("Memo", self.memo), ("", self.explain)):
            form.addRow(label, w)
        if not self.companies:
            form.addRow("", rich(f"<span style='color:{RED}'>No other company you can post in. You need a login with "
                                 "the same username, allowed to post journal entries, in the other company.</span>"))
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Post in both companies", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._defaults()

    def _pick(self, combo, accounts, want_money: bool, want_type: str):
        keep = combo.currentData()
        pool = [a for a in accounts if a["subtype"] in ("bank", "cash")] if want_money else accounts
        if want_money:
            default = next((a["id"] for a in pool if a.get("system_key") == "bank"), None)
        else:  # fees between companies: Professional Fees / Service Income, if the chart has them
            prefer = "professional fees" if want_type == "expense" else "service income"
            default = next((a["id"] for a in pool if a["name"].lower() == prefer),
                           next((a["id"] for a in pool if a["type"] == want_type), None))
        fill_combo(combo, pool, account_label, selected=keep if any(a["id"] == keep for a in pool) else default)

    def _defaults(self, *_a):
        k = self.kind.currentData()
        money_kind = k in ("send", "receive")
        self._pick(self.mine, self.mine_all, money_kind, "income" if k == "charge" else "expense")
        self._pick(self.theirs, self.theirs_all, money_kind, "expense" if k == "charge" else "income")
        other = self.company.currentText() if self.company.currentData() else "the other company"
        text = {"charge": f"We record the income and {other} records the expense; they owe us.",
                "send": f"Money leaves our bank and arrives in {other}'s; they owe us (or owe us less).",
                "charged": f"{other} records the income and we record the expense; we owe them.",
                "receive": f"Money leaves {other}'s bank and arrives in ours; we owe them (or they owe us less)."}[k]
        self.explain.setText(f"<span style='color:{GREY}'>{esc(text)} Both companies' Intercompany Balances "
                             "accounts are updated at once.</span>")

    def _load_theirs(self, *_a):
        cid = self.company.currentData()
        try:
            self.theirs_all = [a for a in self.api.get(f"/api/intercompany/companies/{cid}/accounts")
                               if a.get("system_key") != "intercompany" and not a.get("currency")
                               and a["subtype"] not in ("accounts_receivable", "accounts_payable")] if cid else []
        except ApiError as exc:
            show_error(self, exc)
            self.theirs_all = []
        self._defaults()

    def save(self):
        body = {"company_id": self.company.currentData(), "kind": self.kind.currentData(),
                "entry_date": get_date(self.date).isoformat(), "amount": f"{self.amount.value():.2f}",
                "my_account_id": self.mine.currentData(), "their_account_id": self.theirs.currentData(),
                "memo": self.memo.text().strip() or None}
        if not body["company_id"]:
            show_error(self, ValueError("Choose the other company."))
            return
        try:
            self.saved = self.api.post("/api/intercompany", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class IntercompanyPanel(QWidget):
    title = "Intercompany"

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.balances = _table(["Company", "Our books", "Their books", "", "Entries"], 0)
        self.balances.setMaximumHeight(170)
        self.entries = _table(["Number", "Date", "Company", "What happened", "Our account", "Amount", "Their no.",
                               "Status"], 3)
        self.entries.doubleClicked.connect(self.void)
        new = QPushButton("New intercompany transaction…")
        new.setEnabled(can(api, "journal.post"))
        new.clicked.connect(self.new)
        void = QPushButton("Void…")
        void.setEnabled(can(api, "journal.post"))
        void.clicked.connect(self.void)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        bottom = QHBoxLayout()
        for w in (new, void):
            bottom.addWidget(w)
        bottom.addStretch(1)
        bottom.addWidget(refresh)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<h2>Intercompany</h2>"))
        lay.addWidget(rich("<b>Balances</b> (positive: they owe us; negative: we owe them), checked against each "
                           "company's own books"))
        lay.addWidget(self.balances)
        lay.addWidget(rich("<b>Transactions</b>"))
        lay.addWidget(self.entries, 1)
        lay.addLayout(bottom)
        self.refresh()

    def refresh(self, *_a):
        try:
            bal = self.api.get("/api/intercompany/balances")
            self.rows = self.api.get("/api/intercompany")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.balances.setRowCount(len(bal))
        for r, b in enumerate(bal):
            ok = b["matches"]
            status = "Matches" if ok else ("Can't check" if b["theirs"] is None else "Doesn't match")
            for c, (text, right, colour) in enumerate(((b["name"], False, None), (fmt_money(b["ours"]), True, None),
                                                       (fmt_money(b["theirs"]) if b["theirs"] is not None else "", True,
                                                        None), (status, False, GREEN if ok else RED),
                                                       (b["entries"], True, None))):
                self.balances.setItem(r, c, _cell(text, right, colour))
        self.entries.setRowCount(len(self.rows))
        for r, e in enumerate(self.rows):
            grey = GREY if e["status"] == "void" else None
            for c, text in enumerate((e["number"], fmt_date(e["entry_date"]), e["company_name"], e["kind_label"],
                                      e["account"], fmt_money(e["amount"]), e.get("their_number") or "",
                                      e["status"].capitalize())):
                self.entries.setItem(r, c, _cell(text, right=c == 5, colour=grey))

    def new(self):
        if IntercompanyDialog(self.api, self).exec():
            self.refresh()

    def void(self, *_a):
        r = self.entries.currentRow()
        if r < 0 or self.rows[r]["status"] != "posted":
            return
        from PySide6.QtWidgets import QInputDialog

        e = self.rows[r]
        reason, ok = QInputDialog.getText(self, "Void", f"Void {e['number']}? It's voided in {e['company_name']} "
                                                        "too.\n\nReason:")
        if ok:
            try:
                self.api.post(f"/api/intercompany/{e['id']}/void", {"reason": reason})
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()


# -- accountant's copy ---------------------------------------------------------------------------

def copy_status(api: ApiClient) -> Optional[dict]:
    try:
        return api.get("/api/accountant-copy")["status"]
    except ApiError:
        return None


def banner_text(st: Optional[dict]) -> str:
    if not st:
        return ""
    d = fmt_date(st["dividing_date"])
    if st["mode"] == "client":
        return f"Accountant's copy out: nothing on or before {d} can be changed"
    return f"Accountant's copy of {st['client_name']} (dividing date {d})"


class AccountantCopyDialog(QDialog):
    """Company > Accountant's Copy…: make one, import the changes, or (in a copy) export them."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Accountant's copy")
        self.resize(760, 520)
        self.lay = QVBoxLayout(self)
        self.build()

    def _clear(self):
        while self.lay.count():
            item = self.lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.setParent(None)
            elif item.layout():
                sub = item.layout()
                while sub.count():
                    x = sub.takeAt(0).widget()
                    if x:
                        x.hide()
                        x.setParent(None)

    def build(self):
        self._clear()
        st = self.st = copy_status(self.api)
        if st and st["mode"] == "accountant":
            return self._accountant(st)
        if st and st["mode"] == "client":
            return self._client_out(st)
        return self._client_new()

    def _row(self, *buttons):
        row = QHBoxLayout()
        for b in buttons:
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.lay.addLayout(row)

    def _client_new(self):
        text = rich(
            "<h3>Send your accountant a copy of your books</h3>"
            "<p>Your accountant can make adjustments (journal entries, new or renamed accounts) in their copy "
            "while you carry on working.</p>"
            "<p><b>The dividing date</b> is usually the end of the period they are reviewing. Until their "
            "changes come back, nothing dated on or before it can be posted, voided or changed here. Work dated "
            "after it carries on as normal.</p>"
            "<p>When they send back their changes file, use <b>Import accountant's changes</b> here. That applies "
            "their adjustments and lifts the restriction.</p>")
        text.setWordWrap(True)
        self.dividing = date_edit(date(date.today().year, 1, 1) - timedelta(days=1))
        form = QFormLayout()
        form.addRow("Dividing date", self.dividing)
        make = QPushButton("Create accountant's copy…")
        make.setEnabled(can(self.api, "settings.manage"))
        make.clicked.connect(lambda: self.create())
        self.lay.addWidget(text)
        self.lay.addLayout(form)
        self.lay.addStretch(1)
        self._row(make)

    def create(self, save_to: Optional[str] = None):
        d = get_date(self.dividing)
        try:
            self.api._request("POST", "/api/accountant-copy", timeout=900, json={"dividing_date": d.isoformat()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.save_copy(save_to)
        self.build()

    def save_copy(self, save_to: Optional[str] = None):
        name = f"Accountant's copy {fmt_date(self.st['dividing_date']) if self.st else ''}".strip() + ".acopy"
        path = save_to or QFileDialog.getSaveFileName(self, "Save the accountant's copy", str(Path.home() / name),
                                                      "Accountant's copy (*.acopy)")[0]
        if not path:
            return
        try:
            Path(path).write_bytes(self.api.get_bytes("/api/accountant-copy/file"))
        except (ApiError, OSError) as exc:
            show_error(self, exc)
            return
        self.saved_path = path
        if save_to is None:
            QMessageBox.information(self, "Saved", f"Saved {Path(path).name}. Send it to your accountant (by "
                                                   "email or a USB drive). It contains all your books, so keep it safe.")

    def _client_out(self, st):
        d = fmt_date(st["dividing_date"])
        text = rich(f"<h3>Your accountant has a copy of your books</h3>"
                    f"<p>Made on {fmt_date(st['created_at'][:10])} by {esc(st['created_by'])}, with dividing date "
                    f"<b>{d}</b>. Nothing on or before {d} can be posted, voided or changed until their changes are "
                    "imported.</p>"
                    "<p><b>Import accountant's changes</b>: choose the changes file they sent back. You can review it "
                    "before anything is posted.</p>"
                    "<p><b>Remove restriction</b>: if your accountant won't be sending changes. Their changes can't be "
                    "imported afterwards.</p>")
        text.setWordWrap(True)
        self.lay.addWidget(text)
        self.preview_box = rich("")
        self.preview_box.setWordWrap(True)
        self.lay.addWidget(self.preview_box, 1)
        imp = QPushButton("Import accountant's changes…")
        again = QPushButton("Save the copy file again…")
        remove = QPushButton("Remove restriction…")
        for b in (imp, again, remove):
            b.setEnabled(can(self.api, "settings.manage"))
        imp.clicked.connect(lambda: self.import_changes())
        again.clicked.connect(lambda: self.save_copy())
        remove.clicked.connect(self.remove)
        self._row(imp, again, remove)

    def import_changes(self, path: Optional[str] = None, confirm: bool = True) -> Optional[dict]:
        path = path or QFileDialog.getOpenFileName(self, "Accountant's changes", str(Path.home()),
                                                   "Accountant's changes (*.achanges);;All files (*)")[0]
        if not path:
            return None
        body = {"filename": Path(path).name, "content_base64": base64.b64encode(Path(path).read_bytes()).decode()}
        try:
            p = self.api.post("/api/accountant-copy/changes/preview", body)
        except ApiError as exc:
            show_error(self, exc)
            return None
        self.show_preview(p)
        if confirm and QMessageBox.question(self, "Import", "Post these changes from your accountant?") != \
                QMessageBox.Yes:
            return None
        try:
            result = self.api.post("/api/accountant-copy/changes/import", body)
        except ApiError as exc:
            show_error(self, exc)
            return None
        if confirm:
            a = result["applied"]
            QMessageBox.information(self, "Imported", f"Posted {a['entries']} journal entries, voided {a['voids']}, "
                                                      f"{a['accounts_new']} new and {a['accounts_changed']} changed "
                                                      "accounts. The restriction is lifted."
                                    + ("\n\n" + "\n".join(result["notes"]) if result["notes"] else ""))
        self.build()
        return result

    def show_preview(self, p: dict):
        parts = [f"<b>Changes from {esc(p.get('accountant') or 'your accountant')}</b> "
                 f"(exported {fmt_date(p['exported_at'][:10])})<ul>"]
        for a in p["accounts_new"]:
            parts.append(f"<li>New account {esc(a['code'])} {esc(a['name'])}</li>")
        for a in p["accounts_changed"]:
            parts.append(f"<li>Account {esc(a['old_code'])} {esc(a['old_name'])} becomes {esc(a['code'])} "
                         f"{esc(a['name'])}</li>")
        for e in p["entries"]:
            parts.append(f"<li>Journal entry {fmt_date(e['entry_date'])}: {esc(e.get('memo') or '')} "
                         f"({fmt_money(e['total'])})</li>")
        for v in p["voids"]:
            parts.append(f"<li>Void {esc(v['number'])} ({fmt_date(v['entry_date'])}, {esc(v.get('memo') or '')})"
                         f"{': ' + esc(v['reason']) if v.get('reason') else ''}</li>")
        parts.append("</ul>")
        if hasattr(self, "preview_box"):
            self.preview_box.setText("".join(parts))

    def remove(self):
        if QMessageBox.question(self, "Remove restriction",
                                "Remove the restriction? Your accountant's changes can't be imported afterwards.") \
                != QMessageBox.Yes:
            return
        try:
            self.api.delete("/api/accountant-copy")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.build()

    def _accountant(self, st):
        d = fmt_date(st["dividing_date"])
        text = rich(f"<h3>Accountant's copy of {esc(st['client_name'])}</h3>"
                    f"<p>Dividing date <b>{d}</b>. Here you can make journal entries dated on or before {d}, void "
                    "journal entries, and add or change accounts. When you're done, export your changes and send "
                    "the file to your client to import.</p>")
        text.setWordWrap(True)
        self.lay.addWidget(text)
        self.changes = _table(["Change", "Date", "Details", "Amount"], 2)
        self.lay.addWidget(self.changes, 1)
        try:
            ch = self.api.get("/api/accountant-copy/changes")
        except ApiError as exc:
            show_error(self, exc)
            ch = {"accounts_new": [], "accounts_changed": [], "entries": [], "voids": []}
        rows = ([("New account", "", f"{a['code']} {a['name']}", "") for a in ch["accounts_new"]]
                + [("Changed account", "", f"{a['old_code']} {a['old_name']} → {a['code']} {a['name']}", "")
                   for a in ch["accounts_changed"]]
                + [("Journal entry", fmt_date(e["entry_date"]), f"{e['number']}: {e.get('memo') or ''}",
                    fmt_money(e["total"])) for e in ch["entries"]]
                + [("Void", fmt_date(v["entry_date"]), f"{v['number']}: {v.get('memo') or ''}", "") for v in ch["voids"]])
        self.changes.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                self.changes.setItem(r, c, _cell(text, right=c == 3))
        export = QPushButton("Export changes…")
        export.clicked.connect(lambda: self.export())
        self._row(export)

    def export(self, save_to: Optional[str] = None):
        name = f"Accountant changes {self.st['client_name']}.achanges"
        path = save_to or QFileDialog.getSaveFileName(self, "Export changes", str(Path.home() / name),
                                                      "Accountant's changes (*.achanges)")[0]
        if not path:
            return
        try:
            Path(path).write_bytes(self.api.get_bytes("/api/accountant-copy/changes/file"))
        except (ApiError, OSError) as exc:
            show_error(self, exc)
            return
        if save_to is None:
            QMessageBox.information(self, "Exported", f"Saved {Path(path).name}. Send it to your client: they "
                                                      "import it under Company > Accountant's Copy.")


def open_client_copy(parent, api: ApiClient, path: Optional[str] = None) -> Optional[dict]:
    """The accountant opens a copy sent by a client, as a company of its own."""
    path = path or QFileDialog.getOpenFileName(parent, "Open a client's accountant's copy", str(Path.home()),
                                               "Accountant's copy (*.acopy)")[0]
    if not path:
        return None
    try:
        return api._request("POST", "/api/companies/accountant-copy", timeout=900,
                            json={"filename": Path(path).name,
                                  "content_base64": base64.b64encode(Path(path).read_bytes()).decode()})
    except ApiError as exc:
        show_error(parent, exc)
        return None
