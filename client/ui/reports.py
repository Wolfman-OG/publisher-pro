"""Stage 10 screens: the Report Centre and the report viewer (choose dates,
run, drill down, print as PDF, save as Excel or CSV)."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREY, RED, RIGHT, account_label, date_edit, esc, fill_combo, get_date, set_date,
                              show_error, SECTION_BG_COLOUR, TOTAL_BG_COLOUR)

RIGHT_KINDS = {"money", "qty", "percent"}
SECTION_BG = QColor(SECTION_BG_COLOUR)
TOTAL_BG = QColor(TOTAL_BG_COLOUR)


def fmt(value, kind: str) -> str:
    from decimal import Decimal

    if value is None or value == "":
        return ""
    if kind == "money":
        d = Decimal(value)
        return f"({abs(d):,.2f})" if d < 0 else f"{d:,.2f}"
    if kind == "qty":
        d = Decimal(value).normalize()
        return f"{d:,f}"
    if kind == "percent":
        return f"{Decimal(value):,.1f}%"
    if kind == "date":
        return date.fromisoformat(value).strftime("%d %b %Y")
    return str(value)


# -- date presets -------------------------------------------------------------------------------

def presets(today: Optional[date] = None) -> dict[str, tuple[date, date]]:
    t = today or date.today()

    def month_end(y, m):
        return date(y, m, calendar.monthrange(y, m)[1])

    first = t.replace(day=1)
    last_month_end = first - timedelta(days=1)
    q = (t.month - 1) // 3
    q_start = date(t.year, q * 3 + 1, 1)
    lq_end = q_start - timedelta(days=1)
    lq_start = date(lq_end.year, ((lq_end.month - 1) // 3) * 3 + 1, 1)
    return {
        "This month": (first, month_end(t.year, t.month)),
        "Last month": (last_month_end.replace(day=1), last_month_end),
        "This quarter": (q_start, month_end(t.year, q * 3 + 3)),
        "Last quarter": (lq_start, lq_end),
        "This year": (date(t.year, 1, 1), date(t.year, 12, 31)),
        "Year to date": (date(t.year, 1, 1), t),
        "Last year": (date(t.year - 1, 1, 1), date(t.year - 1, 12, 31)),
    }


class ReportView(QWidget):
    """One report: its options, the figures, and print/export."""

    def __init__(self, api: ApiClient, definition: dict, params: Optional[dict] = None, parent=None,
                 open_report=None) -> None:
        super().__init__(parent)
        self.api = api
        self.definition = definition
        self.open_report = open_report
        self.report: Optional[dict] = None
        p = params or {}
        bar = QHBoxLayout()
        title = QLabel(f"<h2>{esc(definition['title'])}</h2>")
        bar.addWidget(title)
        bar.addSpacing(16)
        needs = definition["params"]
        self.period = QComboBox()
        self.date_from = date_edit()
        self.date_to = date_edit()
        self.as_of = date_edit()
        self.compare = QComboBox()
        self.account = QComboBox()
        if "date_range" in needs:
            self.period.addItems(list(presets()) + ["Custom"])
            self.period.setCurrentText("This month" if definition["category"] != "Tax" else "Last month")
            self.period.currentTextChanged.connect(self._preset)
            self._preset(self.period.currentText())
            if p.get("date_from"):
                self.period.setCurrentText("Custom")
                set_date(self.date_from, p["date_from"])
                set_date(self.date_to, p["date_to"])
            for w in (QLabel("Period"), self.period, QLabel("From"), self.date_from, QLabel("to"), self.date_to):
                bar.addWidget(w)
            for w in (self.date_from, self.date_to):
                w.dateChanged.connect(lambda *_: self.period.blockSignals(True) or self.period.setCurrentText("Custom")
                                      or self.period.blockSignals(False))
        if "as_of" in needs:
            if p.get("as_of"):
                set_date(self.as_of, p["as_of"])
            bar.addWidget(QLabel("As of"))
            bar.addWidget(self.as_of)
        if "compare" in needs:
            for label, key in (("No comparison", "none"), ("Compare with previous period", "previous_period"),
                               ("Compare with last year", "previous_year")):
                self.compare.addItem(label, key)
            bar.addWidget(self.compare)
        if "account" in needs:
            fill_combo(self.account, api.get("/api/accounts"), account_label, selected=p.get("account_id"),
                       blank="All accounts")
            bar.addWidget(self.account)
        self.job = QComboBox()
        if "job" in needs:
            fill_combo(self.job, api.get("/api/jobs"), lambda j: f"{j['name']} ({j['customer_name']})",
                       selected=p.get("job_id"))
            bar.addWidget(QLabel("Job"))
            bar.addWidget(self.job)
        self.loan = QComboBox()
        if "loan" in needs:
            fill_combo(self.loan, api.get("/api/loans"), lambda l: f"{l['number']} {l['name']}", selected=p.get("loan_id"))
            bar.addWidget(QLabel("Loan"))
            bar.addWidget(self.loan)
        self.vendor_type = QComboBox()
        if "vendor_type" in needs:
            self.vendor_type.addItem("All supplier types", None)
            for t in api.get("/api/vendor-types"):
                self.vendor_type.addItem(t["name"], t["id"])
            self.vendor_type.addItem("(no type)", 0)
            self.vendor_type.setCurrentIndex(max(0, self.vendor_type.findData(p.get("vendor_type_id"))))
            bar.addWidget(QLabel("Supplier type"))
            bar.addWidget(self.vendor_type)
        self.budget = QComboBox()
        if "budget" in needs:
            fill_combo(self.budget, api.get("/api/budgets"), lambda b: f"{b['name']} ({b['fiscal_year']})",
                       selected=p.get("budget_id"), blank="Budget for the period")
            bar.addWidget(QLabel("Budget"))
            bar.addWidget(self.budget)
        bar.addStretch(1)
        run = QPushButton("Run report")
        run.setDefault(True)
        run.clicked.connect(self.run)
        bar.addWidget(run)

        self.heading = QLabel()
        self.heading.setAlignment(Qt.AlignCenter)
        self.table = QTableWidget(0, 0)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.doubleClicked.connect(self.drill)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.RichText)
        self.notes.setStyleSheet(f"color: {GREY};")
        buttons = QHBoxLayout()
        for label, slot in (("Print / PDF…", self.print_pdf), ("Save as Excel…", lambda: self.save("xlsx")),
                            ("Save as CSV…", lambda: self.save("csv"))):
            b = QPushButton(label)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        hint = QLabel("Double-click a line to see what's behind it.")
        hint.setStyleSheet(f"color: {GREY};")
        buttons.addStretch(1)
        buttons.addWidget(hint)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.heading)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.notes)
        layout.addLayout(buttons)
        self.run()

    def _preset(self, name: str) -> None:
        if name in presets():
            f, t = presets()[name]
            for w, d in ((self.date_from, f), (self.date_to, t)):
                w.blockSignals(True)
                set_date(w, d)
                w.blockSignals(False)

    def params(self) -> dict:
        needs = self.definition["params"]
        out = {}
        if "date_range" in needs:
            out.update(date_from=get_date(self.date_from).isoformat(), date_to=get_date(self.date_to).isoformat())
        if "as_of" in needs:
            out["as_of"] = get_date(self.as_of).isoformat()
        if "compare" in needs:
            out["compare"] = self.compare.currentData()
        if "account" in needs and self.account.currentData():
            out["account_id"] = self.account.currentData()
        if "job" in needs and self.job.currentData():
            out["job_id"] = self.job.currentData()
        if "budget" in needs and self.budget.currentData():
            out["budget_id"] = self.budget.currentData()
        if "loan" in needs and self.loan.currentData():
            out["loan_id"] = self.loan.currentData()
        if "vendor_type" in needs and self.vendor_type.currentData() is not None:
            out["vendor_type_id"] = self.vendor_type.currentData()
        return out

    def run(self) -> None:
        try:
            self.report = self.api.get(f"/api/reports/run/{self.definition['key']}", **self.params())
        except ApiError as exc:
            show_error(self, exc, "Could not run the report")
            return
        self.show_report(self.report)

    def show_report(self, rep: dict) -> None:
        cols = rep["columns"]
        self.heading.setText(f"<b>{esc(rep['company'])}</b><br><span style='font-size:15px'>{esc(rep['title'])}"
                             f"</span><br>{esc(rep['subtitle'])}")
        self.table.clear()
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels([c["label"] for c in cols])
        self.table.setRowCount(len(rep["rows"]))
        bold = QFont()
        bold.setBold(True)
        for r, row in enumerate(rep["rows"]):
            for c, col in enumerate(cols):
                text = fmt(row["cells"].get(col["key"]), col["kind"])
                if c == 0 and row["level"]:
                    text = "    " * row["level"] + text
                item = QTableWidgetItem(text)
                if col["kind"] in RIGHT_KINDS:
                    item.setTextAlignment(RIGHT)
                if row["style"] != "normal":
                    item.setFont(bold)
                if row["style"] == "section":
                    item.setBackground(QBrush(SECTION_BG))
                elif row["style"] == "total":
                    item.setBackground(QBrush(TOTAL_BG))
                v = row["cells"].get(col["key"])
                if col["kind"] == "money" and v not in (None, "") and str(v).startswith("-"):
                    item.setForeground(QColor(RED))
                if c == 0:
                    item.setData(Qt.UserRole, row.get("link"))
                    if row.get("link"):
                        item.setToolTip("Double-click to see the details")
                self.table.setItem(r, c, item)
        h = self.table.horizontalHeader()
        for c in range(len(cols)):
            h.setSectionResizeMode(c, QHeaderView.Stretch if c == self._stretch_col(cols) else QHeaderView.ResizeToContents)
        self.notes.setText("<br>".join(esc(n) for n in rep["notes"]))

    @staticmethod
    def _stretch_col(cols) -> int:
        for i, c in enumerate(cols):
            if c["kind"] == "text" and c["key"] in ("name", "document"):
                return i
        return 0

    # -- drill down and export -------------------------------------------------------------
    def drill(self, *_a) -> None:
        r = self.table.currentRow()
        item = self.table.item(r, 0)
        link = item.data(Qt.UserRole) if item else None
        if not link:
            return
        kind = link.get("type")
        p = self.report["params"]
        if kind == "account" and self.open_report:
            date_from = p.get("date_from") or date(date.fromisoformat(p["as_of"]).year, 1, 1).isoformat()
            date_to = p.get("date_to") or p["as_of"]
            self.open_report("general_ledger", {"date_from": date_from, "date_to": date_to, "account_id": link["id"]})
        elif kind == "loan" and self.open_report:
            self.open_report("loan_schedule", {"loan_id": link["id"]})
        elif kind == "job" and self.open_report:
            self.open_report("job_detail", {"job_id": link["id"], "as_of": p.get("as_of")})
        elif kind == "entry":
            open_document(self, self.api, link.get("source_type"), link.get("source_id"))
        else:
            open_document(self, self.api, kind, link.get("id"))

    def print_pdf(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        rep = self.report or {}
        show_pdf(self, self.api, f"/api/reports/export/{self.definition['key']}.pdf",
                 f"{rep.get('title', '')} - {rep.get('subtitle', '')}", f"{rep.get('title', 'Report')}.pdf",
                 **self.params())

    def save(self, fmt_: str) -> None:
        rep = self.report or {}
        name = f"{rep.get('title', 'Report')} {rep.get('subtitle', '')}".strip().replace("/", "-")
        path, _ = QFileDialog.getSaveFileName(self, "Save report", str(Path.home() / f"{name}.{fmt_}"),
                                              "Excel workbook (*.xlsx)" if fmt_ == "xlsx" else "CSV file (*.csv)")
        if not path:
            return
        try:
            data = self.api.get_bytes(f"/api/reports/export/{self.definition['key']}.{fmt_}", **self.params())
            Path(path).write_bytes(data)
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not save the report")
            return
        QMessageBox.information(self, "Saved", f"Saved {Path(path).name}.")


def open_document(parent, api: ApiClient, kind: Optional[str], doc_id: Optional[int]) -> bool:
    """Open a customer, supplier, item or document from a report or search result."""
    if not kind or not doc_id:
        return False
    try:
        if kind == "invoice":
            from client.ui.pdf_viewer import show_invoice

            show_invoice(parent, api, doc_id)
        elif kind == "customer":
            from client.ui.customers import CustomerDialog

            CustomerDialog(api, api.get(f"/api/customers/{doc_id}"), parent).exec()
        elif kind == "vendor":
            from client.ui.purchasing import VendorDialog

            VendorDialog(api, api.get(f"/api/vendors/{doc_id}"), parent).exec()
        elif kind == "item":
            from client.ui.items import ItemDialog

            item = next((i for i in api.get("/api/items", include_inactive=True) if i["id"] == doc_id), None)
            if item:
                ItemDialog(api, item, parent).exec()
        elif kind in ("bill", "expense", "purchase_order"):
            from client.ui import purchasing as p

            dlg, path = {"bill": (p.BillDialog, "bills"), "expense": (p.ExpenseDialog, "expenses"),
                         "purchase_order": (p.PurchaseOrderDialog, "purchase-orders")}[kind]
            dlg(api, api.get(f"/api/{path}/{doc_id}"), parent).exec()
        elif kind in ("sales_receipt", "credit_note", "sales_order"):
            from client.ui import sales2 as s

            dlg, path = {"sales_receipt": (s.SalesReceiptDialog, "sales-receipts"),
                         "credit_note": (s.CreditNoteDialog, "credit-notes"),
                         "sales_order": (s.SalesOrderDialog, "sales-orders")}[kind]
            dlg(api, api.get(f"/api/{path}/{doc_id}"), parent).exec()
        elif kind == "estimate":
            from client.ui.estimate_form import EstimateDialog

            EstimateDialog(api, api.get(f"/api/estimates/{doc_id}"), parent).exec()
        else:
            return False
    except ApiError as exc:
        show_error(parent, exc, "Could not open")
        return False
    return True


class ReportCentre(QWidget):
    """Every report, grouped, with a short description."""

    def __init__(self, api: ApiClient, open_report, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.open_report = open_report
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.tree.currentItemChanged.connect(self._describe)
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setAlignment(Qt.AlignTop)
        self.description.setMinimumWidth(280)
        open_btn = QPushButton("Open report")
        open_btn.clicked.connect(self.open_selected)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(self.description, 1)
        rl.addWidget(open_btn)
        split = QSplitter()
        split.addWidget(self.tree)
        split.addWidget(right)
        split.setSizes([420, 420])
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Report Centre</h2>"))
        layout.addWidget(split, 1)
        self.reports = api.get("/api/reports")
        groups: dict[str, QTreeWidgetItem] = {}
        bold = QFont()
        bold.setBold(True)
        for r in self.reports:
            g = groups.get(r["category"])
            if g is None:
                g = QTreeWidgetItem([r["category"]])
                g.setFont(0, bold)
                g.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(g)
                groups[r["category"]] = g
            child = QTreeWidgetItem([r["title"]])
            child.setData(0, Qt.UserRole, r)
            g.addChild(child)
        self.tree.expandAll()
        first = self.tree.topLevelItem(0)
        if first and first.childCount():
            self.tree.setCurrentItem(first.child(0))

    def _describe(self, item, *_a) -> None:
        r = item.data(0, Qt.UserRole) if item else None
        self.description.setText(f"<h3>{esc(r['title'])}</h3><p>{esc(r['description'])}</p>" if r else "")

    def refresh(self) -> None:
        pass

    def open_selected(self) -> None:
        item = self.tree.currentItem()
        r = item.data(0, Qt.UserRole) if item else None
        if r:
            self.open_report(r["key"])
