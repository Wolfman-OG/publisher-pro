"""Stage 11 screens: employees, timesheets, pay runs (prepare, approve, pay,
payslips), statutory payments, payroll settings and rates, pay calculator."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, RIGHT, Column, ListPanel, account_label, can, confirm, date_edit, esc,
                              fill_combo, fmt_date, fmt_money, fmt_qty, get_date, money, rich, set_date, show_error,
                              to_decimal, AMBER, BLUE)

FREQUENCIES = [("monthly", "Monthly"), ("fortnightly", "Fortnightly"), ("weekly", "Weekly")]
STATUS_COLOURS = {"draft": AMBER, "posted": BLUE, "paid": GREEN, "void": RED}
EXEMPT = [("nis", "No NIS (aged 70 or over, or otherwise exempt)"), ("nht", "No NHT (aged 65 or over)"),
          ("education_tax", "No Education Tax"), ("threshold", "No tax-free threshold (non-resident)"),
          ("heart", "No HEART levy for this employee")]  # Jamaica; other countries come from their pack


def pack(api) -> dict:
    """The company's country's payroll pack: its deductions, labels, exemptions and rate kinds."""
    from client.ui.country import profile

    p = (profile(api) or {}).get("payroll") or {}
    if not p.get("keys"):
        p = {"code": "JM", "keys": ["paye", "nis", "nht", "education_tax", "heart"],
             "short": {"paye": "PAYE", "nis": "NIS", "nht": "NHT", "education_tax": "Ed. Tax", "heart": "HEART"},
             "employee_keys": ["nis", "nht", "education_tax", "paye"], "exempt": EXEMPT,
             "levy": "The company pays the HEART/NSTA levy (3% employer)"}
    return p


def money_spin(maximum: float = 999_999_999) -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(0, maximum)
    w.setDecimals(2)
    w.setGroupSeparatorShown(True)
    return w


class ItemsTable(QWidget):
    """Allowances and deductions: name, earning/deduction, amount, taxed?"""

    def __init__(self, items: list, parent=None) -> None:
        super().__init__(parent)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Kind", "Amount each pay", "Taxed"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        add = QPushButton("Add")
        add.clicked.connect(lambda: self.add_row())
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        for it in items or []:
            self.add_row(it)

    def add_row(self, it: Optional[dict] = None) -> None:
        it = it or {"name": "", "kind": "earning", "amount": "0", "taxable": True}
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(it["name"]))
        kind = QComboBox()
        kind.addItem("Earning", "earning")
        kind.addItem("Deduction", "deduction")
        kind.setCurrentIndex(kind.findData(it["kind"]))
        self.table.setCellWidget(r, 1, kind)
        amt = QTableWidgetItem(fmt_money(it["amount"]))
        amt.setTextAlignment(RIGHT)
        self.table.setItem(r, 2, amt)
        taxed = QCheckBox()
        taxed.setChecked(bool(it.get("taxable", True)))
        self.table.setCellWidget(r, 3, taxed)

    def items(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            if not name:
                continue
            out.append({"name": name, "kind": self.table.cellWidget(r, 1).currentData(),
                        "amount": str(money(self.table.item(r, 2).text())),
                        "taxable": self.table.cellWidget(r, 3).isChecked()})
        return out


# -- employees ------------------------------------------------------------------------------------------

class EmployeeDialog(QDialog):
    def __init__(self, api: ApiClient, emp: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.emp = emp
        self.saved: Optional[dict] = None
        self.setWindowTitle(f"Employee {emp['number']}: {emp['name']}" if emp else "New employee")
        self.resize(640, 560)
        e = emp or {}
        tabs = QTabWidget()
        # Details
        self.first = QLineEdit(e.get("first_name", ""))
        self.last = QLineEdit(e.get("last_name", ""))
        self.job = QLineEdit(e.get("job_title") or "")
        from client.ui.country import profile

        cp = profile(api)
        self.trn = QLineEdit(e.get("trn") or "")
        self.trn.setPlaceholderText(cp.get("tax_id_hint") or "")
        self.nis = QLineEdit(e.get("nis_number") or "")
        self.address = QPlainTextEdit(e.get("address") or "")
        self.address.setFixedHeight(56)
        self.phone = QLineEdit(e.get("phone") or "")
        self.email = QLineEdit(e.get("email") or "")
        self.dob, self.has_dob = self._opt_date(e.get("date_of_birth"))
        self.hired, self.has_hired = self._opt_date(e.get("hire_date"))
        self.left, self.has_left = self._opt_date(e.get("leave_date"))
        self.active = QCheckBox("Active (included in pay runs)")
        self.active.setChecked(e.get("is_active", True))
        details = QWidget()
        f = QFormLayout(details)
        name_row = QHBoxLayout()
        name_row.addWidget(self.first)
        name_row.addWidget(self.last)
        f.addRow("First and last name *", name_row)
        f.addRow("Job title", self.job)
        f.addRow(cp.get("tax_id", "TRN"), self.trn)
        f.addRow(cp.get("social_id", "NIS number"), self.nis)
        f.addRow("Address", self.address)
        f.addRow("Phone", self.phone)
        f.addRow("Email", self.email)
        f.addRow("Date of birth", self._row(self.has_dob, self.dob))
        f.addRow("Started", self._row(self.has_hired, self.hired))
        f.addRow("Left", self._row(self.has_left, self.left))
        f.addRow("", self.active)
        tabs.addTab(details, "Details")
        # Pay
        self.freq = QComboBox()
        for k, label in FREQUENCIES:
            self.freq.addItem(label, k)
        self.freq.setCurrentIndex(self.freq.findData(e.get("pay_frequency", "monthly")))
        self.pay_type = QComboBox()
        self.pay_type.addItem("Salary (a yearly amount)", "salary")
        self.pay_type.addItem("Hourly", "hourly")
        self.pay_type.setCurrentIndex(self.pay_type.findData(e.get("pay_type", "salary")))
        self.salary = money_spin()
        self.salary.setValue(float(to_decimal(e.get("annual_salary"))))
        self.rate = money_spin(1_000_000)
        self.rate.setValue(float(to_decimal(e.get("hourly_rate"))))
        self.hours = QDoubleSpinBox()
        self.hours.setRange(1, 80)
        self.hours.setValue(float(to_decimal(e.get("standard_hours") or 40)))
        self.hours.setSuffix(" hours a week")
        self.ot = QDoubleSpinBox()
        self.ot.setRange(1, 3)
        self.ot.setSingleStep(0.25)
        self.ot.setValue(float(to_decimal(e.get("overtime_multiplier") or "1.5")))
        self.ot.setSuffix(" × normal rate")
        self.pension = QDoubleSpinBox()
        self.pension.setRange(0, 100)
        self.pension.setSuffix(" % of pay")
        self.pension.setValue(float(to_decimal(e.get("pension_percent"))))
        self.er_pension = QDoubleSpinBox()
        self.er_pension.setRange(0, 100)
        self.er_pension.setSuffix(" % of pay")
        self.er_pension.setValue(float(to_decimal(e.get("employer_pension_percent"))))
        pay = QWidget()
        p = QFormLayout(pay)
        p.addRow("Paid", self.freq)
        p.addRow("Pay type", self.pay_type)
        p.addRow("Yearly salary", self.salary)
        p.addRow("Hourly rate", self.rate)
        p.addRow("Normal week", self.hours)
        p.addRow("Overtime", self.ot)
        p.addRow("Pension (employee, approved scheme)", self.pension)
        p.addRow("Pension (employer)", self.er_pension)
        self.pay_type.currentIndexChanged.connect(self._pay_type)
        self._pay_type()
        tabs.addTab(pay, "Pay")
        self.items = ItemsTable(e.get("recurring") or [])
        items_tab = QWidget()
        il = QVBoxLayout(items_tab)
        il.addWidget(QLabel("Allowances and deductions paid or taken every pay day (a travel allowance, a "
                            "staff loan, union dues). Untick 'Taxed' for allowances that aren't taxable."))
        il.addWidget(self.items)
        tabs.addTab(items_tab, "Allowances and deductions")
        # Exemptions and bank
        self.exempt = {}
        other = QWidget()
        o = QFormLayout(other)
        current = e.get("exemptions") or {}
        for k, label in pack(api).get("exempt") or EXEMPT:
            cb = QCheckBox(label)
            cb.setChecked(bool(current.get(k)))
            self.exempt[k] = cb
            o.addRow("", cb)
        self.bank = QLineEdit(e.get("bank_name") or "")
        self.bank_acc = QLineEdit(e.get("bank_account") or "")
        o.addRow("Bank", self.bank)
        o.addRow("Account number", self.bank_acc)
        self.notes = QPlainTextEdit(e.get("notes") or "")
        self.notes.setFixedHeight(60)
        o.addRow("Notes", self.notes)
        tabs.addTab(other, "Exemptions and bank")
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        if not can(api, "payroll.run"):
            box.button(QDialogButtonBox.Save).setEnabled(False)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(box)

    def _opt_date(self, value):
        w = date_edit()
        cb = QCheckBox()
        if value:
            set_date(w, value)
            cb.setChecked(True)
        w.setEnabled(cb.isChecked())
        cb.toggled.connect(w.setEnabled)
        return w, cb

    @staticmethod
    def _row(cb, w) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(cb)
        row.addWidget(w)
        row.addStretch(1)
        return row

    def _pay_type(self, *_a) -> None:
        hourly = self.pay_type.currentData() == "hourly"
        self.salary.setEnabled(not hourly)
        self.rate.setEnabled(hourly)

    def body(self) -> dict:
        def opt(t):
            return t.strip() or None

        return {"first_name": self.first.text().strip(), "last_name": self.last.text().strip(),
                "job_title": opt(self.job.text()), "trn": opt(self.trn.text()), "nis_number": opt(self.nis.text()),
                "address": opt(self.address.toPlainText()), "phone": opt(self.phone.text()),
                "email": opt(self.email.text()),
                "date_of_birth": get_date(self.dob).isoformat() if self.has_dob.isChecked() else None,
                "hire_date": get_date(self.hired).isoformat() if self.has_hired.isChecked() else None,
                "leave_date": get_date(self.left).isoformat() if self.has_left.isChecked() else None,
                "pay_frequency": self.freq.currentData(), "pay_type": self.pay_type.currentData(),
                "annual_salary": f"{self.salary.value():.2f}", "hourly_rate": f"{self.rate.value():.2f}",
                "standard_hours": f"{self.hours.value():.2f}", "overtime_multiplier": f"{self.ot.value():.2f}",
                "pension_percent": f"{self.pension.value():.3f}",
                "employer_pension_percent": f"{self.er_pension.value():.3f}",
                "exemptions": {k: cb.isChecked() for k, cb in self.exempt.items() if cb.isChecked()},
                "recurring": self.items.items(), "bank_name": opt(self.bank.text()),
                "bank_account": opt(self.bank_acc.text()), "notes": opt(self.notes.toPlainText()),
                "is_active": self.active.isChecked()}

    def save(self) -> None:
        try:
            self.saved = (self.api.put(f"/api/payroll/employees/{self.emp['id']}", self.body()) if self.emp
                          else self.api.post("/api/payroll/employees", self.body()))
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class EmployeesPanel(ListPanel):
    title = "Employees"
    new_label = "New employee"
    new_permission = "payroll.run"

    def columns(self):
        freq = dict(FREQUENCIES)

        def pay(r):
            if r["pay_type"] == "salary":
                return f"{fmt_money(r['annual_salary'])} a year"
            return f"{fmt_money(r['hourly_rate'])} an hour"

        return [Column("No.", lambda r: r["number"]), Column("Name", lambda r: r["name"], stretch=True),
                Column("Job", lambda r: r.get("job_title") or ""), Column("Paid", lambda r: freq[r["pay_frequency"]]),
                Column("Pay", pay, RIGHT), Column(_w("TRN"), lambda r: r.get("trn") or "")]

    def load(self):
        return self.api.get("/api/payroll/employees", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if EmployeeDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if EmployeeDialog(self.api, row, self).exec():
            self.refresh()


# -- timesheets -------------------------------------------------------------------------------------------

class TimesheetsPanel(QWidget):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        today = date.today()
        self.date_from = date_edit(today.replace(day=1))
        self.date_to = date_edit(today)
        self.employee = QComboBox()
        fill_combo(self.employee, api.get("/api/payroll/employees"), lambda e: e["name"], blank="All employees")
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(self.refresh)
        self.employee.currentIndexChanged.connect(self.refresh)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Date", "Employee", "Hours", "Overtime", "Note", "Paid in", "Job"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.total = QLabel()
        add = QPushButton("Add hours…")
        add.setEnabled(can(api, "payroll.run"))
        add.clicked.connect(lambda: self.add())
        delete = QPushButton("Delete")
        delete.setEnabled(can(api, "payroll.run"))
        delete.clicked.connect(self.delete)
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Timesheets</h2>"))
        top.addStretch(1)
        for w in (self.employee, QLabel("From"), self.date_from, QLabel("to"), self.date_to):
            top.addWidget(w)
        bottom = QHBoxLayout()
        bottom.addWidget(add)
        bottom.addWidget(delete)
        bottom.addStretch(1)
        bottom.addWidget(self.total)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addLayout(bottom)
        self.rows: list[dict] = []
        self.refresh()

    def refresh(self, *_a) -> None:
        self.rows = self.api.get("/api/payroll/timesheets", date_from=get_date(self.date_from).isoformat(),
                                 date_to=get_date(self.date_to).isoformat(), employee_id=self.employee.currentData())
        self.table.setRowCount(len(self.rows))
        for r, t in enumerate(self.rows):
            for c, v in enumerate((fmt_date(t["work_date"]), t["employee_name"], fmt_qty(t["hours"]),
                                   fmt_qty(t["overtime_hours"]) if to_decimal(t["overtime_hours"]) else "",
                                   t.get("note") or "", t.get("pay_run") or "", t.get("job_name") or "")):
                item = QTableWidgetItem(v)
                if c in (2, 3):
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)
        h = sum((to_decimal(t["hours"]) for t in self.rows), Decimal(0))
        ot = sum((to_decimal(t["overtime_hours"]) for t in self.rows), Decimal(0))
        self.total.setText(f"{fmt_qty(h)} hours, {fmt_qty(ot)} overtime")

    def add(self, values: Optional[dict] = None) -> None:
        if values is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Add hours")
            emp = QComboBox()
            fill_combo(emp, self.api.get("/api/payroll/employees"), lambda e: e["name"],
                       selected=self.employee.currentData())
            day = date_edit()
            hours = QDoubleSpinBox()
            hours.setRange(0, 24)
            hours.setValue(8)
            ot = QDoubleSpinBox()
            ot.setRange(0, 24)
            note = QLineEdit()
            job = QComboBox()
            fill_combo(job, [j for j in self.api.get("/api/jobs") if j["status"] == "active"],
                       lambda j: f"{j['name']} ({j['customer_name']})", blank="(no job)")
            form = QFormLayout(dlg)
            for label, w in (("Employee", emp), ("Date", day), ("Hours", hours), ("Overtime hours", ot),
                             ("Job (for job costing)", job), ("Note", note)):
                form.addRow(label, w)
            box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
            box.accepted.connect(dlg.accept)
            box.rejected.connect(dlg.reject)
            form.addRow(box)
            if not dlg.exec():
                return
            values = {"employee_id": emp.currentData(), "work_date": get_date(day).isoformat(),
                      "hours": f"{hours.value():.2f}", "overtime_hours": f"{ot.value():.2f}",
                      "note": note.text().strip() or None, "job_id": job.currentData()}
        try:
            self.api.post("/api/payroll/timesheets", values)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.refresh()

    def delete(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            try:
                self.api._request("DELETE", f"/api/payroll/timesheets/{self.rows[r]['id']}")
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()


# -- pay runs ------------------------------------------------------------------------------------------------

def period_for(frequency: str, today: Optional[date] = None) -> tuple[date, date, date]:
    """A sensible next period: this month, the last two weeks, or this week (Monday to Sunday)."""
    t = today or date.today()
    if frequency == "monthly":
        end = date(t.year, t.month, calendar.monthrange(t.year, t.month)[1])
        return t.replace(day=1), end, end - timedelta(days=3)
    start = t - timedelta(days=t.weekday())
    if frequency == "fortnightly":
        start -= timedelta(days=7)
        return start, start + timedelta(days=13), start + timedelta(days=14)
    return start, start + timedelta(days=6), start + timedelta(days=7)


class NewPayRunDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.run: Optional[dict] = None
        self.setWindowTitle("New pay run")
        self.freq = QComboBox()
        for k, label in FREQUENCIES:
            self.freq.addItem(label, k)
        self.start, self.end, self.pay_date = date_edit(), date_edit(), date_edit()
        self.freq.currentIndexChanged.connect(self._dates)
        self._dates()
        form = QFormLayout(self)
        form.addRow("Employees paid", self.freq)
        form.addRow("Period from", self.start)
        form.addRow("to", self.end)
        form.addRow("Pay date", self.pay_date)
        form.addRow("", rich(f"<span style='color:{GREY}'>Rates in force on the pay date are used. Hours come from "
                             "the timesheets; you can change anything before approving.</span>"))
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        ok = box.addButton("Prepare pay run", QDialogButtonBox.AcceptRole)
        ok.setDefault(True)
        box.accepted.connect(self.create)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def _dates(self, *_a) -> None:
        s, e, p = period_for(self.freq.currentData())
        for w, d in ((self.start, s), (self.end, e), (self.pay_date, p)):
            set_date(w, d)

    def create(self) -> None:
        try:
            self.run = self.api.post("/api/payroll/runs", {
                "frequency": self.freq.currentData(), "period_start": get_date(self.start).isoformat(),
                "period_end": get_date(self.end).isoformat(), "pay_date": get_date(self.pay_date).isoformat()})
        except ApiError as exc:
            show_error(self, exc, "Could not prepare the pay run")
            return
        self.accept()


class PayslipDialog(QDialog):
    """Change one payslip before approval: hours and one-off items."""

    def __init__(self, line: dict, editable: bool, parent=None) -> None:
        super().__init__(parent)
        self.line = line
        self.setWindowTitle(f"Payslip: {line['employee_name']}")
        self.resize(720, 560)
        self.hours = QDoubleSpinBox()
        self.hours.setRange(0, 500)
        self.hours.setValue(float(to_decimal(line["hours"])))
        self.hours.setEnabled(line["pay_type"] == "hourly" and editable)
        self.ot = QDoubleSpinBox()
        self.ot.setRange(0, 300)
        self.ot.setValue(float(to_decimal(line["overtime_hours"])))
        self.ot.setEnabled(editable)
        self.extras = ItemsTable(line.get("extras") or [])
        self.extras.setEnabled(editable)
        detail = QTableWidget(0, 2)
        detail.setHorizontalHeaderLabels(["", "Amount"])
        detail.verticalHeader().setVisible(False)
        detail.setEditTriggers(QAbstractItemView.NoEditTriggers)
        detail.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        rows = [("Earnings", None, True)] + [(e["name"] + ("" if e["taxable"] else " (not taxed)"), e["amount"], False)
                                              for e in line["earnings"]]
        rows += [("Deductions", None, True)] + [(d["name"], d["amount"], False) for d in line["deductions"]]
        rows += [("Net pay", line["net"], True), ("Employer pays", None, True)]
        rows += [(e["name"], e["amount"], False) for e in line["employer"]]
        detail.setRowCount(len(rows))
        bold = QFont()
        bold.setBold(True)
        for r, (label, amount, strong) in enumerate(rows):
            a = QTableWidgetItem(label)
            b = QTableWidgetItem(fmt_money(amount) if amount is not None else "")
            b.setTextAlignment(RIGHT)
            if strong:
                a.setFont(bold)
                b.setFont(bold)
            detail.setItem(r, 0, a)
            detail.setItem(r, 1, b)
        form = QFormLayout()
        form.addRow("Hours", self.hours)
        form.addRow("Overtime hours", self.ot)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("One-off items for this pay day only (a bonus, an advance to take back):"))
        layout.addWidget(self.extras)
        layout.addWidget(QLabel("As worked out now (save to recalculate):"))
        layout.addWidget(detail, 1)
        for w in line.get("warnings") or []:
            layout.addWidget(rich(f"<span style='color:{RED}'>{esc(w)}</span>"))
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel if editable else QDialogButtonBox.Close)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def body(self) -> dict:
        return {"hours": f"{self.hours.value():.2f}", "overtime_hours": f"{self.ot.value():.2f}",
                "extras": self.extras.items()}


class PayRunDialog(QDialog):
    COLS = ["Employee", "Hours", "Gross", "NIS", "NHT", "Ed. Tax", "PAYE", "Other", "Net pay", "Employer cost"]

    def __init__(self, api: ApiClient, run: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.changed = False
        self.resize(1200, 600)
        pk = pack(api)
        self.keys = list(run.get("keys") or pk["employee_keys"])
        self.COLS = (["Employee", "Hours", "Overtime", "Gross"] + [pk["short"].get(k, k) for k in self.keys]
                     + ["Other", "Net pay", "Employer cost"])
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(72)  # the name, Hours and Overtime stay readable
        self.table.horizontalHeader().setDefaultSectionSize(86)
        self.table.doubleClicked.connect(self.edit_line)
        self.header = rich("")
        self.summary = rich("")
        self.buttons = {}
        bar = QHBoxLayout()
        for key, label, slot in (("edit", "Payslip…", self.edit_line), ("add", "Add employee…", self.add_employee),
                                 ("remove", "Remove", self.remove_line), ("recalc", "Recalculate", self.recalculate),
                                 ("slips", "Payslips", self.payslips), ("email", "Email payslips…", self.email_slips),
                                 ("approve", "Approve and post…", self.approve),
                                 ("pay", "Pay employees…", self.pay), ("void", "Void…", self.void)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            self.buttons[key] = b
            bar.addWidget(b)
        bar.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.header)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addLayout(bar)
        self.show_run(run)

    def show_run(self, run: dict) -> None:
        self.run = run
        self.setWindowTitle(f"Pay run {run['number']}")
        colour = STATUS_COLOURS.get(run["status"], GREY)
        extra = f" &nbsp; Checked by <b>{esc(run['reviewed_by_accountant'])}</b>" if run.get("reviewed_by_accountant") else ""
        self.header.setText(f"<h3>{esc(run['number'])} &nbsp; <span style='color:{colour}'>{run['status'].upper()}</span>"
                            f"</h3>{run['frequency'].capitalize()} pay for {fmt_date(run['period_start'])} to "
                            f"{fmt_date(run['period_end'])}, paid {fmt_date(run['pay_date'])}{extra}")
        lines = run["lines"]
        self.table.setRowCount(len(lines))
        for r, l in enumerate(lines):
            vals = [l["employee_name"], fmt_qty(l.get("worked_hours", l["hours"])),
                    fmt_qty(l.get("worked_overtime", l["overtime_hours"])),
                    fmt_money(to_decimal(l["gross"]) + to_decimal(l["non_taxable"])),
                    *[fmt_money((l.get("statutory") or {}).get(k, l.get(k, 0))) for k in self.keys],
                    fmt_money(l["other"], blank_zero=True), fmt_money(l["net"]), fmt_money(l["employer_total"])]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c:
                    item.setTextAlignment(RIGHT)
                if l.get("warnings"):
                    item.setForeground(QColor(RED))
                    item.setToolTip("\n".join(l["warnings"]))
                self.table.setItem(r, c, item)
        warn = sum(1 for l in lines if l.get("warnings"))
        self.summary.setText(f"{len(lines)} employee(s) &nbsp; Gross <b>{fmt_money(run['total_gross'])}</b> &nbsp; "
                             f"Net pay <b>{fmt_money(run['total_net'])}</b> &nbsp; Employer contributions "
                             f"<b>{fmt_money(run['total_employer'])}</b>"
                             + (f" &nbsp; <span style='color:{RED}'>{warn} payslip(s) need a look (in red)</span>"
                                if warn else ""))
        draft = run["status"] == "draft"
        for k in ("add", "remove", "recalc"):
            self.buttons[k].setEnabled(draft and can(self.api, "payroll.run"))
        self.buttons["approve"].setEnabled(draft and can(self.api, "payroll.approve"))
        self.buttons["pay"].setEnabled(run["status"] == "posted" and can(self.api, "payroll.approve"))
        self.buttons["void"].setEnabled(run["status"] != "void" and can(self.api, "payroll.approve"))
        self.buttons["void"].setText("Delete draft…" if draft else "Void…")
        self.buttons["email"].setEnabled(run["status"] in ("posted", "paid") and can(self.api, "payroll.run"))

    def _selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        return self.run["lines"][r] if 0 <= r < len(self.run["lines"]) else None

    def _post(self, path: str, body=None, method="POST") -> None:
        try:
            out = self.api._request(method, path, json=body if body is not None else {})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.changed = True
        if isinstance(out, dict) and "lines" in out:
            self.show_run(out)

    def edit_line(self, *_a) -> None:
        line = self._selected()
        if not line:
            return
        editable = self.run["status"] == "draft" and can(self.api, "payroll.run")
        dlg = PayslipDialog(line, editable, self)
        if dlg.exec() and editable:
            self._post(f"/api/payroll/runs/{self.run['id']}/lines/{line['id']}", dlg.body(), "PUT")

    def add_employee(self) -> None:
        emps = [e for e in self.api.get("/api/payroll/employees") if e["pay_frequency"] == self.run["frequency"]
                and e["id"] not in {l["employee_id"] for l in self.run["lines"]}]
        if not emps:
            QMessageBox.information(self, "Add employee", "Everyone paid this way is already in the pay run.")
            return
        name, ok = QInputDialog.getItem(self, "Add employee", "Employee:", [e["name"] for e in emps], 0, False)
        if ok:
            emp = next(e for e in emps if e["name"] == name)
            self._post(f"/api/payroll/runs/{self.run['id']}/employees/{emp['id']}")

    def remove_line(self) -> None:
        line = self._selected()
        if line and confirm(self, "Remove", f"Leave {line['employee_name']} out of this pay run?"):
            self._post(f"/api/payroll/runs/{self.run['id']}/lines/{line['id']}", method="DELETE")

    def recalculate(self) -> None:
        self._post(f"/api/payroll/runs/{self.run['id']}/recalculate")

    def payslips(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        line = self._selected()
        params = {"employee_id": line["employee_id"]} if line and self.table.selectionModel().hasSelection() else {}
        show_pdf(self, self.api, f"/api/payroll/runs/{self.run['id']}/payslips.pdf", f"Payslips {self.run['number']}",
                 f"Payslips {self.run['number']}.pdf", **params)

    def email_slips(self) -> None:
        from client.ui.online import email_payslips

        email_payslips(self.api, self.run, self)

    def approve(self, reviewed_by: Optional[str] = None) -> None:
        if reviewed_by is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Approve and post pay run")
            name = QLineEdit()
            name.setPlaceholderText("For example: J. Brown, CPA")
            check = QCheckBox("An accountant has checked these payslips and the deductions")
            form = QFormLayout(dlg)
            form.addRow(rich(f"Approving posts {esc(self.run['number'])} to the accounts: wages "
                             f"{fmt_money(self.run['total_gross'])}, net pay {fmt_money(self.run['total_net'])}. "
                             "Payslips can't be changed afterwards (void the run to redo it)."))
            form.addRow("Checked by", name)
            form.addRow("", check)
            box = QDialogButtonBox(QDialogButtonBox.Cancel)
            ok = box.addButton("Approve and post", QDialogButtonBox.AcceptRole)
            ok.setEnabled(False)
            check.toggled.connect(lambda on: ok.setEnabled(on and bool(name.text().strip())))
            name.textChanged.connect(lambda t: ok.setEnabled(check.isChecked() and bool(t.strip())))
            box.accepted.connect(dlg.accept)
            box.rejected.connect(dlg.reject)
            form.addRow(box)
            if not dlg.exec():
                return
            reviewed_by = name.text().strip()
        self._post(f"/api/payroll/runs/{self.run['id']}/approve", {"reviewed_by": reviewed_by})

    def pay(self, account_id: Optional[int] = None) -> None:
        if account_id is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Pay employees")
            acc = QComboBox()
            banks = [a for a in self.api.get("/api/accounts") if a["subtype"] in ("bank", "cash")]
            fill_combo(acc, banks, account_label,
                       selected=next((a["id"] for a in banks if a.get("system_key") == "bank"), None))
            when = date_edit()
            set_date(when, self.run["pay_date"])
            form = QFormLayout(dlg)
            form.addRow(rich(f"Record paying net wages of <b>{fmt_money(self.run['total_net'])}</b> "
                             "(by bank transfer or cheques)."))
            form.addRow("Paid from", acc)
            form.addRow("Date", when)
            box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            box.accepted.connect(dlg.accept)
            box.rejected.connect(dlg.reject)
            form.addRow(box)
            if not dlg.exec():
                return
            account_id, on = acc.currentData(), get_date(when).isoformat()
        else:
            on = self.run["pay_date"]
        self._post(f"/api/payroll/runs/{self.run['id']}/pay", {"account_id": account_id, "payment_date": on})

    def void(self) -> None:
        draft = self.run["status"] == "draft"
        reason, ok = QInputDialog.getText(self, "Delete draft" if draft else "Void pay run",
                                          ("Delete this draft?" if draft else
                                           f"Void {self.run['number']}? Its postings (and the payment) are cancelled.")
                                          + "\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"/api/payroll/runs/{self.run['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.changed = True
        self.accept()


class PayRunsPanel(ListPanel):
    title = "Pay Runs"
    new_label = "New pay run"
    new_permission = "payroll.run"
    inactive_toggle = False

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Pay date", lambda r: fmt_date(r["pay_date"])),
                Column("Period", lambda r: f"{fmt_date(r['period_start'])} – {fmt_date(r['period_end'])}", stretch=True),
                Column("Paid", lambda r: r["frequency"].capitalize()), Column("Staff", lambda r: r["employees"], RIGHT),
                Column("Gross", lambda r: fmt_money(r["total_gross"]), RIGHT),
                Column("Net pay", lambda r: fmt_money(r["total_net"]), RIGHT),
                Column("Status", lambda r: r["status"].capitalize(), color=lambda r: STATUS_COLOURS.get(r["status"]))]

    def load(self):
        return self.api.get("/api/payroll/runs")

    def on_new(self):
        dlg = NewPayRunDialog(self.api, self)
        if dlg.exec() and dlg.run:
            self.refresh()
            PayRunDialog(self.api, dlg.run, self).exec()
            self.refresh()

    def on_edit(self, row):
        dlg = PayRunDialog(self.api, self.api.get(f"/api/payroll/runs/{row['id']}"), self)
        dlg.exec()
        self.refresh()


# -- statutory payments, settings, calculator --------------------------------------------------------------------

class StatutoryPaymentDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        from client.ui.country import profile

        cp = profile(api)
        jm = cp.get("code", "JM") == "JM"
        self.setWindowTitle("Pay statutory deductions (S01)" if jm else "Pay statutory deductions")
        self.resize(640, 420)
        today = date.today()
        prev = today.replace(day=1) - timedelta(days=1)
        self.month = QComboBox()
        d = today.replace(day=1)
        for _ in range(13):
            self.month.addItem(d.strftime("%B %Y"), d.strftime("%Y-%m"))
            d = (d - timedelta(days=1)).replace(day=1)
        self.month.setCurrentIndex(self.month.findData(prev.strftime("%Y-%m")))
        self.month.currentIndexChanged.connect(self.load)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Employees", "Employer", "Already paid", "To pay now"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.account = QComboBox()
        banks = [a for a in api.get("/api/accounts") if a["subtype"] in ("bank", "cash")]
        fill_combo(self.account, banks, account_label,
                   selected=next((a["id"] for a in banks if a.get("system_key") == "bank"), None))
        self.date = date_edit()
        self.ref = QLineEdit()
        self.ref.setPlaceholderText(f"{cp.get('authority', 'TAJ')} receipt or transfer number" if jm else
                                    "Receipt or transfer number")
        self.total = rich("")
        form = QFormLayout()
        form.addRow("Deductions for", self.month)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.total)
        f2 = QFormLayout()
        f2.addRow("Paid from", self.account)
        f2.addRow("Date paid", self.date)
        f2.addRow("Reference", self.ref)
        layout.addLayout(f2)
        layout.addWidget(rich(f"<span style='color:{GREY}'>" + (
            "The S01 is due by the 14th of the following month. File it with TAJ, then record the payment here."
            if jm else "See Accounting > Tax Filing for each return and when it's due. File the returns, then "
                       "record what you paid here.") + "</span>"))
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.pay_btn = box.addButton("Record payment", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.pay)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.load()

    def load(self, *_a) -> None:
        self.data = self.api.get(f"/api/payroll/statutory/{self.month.currentData()}")
        rows = self.data["rows"]
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, v in enumerate((row["label"], fmt_money(row["employee"]), fmt_money(row["employer"]),
                                   fmt_money(row["paid"], blank_zero=True), fmt_money(row["due"]))):
                item = QTableWidgetItem(v)
                if c:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)
        self.total.setText(f"Pay runs: {esc(', '.join(self.data['runs']) or 'none')} &nbsp; "
                           f"Total to pay <b>{fmt_money(self.data['due'])}</b>")
        self.pay_btn.setEnabled(to_decimal(self.data["due"]) > 0 and can(self.api, "payroll.approve"))

    def pay(self) -> None:
        try:
            self.saved = self.api.post("/api/payroll/statutory-payments", {
                "period": self.month.currentData(), "payment_date": get_date(self.date).isoformat(),
                "account_id": self.account.currentData(), "reference": self.ref.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


RATE_FIELDS = {"paye_threshold": [("annual", "Tax-free threshold a year")],
               "paye_rates": [("basic", "Basic rate %"), ("higher", "Higher rate %"),
                              ("higher_from_annual", "Higher rate on income over (a year)")],
               "nis": [("employee", "Employee %"), ("employer", "Employer %"), ("ceiling_annual", "Wage ceiling a year")],
               "nht": [("employee", "Employee %"), ("employer", "Employer %")],
               "education_tax": [("employee", "Employee %"), ("employer", "Employer %")],
               "heart": [("employer", "Employer %")], "minimum_wage": [("weekly", "Minimum wage a week")]}
RATE_NAMES = {"paye_threshold": "Income tax threshold", "paye_rates": "Income tax rates", "nis": "NIS", "nht": "NHT",
              "education_tax": "Education Tax", "heart": "HEART/NSTA", "minimum_wage": "Minimum wage"}


class PayrollSettingsDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Payroll settings")
        self.resize(820, 600)
        s = api.get("/api/payroll/settings")
        tabs = QTabWidget()
        general = QWidget()
        g = QFormLayout(general)
        pk = s.get("pack") or pack(api)
        self.rate_fields = None
        self.heart = QCheckBox(pk.get("levy") or "")
        self.heart.setChecked(s["company_pays_heart"])
        self.trn = QLineEdit(s.get("employer_trn") or "")
        self.nis_no = QLineEdit(s.get("nis_employer_number") or "")
        if pk.get("levy"):
            g.addRow("", self.heart)
        else:
            self.heart.hide()
        g.addRow(_w("Employer TRN"), self.trn)
        g.addRow("NIS employer number", self.nis_no)
        accounts = api.get("/api/accounts")
        self.accounts = {}
        for role, label in s["labels"].items():
            want = "expense" if "expense" in label else "liability"
            box = QComboBox()
            fill_combo(box, [a for a in accounts if a["type"] == want and a["is_active"]], account_label,
                       selected=s["accounts"].get(role))
            self.accounts[role] = box
            g.addRow(label, box)
        tabs.addTab(general, "General and accounts")
        rates = QWidget()
        rl = QVBoxLayout(rates)
        rl.addWidget(rich("These are the rates the payroll uses, by the date they take effect. <b>Your accountant "
                          "should confirm them.</b> When the law changes, add the new rate with its start date; "
                          "earlier pay keeps the old rate."))
        self.rates_table = QTableWidget(0, 4)
        self.rates_table.setHorizontalHeaderLabels(["Rate", "From", "Values", "Where it came from"])
        self.rates_table.verticalHeader().setVisible(False)
        self.rates_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for c in range(3):
            self.rates_table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.rates_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        rl.addWidget(self.rates_table, 1)
        add = QPushButton("Add a rate…")
        add.setEnabled(can(api, "payroll.approve"))
        add.clicked.connect(lambda: self.add_rate())
        rl.addWidget(add)
        tabs.addTab(rates, "Rates")
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.Save).setEnabled(can(api, "payroll.approve"))
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(box)
        self.tabs = tabs
        self.load_rates()

    def load_rates(self) -> None:
        data = self.api.get("/api/payroll/rates")
        self.rate_fields = data.get("fields") or RATE_FIELDS
        self.rate_names = data.get("names") or RATE_NAMES
        rows = []
        for kind, items in data["table"].items():
            for it in items:
                if kind == "nis_classes":
                    values = f"{len(it.get('classes', []))} earnings classes"
                else:
                    values = ", ".join(f"{label} {it.get(k)}" for k, label in self.rate_fields.get(kind, [])
                                       if it.get(k))
                rows.append((self.rate_names.get(kind, kind), it["from"], values,
                             (it.get("source") or "") + ("" if it.get("origin") == "built in" else " (added in the app)")))
        self.rates_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                item = QTableWidgetItem(fmt_date(v) if c == 1 else v)
                self.rates_table.setItem(r, c, item)

    def add_rate(self, kind: Optional[str] = None, values: Optional[dict] = None, start: Optional[str] = None) -> None:
        if kind is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Add a payroll rate")
            which = QComboBox()
            for k in self.rate_fields:
                which.addItem(self.rate_names.get(k, k), k)
            when = date_edit()
            src = QLineEdit()
            src.setPlaceholderText(_w("For example: TAJ notice, April 2027"))
            form = QFormLayout(dlg)
            form.addRow("Rate", which)
            form.addRow("Takes effect", when)
            holder = QWidget()
            hf = QFormLayout(holder)
            edits: dict = {}

            def fields(*_x):
                while hf.rowCount():
                    hf.removeRow(0)
                edits.clear()
                for key, label in self.rate_fields[which.currentData()]:
                    e = QLineEdit()
                    edits[key] = e
                    hf.addRow(label, e)

            which.currentIndexChanged.connect(fields)
            fields()
            form.addRow(holder)
            form.addRow("Source", src)
            box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
            box.accepted.connect(dlg.accept)
            box.rejected.connect(dlg.reject)
            form.addRow(box)
            if not dlg.exec():
                return
            kind, start = which.currentData(), get_date(when).isoformat()
            values = {k: e.text().replace(",", "").strip() for k, e in edits.items()}
            source = src.text().strip() or None
        else:
            source = "Added in the app"
        try:
            self.api.post("/api/payroll/rates", {"kind": kind, "effective_from": start, "values": values,
                                                 "source": source})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.load_rates()

    def save(self) -> None:
        try:
            self.api.put("/api/payroll/settings", {
                "company_pays_heart": self.heart.isChecked(), "employer_trn": self.trn.text().strip(),
                "nis_employer_number": self.nis_no.text().strip(),
                "accounts": {k: b.currentData() for k, b in self.accounts.items()}})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class PayCalculatorDialog(QDialog):
    """What an amount of pay works out to, without saving anything."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Pay calculator")
        self.resize(560, 460)
        self.gross = money_spin()
        self.gross.setValue(150000)
        self.freq = QComboBox()
        for k, label in FREQUENCIES:
            self.freq.addItem(label, k)
        self.when = date_edit()
        self.pension = money_spin()
        for w in (self.gross, self.pension):
            w.valueChanged.connect(self.run)
        self.freq.currentIndexChanged.connect(self.run)
        self.when.dateChanged.connect(self.run)
        self.out = rich("")
        form = QFormLayout(self)
        form.addRow("Gross pay", self.gross)
        form.addRow("Paid", self.freq)
        form.addRow("Pay date", self.when)
        form.addRow("Approved pension", self.pension)
        form.addRow(self.out)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        form.addRow(close)
        self.run()

    def run(self, *_a) -> None:
        try:
            r = self.api.get("/api/payroll/preview", gross=f"{self.gross.value():.2f}", frequency=self.freq.currentData(),
                             pay_date=get_date(self.when).isoformat(), pension=f"{self.pension.value():.2f}")
        except ApiError as exc:
            self.out.setText(esc(exc.message))
            return
        rows = "".join(f"<tr><td>{esc(l['label'])}</td><td align=right>{fmt_money(l['amount'])}</td></tr>"
                       for l in r["employee"])
        ers = "".join(f"<tr><td>{esc(l['label'])}</td><td align=right>{fmt_money(l['amount'])}</td></tr>"
                      for l in r["employer"])
        self.out.setText(f"<table width=100% cellspacing=4><tr><td colspan=2><b>Taken off</b></td></tr>{rows}"
                         f"<tr><td><b>Take-home pay</b></td><td align=right><b>{fmt_money(r['net'])}</b></td></tr>"
                         f"<tr><td colspan=2><br><b>The employer also pays</b></td></tr>{ers}"
                         f"<tr><td colspan=2><br><span style='color:{GREY}'>Statutory income "
                         f"{fmt_money(r['statutory_income'])}; tax-free allowance for the period "
                         f"{fmt_money(r['threshold'])}.</span></td></tr></table>")
