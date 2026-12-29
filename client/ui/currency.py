"""Stage 14b-2 screens: Lists > Currencies (with exchange rates), the exchange
rate row shown on foreign documents, and Accounting > Revalue Foreign Currency."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, GREEN, RED, RIGHT, can, date_edit, fmt_date, fmt_money, get_date, rich, show_error


def home_currency(api: ApiClient) -> dict:
    cache = getattr(api, "_home_currency", None)
    if cache is None:
        try:
            cache = next((c for c in api.get("/api/currencies") if c["home"]), None) or {"code": "JMD", "symbol": "J$"}
        except ApiError:
            cache = {"code": "JMD", "symbol": "J$"}
        api._home_currency = cache
    return cache


def active_currencies(api: ApiClient) -> list[dict]:
    try:
        return api.get("/api/currencies", active_only=True)
    except ApiError:
        return []


def currency_combo(api: ApiClient, selected: Optional[str] = None) -> QComboBox:
    """Active currencies; the home currency's data is None."""
    combo = QComboBox()
    for c in active_currencies(api):
        combo.addItem(f"{c['code']} - {c['name']}" + (" (home)" if c["home"] else ""), None if c["home"] else c["code"])
    if selected and combo.findData(selected) < 0:
        combo.addItem(selected, selected)
    combo.setCurrentIndex(max(0, combo.findData(selected)))
    if combo.count() <= 1:
        combo.setToolTip("Turn on other currencies under Lists > Currencies")
    return combo


def fmt_rate(rate) -> str:
    return f"{Decimal(str(rate)).normalize():f}" if rate not in (None, "") else ""


class RateRow(QWidget):
    """'In US$ at [rate] J$ per US$ = J$ …' for a document in another currency."""

    def __init__(self, api: ApiClient, total: Optional[Callable[[], Decimal]] = None, editable: bool = True) -> None:
        super().__init__()
        self.api = api
        self.total = total
        self.code: Optional[str] = None
        self.user_set = False
        self.home = home_currency(api)
        self.caption = QLabel()
        self.rate = QDoubleSpinBox()
        self.rate.setDecimals(6)
        self.rate.setRange(0, 1_000_000)
        self.rate.setMinimumWidth(130)
        self.rate.setEnabled(editable)
        self.rate.valueChanged.connect(self._edited)
        self.per = QLabel()
        self.equiv = rich("")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (self.caption, self.rate, self.per, self.equiv):
            lay.addWidget(w)
        lay.addStretch(1)
        self.setVisible(False)

    def _edited(self, *_):
        if not getattr(self, "_loading", False):
            self.user_set = True
        self.refresh()

    def set_currency(self, code: Optional[str], on: date, rate=None) -> None:
        self.code = code
        self.setVisible(bool(code))
        if not code:
            return
        self.caption.setText(f"Amounts in <b>{code}</b> at")
        self.per.setText(f"{self.home['code']} per 1 {code}")
        self.user_set = rate is not None
        self._loading = True
        self.rate.setValue(float(rate) if rate is not None else 0)
        self._loading = False
        if rate is None:
            self.set_date(on)
        self.refresh()

    def set_date(self, on: date) -> None:
        if not self.code or self.user_set:
            return
        try:
            r = self.api.get("/api/exchange-rate", currency_code=self.code, on=on.isoformat())["rate"]
        except ApiError:
            r = None
        self._loading = True
        self.rate.setValue(float(r) if r else 0)
        self._loading = False
        self.refresh()

    def refresh(self, *_):
        if not self.code:
            return
        if not self.rate.value():
            self.equiv.setText(f"<span style='color:{RED}'>No rate saved for this date: enter it</span>")
            return
        if self.total is not None:
            home = Decimal(str(self.total() or 0)) * Decimal(str(self.rate.value()))
            self.equiv.setText(f"<span style='color:{GREY}'>= {self.home['code']} {fmt_money(home)}</span>")
        else:
            self.equiv.setText("")

    def body(self) -> dict:
        if self.code and self.rate.value():
            return {"exchange_rate": f"{self.rate.value():.6f}"}
        return {}


# -- Lists > Currencies -------------------------------------------------------------------------

class CurrenciesDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Currencies")
        self.resize(1000, 540)
        self.editable = can(api, "accounts.edit")
        self.rows: list[dict] = []
        self.cur = QTableWidget(0, 5)
        self.cur.setHorizontalHeaderLabels(["Use", "Currency", "Symbol", "Latest rate", "On"])
        self.cur.verticalHeader().setVisible(False)
        self.cur.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.cur.setSelectionMode(QAbstractItemView.SingleSelection)
        self.cur.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i in range(5):
            self.cur.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i == 1
                                                             else QHeaderView.ResizeToContents)
        self.cur.itemSelectionChanged.connect(self.load_rates)
        self.cur.itemChanged.connect(self._toggled)

        self.rates_title = rich("")
        self.rates = QTableWidget(0, 2)
        self.rates.setHorizontalHeaderLabels(["Date", "Rate"])
        self.rates.verticalHeader().setVisible(False)
        self.rates.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rates.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rates.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.on = date_edit()
        self.value = QDoubleSpinBox()
        self.value.setDecimals(6)
        self.value.setRange(0, 1_000_000)
        self.add = QPushButton("Save rate")
        self.add.clicked.connect(self.save_rate)
        self.delete = QPushButton("Delete rate")
        self.delete.clicked.connect(self.delete_rate)
        for w in (self.on, self.value, self.add, self.delete):
            w.setEnabled(self.editable)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.rates_title)
        rl.addWidget(self.rates, 1)
        row = QHBoxLayout()
        self.per = QLabel()
        for w in (QLabel("Date"), self.on, QLabel("Rate"), self.value, self.per):
            row.addWidget(w)
        rl.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(self.add)
        row2.addWidget(self.delete)
        row2.addStretch(1)
        rl.addLayout(row2)
        split = QSplitter()
        split.addWidget(self.cur)
        split.addWidget(right)
        split.setSizes([600, 400])
        home = home_currency(api)
        note = rich(f"Your home currency is <b>{home['code']}</b>. Tick a currency to use it for customers, "
                    "suppliers and bank accounts. A rate is how much home currency one unit is worth; documents use "
                    "the latest rate on or before their date, and you can change it on each one.")
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addWidget(split, 1)
        lay.addWidget(box)
        self.refresh()

    def refresh(self, keep: Optional[str] = None) -> None:
        self.rows = self.api.get("/api/currencies")
        self.cur.blockSignals(True)
        self.cur.setRowCount(len(self.rows))
        for r, c in enumerate(self.rows):
            use = QTableWidgetItem()
            flags = Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable
            if c["home"] or not self.editable:
                flags &= ~Qt.ItemIsUserCheckable
            use.setFlags(flags)
            use.setCheckState(Qt.Checked if c["is_active"] else Qt.Unchecked)
            self.cur.setItem(r, 0, use)
            cells = (f"{c['code']} - {c['name']}" + (" (home)" if c["home"] else ""), c["symbol"],
                     "1" if c["home"] else fmt_rate(c["rate"]), fmt_date(c["rate_date"]) if c["rate_date"] else "")
            for i, text in enumerate(cells, start=1):
                it = QTableWidgetItem(text)
                if i == 3:
                    it.setTextAlignment(RIGHT)
                if not c["is_active"]:
                    it.setForeground(QColor(GREY))
                self.cur.setItem(r, i, it)
        self.cur.blockSignals(False)
        idx = next((i for i, c in enumerate(self.rows) if c["code"] == keep), None)
        if idx is None:
            idx = next((i for i, c in enumerate(self.rows) if c["is_active"] and not c["home"]), 0)
        self.cur.selectRow(idx)
        self.load_rates()

    def _selected(self) -> Optional[dict]:
        r = self.cur.currentRow()
        return self.rows[r] if 0 <= r < len(self.rows) else None

    def _toggled(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        c = self.rows[item.row()]
        try:
            self.api.put(f"/api/currencies/{c['code']}", {"is_active": item.checkState() == Qt.Checked})
        except ApiError as exc:
            show_error(self, exc)
        self.api._home_currency = None
        self.refresh(keep=c["code"])

    def load_rates(self) -> None:
        c = self._selected()
        self.rates.setRowCount(0)
        if c is None:
            return
        home = home_currency(self.api)
        if c["home"]:
            self.rates_title.setText(f"<b>{c['code']}</b> is the home currency: its rate is always 1.")
            for w in (self.on, self.value, self.add, self.delete):
                w.setEnabled(False)
            return
        for w in (self.on, self.value, self.add, self.delete):
            w.setEnabled(self.editable)
        self.rates_title.setText(f"<b>Exchange rates for {c['code']}</b> ({home['code']} per 1 {c['code']})")
        self.per.setText(f"{home['code']} per 1 {c['code']}")
        self.rate_rows = self.api.get(f"/api/currencies/{c['code']}/rates")
        self.rates.setRowCount(len(self.rate_rows))
        for r, x in enumerate(self.rate_rows):
            self.rates.setItem(r, 0, QTableWidgetItem(fmt_date(x["rate_date"])))
            it = QTableWidgetItem(fmt_rate(x["rate"]))
            it.setTextAlignment(RIGHT)
            self.rates.setItem(r, 1, it)
        if self.rate_rows:
            self.value.setValue(float(self.rate_rows[0]["rate"]))

    def save_rate(self) -> None:
        c = self._selected()
        if c is None or not self.value.value():
            return
        try:
            self.api.post("/api/exchange-rates", {"currency": c["code"], "rate_date": get_date(self.on).isoformat(),
                                                  "rate": f"{self.value.value():.6f}"})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.refresh(keep=c["code"])

    def delete_rate(self) -> None:
        c, r = self._selected(), self.rates.currentRow()
        if c is None or r < 0:
            return
        try:
            self.api.delete(f"/api/exchange-rates/{self.rate_rows[r]['id']}")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.refresh(keep=c["code"])


# -- Accounting > Revalue Foreign Currency ------------------------------------------------------

KIND = {"bank": "Bank", "receivable": "Customer", "payable": "Supplier"}


class RevaluationDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.result_info: Optional[dict] = None
        self.setWindowTitle("Revalue foreign currency")
        self.resize(980, 560)
        today = date.today()
        self.on = date_edit(date.fromordinal(date(today.year, today.month, 1).toordinal() - 1))
        self.on.dateChanged.connect(lambda *_: self.preview(reset=True))
        self.rate_box = QHBoxLayout()
        self.rate_spins: dict[str, QDoubleSpinBox] = {}
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Kind", "Name", "Currency", "Foreign amount", "In the books",
                                              "At the new rate", "Gain (loss)", "Documents"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i in range(8):
            self.table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i in (1, 7)
                                                               else QHeaderView.ResizeToContents)
        self.info = rich("")
        self.info.setWordWrap(True)
        history = QPushButton("Undo a revaluation…")
        history.clicked.connect(self.undo)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.post = box.addButton("Post revaluation", QDialogButtonBox.AcceptRole)
        self.post.setEnabled(can(api, "journal.post"))
        box.accepted.connect(self.run)
        box.rejected.connect(self.reject)
        top = QHBoxLayout()
        top.addWidget(QLabel("Revalue balances on"))
        top.addWidget(self.on)
        top.addSpacing(20)
        top.addLayout(self.rate_box)
        top.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.info)
        bottom = QHBoxLayout()
        bottom.addWidget(history)
        bottom.addStretch(1)
        bottom.addWidget(box)
        lay.addLayout(bottom)
        self.preview(reset=True)

    def _rates(self) -> dict:
        return {k: f"{s.value():.6f}" for k, s in self.rate_spins.items() if s.value()}

    def preview(self, *_, reset: bool = False) -> None:
        body = {"revalue_date": get_date(self.on).isoformat(), "rates": {} if reset else self._rates()}
        try:
            p = self.api.post("/api/revaluations/preview", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        if reset or set(self.rate_spins) != {r["currency"] for r in p["rates"]}:
            while self.rate_box.count():
                w = self.rate_box.takeAt(0).widget()
                if w:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self.rate_spins = {}
            for r in p["rates"]:
                s = QDoubleSpinBox()
                s.setDecimals(6)
                s.setRange(0, 1_000_000)
                s.setValue(float(r["rate"] or 0))
                s.valueChanged.connect(lambda *_: self.preview())
                self.rate_box.addWidget(QLabel(f"{r['currency']} rate"))
                self.rate_box.addWidget(s)
                self.rate_spins[r["currency"]] = s
        self.table.setRowCount(len(p["rows"]))
        for i, r in enumerate(p["rows"]):
            gain = Decimal(r["gain"]) if r["gain"] is not None else None
            cells = (KIND[r["kind"]], r["name"], r["currency"], fmt_money(r["foreign"]), fmt_money(r["booked"]),
                     fmt_money(r["value"]) if r["value"] is not None else "no rate",
                     fmt_money(gain) if gain is not None else "", ", ".join(r["documents"][:6]))
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if 3 <= c <= 6:
                    it.setTextAlignment(RIGHT)
                if c == 6 and gain:
                    it.setForeground(QColor(GREEN if gain > 0 else RED))
                self.table.setItem(i, c, it)
        total = Decimal(p["total_gain"])
        if not p["rows"]:
            self.info.setText("There are no foreign-currency balances on this date.")
        elif p["missing"]:
            self.info.setText(f"<span style='color:{RED}'>Enter a rate for {', '.join(p['missing'])}.</span>")
        else:
            word = "gain" if total >= 0 else "loss"
            self.info.setText(f"Unrealised {word}: <b>{fmt_money(abs(total))}</b>. It's posted on "
                              f"{fmt_date(p['date'])} and reversed the next day, so payments are still measured "
                              "against each document's own rate. The rates are saved for that date.")
        self.post.setEnabled(bool(p["rows"]) and not p["missing"] and can(self.api, "journal.post"))

    def run(self) -> None:
        try:
            self.result_info = self.api.post("/api/revaluations", {"revalue_date": get_date(self.on).isoformat(),
                                                                   "rates": self._rates()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def undo(self) -> None:
        rows = [r for r in self.api.get("/api/revaluations") if r["status"] == "posted"]
        if not rows:
            QMessageBox.information(self, "Undo", "There are no revaluations to undo.")
            return
        from PySide6.QtWidgets import QInputDialog

        labels = [f"{fmt_date(r['revalue_date'])}: {'gain' if Decimal(r['total']) >= 0 else 'loss'} "
                  f"{fmt_money(abs(Decimal(r['total'])))} ({r['journal_number']})" for r in rows]
        choice, ok = QInputDialog.getItem(self, "Undo a revaluation", "Revaluation to undo:", labels, 0, False)
        if not ok:
            return
        try:
            self.api.post(f"/api/revaluations/{rows[labels.index(choice)]['id']}/undo")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.preview(reset=True)
