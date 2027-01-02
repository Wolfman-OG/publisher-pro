"""Stage 8 screens (banking): account register, transfers, other deposits,
statement import and matching, reconciliation."""

from __future__ import annotations

import base64
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (
    rich,
    GREEN,
    GREY,
    RED,
    RIGHT,
    account_label,
    can,
    confirm,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    get_date,
    money,
    show_error,
    tax_label,
    to_decimal,
    AMBER,
)


def money_spin(allow_negative: bool = False) -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(-999_999_999 if allow_negative else 0, 999_999_999)
    w.setDecimals(2)
    w.setGroupSeparatorShown(True)
    return w


def account_picker(api: ApiClient, selected=None) -> QComboBox:
    box = QComboBox()
    accounts = api.get("/api/banking/accounts")
    fill_combo(box, accounts, lambda a: f"{a['code']}  {a['name']}  ({fmt_money(a['balance'])})", selected=selected)
    return box


def table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setAlternatingRowColors(True)
    h = t.horizontalHeader()
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else QHeaderView.ResizeToContents)
    return t


def put_row(t: QTableWidget, r: int, values: list, right_from: int, data=None, colour: Optional[str] = None) -> None:
    for c, v in enumerate(values):
        item = QTableWidgetItem("" if v is None else str(v))
        if c >= right_from:
            item.setTextAlignment(RIGHT)
        if c == 0 and data is not None:
            item.setData(Qt.UserRole, data)
        if colour:
            item.setForeground(QColor(colour))
        t.setItem(r, c, item)


def doc_label(row: dict) -> str:
    label = row["type"] + (f" {row['cheque_number']}" if row.get("cheque_number") else "")
    return f"{label} ({row['number']})" if row.get("cheque_number") else f"{row['type']} {row['number']}"


# -- register ---------------------------------------------------------------------------------

class RegisterPanel(QWidget):
    """Everything in and out of one bank or cash account, with the running balance."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.account = account_picker(api)
        self.account.currentIndexChanged.connect(self.refresh)
        self.date_from = date_edit(date.today().replace(day=1))
        self.date_to = date_edit()
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(self.refresh)
        self.table = table(["Date", "Document", "Paid to / from", "Memo", "Money in", "Money out", "Balance", "✓"], 3)
        self.info = QLabel()
        self.info.setStyleSheet(f"color: {GREY};")
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Bank Register</h2>"))
        top.addStretch(1)
        for w in (self.account, QLabel("From"), self.date_from, QLabel("to"), self.date_to):
            top.addWidget(w)
        buttons = QHBoxLayout()
        allowed = can(api, "banking.post")
        for label, slot in (("Transfer…", self.transfer), ("Make deposit…", self.deposit),
                            ("Import statement…", self.import_statement), ("Match statement…", self.match),
                            ("Reconcile…", self.reconcile)):
            b = QPushButton(label)
            b.setEnabled(allowed)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.info)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        buttons.addWidget(refresh)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self, *_a) -> None:
        aid = self.account.currentData()
        if aid is None:
            return
        try:
            data = self.api.get(f"/api/banking/register/{aid}", date_from=get_date(self.date_from).isoformat(),
                                date_to=get_date(self.date_to).isoformat())
        except ApiError as exc:
            show_error(self, exc, "Could not load")
            return
        rows = data["rows"]
        self.table.setRowCount(len(rows) + 1)
        put_row(self.table, 0, [fmt_date(get_date(self.date_from)), "Opening balance", "", "", "", "",
                                fmt_money(data["opening_balance"]), ""], 4, colour=GREY)
        for r, row in enumerate(rows, start=1):
            put_row(self.table, r, [fmt_date(row["date"]), doc_label(row), row.get("payee") or "", row.get("memo") or "",
                                    fmt_money(row["money_in"], blank_zero=True),
                                    fmt_money(row["money_out"], blank_zero=True), fmt_money(row["balance"]),
                                    "✓" if row["reconciled"] else ""], 4, data=row)
        accounts = {a["id"]: a for a in self.api.get("/api/banking/accounts")}
        a = accounts.get(aid, {})
        parts = [f"Balance in the books {fmt_money(a.get('balance'))}"]
        if a.get("reconciled_to"):
            parts.append(f"reconciled to {fmt_date(a['reconciled_to'])}")
        if a.get("unmatched_statement_lines"):
            parts.append(f"{a['unmatched_statement_lines']} statement line(s) to match")
        self.info.setText(" · ".join(parts))

    def transfer(self):
        if TransferDialog(self.api, self.account.currentData(), self).exec():
            self.refresh()

    def deposit(self):
        if DepositDialog(self.api, self.account.currentData(), self).exec():
            self.refresh()

    def import_statement(self):
        if import_statement_file(self, self.api, self.account.currentData()):
            self.match()

    def match(self):
        StatementLinesDialog(self.api, self.account.currentData(), self).exec()
        self.refresh()

    def reconcile(self):
        start_reconciliation(self, self.api, self.account.currentData())
        self.refresh()


# -- transfers and deposits -------------------------------------------------------------------------

class TransferDialog(QDialog):
    def __init__(self, api: ApiClient, from_id=None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("Transfer between accounts")
        self.src = account_picker(api, from_id)
        self.dst = account_picker(api)
        if self.dst.currentData() == self.src.currentData() and self.dst.count() > 1:
            self.dst.setCurrentIndex(1)
        self.date = date_edit()
        self.amount = money_spin()
        self.to_amount = money_spin()
        self.to_label = QLabel("Amount that arrived")
        self.memo = QLineEdit()
        self.cur = {a["id"]: a.get("currency") for a in api.get("/api/accounts")}
        self.note = QLabel()
        self.note.setWordWrap(True)
        form = QFormLayout(self)
        for label, w in (("From", self.src), ("To", self.dst), ("Date", self.date), ("Amount sent", self.amount)):
            form.addRow(label, w)
        form.addRow(self.to_label, self.to_amount)
        form.addRow("", self.note)
        form.addRow("Memo", self.memo)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)
        for combo in (self.src, self.dst):
            combo.currentIndexChanged.connect(self._currencies)
        self._currencies()

    def _currencies(self, *_a) -> None:
        a, b = self.cur.get(self.src.currentData()), self.cur.get(self.dst.currentData())
        differ = self._differ = a != b
        self.to_label.setVisible(differ)
        self.to_amount.setVisible(differ)
        self.note.setVisible(differ)
        if differ:
            from client.ui.currency import home_currency

            home = home_currency(self.api)["code"]
            self.to_label.setText(f"Amount that arrived ({b or home})")
            self.note.setText(f"<span style='color:{GREY}'>Sent in {a or home}, arrived in {b or home}. Leave the "
                              "amount that arrived at 0 to work it out at the day's rate; any difference from the "
                              "day's rate is an exchange gain or loss.</span>")

    def save(self):
        try:
            self.saved = self.api.post("/api/banking/transfers", {
                "transfer_date": get_date(self.date).isoformat(), "from_account_id": self.src.currentData(),
                "to_account_id": self.dst.currentData(), "amount": str(money(self.amount.value())),
                "to_amount": str(money(self.to_amount.value())) if self._differ and self.to_amount.value() else None,
                "memo": self.memo.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class DepositDialog(QDialog):
    """Money in that isn't a customer payment: a loan, the owner's money, interest."""

    def __init__(self, api: ApiClient, account_id=None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.saved = None
        self.setWindowTitle("Make a deposit")
        self.resize(720, 420)
        self.account = account_picker(api, account_id)
        self.date = date_edit()
        self.received_from = QLineEdit()
        self.memo = QLineEdit()
        self.sources = [a for a in api.get("/api/accounts") if a["is_active"] and a["subtype"] not in
                        ("bank", "cash", "accounts_receivable", "accounts_payable")]
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["From account", "Description", "Amount"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.itemChanged.connect(self.update_total)
        self.total = QLabel()
        add = QPushButton("Add line")
        add.clicked.connect(self.add_line)
        form = QFormLayout()
        form.addRow("Deposit to", self.account)
        form.addRow("Date", self.date)
        form.addRow("Received from", self.received_from)
        form.addRow("Memo", self.memo)
        form.addRow("", QLabel(f"<span style='color:{GREY}'>For customer payments use Sales > Receive Payment. "
                               "Use this for a loan, money the owner puts in, interest and the like.</span>"))
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(add)
        bottom.addWidget(self.total, 1)
        bottom.addWidget(box)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        for _ in range(2):
            self.add_line()

    def add_line(self) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        box = QComboBox()
        fill_combo(box, self.sources, account_label, blank="Choose…")
        self.table.setCellWidget(r, 0, box)
        self.table.setItem(r, 1, QTableWidgetItem(""))
        amt = QTableWidgetItem("")
        amt.setTextAlignment(RIGHT)
        self.table.setItem(r, 2, amt)

    def lines(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            amt = money(self.table.item(r, 2).text())
            if amt > 0:
                out.append({"account_id": self.table.cellWidget(r, 0).currentData(),
                            "description": self.table.item(r, 1).text().strip() or None, "amount": str(amt)})
        return out

    def update_total(self, *_a):
        self.total.setText(f"Total <b>{fmt_money(sum((money(l['amount']) for l in self.lines()), Decimal('0')))}</b>")

    def save(self):
        lines = self.lines()
        if not lines or any(l["account_id"] is None for l in lines):
            show_error(self, ValueError("Enter at least one amount and choose where each came from."))
            return
        try:
            self.saved = self.api.post("/api/banking/deposits", {
                "account_id": self.account.currentData(), "deposit_date": get_date(self.date).isoformat(),
                "received_from": self.received_from.text().strip() or None,
                "memo": self.memo.text().strip() or None, "lines": lines})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


# -- statement import and matching ------------------------------------------------------------------------

def import_statement_file(parent, api: ApiClient, account_id: Optional[int], path: Optional[str] = None) -> bool:
    if path is None:
        path, _ = QFileDialog.getOpenFileName(parent, "Choose the statement file from your bank", str(Path.home()),
                                              "Bank statements (*.csv *.ofx *.qfx *.txt);;All files (*)")
        if not path:
            return False
    try:
        data = Path(path).read_bytes()
        result = api.post("/api/banking/statements/import", {
            "account_id": account_id, "filename": Path(path).name,
            "content_base64": base64.b64encode(data).decode()})
    except (OSError, ApiError) as exc:
        show_error(parent, exc, "Could not import the statement")
        return False
    from PySide6.QtWidgets import QMessageBox

    QMessageBox.information(parent, "Statement imported",
                            f"Read {result['read']} line(s): {result['added']} new, {result['skipped']} already "
                            f"imported.\n{result['matched']} matched what's already in the books automatically.")
    return True


class StatementLinesDialog(QDialog):
    def __init__(self, api: ApiClient, account_id: Optional[int], parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Match bank statement")
        self.resize(1000, 560)
        self.account = account_picker(api, account_id)
        self.account.currentIndexChanged.connect(self.refresh)
        self.show_all = QCheckBox("Show matched and ignored lines too")
        self.show_all.toggled.connect(self.refresh)
        self.table = table(["Date", "Bank's description", "Amount", "Status", "Matched to"], 1)
        self.table.doubleClicked.connect(self.match)
        imp = QPushButton("Import statement…")
        imp.clicked.connect(lambda: import_statement_file(self, api, self.account.currentData()) and self.refresh())
        match = QPushButton("Match…")
        match.clicked.connect(self.match)
        record = QPushButton("Record it…")
        record.setToolTip("Add it to the books: money out as an expense, money in as a deposit")
        record.clicked.connect(self.record)
        ignore = QPushButton("Ignore")
        ignore.clicked.connect(lambda: self.unmatch(True))
        unmatch = QPushButton("Unmatch")
        unmatch.clicked.connect(lambda: self.unmatch(False))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        top = QHBoxLayout()
        top.addWidget(self.account, 1)
        top.addWidget(self.show_all)
        bottom = QHBoxLayout()
        for b in (imp, match, record, ignore, unmatch):
            bottom.addWidget(b)
        bottom.addStretch(1)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.lines: list[dict] = []
        self.refresh()

    def refresh(self, *_a) -> None:
        aid = self.account.currentData()
        self.lines = self.api.get(f"/api/banking/statements/{aid}/lines",
                                  status=None if self.show_all.isChecked() else "new") if aid else []
        self.table.setRowCount(len(self.lines))
        colours = {"new": AMBER, "matched": GREEN, "ignored": GREY}
        for r, l in enumerate(self.lines):
            m = l.get("matched_to")
            put_row(self.table, r, [fmt_date(l["txn_date"]), l["description"], fmt_money(l["amount"]),
                                    {"new": "To match"}.get(l["status"], l["status"].capitalize()),
                                    f"{doc_label(m)} {m.get('payee') or ''}".strip() if m else ""], 2, data=l)
            self.table.item(r, 3).setForeground(QColor(colours.get(l["status"], GREY)))
            self.table.item(r, 3).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.table.item(r, 4).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        return self.lines[r] if 0 <= r < len(self.lines) else None

    def match(self, *_a) -> None:
        line = self.selected()
        if line is None:
            return
        options = self.api.get(f"/api/banking/statement-lines/{line['id']}/candidates")
        if not options:
            show_error(self, ValueError("Nothing in the books has this amount within 60 days. Use 'Record it' to "
                                        "add it."), "No match")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Match to an entry")
        pick = QComboBox()
        for o in options:
            pick.addItem(f"{fmt_date(o['date'])}  {doc_label(o)}  {o.get('payee') or ''}  {fmt_money(o['amount'])}",
                         o["journal_line_id"])
        form = QFormLayout(dlg)
        form.addRow("Statement", rich(f"{fmt_date(line['txn_date'])}  {esc(line['description'])}  "
                                        f"{fmt_money(line['amount'])}"))
        form.addRow("Books", pick)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if not dlg.exec():
            return
        try:
            self.api.post(f"/api/banking/statement-lines/{line['id']}/match", {"journal_line_id": pick.currentData()})
        except ApiError as exc:
            show_error(self, exc, "Could not match")
        self.refresh()

    def record(self) -> None:
        line = self.selected()
        if line is None or line["status"] == "matched":
            return
        out = to_decimal(line["amount"]) < 0
        dlg = QDialog(self)
        dlg.setWindowTitle("Record expense" if out else "Record deposit")
        accounts = [a for a in self.api.get("/api/accounts") if a["is_active"] and a["subtype"] not in
                    ("bank", "cash", "accounts_receivable", "accounts_payable")]
        acc = QComboBox()
        fill_combo(acc, accounts, account_label, blank="Choose…")
        tax = QComboBox()
        fill_combo(tax, self.api.get("/api/tax-codes"), tax_label, blank=_w("No GCT"))
        vendor = QComboBox()
        fill_combo(vendor, self.api.get("/api/vendors"), lambda v: v["name"], blank="(as on the statement)")
        memo = QLineEdit(line["description"])
        form = QFormLayout(dlg)
        form.addRow("Statement", QLabel(f"{fmt_date(line['txn_date'])}  {fmt_money(line['amount'])}"))
        form.addRow("What it was for" if out else "Where it came from", acc)
        if out:
            form.addRow(_w("GCT included"), tax)
            form.addRow("Supplier", vendor)
        form.addRow("Description", memo)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if not dlg.exec():
            return
        if acc.currentData() is None:
            show_error(self, ValueError("Choose an account."))
            return
        try:
            self.api.post(f"/api/banking/statement-lines/{line['id']}/create", {
                "account_id": acc.currentData(), "tax_code_id": tax.currentData() if out else None,
                "vendor_id": vendor.currentData() if out else None, "memo": memo.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc, "Could not record it")
        self.refresh()

    def unmatch(self, ignore: bool) -> None:
        line = self.selected()
        if line is None:
            return
        try:
            self.api.post(f"/api/banking/statement-lines/{line['id']}/unmatch?ignore={'true' if ignore else 'false'}")
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()


# -- reconciliation ------------------------------------------------------------------------------------------

def start_reconciliation(parent, api: ApiClient, account_id: Optional[int]) -> None:
    accounts = {a["id"]: a for a in api.get("/api/banking/accounts")}
    a = accounts.get(account_id)
    if a and a.get("reconciliation_in_progress"):
        ReconcileDialog(api, api.get(f"/api/banking/reconciliations/{a['reconciliation_in_progress']}"), parent).exec()
        return
    dlg = QDialog(parent)
    dlg.setWindowTitle("Reconcile")
    acc = account_picker(api, account_id)
    when = date_edit()
    balance = money_spin(allow_negative=True)
    last = QLabel()

    def show_last(*_x):
        info = accounts.get(acc.currentData()) or {}
        last.setText(f"Last reconciled to {fmt_date(info['reconciled_to'])} with "
                     f"{fmt_money(info['reconciled_balance'])}" if info.get("reconciled_to") else "Not reconciled yet")

    acc.currentIndexChanged.connect(show_last)
    show_last()
    undo = QPushButton("Undo last reconciliation…")
    form = QFormLayout(dlg)
    form.addRow("Account", acc)
    form.addRow("", last)
    form.addRow("Statement end date", when)
    form.addRow("Ending balance on the statement", balance)
    box = QDialogButtonBox(QDialogButtonBox.Cancel)
    go = box.addButton("Start", QDialogButtonBox.AcceptRole)
    go.setDefault(True)
    box.addButton(undo, QDialogButtonBox.ResetRole)
    box.accepted.connect(dlg.accept)
    box.rejected.connect(dlg.reject)

    def do_undo():
        info = accounts.get(acc.currentData()) or {}
        if not info.get("reconciled_to"):
            return
        if confirm(dlg, "Undo reconciliation", f"Undo the reconciliation to {fmt_date(info['reconciled_to'])}? "
                                               "Its entries become unticked."):
            try:
                api.post(f"/api/banking/reconciliations/undo-last?account_id={acc.currentData()}")
            except ApiError as exc:
                show_error(dlg, exc, "Could not undo")
            dlg.reject()

    undo.clicked.connect(do_undo)
    form.addRow(box)
    if not dlg.exec():
        return
    try:
        rec = api.post("/api/banking/reconciliations", {"account_id": acc.currentData(),
                                                        "statement_date": get_date(when).isoformat(),
                                                        "statement_balance": str(money(balance.value()))})
    except ApiError as exc:
        show_error(parent, exc, "Could not start")
        return
    ReconcileDialog(api, rec, parent).exec()


class ReconcileDialog(QDialog):
    TICK, DATE, DOC, PAYEE, IN, OUT = range(6)

    def __init__(self, api: ApiClient, rec: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.rec = rec
        self.setWindowTitle(f"Reconcile {rec['account_name']} to {fmt_date(rec['statement_date'])}")
        self.resize(980, 620)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Cleared", "Date", "Document", "Paid to / from", "Money in", "Money out"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for c in (self.TICK, self.DATE, self.DOC, self.IN, self.OUT):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(self.PAYEE, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._ticked)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.RichText)
        tick_all = QPushButton("Tick all")
        tick_all.clicked.connect(lambda: self._set_all(True))
        untick_all = QPushButton("Untick all")
        untick_all.clicked.connect(lambda: self._set_all(False))
        self.finish_button = QPushButton("Finish")
        self.finish_button.setDefault(True)
        self.finish_button.clicked.connect(self.finish)
        later = QPushButton("Save for later")
        later.clicked.connect(self.accept)
        cancel = QPushButton("Cancel reconciliation")
        cancel.clicked.connect(self.cancel)
        bottom = QHBoxLayout()
        for b in (tick_all, untick_all):
            bottom.addWidget(b)
        bottom.addStretch(1)
        for b in (cancel, later, self.finish_button):
            bottom.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Tick each entry that appears on the bank statement. Entries already matched to an "
                                "imported statement are ticked for you."))
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addLayout(bottom)
        self.show_rec(rec)

    def show_rec(self, rec: dict) -> None:
        self.rec = rec
        self.table.blockSignals(True)
        self.table.setRowCount(len(rec["rows"]))
        for r, row in enumerate(rec["rows"]):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            tick.setCheckState(Qt.Checked if row["cleared"] else Qt.Unchecked)
            tick.setData(Qt.UserRole, row["line_id"])
            self.table.setItem(r, self.TICK, tick)
            for c, v in ((self.DATE, fmt_date(row["date"])), (self.DOC, doc_label(row)),
                         (self.PAYEE, row.get("payee") or row.get("memo") or ""),
                         (self.IN, fmt_money(row["money_in"], blank_zero=True)),
                         (self.OUT, fmt_money(row["money_out"], blank_zero=True))):
                item = QTableWidgetItem(v)
                if c >= self.IN:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)
        diff = to_decimal(rec["difference"])
        colour = GREEN if diff == 0 else RED
        self.summary.setText(
            f"Opening {fmt_money(rec['opening_balance'])} &nbsp; + cleared in {fmt_money(rec['cleared_deposits'])} "
            f"&nbsp; − cleared out {fmt_money(rec['cleared_payments'])} &nbsp; = cleared balance "
            f"<b>{fmt_money(rec['cleared_balance'])}</b> &nbsp; Statement <b>{fmt_money(rec['statement_balance'])}</b>"
            f" &nbsp; <b style='color:{colour}'>Difference {fmt_money(diff)}</b>")
        self.finish_button.setEnabled(diff == 0)

    def _post_clear(self, ids: list[int], cleared: bool) -> None:
        try:
            rec = self.api.post(f"/api/banking/reconciliations/{self.rec['id']}/clear",
                                {"line_ids": ids, "cleared": cleared})
        except ApiError as exc:
            show_error(self, exc)
            rec = self.api.get(f"/api/banking/reconciliations/{self.rec['id']}")
        self.show_rec(rec)

    def _ticked(self, item: QTableWidgetItem) -> None:
        if item.column() == self.TICK:
            self._post_clear([item.data(Qt.UserRole)], item.checkState() == Qt.Checked)

    def _set_all(self, cleared: bool) -> None:
        self._post_clear([r["line_id"] for r in self.rec["rows"]], cleared)

    def finish(self) -> None:
        try:
            self.api.post(f"/api/banking/reconciliations/{self.rec['id']}/finish")
        except ApiError as exc:
            show_error(self, exc, "Not balanced yet")
            return
        self.accept()

    def cancel(self) -> None:
        if not confirm(self, "Cancel reconciliation", "Cancel this reconciliation? All the ticks are cleared."):
            return
        try:
            self.api.post(f"/api/banking/reconciliations/{self.rec['id']}/cancel")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.reject()
