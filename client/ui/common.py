"""Shared pieces for the screens: money formatting, list panels, pickers."""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.api_client import ApiClient, ApiError
from client.ui import appearance

RIGHT = Qt.AlignRight | Qt.AlignVCenter
LEFT = Qt.AlignLeft | Qt.AlignVCenter
CENTER = Qt.AlignCenter
# Picked to suit the theme in use when the app starts (see appearance.py).
_COLOURS = appearance.colours()
RED, GREEN, GREY = _COLOURS["RED"], _COLOURS["GREEN"], _COLOURS["GREY"]
BLUE, AMBER = _COLOURS["BLUE"], _COLOURS["AMBER"]
AMBER_BG, SECTION_BG_COLOUR, TOTAL_BG_COLOUR = _COLOURS["AMBER_BG"], _COLOURS["SECTION_BG"], _COLOURS["TOTAL_BG"]


# -- money -----------------------------------------------------------------

def to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    text = str(value).replace(",", "").replace("$", "").replace("J", "").strip()
    try:
        return Decimal(text)
    except InvalidOperation:
        return default


def money(value: Any) -> Decimal:
    return to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt_money(value: Any, blank_zero: bool = False) -> str:
    d = money(value)
    if blank_zero and d == 0:
        return ""
    return f"{d:,.2f}"


def fmt_qty(value: Any) -> str:
    d = to_decimal(value).normalize()
    text = f"{d:f}"
    return text


def fmt_rate(value: Any) -> str:
    d = to_decimal(value).normalize()
    return f"{d:f}%"


def esc(text: Any) -> str:
    return html.escape(str(text or ""))


def rich(text: str) -> "QLabel":
    """A label that always reads its text as HTML, so escaped names (O'niel, Smith & Sons) show correctly."""
    label = QLabel(text)
    label.setTextFormat(Qt.RichText)
    return label


# -- permissions -------------------------------------------------------------

def can(api: ApiClient, permission: str) -> bool:
    """What the logged-in user's role allows (the server checks again)."""
    return permission in ((api.user or {}).get("permissions") or [])


# -- dates -----------------------------------------------------------------

def date_edit(value: Optional[date] = None) -> QDateEdit:
    w = QDateEdit()
    w.setCalendarPopup(True)
    w.setDisplayFormat("dd MMM yyyy")
    set_date(w, value or date.today())
    return w


def set_date(widget: QDateEdit, value: date | str) -> None:
    if isinstance(value, str):
        value = date.fromisoformat(value)
    widget.setDate(QDate(value.year, value.month, value.day))


def get_date(widget: QDateEdit) -> date:
    q = widget.date()
    return date(q.year(), q.month(), q.day())


def parse_datetime(value: str) -> datetime:
    """ISO timestamp from the server. Python 3.10 (Mint 21) can't read a trailing 'Z'."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def fmt_date(value: Any) -> str:
    if not value:
        return ""
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return d.strftime("%d %b %Y")


# -- messages --------------------------------------------------------------

def show_error(parent: QWidget, exc: Exception, title: str = "Could not save") -> None:
    message = exc.message if isinstance(exc, ApiError) else str(exc)
    QMessageBox.warning(parent, title, message)


def confirm(parent: QWidget, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


# -- pickers ---------------------------------------------------------------

def fill_combo(combo: QComboBox, rows: Sequence[dict], label: Callable[[dict], str],
               selected: Any = None, blank: Optional[str] = None) -> None:
    combo.blockSignals(True)
    combo.clear()
    if blank is not None:
        combo.addItem(blank, None)
    for row in rows:
        combo.addItem(label(row), row["id"])
    if selected is not None:
        i = combo.findData(selected)
        if i >= 0:
            combo.setCurrentIndex(i)
    combo.blockSignals(False)


def account_label(a: dict) -> str:
    return f"{a['code']}  {a['name']}" + (f"  ({a['currency']})" if a.get("currency") else "")


def tax_label(t: dict) -> str:
    rate = t.get("current_rate")
    return f"{t['code']} - {t['name']}" + (f" ({fmt_rate(rate)})" if rate is not None and t["kind"] == "taxable" else "")


# -- list panel ------------------------------------------------------------

@dataclass
class Column:
    title: str
    value: Callable[[dict], Any]
    align: Any = LEFT
    stretch: bool = False
    color: Optional[Callable[[dict], Optional[str]]] = None


class ListPanel(QWidget):
    """A searchable table with New/Edit buttons. Subclasses supply load() and dialogs."""

    title = ""
    new_label = "New"
    new_permission: Optional[str] = None  # needed for the New button
    searchable = True
    inactive_toggle = True

    def __init__(self, api: ApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api = api
        self.rows: list[dict] = []

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        self.show_inactive = QCheckBox("Show inactive")
        self.show_inactive.toggled.connect(self.refresh)

        self.new_button = QPushButton(self.new_label)
        self.new_button.clicked.connect(self.on_new)
        self.edit_button = QPushButton("Open")
        self.edit_button.clicked.connect(self._edit_selected)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)

        top = QHBoxLayout()
        heading = QLabel(f"<h2>{esc(self.title)}</h2>")
        top.addWidget(heading)
        top.addStretch(1)
        self.add_filters(top)
        if self.searchable:
            top.addWidget(self.search)
        if self.inactive_toggle:
            top.addWidget(self.show_inactive)

        self.table = QTableWidget(0, len(self.columns()))
        self.table.setHorizontalHeaderLabels([c.title for c in self.columns()])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self._edit_selected)
        header = self.table.horizontalHeader()
        for i, c in enumerate(self.columns()):
            header.setSectionResizeMode(i, QHeaderView.Stretch if c.stretch else QHeaderView.ResizeToContents)

        if self.new_permission and not can(api, self.new_permission):
            self.new_button.setEnabled(False)
            self.new_button.setToolTip("Your role can't do this")
        self.buttons = QHBoxLayout()
        self.buttons.addWidget(self.new_button)
        self.buttons.addWidget(self.edit_button)
        self.add_buttons(self.buttons)
        self.buttons.addStretch(1)
        self.footer = QLabel()
        self.footer.setStyleSheet(f"color: {GREY};")
        self.buttons.addWidget(self.footer)
        self.buttons.addWidget(refresh)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addLayout(self.buttons)
        self.refresh()

    # subclasses override --------------------------------------------------
    def columns(self) -> list[Column]:
        raise NotImplementedError

    def load(self) -> list[dict]:
        raise NotImplementedError

    def on_new(self) -> None:
        pass

    def on_edit(self, row: dict) -> None:
        pass

    def add_buttons(self, layout: QHBoxLayout) -> None:
        pass

    def add_filters(self, layout: QHBoxLayout) -> None:
        pass

    def search_text(self, row: dict) -> str:
        return " ".join(str(c.value(row)) for c in self.columns())

    def summary(self, rows: list[dict]) -> str:
        return f"{len(rows)} shown"

    # ---------------------------------------------------------------------
    def selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        if r < 0:
            return None
        item = self.table.item(r, 0)
        return item.data(Qt.UserRole) if item else None

    def _edit_selected(self, *_args) -> None:
        row = self.selected()
        if row is not None:
            self.on_edit(row)

    def refresh(self, *_args) -> None:
        try:
            self.rows = self.load()
        except ApiError as exc:
            show_error(self, exc, "Could not load")
            self.rows = []
        self.apply_filter()

    def apply_filter(self, *_args) -> None:
        needle = self.search.text().strip().lower()
        rows = [r for r in self.rows if not needle or needle in self.search_text(r).lower()]
        cols = self.columns()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, col in enumerate(cols):
                value = col.value(row)
                item = QTableWidgetItem("" if value is None else str(value))
                item.setTextAlignment(col.align)
                if c == 0:
                    item.setData(Qt.UserRole, row)
                if col.color is not None:
                    colour = col.color(row)
                    if colour:
                        item.setForeground(QColor(colour))
                if row.get("is_active") is False or row.get("status") == "void":
                    item.setForeground(QColor(GREY))
                self.table.setItem(r, c, item)
        self.footer.setText(self.summary(rows))
