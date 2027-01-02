"""Stage 12 screens: File > Import from QuickBooks Desktop (a guided wizard),
and Reports > QuickBooks Archive (the read-only QuickBooks history)."""

from __future__ import annotations

import base64
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.quickbooks import connection as qb_connection
from client.ui.common import (GREEN, GREY, LEFT, RED, RIGHT, account_label, date_edit, esc, fill_combo, fmt_date,
                              fmt_money, fmt_qty, get_date, rich, set_date, show_error, tax_label, to_decimal, AMBER)

LEVEL = {"error": ("✖", RED, "Must be fixed"), "warning": ("▲", AMBER, "Check this"), "note": ("●", GREY, "Note")}
KIND_LABELS = {"iif": "Lists (IIF): accounts, customers, suppliers, items", "trial_balance": "Trial Balance",
               "journal": "Journal (history)", "open_invoices": "Open Invoices", "unpaid_bills": "Unpaid Bills Detail",
               "inventory_valuation": "Inventory Valuation Summary"}
NEEDED = ["iif", "trial_balance", "open_invoices", "unpaid_bills", "inventory_valuation", "journal"]
TYPES = [("asset", "Asset"), ("liability", "Liability"), ("equity", "Equity"), ("income", "Income"),
         ("expense", "Expense")]
QB_TYPE_TO_TYPE = {"Bank": "asset", "Accounts Receivable": "asset", "Other Current Asset": "asset", "Fixed Asset": "asset",
                   "Other Asset": "asset", "Accounts Payable": "liability", "Credit Card": "liability",
                   "Other Current Liability": "liability", "Long Term Liability": "liability", "Equity": "equity",
                   "Income": "income", "Other Income": "income", "Cost of Goods Sold": "expense", "Expense": "expense",
                   "Other Expense": "expense"}
SUBTYPES = {"asset": "current_asset", "liability": "current_liability", "equity": "equity", "income": "income",
            "expense": "expense"}

EXPORT_STEPS = """
<p>In <b>QuickBooks Desktop 2024</b>, sign in as the administrator and make these files. Save them all in one
folder (a USB drive is fine). Use the <b>same date</b> for every report: the last day before you start using
Publisher Pro, usually the end of a month or of your financial year.</p>
<ol>
<li><b>Lists</b>: <i>File &gt; Utilities &gt; Export &gt; Lists to IIF Files</i>. Tick <b>Chart of Accounts</b>,
<b>Customer:Job List</b>, <b>Vendor List</b>, <b>Item List</b> and <b>Terms List</b>, click OK and save the file.</li>
<li><b>Trial Balance</b>: <i>Reports &gt; Accountant &amp; Taxes &gt; Trial Balance</i>. Set <b>Dates</b> to
Custom, From and To both your date. Click <b>Excel &gt; Create New Worksheet</b> (or <i>Export</i>) and save it as an
Excel workbook or a CSV file.</li>
<li><b>Open Invoices</b>: <i>Reports &gt; Customers &amp; Receivables &gt; Open Invoices</i>, dated your date. Export it
the same way.</li>
<li><b>Unpaid Bills Detail</b>: <i>Reports &gt; Vendors &amp; Payables &gt; Unpaid Bills Detail</i>, dated your date.</li>
<li><b>Inventory Valuation Summary</b> (if you track stock): <i>Reports &gt; Inventory &gt; Inventory Valuation
Summary</i>, dated your date.</li>
<li><b>Journal</b> (to keep your history): <i>Reports &gt; Accountant &amp; Taxes &gt; Journal</i>, Dates <b>All</b>
(or from the start of your records to your date). This is kept as a read-only archive.</li>
</ol>
<p>Before exporting, it helps to reconcile your bank accounts in QuickBooks up to your date.</p>
"""

LIVE_STEPS = """
<p><b>On Windows, with QuickBooks Desktop on the same computer</b>, you can skip the exports: open QuickBooks with
your company file, signed in as the administrator, then click <b>Read from QuickBooks…</b> on the next page.
The first time, QuickBooks asks whether to let Publisher Pro read the file: choose
<b>Yes, whenever this QuickBooks company file is open</b>. Publisher Pro only reads; nothing in QuickBooks
changes.</p>
"""


class ReadQuickBooksDialog(QDialog):
    """The dates for reading straight from QuickBooks: the opening-balance date and how far back the history goes."""

    def __init__(self, cutover: date, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Read from QuickBooks")
        lay = QVBoxLayout(self)
        intro = rich("Publisher Pro will read your lists and the five reports straight from QuickBooks. Keep "
                     "QuickBooks open with your company file, and close any windows open inside it.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("Opening balances at"))
        self.cutover = date_edit(cutover)
        row.addWidget(self.cutover)
        row.addStretch(1)
        lay.addLayout(row)
        self.all_history = QCheckBox("Keep all the history (the Journal from the start of your records)")
        self.all_history.setChecked(True)
        lay.addWidget(self.all_history)
        row = QHBoxLayout()
        row.addWidget(QLabel("Or keep the history from"))
        self.history_from = date_edit(date(cutover.year, 1, 1))
        row.addWidget(self.history_from)
        row.addStretch(1)
        lay.addLayout(row)
        self.all_history.toggled.connect(lambda on: self.history_from.setEnabled(not on))
        self.history_from.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(QLabel("Company file (leave blank for the one open in QuickBooks)"))
        self.company_file = QLineEdit()
        row.addWidget(self.company_file, 1)
        lay.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Read from QuickBooks")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> tuple[date, date, str]:
        start = date(1990, 1, 1) if self.all_history.isChecked() else get_date(self.history_from)
        return get_date(self.cutover), start, self.company_file.text().strip()


def _ro(text, align=LEFT, color: Optional[str] = None) -> QTableWidgetItem:
    item = QTableWidgetItem("" if text is None else str(text))
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    item.setTextAlignment(align)
    if color:
        from PySide6.QtGui import QColor

        item.setForeground(QColor(color))
    return item


def _table(headers: list[str], stretch: int = 0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    h = t.horizontalHeader()
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t


class ImportWizard(QDialog):
    PAGES = ["Before you start", "Your QuickBooks files", "Accounts", "GCT codes and options", "Import",
             "Check against QuickBooks"]
    qb_live = qb_connection.available()   # Stage 5: reading straight from QuickBooks (Windows)
    qb_dispatch = None                    # tests put a stand-in QuickBooks here

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Import from QuickBooks Desktop")
        self.resize(1080, 720)
        self.s: dict = {}
        self.accounts: list[dict] = []
        self.tax_codes: list[dict] = []
        self.running = False
        self.finished_import = False

        self.steps = QListWidget()
        self.steps.setFixedWidth(220)
        for p in self.PAGES:
            self.steps.addItem(p)
        self.steps.setEnabled(False)
        self.stack = QStackedWidget()
        for build in (self._page_intro, self._page_files, self._page_accounts, self._page_tax, self._page_import,
                      self._page_check):
            self.stack.addWidget(build())

        self.back = QPushButton("< Back")
        self.back.clicked.connect(lambda: self.go(self.stack.currentIndex() - 1))
        self.next = QPushButton("Next >")
        self.next.clicked.connect(self._next)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        nav = QHBoxLayout()
        nav.addStretch(1)
        nav.addWidget(self.back)
        nav.addWidget(self.next)
        nav.addWidget(self.close_button)
        body = QHBoxLayout()
        body.addWidget(self.steps)
        body.addWidget(self.stack, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addLayout(nav)
        self.reload(start=True)

    # -- session -------------------------------------------------------------------------------
    def reload(self, start: bool = False, session: Optional[dict] = None) -> None:
        try:
            if session is not None:
                self.s = session
            elif not self.s:
                self.s = self.api.post("/api/migration")
            else:
                self.s = self.api.get(f"/api/migration/{self.s['id']}")
            self.accounts = self.api.get("/api/accounts")
            self.tax_codes = self.api.get("/api/tax-codes")
        except ApiError as exc:
            show_error(self, exc, "Could not load the import")
            return
        self.show_files()
        if start:
            status = self.s["status"]
            self.go({"draft": 1 if self.s["files"] else 0, "loading": 4, "loaded": 5}.get(status, 0))

    def go(self, page: int) -> None:
        page = max(0, min(page, len(self.PAGES) - 1))
        if page == 2:
            self.show_accounts()
        elif page == 3:
            self.show_tax()
        elif page == 4:
            self.show_import()
        elif page == 5:
            self.show_check()
        self.stack.setCurrentIndex(page)
        self.steps.setCurrentRow(page)
        draft = self.s.get("status") == "draft"
        self.back.setEnabled(page > 0 and (draft and page <= 4) and not self.running)
        self.next.setVisible(page < 4)
        check = self.s.get("check") or {}
        self.next.setEnabled(not (page == 1 and not check.get("ok")))
        self.next.setToolTip("" if self.next.isEnabled() else "Fix the problems marked ✖ first")

    def _next(self) -> None:
        page = self.stack.currentIndex()
        if page == 2 and not self.save_accounts():
            return
        if page == 3 and not self.save_tax():
            return
        self.go(page + 1)

    # -- page 0: what to export ----------------------------------------------------------------
    def _page_intro(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>Bring your company over from QuickBooks Desktop</h2>"))
        steps = rich(EXPORT_STEPS + (LIVE_STEPS if self.qb_live else ""))
        steps.setWordWrap(True)
        lay.addWidget(steps)
        note = rich("<b>Import into a new, empty company</b> (File &gt; New Company): the opening balances are "
                    "added as at your date. You can stop the import at any time and carry on later.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {GREY};")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    # -- page 1: files and check ---------------------------------------------------------------
    def _page_files(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>Your QuickBooks files</h2>"))
        top = QHBoxLayout()
        add = QPushButton("Add files…")
        add.clicked.connect(self.choose_files)
        self.remove_file_button = QPushButton("Remove")
        self.remove_file_button.clicked.connect(self.remove_file)
        top.addWidget(add)
        self.read_qb_button = QPushButton("Read from QuickBooks…")
        self.read_qb_button.setToolTip("Read the lists and reports straight from QuickBooks Desktop on this computer")
        self.read_qb_button.clicked.connect(lambda: self.read_from_quickbooks())
        self.read_qb_button.setVisible(self.qb_live)
        top.addWidget(self.read_qb_button)
        top.addWidget(self.remove_file_button)
        top.addStretch(1)
        top.addWidget(QLabel("Opening balances at"))
        self.cutover = date_edit()
        self.cutover.dateChanged.connect(self._dates_changed)
        top.addWidget(self.cutover)
        top.addWidget(QLabel("Dates in the files"))
        self.order = QComboBox()
        self.order.addItem("day/month/year", "dmy")
        self.order.addItem("month/day/year", "mdy")
        self.order.currentIndexChanged.connect(self._dates_changed)
        top.addWidget(self.order)
        lay.addLayout(top)
        self.files = _table(["File", "What it is", "Size"], stretch=0)
        self.files.setMaximumHeight(230)
        lay.addWidget(self.files)
        self.missing = rich("")
        self.missing.setWordWrap(True)
        lay.addWidget(self.missing)
        self.counts = rich("")
        self.counts.setWordWrap(True)
        lay.addWidget(self.counts)
        self.problems = _table(["", "", "What was found"], stretch=2)
        self.problems.setWordWrap(True)
        self.problems.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        lay.addWidget(self.problems, 1)
        return w

    def add_file(self, name: str, data: bytes) -> None:
        r = self.api.post(f"/api/migration/{self.s['id']}/files",
                          {"filename": name, "content_base64": base64.b64encode(data).decode()})
        self.s = r["session"]

    def read_from_quickbooks(self, values: Optional[tuple] = None) -> bool:
        """Stage 5: read the company straight from QuickBooks Desktop (Windows) and add it as files."""
        from PySide6.QtWidgets import QApplication

        from client.quickbooks import exporter

        if self.s.get("status") != "draft":
            return False
        if values is None:
            dlg = ReadQuickBooksDialog(get_date(self.cutover), self)
            if dlg.exec() != QDialog.Accepted:
                return False
            values = dlg.values()
        cutover, history_from, company_file = values
        set_date(self.cutover, cutover)
        self.missing.setText("Connecting to QuickBooks…")
        QApplication.setOverrideCursor(Qt.WaitCursor)

        def progress(msg: str) -> None:
            self.missing.setText(msg)
            QApplication.processEvents()

        try:
            with qb_connection.Connection(company_file, dispatch=self.qb_dispatch) as qb:
                files = exporter.read_company(qb.request, cutover, history_from, progress)
            progress("Checking what was read…")
            for name, data in files.items():
                self.add_file(name, data)
        except (qb_connection.QuickBooksError, ApiError, Exception) as exc:  # noqa: BLE001 - shown to the person
            QApplication.restoreOverrideCursor()
            show_error(self, exc, "Could not read from QuickBooks")
            self.show_files()
            return False
        QApplication.restoreOverrideCursor()
        self.show_files()
        self.go(1)
        return True

    def choose_files(self, paths: Optional[list[str]] = None) -> None:
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "Choose the files exported from QuickBooks", str(Path.home()),
                                                    "QuickBooks exports (*.iif *.IIF *.xlsx *.csv *.CSV);;All files (*)")
        for p in paths or []:
            try:
                data = Path(p).read_bytes()
                r = self.api.post(f"/api/migration/{self.s['id']}/files",
                                  {"filename": Path(p).name, "content_base64": base64.b64encode(data).decode()})
                self.s = r["session"]
            except (ApiError, OSError) as exc:
                show_error(self, exc, f"Could not read {Path(p).name}")
        self.show_files()
        self.go(1)

    def remove_file(self) -> None:
        row = self.files.currentRow()
        if row < 0 or self.s["status"] != "draft":
            return
        fid = self.files.item(row, 0).data(Qt.UserRole)
        try:
            self.s = self.api._request("DELETE", f"/api/migration/{self.s['id']}/files/{fid}")
        except ApiError as exc:
            show_error(self, exc)
        self.show_files()
        self.go(1)

    def _dates_changed(self, *_):
        if getattr(self, "_loading", False) or self.s.get("status") != "draft":
            return
        try:
            self.s = self.api.put(f"/api/migration/{self.s['id']}", {"cutover_date": get_date(self.cutover).isoformat(),
                                                                     "date_order": self.order.currentData()})
        except ApiError as exc:
            show_error(self, exc)
        self.show_files()
        self.go(1)

    def show_files(self) -> None:
        self._loading = True
        s = self.s
        self.files.setRowCount(0)
        for f in s.get("files", []):
            r = self.files.rowCount()
            self.files.insertRow(r)
            item = _ro(f["filename"])
            item.setData(Qt.UserRole, f["id"])
            self.files.setItem(r, 0, item)
            self.files.setItem(r, 1, _ro(KIND_LABELS.get(f["kind"], f["kind"])))
            self.files.setItem(r, 2, _ro(f"{max(f['size'] / 1024, 1):,.0f} KB", RIGHT))
        if s.get("cutover_date"):
            set_date(self.cutover, s["cutover_date"])
        self.order.setCurrentIndex(max(self.order.findData(s.get("date_order") or "dmy"), 0))
        have = {f["kind"] for f in s.get("files", [])}
        missing = [KIND_LABELS[k] for k in NEEDED if k not in have]
        self.missing.setText(("Not added yet: " + ", ".join(missing) + ".") if missing else
                             "<span style='color:%s'>All the files are here.</span>" % GREEN)
        check = s.get("check") or {}
        c = check.get("counts", {})
        labels = [("accounts", "accounts"), ("customers", "customers"), ("jobs", "jobs"), ("suppliers", "suppliers"),
                  ("items", "items"), ("open_invoices", "open invoices"), ("customer_credits", "customer credits"),
                  ("unpaid_bills", "unpaid bills"), ("supplier_credits", "supplier credits"),
                  ("stock_items", "items in stock"), ("history", "transactions of history")]
        found = ", ".join(f"<b>{c[k]}</b> {label}" for k, label in labels if c.get(k))
        self.counts.setText(f"Found: {found}." if found else "")
        self.problems.setRowCount(0)
        for p in sorted(check.get("problems", []), key=lambda p: ["error", "warning", "note"].index(p["level"])):
            r = self.problems.rowCount()
            self.problems.insertRow(r)
            sym, colour, label = LEVEL[p["level"]]
            self.problems.setItem(r, 0, _ro(sym, color=colour))
            self.problems.setItem(r, 1, _ro(label, color=colour))
            self.problems.setItem(r, 2, _ro(p["text"]))
        self.problems.resizeRowsToContents()
        self.remove_file_button.setEnabled(s.get("status") == "draft")
        self._loading = False

    # -- page 2: accounts ----------------------------------------------------------------------
    def _page_accounts(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>Accounts</h2>"))
        intro = rich("Each QuickBooks account goes into an account here. Accounts with the same job (receivables, "
                     "payables, inventory, GCT, retained earnings) are matched to this app's own; the rest become new "
                     "accounts with QuickBooks' names and numbers. Change anything you like.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.acc_table = _table(["QuickBooks account", "QuickBooks type", "Balance", "Account here", "New code",
                                 "New name", "Type"], stretch=0)
        lay.addWidget(self.acc_table, 1)
        return w

    def show_accounts(self) -> None:
        m = self.s.get("settings", {}).get("accounts", {})
        info = self.s.get("qb_accounts") or {}
        qb_types = {k: v["type"] for k, v in info.items()}
        balances = {k: v["balance"] for k, v in info.items() if v.get("balance") is not None}
        self.acc_table.setRowCount(0)
        self._acc_rows = []
        for name in sorted(m, key=lambda n: (m[n].get("code") or "", n)):
            ch = m[name]
            r = self.acc_table.rowCount()
            self.acc_table.insertRow(r)
            self.acc_table.setItem(r, 0, _ro(name))
            self.acc_table.setItem(r, 1, _ro(qb_types.get(name, "")))
            bal = to_decimal(balances.get(name))
            self.acc_table.setItem(r, 2, _ro("" if name not in balances else
                                             f"{fmt_money(abs(bal))} {'Dr' if bal >= 0 else 'Cr'}", RIGHT))
            combo = QComboBox()
            combo.addItem("New account", "new")
            for a in self.accounts:
                if a.get("is_active", True):
                    combo.addItem(account_label(a), a["id"])
            if ch["action"] == "map":
                combo.setCurrentIndex(max(combo.findData(ch["account_id"]), 0))
            self.acc_table.setCellWidget(r, 3, combo)
            code = QTableWidgetItem(ch.get("code") or "")
            nm = QTableWidgetItem(ch.get("name") or name.replace(":", " - "))
            self.acc_table.setItem(r, 4, code)
            self.acc_table.setItem(r, 5, nm)
            typ = QComboBox()
            for k, label in TYPES:
                typ.addItem(label, k)
            typ.setCurrentIndex(max(typ.findData(ch.get("type") or QB_TYPE_TO_TYPE.get(qb_types.get(name), "expense")), 0))
            self.acc_table.setCellWidget(r, 6, typ)
            self._acc_rows.append((name, combo, code, nm, typ, ch))

            def toggle(_=None, combo=combo, code=code, nm=nm, typ=typ):
                new = combo.currentData() == "new"
                for it in (code, nm):
                    it.setFlags((it.flags() | Qt.ItemIsEditable) if new else (it.flags() & ~Qt.ItemIsEditable))
                    it.setData(Qt.ForegroundRole, None if new else QColor(GREY))
                typ.setEnabled(new)

            combo.currentIndexChanged.connect(toggle)
            toggle()

    def save_accounts(self) -> bool:
        if self.s.get("status") != "draft":
            return True
        out = {}
        for name, combo, code, nm, typ, ch in self._acc_rows:
            if combo.currentData() == "new":
                t = typ.currentData()
                subtype = ch.get("subtype") if ch.get("type") == t and ch.get("subtype") else SUBTYPES[t]
                out[name] = {"action": "create", "code": code.text().strip(), "name": nm.text().strip() or name,
                             "type": t, "subtype": subtype, "description": ch.get("description")}
            else:
                out[name] = {"action": "map", "account_id": combo.currentData()}
        try:
            self.s = self.api.put(f"/api/migration/{self.s['id']}", {"accounts": out})
        except ApiError as exc:
            show_error(self, exc, "Check the accounts")
            return False
        return True

    # -- page 3: GCT and options ---------------------------------------------------------------
    def _page_tax(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>GCT codes and options</h2>"))
        intro = rich("QuickBooks marks items and customers with a sales tax code. Choose the GCT code each one "
                     "becomes. A customer marked taxable uses each item's own GCT code.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.tax_table = _table(["QuickBooks sales tax code", "GCT code here"], stretch=1)
        self.tax_table.setMaximumHeight(200)
        lay.addWidget(self.tax_table)
        self.opt_archive = QCheckBox("Keep the QuickBooks history from the Journal as a read-only archive "
                                     "(Reports > QuickBooks Archive)")
        self.opt_inactive = QCheckBox("Bring in inactive customers, suppliers and items too (they stay inactive)")
        self.opt_unused = QCheckBox("When finished, make this app's starting accounts that weren't used inactive")
        for cb in (self.opt_archive, self.opt_inactive, self.opt_unused):
            lay.addWidget(cb)
        lay.addStretch(1)
        return w

    def show_tax(self) -> None:
        st = self.s.get("settings", {})
        self.tax_table.setRowCount(0)
        self._tax_rows = []
        for code, tid in sorted((st.get("tax_codes") or {}).items()):
            r = self.tax_table.rowCount()
            self.tax_table.insertRow(r)
            self.tax_table.setItem(r, 0, _ro(code))
            combo = QComboBox()
            fill_combo(combo, self.tax_codes, tax_label, selected=tid)
            self.tax_table.setCellWidget(r, 1, combo)
            self._tax_rows.append((code, combo))
        o = st.get("options") or {}
        self.opt_archive.setChecked(o.get("archive", True))
        self.opt_inactive.setChecked(o.get("import_inactive", True))
        self.opt_unused.setChecked(o.get("deactivate_unused", True))

    def save_tax(self) -> bool:
        if self.s.get("status") != "draft":
            return True
        try:
            self.s = self.api.put(f"/api/migration/{self.s['id']}", {
                "tax_codes": {code: combo.currentData() for code, combo in self._tax_rows},
                "options": {"archive": self.opt_archive.isChecked(), "import_inactive": self.opt_inactive.isChecked(),
                            "deactivate_unused": self.opt_unused.isChecked()}})
        except ApiError as exc:
            show_error(self, exc)
            return False
        return True

    # -- page 4: import ------------------------------------------------------------------------
    def _page_import(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>Import</h2>"))
        self.import_intro = rich("")
        self.import_intro.setWordWrap(True)
        lay.addWidget(self.import_intro)
        self.step_rows = []
        grid = QVBoxLayout()
        for key, label in [("accounts", "Accounts"), ("customers", "Customers"), ("vendors", "Suppliers"),
                           ("jobs", "Jobs"), ("items", "Items"), ("opening", "Opening balances"),
                           ("invoices", "Open invoices and credits"), ("bills", "Unpaid bills"),
                           ("stock", "Stock on hand"), ("archive", "QuickBooks history (archive)"),
                           ("compare", "Comparing with QuickBooks")]:
            row = QHBoxLayout()
            name = QLabel(label)
            name.setFixedWidth(230)
            bar = QProgressBar()
            bar.setTextVisible(True)
            bar.setFormat("waiting")
            row.addWidget(name)
            row.addWidget(bar, 1)
            grid.addLayout(row)
            self.step_rows.append((key, bar))
        lay.addLayout(grid)
        self.import_error = rich("")
        self.import_error.setWordWrap(True)
        lay.addWidget(self.import_error)
        buttons = QHBoxLayout()
        self.start_button = QPushButton("Start the import")
        self.start_button.clicked.connect(self.start_import)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop_import)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        lay.addStretch(1)
        return w

    def show_import(self) -> None:
        st = self.s.get("status")
        cut = fmt_date(self.s.get("cutover_date")) if self.s.get("cutover_date") else ""
        self.import_intro.setText(
            f"Everything is brought in with opening balances at <b>{cut}</b>. You can stop at any time; "
            "come back here to carry on." if st == "draft" else
            "The import has started. If it was stopped, click <b>Carry on</b>." if st == "loading" else
            "The import is loaded.")
        self.start_button.setText("Start the import" if st == "draft" else "Carry on")
        self.start_button.setEnabled(st in ("draft", "loading") and not self.running)
        self.stop_button.setEnabled(self.running)
        self.update_bars(self.s.get("progress") or {})
        err = (self.s.get("progress") or {}).get("error")
        self.import_error.setText(f"<span style='color:{RED}'>Stopped: {esc(err)}</span>" if err else "")

    def update_bars(self, progress: dict) -> None:
        steps = {s["key"]: s for s in progress.get("steps", [])}
        for key, bar in self.step_rows:
            s = steps.get(key, {})
            total = s.get("total")
            if s.get("finished"):
                bar.setRange(0, 1)
                bar.setValue(1)
                bar.setFormat(f"done ({s.get('done', 0):,})" if total else "done (nothing to bring in)")
            elif total:
                bar.setRange(0, total)
                bar.setValue(s.get("done", 0))
                bar.setFormat(f"{s.get('done', 0):,} of {total:,}")
            else:
                bar.setRange(0, 1)
                bar.setValue(0)
                bar.setFormat("waiting")

    def start_import(self) -> None:
        if self.s["status"] == "draft":
            if QMessageBox.question(self, "Start the import",
                                    "Bring everything in now? After this the files and choices can't be changed.") \
                    != QMessageBox.Yes:
                return
            try:
                self.s = self.api.post(f"/api/migration/{self.s['id']}/start")
            except ApiError as exc:
                show_error(self, exc, "Could not start")
                return
        self.running = True
        self.show_import()
        self.go(4)
        QTimer.singleShot(0, self._tick)

    def stop_import(self) -> None:
        self.running = False
        self.show_import()

    def _tick(self) -> None:
        if not self.running:
            return
        if self.step():
            QTimer.singleShot(0, self._tick)

    def step(self, seconds: float = 1.5) -> bool:
        """One part of the import. True while there's more to do."""
        try:
            prog = self.api.post(f"/api/migration/{self.s['id']}/run?seconds={seconds}")
        except ApiError as exc:
            self.running = False
            self.reload()
            self.show_import()
            self.import_error.setText(f"<span style='color:{RED}'>Stopped: {esc(str(exc))}</span> "
                                      "Fix the problem if you can, then click <b>Carry on</b>.")
            return False
        self.update_bars(prog)
        if prog["finished"]:
            self.running = False
            self.reload()
            self.go(5)
            return False
        return True

    def run_to_end(self) -> None:
        """For tests: start (if needed) and run the whole import without the timer."""
        if self.s["status"] == "draft":
            self.s = self.api.post(f"/api/migration/{self.s['id']}/start")
        self.running = True
        while self.running and self.step(seconds=5):
            pass

    # -- page 5: check -------------------------------------------------------------------------
    def _page_check(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h2>Check against QuickBooks</h2>"))
        self.verdict = rich("")
        self.verdict.setWordWrap(True)
        lay.addWidget(self.verdict)
        self.check_tabs = QTabWidget()
        lay.addWidget(self.check_tabs, 1)
        self.archive_note = rich("")
        self.archive_note.setWordWrap(True)
        self.archive_note.setStyleSheet(f"color: {GREY};")
        lay.addWidget(self.archive_note)
        row = QHBoxLayout()
        pdf = QPushButton("Print / PDF…")
        pdf.clicked.connect(self.comparison_pdf)
        xlsx = QPushButton("Save as Excel…")
        xlsx.clicked.connect(self.comparison_excel)
        again = QPushButton("Compare again")
        again.clicked.connect(self.compare_again)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self.finish)
        for b in (pdf, xlsx, again):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.finish_button)
        lay.addLayout(row)
        return w

    def show_check(self) -> None:
        res = self.s.get("result") or {}
        if res.get("ok"):
            self.verdict.setText(f"<span style='color:{GREEN};font-size:13pt'><b>✔ Everything matches QuickBooks</b>"
                                 f"</span> at {fmt_date(res.get('cutover'))}: every account, every customer and "
                                 "supplier balance, and every stock item. Have your accountant look over the "
                                 "comparison, then click <b>Finish</b>.")
        else:
            self.verdict.setText(f"<span style='color:{RED};font-size:13pt'><b>{res.get('differences', 0)} line(s) "
                                 "don't match QuickBooks</b></span>. They're shown below with the difference. "
                                 "Usually a report was for a different date; your accountant can correct small "
                                 "differences with a journal entry.")
        self.check_tabs.clear()
        for sec in res.get("sections", []):
            cols = sec["columns"]
            t = _table([label for _, label in cols], stretch=1 if sec["title"] != "Accounts" else 2)
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            for row in sec["rows"]:
                r = t.rowCount()
                t.insertRow(r)
                off = any(to_decimal(row.get(k)) != 0 for k in ("difference", "qty_difference") if row.get(k) is not None)
                for j, (key, _) in enumerate(cols):
                    v = row.get(key)
                    if key in ("quickbooks", "here", "difference"):
                        text, align = fmt_money(v), RIGHT
                    elif key in ("qb_qty", "qty", "qty_difference"):
                        text, align = ("" if v is None else fmt_qty(v)), RIGHT
                    else:
                        text, align = v, LEFT
                    t.setItem(r, j, _ro(text, align, RED if off and key in ("difference", "qty_difference") else None))
            label = sec["title"] + (f" ({sec['differences']})" if sec["differences"] else " ✔")
            self.check_tabs.addTab(t, label)
        self.archive_note.setText(esc(res.get("archive_note") or ""))
        self.finish_button.setEnabled(self.s.get("status") == "loaded")

    def comparison_pdf(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, f"/api/migration/{self.s['id']}/comparison.pdf", "QuickBooks Comparison",
                 "QuickBooks Comparison.pdf")

    def comparison_excel(self, path: Optional[str] = None) -> None:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save the comparison",
                                                  str(Path.home() / "QuickBooks Comparison.xlsx"),
                                                  "Excel workbook (*.xlsx)")
        if not path:
            return
        try:
            Path(path).write_bytes(self.api.get_bytes(f"/api/migration/{self.s['id']}/comparison.xlsx"))
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not save")

    def compare_again(self) -> None:
        try:
            self.api.post(f"/api/migration/{self.s['id']}/compare")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.reload()
        self.go(5)

    def finish(self, confirm: bool = True) -> None:
        res = self.s.get("result") or {}
        if confirm and not res.get("ok") and QMessageBox.question(
                self, "Finish", "Some lines don't match QuickBooks. Finish anyway?") != QMessageBox.Yes:
            return
        try:
            out = self.api.post(f"/api/migration/{self.s['id']}/finish")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.s = {**self.s, **out}
        self.finished_import = True
        made = out.get("made_inactive") or []
        if confirm:
            QMessageBox.information(self, "Import finished",
                                    "Your QuickBooks company is now in Publisher Pro, with opening balances at "
                                    f"{fmt_date(self.s.get('cutover_date'))}.\n\n"
                                    + (f"{len(made)} unused account(s) were made inactive.\n\n" if made else "")
                                    + "The QuickBooks history is in Reports > QuickBooks Archive.")
        self.accept()


# -- the archive ----------------------------------------------------------------------------------

class ArchivePanel(QWidget):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search number, name, memo or account…")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.refresh)
        self.date_from = date_edit(date(2000, 1, 1))
        self.date_to = date_edit(date.today())
        self.type = QComboBox()
        self.type.addItem("All types", None)
        self.type.currentIndexChanged.connect(self.refresh)
        go = QPushButton("Search")
        go.clicked.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>QuickBooks Archive</h2>"))
        top.addStretch(1)
        for w in (self.search, QLabel("From"), self.date_from, QLabel("to"), self.date_to, self.type, go):
            top.addWidget(w)
        self.table = _table(["Date", "Type", "Num", "Name", "Memo", "Amount"], stretch=4)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(self.open_selected)
        note = QLabel("Transactions brought from QuickBooks, kept for reference. They aren't part of these books "
                      "and can't be changed. Double-click one to see its lines.")
        note.setStyleSheet(f"color: {GREY};")
        self.footer = QLabel()
        self.footer.setStyleSheet(f"color: {GREY};")
        bottom = QHBoxLayout()
        open_ = QPushButton("Open")
        open_.clicked.connect(self.open_selected)
        xlsx = QPushButton("Save as Excel…")
        xlsx.clicked.connect(lambda: self.save("xlsx"))
        pdf = QPushButton("Print / PDF…")
        pdf.clicked.connect(self.pdf)
        for b in (open_, xlsx, pdf):
            bottom.addWidget(b)
        bottom.addStretch(1)
        bottom.addWidget(self.footer)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(note)
        lay.addWidget(self.table, 1)
        lay.addLayout(bottom)
        self.entries: list[dict] = []
        self.refresh()

    def params(self) -> dict:
        p = {"date_from": get_date(self.date_from).isoformat(), "date_to": get_date(self.date_to).isoformat()}
        if self.search.text().strip():
            p["q"] = self.search.text().strip()
        if self.type.currentData():
            p["type"] = self.type.currentData()
        return p

    def refresh(self) -> None:
        try:
            out = self.api.get("/api/migration/archive/entries", **self.params())
        except ApiError as exc:
            show_error(self, exc, "Could not load the archive")
            return
        current = self.type.currentData()
        self.type.blockSignals(True)
        self.type.clear()
        self.type.addItem("All types", None)
        for t in out.get("types", []):
            self.type.addItem(t, t)
        self.type.setCurrentIndex(max(self.type.findData(current), 0))
        self.type.blockSignals(False)
        self.entries = out["entries"]
        self.table.setRowCount(0)
        for e in self.entries:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for j, v in enumerate([fmt_date(e["date"]), e["type"], e["num"], e["name"], e["memo"]]):
                self.table.setItem(r, j, _ro(v))
            self.table.setItem(r, 5, _ro(fmt_money(e["amount"]), RIGHT))
        shown = len(self.entries)
        self.footer.setText(f"{shown:,} of {out['total']:,} shown" if out["total"] > shown else f"{shown:,} shown")

    def open_selected(self, *_):
        r = self.table.currentRow()
        if r < 0:
            return
        ArchiveEntryDialog(self.api, self.entries[r]["id"], self).exec()

    def save(self, fmt_: str, path: Optional[str] = None) -> None:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save", str(Path.home() / f"QuickBooks Archive.{fmt_}"),
                                                  "Excel workbook (*.xlsx)")
        if not path:
            return
        try:
            Path(path).write_bytes(self.api.get_bytes(f"/api/migration/archive/export.{fmt_}", **self.params()))
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not save")

    def pdf(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, "/api/migration/archive/export.pdf", "QuickBooks Archive", "QuickBooks Archive.pdf",
                 **self.params())


class ArchiveEntryDialog(QDialog):
    def __init__(self, api: ApiClient, entry_id: int, parent=None) -> None:
        super().__init__(parent)
        e = api.get(f"/api/migration/archive/entries/{entry_id}")
        self.entry = e
        self.setWindowTitle(f"QuickBooks {e['type'] or 'transaction'} {e['num'] or ''}".strip())
        self.resize(860, 380)
        head = rich(f"<b>{esc(e['type'] or '')} {esc(e['num'] or '')}</b> &nbsp; {fmt_date(e['date'])} &nbsp; "
                    f"{esc(e['name'] or '')}<br><span style='color:{GREY}'>QuickBooks transaction "
                    f"{esc(e['trans_no'])} (read-only){': ' + esc(e['memo']) if e.get('memo') else ''}</span>")
        t = _table(["Account", "Name", "Memo", "Debit", "Credit"], stretch=2)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        td = tc = Decimal("0")
        for l in e["lines"]:
            r = t.rowCount()
            t.insertRow(r)
            for j, v in enumerate([l["account"], l["name"], l["memo"]]):
                t.setItem(r, j, _ro(v))
            t.setItem(r, 3, _ro(fmt_money(l["debit"], True), RIGHT))
            t.setItem(r, 4, _ro(fmt_money(l["credit"], True), RIGHT))
            td += to_decimal(l["debit"])
            tc += to_decimal(l["credit"])
        total = QLabel(f"Total debits {fmt_money(td)}   credits {fmt_money(tc)}")
        total.setAlignment(Qt.AlignRight)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(t, 1)
        lay.addWidget(total)
        lay.addWidget(box)
