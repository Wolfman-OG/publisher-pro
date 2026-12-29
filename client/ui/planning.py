"""Stage 14a screens: Accounting > Budgets (a month-by-month grid for each
income and expense account)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREY, RIGHT, Column, ListPanel, can, fill_combo, fmt_money, rich, show_error,
                              to_decimal)


class NewBudgetDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.created: Optional[dict] = None
        self.setWindowTitle("New budget")
        self.setMinimumWidth(460)
        year = date.today().year + (1 if date.today().month >= 10 else 0)
        self.fy = QSpinBox()
        self.fy.setRange(2000, 2100)
        self.fy.setValue(year)
        self.name = QLineEdit(f"{year} budget")
        self.fy.valueChanged.connect(lambda v: self.name.setText(f"{v} budget"))
        self.start = QComboBox()
        self.start.addItem("Empty: I'll type the amounts", "none")
        self.start.addItem("Last year's actual figures", "last_year")
        others = api.get("/api/budgets")
        if others:
            self.start.addItem("A copy of another budget", "budget")
        self.other = QComboBox()
        fill_combo(self.other, others, lambda b: f"{b['name']} ({b['fiscal_year']})")
        self.increase = QDoubleSpinBox()
        self.increase.setRange(-100, 1000)
        self.increase.setSuffix(" %")
        self.start.currentIndexChanged.connect(self._toggle)
        form = QFormLayout(self)
        form.addRow("Financial year starting in", self.fy)
        form.addRow("Name", self.name)
        form.addRow("Start from", self.start)
        form.addRow("Budget to copy", self.other)
        form.addRow("Add or take off", self.increase)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        box.addButton("Create", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._toggle()

    def _toggle(self, *_):
        mode = self.start.currentData()
        self.other.setEnabled(mode == "budget")
        self.increase.setEnabled(mode != "none")

    def save(self) -> None:
        body = {"name": self.name.text().strip(), "fiscal_year": self.fy.value(), "copy_from": self.start.currentData(),
                "from_budget_id": self.other.currentData(), "increase_percent": f"{self.increase.value():.2f}"}
        try:
            self.created = self.api.post("/api/budgets", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class BudgetDialog(QDialog):
    """The grid: one row per income and expense account, one column per month."""

    def __init__(self, api: ApiClient, budget: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.b = budget
        self.editable = can(api, "budgets.edit")
        self.setWindowTitle(f"Budget: {budget['name']}")
        self.resize(1240, 720)
        self.name = QLineEdit(budget["name"])
        self.name.setEnabled(self.editable)
        head = QHBoxLayout()
        head.addWidget(QLabel("Name"))
        head.addWidget(self.name, 1)
        head.addWidget(QLabel(f"Financial year {budget['start'][:4]}"
                              + (f"/{budget['end'][2:4]}" if budget['start'][:4] != budget['end'][:4] else "")))
        self.table = QTableWidget(0, 15)
        self.table.setHorizontalHeaderLabels(["Account"] + budget["months"] + ["Total", "Last year"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.ContiguousSelection)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in range(1, 15):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self._loading = False
        self.table.itemChanged.connect(self._changed)
        self.summary = rich("")
        spread = QPushButton("Spread a yearly amount…")
        spread.clicked.connect(self.spread)
        same = QPushButton("Same as first month")
        same.clicked.connect(self.copy_across)
        for b in (spread, same):
            b.setEnabled(self.editable)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Save).setEnabled(self.editable)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(spread)
        row.addWidget(same)
        row.addStretch(1)
        row.addWidget(self.summary)
        hint = QLabel("Type an amount in any month. Income and expenses are both entered as positive amounts. "
                      "Select an account's row and use the buttons to fill a whole year.")
        hint.setStyleSheet(f"color: {GREY};")
        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(hint)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)
        lay.addWidget(box)
        self.fill()

    def fill(self) -> None:
        self._loading = True
        rows = self.b["rows"]
        self.rows = []
        self.table.setRowCount(0)
        bold = QFont()
        bold.setBold(True)
        for typ, title in (("income", "Income"), ("expense", "Expenses")):
            r = self.table.rowCount()
            self.table.insertRow(r)
            head = QTableWidgetItem(title)
            head.setFont(bold)
            head.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, head)
            self.rows.append(None)
            for data in [x for x in rows if x["type"] == typ]:
                r = self.table.rowCount()
                self.table.insertRow(r)
                acc = QTableWidgetItem(f"{data['code']}  {data['name']}")
                acc.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(r, 0, acc)
                for m in range(12):
                    v = to_decimal(data["months"][m])
                    cell = QTableWidgetItem(fmt_money(v) if v else "")
                    cell.setTextAlignment(RIGHT)
                    if not self.editable:
                        cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(r, m + 1, cell)
                for c, v in ((13, ""), (14, fmt_money(data["last_year"], True))):
                    cell = QTableWidgetItem(v)
                    cell.setTextAlignment(RIGHT)
                    cell.setFlags(Qt.ItemIsEnabled)
                    if c == 14:
                        cell.setForeground(QColor(GREY))
                    self.table.setItem(r, c, cell)
                self.rows.append(data["account_id"])
        self._loading = False
        self.totals()

    def _changed(self, item) -> None:
        if self._loading or not (1 <= item.column() <= 12):
            return
        self._loading = True
        v = to_decimal(item.text())
        item.setText(fmt_money(v) if v else "")
        self._loading = False
        self.totals()

    def values(self, r: int) -> list[Decimal]:
        return [to_decimal(self.table.item(r, c).text()) for c in range(1, 13)]

    def totals(self) -> None:
        self._loading = True
        income = expense = Decimal("0")
        typ = None
        for r, aid in enumerate(self.rows):
            if aid is None:
                typ = self.table.item(r, 0).text()
                continue
            t = sum(self.values(r), Decimal("0"))
            self.table.item(r, 13).setText(fmt_money(t, True))
            if typ == "Income":
                income += t
            else:
                expense += t
        self._loading = False
        self.summary.setText(f"Income <b>{fmt_money(income)}</b> &nbsp; Expenses <b>{fmt_money(expense)}</b> &nbsp; "
                             f"Profit <b>{fmt_money(income - expense)}</b>")

    def _current_rows(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectedItems()} | {self.table.currentRow()})
        return [r for r in rows if 0 <= r < len(self.rows) and self.rows[r] is not None]

    def spread(self, amount: Optional[float] = None) -> None:
        rows = self._current_rows()
        if not rows:
            QMessageBox.information(self, "Spread", "Select an account's row first.")
            return
        if amount is None:
            amount, ok = QInputDialog.getDouble(self, "Spread a yearly amount", "Amount for the whole year:",
                                                float(sum(self.values(rows[0]), Decimal("0"))), 0, 1e12, 2)
            if not ok:
                return
        each = (Decimal(str(amount)) / 12).quantize(Decimal("0.01"))
        last = Decimal(str(amount)) - each * 11
        self._loading = True
        for r in rows:
            for c in range(1, 13):
                self.table.item(r, c).setText(fmt_money(each if c < 12 else last))
        self._loading = False
        self.totals()

    def copy_across(self) -> None:
        self._loading = True
        for r in self._current_rows():
            first = self.table.item(r, 1).text()
            for c in range(2, 13):
                self.table.item(r, c).setText(first)
        self._loading = False
        self.totals()

    def save(self) -> None:
        rows = [{"account_id": aid, "months": [str(v) for v in self.values(r)]}
                for r, aid in enumerate(self.rows) if aid is not None and any(self.values(r))]
        try:
            self.b = self.api.put(f"/api/budgets/{self.b['id']}", {"name": self.name.text().strip(), "rows": rows})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class BudgetsPanel(ListPanel):
    title = "Budgets"
    new_label = "New budget"
    new_permission = "budgets.edit"
    inactive_toggle = False

    def columns(self):
        return [Column("Budget", lambda r: r["name"], stretch=True), Column("Financial year", lambda r: r["fiscal_year"]),
                Column("Income", lambda r: fmt_money(r["income"]), RIGHT),
                Column("Expenses", lambda r: fmt_money(r["expenses"]), RIGHT),
                Column("Profit", lambda r: fmt_money(r["profit"]), RIGHT)]

    def load(self):
        return self.api.get("/api/budgets")

    def add_buttons(self, layout):
        compare = QPushButton("Budget vs actual…")
        compare.clicked.connect(self.compare)
        layout.addWidget(compare)

    def compare(self):
        win = self.window()
        item = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        row = item.data(Qt.UserRole) if item else None
        if hasattr(win, "open_report"):
            win.open_report("budget_vs_actual", {"budget_id": row["id"], "date_from": row["start"],
                                                 "date_to": min(row["end"], date.today().isoformat())} if row else None)

    def on_new(self):
        dlg = NewBudgetDialog(self.api, self)
        if dlg.exec() and dlg.created:
            BudgetDialog(self.api, dlg.created, self).exec()
            self.refresh()

    def on_edit(self, row):
        if BudgetDialog(self.api, self.api.get(f"/api/budgets/{row['id']}"), self).exec():
            self.refresh()
