"""Journal entries: list, new entry with a balancing grid, view/void/reverse."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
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
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    account_label,
    confirm,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    get_date,
    money,
    show_error,
)

SOURCE_LABELS = {"journal": "Journal", "reversal": "Reversal", "invoice": "Invoice", "payment": "Payment"}


class JournalEntryDialog(QDialog):
    """New journal entry. Save stays disabled until debits equal credits."""

    ROWS = 6

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("New journal entry")
        self.resize(820, 460)
        self.accounts = api.get("/api/accounts")
        self.saved = None

        self.date = date_edit()
        self.memo = QLineEdit()
        self.memo.setPlaceholderText("What is this entry for?")
        form = QFormLayout()
        form.addRow("Date", self.date)
        form.addRow("Memo", self.memo)

        self.grid = QTableWidget(0, 4)
        self.grid.setHorizontalHeaderLabels(["Account", "Debit", "Credit", "Description"])
        self.grid.verticalHeader().setVisible(False)
        h = self.grid.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        self.grid.itemChanged.connect(self.update_totals)
        for _ in range(self.ROWS):
            self.add_row()

        add = QPushButton("Add line")
        add.clicked.connect(self.add_row)
        self.totals = QLabel()
        row = QHBoxLayout()
        row.addWidget(add)
        row.addStretch(1)
        row.addWidget(self.totals)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.grid)
        layout.addLayout(row)
        layout.addWidget(self.buttons)
        self.update_totals()

    def add_row(self) -> None:
        r = self.grid.rowCount()
        self.grid.insertRow(r)
        combo = QComboBox()
        combo.setEditable(False)
        fill_combo(combo, self.accounts, account_label, blank="")
        combo.currentIndexChanged.connect(self.update_totals)
        self.grid.setCellWidget(r, 0, combo)
        for c in (1, 2, 3):
            item = QTableWidgetItem("")
            if c in (1, 2):
                item.setTextAlignment(RIGHT)
            self.grid.setItem(r, c, item)

    def set_line(self, row: int, account_code: str, debit=None, credit=None, description: str = "") -> None:
        """Used by tests and by future 'copy entry' features."""
        combo: QComboBox = self.grid.cellWidget(row, 0)
        account = next(a for a in self.accounts if a["code"] == account_code)
        combo.setCurrentIndex(combo.findData(account["id"]))
        self.grid.item(row, 1).setText("" if debit is None else str(debit))
        self.grid.item(row, 2).setText("" if credit is None else str(credit))
        self.grid.item(row, 3).setText(description)

    def lines(self) -> list[dict]:
        out = []
        for r in range(self.grid.rowCount()):
            combo = self.grid.cellWidget(r, 0)
            if combo is None or self.grid.item(r, 3) is None:
                continue  # row still being created
            account_id = combo.currentData()
            debit = money(self.grid.item(r, 1).text())
            credit = money(self.grid.item(r, 2).text())
            if account_id is None and debit == 0 and credit == 0:
                continue
            out.append({"account_id": account_id, "debit": str(debit), "credit": str(credit),
                        "description": self.grid.item(r, 3).text().strip() or None})
        return out

    def update_totals(self, *_args) -> None:
        if not hasattr(self, "buttons"):
            return  # still building the window
        lines = self.lines()
        dr = sum((money(l["debit"]) for l in lines), money(0))
        cr = sum((money(l["credit"]) for l in lines), money(0))
        diff = dr - cr
        ok = dr > 0 and diff == 0 and all(l["account_id"] for l in lines)
        status = "Balanced" if ok else (f"Out of balance by {fmt_money(abs(diff))}" if diff else "Enter at least two lines")
        colour = GREEN if ok else (RED if diff else GREY)
        self.totals.setText(f"Debits <b>{fmt_money(dr)}</b> &nbsp; Credits <b>{fmt_money(cr)}</b> &nbsp; "
                            f"<span style='color:{colour}'>{status}</span>")
        self.buttons.button(QDialogButtonBox.Save).setEnabled(ok)

    def save(self) -> None:
        try:
            self.saved = self.api.post("/api/journal", {
                "entry_date": get_date(self.date).isoformat(),
                "memo": self.memo.text().strip() or None,
                "lines": self.lines(),
            })
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class EntryViewDialog(QDialog):
    def __init__(self, api: ApiClient, entry: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.entry = entry
        self.changed = False
        self.setWindowTitle(f"Journal entry {entry['number']}")
        self.resize(760, 420)

        status = entry["status"].upper()
        info = (f"<b>{esc(entry['number'])}</b> &nbsp; {fmt_date(entry['entry_date'])} &nbsp; "
                f"{SOURCE_LABELS.get(entry['source_type'], entry['source_type'])} &nbsp; "
                f"<span style='color:{RED if entry['status'] == 'void' else GREEN}'>{status}</span>")
        if entry.get("reversed_by"):
            info += f" &nbsp; reversed by {esc(entry['reversed_by'])}"
        if entry.get("void_reason"):
            info += f"<br>Void reason: {esc(entry['void_reason'])}"
        header = QLabel(info + (f"<br>{esc(entry['memo'])}" if entry.get("memo") else ""))

        table = QTableWidget(len(entry["lines"]), 4)
        table.setHorizontalHeaderLabels(["Account", "Debit", "Credit", "Description"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        for r, l in enumerate(entry["lines"]):
            cells = [f"{l['account_code']}  {l['account_name']}", fmt_money(l["debit"], True),
                     fmt_money(l["credit"], True), l.get("description") or ""]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c in (1, 2):
                    item.setTextAlignment(RIGHT)
                table.setItem(r, c, item)

        buttons = QHBoxLayout()
        manual = entry["source_type"] in ("journal", "reversal")
        if entry["status"] == "posted" and manual:
            void = QPushButton("Void…")
            void.clicked.connect(self.void)
            buttons.addWidget(void)
        if entry["status"] == "posted" and entry["source_type"] == "journal" and not entry.get("reversed_by"):
            rev = QPushButton("Reverse…")
            rev.clicked.connect(self.reverse)
            buttons.addWidget(rev)
        if not manual:
            buttons.addWidget(QLabel(f"Created by a {entry['source_type']}; change it from there."))
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addWidget(header)
        layout.addWidget(table)
        layout.addLayout(buttons)

    def void(self) -> None:
        reason, ok = QInputDialog.getText(self, "Void entry", "Reason for voiding:")
        if not ok:
            return
        try:
            self.api.post(f"/api/journal/{self.entry['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
            return
        self.changed = True
        self.accept()

    def reverse(self) -> None:
        if not confirm(self, "Reverse entry",
                       f"Post a new entry that reverses {self.entry['number']}, dated today?"):
            return
        try:
            self.api.post(f"/api/journal/{self.entry['id']}/reverse",
                          {"reverse_date": max(date.today(), date.fromisoformat(self.entry['entry_date'])).isoformat()})
        except ApiError as exc:
            show_error(self, exc, "Could not reverse")
            return
        self.changed = True
        self.accept()


class JournalPanel(ListPanel):
    new_permission = "journal.post"
    title = "Journal Entries"
    new_label = "New journal entry"
    inactive_toggle = False

    def columns(self):
        return [
            Column("Number", lambda r: r["number"]),
            Column("Date", lambda r: fmt_date(r["entry_date"])),
            Column("Source", lambda r: SOURCE_LABELS.get(r["source_type"], r["source_type"])),
            Column("Memo", lambda r: r.get("memo") or "", stretch=True),
            Column("Amount", lambda r: fmt_money(r["total"]), RIGHT),
            Column("Status", lambda r: r["status"].capitalize(),
                   color=lambda r: RED if r["status"] == "void" else None),
        ]

    def load(self):
        return self.api.get("/api/journal", date_from=(date.today() - timedelta(days=730)).isoformat())

    def on_new(self):
        if JournalEntryDialog(self.api, self).exec():
            self.refresh()

    def on_edit(self, row):
        dlg = EntryViewDialog(self.api, row, self)
        dlg.exec()
        if dlg.changed:
            self.refresh()
