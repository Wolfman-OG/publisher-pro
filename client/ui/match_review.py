"""Review what was read from a quote PDF, fix matches, then save it as an estimate."""

from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (
    rich,
    GREEN,
    GREY,
    RED,
    RIGHT,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    fmt_qty,
    show_error,
    to_decimal,
)

CODE, DESC, QTY, PRICE, AMOUNT, ITEM, CONF = range(7)
REASONS = {"code": "Matched by code", "description": "Matched by description", "none": "No match"}


class MatchReviewDialog(QDialog):
    def __init__(self, api: ApiClient, data: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.data = data
        self.saved: Optional[dict] = None
        self.setWindowTitle(f"Review quote — {data['filename']}")
        self.resize(1080, 620)

        self.customers = api.get("/api/customers")
        self.items = api.get("/api/items")

        self.customer = QComboBox()
        fill_combo(self.customer, self.customers, lambda c: c["name"],
                   selected=data["customer_match"]["id"], blank="Choose a customer…")
        new_customer = QPushButton("New customer…")
        new_customer.clicked.connect(self.new_customer)
        crow = QHBoxLayout()
        crow.addWidget(self.customer, 1)
        crow.addWidget(new_customer)

        form = QFormLayout()
        form.addRow("Read with layout", rich(esc(data["layout"])))
        form.addRow("Quote number", rich(esc(data.get("quote_number") or "—")))
        form.addRow("Quote date", QLabel(fmt_date(data.get("quote_date")) or "— (today will be used)"))
        form.addRow("Customer on PDF", rich(esc(data.get("customer_name") or "—")))
        form.addRow("Customer *", crow)

        self.warnings = QLabel("<br>".join(f"⚠ {esc(w)}" for w in data.get("warnings", [])))
        self.warnings.setStyleSheet(f"color: {RED};")
        self.warnings.setWordWrap(True)
        self.warnings.setVisible(bool(data.get("warnings")))

        self.table = QTableWidget(len(data["lines"]), 7)
        self.table.setHorizontalHeaderLabels(["Code on PDF", "Description on PDF", "Qty", "Unit price",
                                              "Amount", "Your item", "Match"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(DESC, QHeaderView.Stretch)
        h.setSectionResizeMode(ITEM, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(CONF, QHeaderView.ResizeToContents)
        for r, line in enumerate(data["lines"]):
            cells = {CODE: line.get("code") or "", DESC: line["description"], QTY: fmt_qty(line["quantity"]),
                     PRICE: fmt_money(line["unit_price"]), AMOUNT: fmt_money(line["amount"])}
            for col, text in cells.items():
                item = QTableWidgetItem(text)
                if col in (QTY, PRICE, AMOUNT):
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, col, item)
            self._item_combo(r, line["match"]["id"])
            self._confidence(r, line["match"])

        create_item = QPushButton("Create item from selected line…")
        create_item.clicked.connect(self.new_item)
        self.totals = QLabel()
        row = QHBoxLayout()
        row.addWidget(create_item)
        row.addStretch(1)
        row.addWidget(self.totals)

        save = QPushButton("Save as estimate")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Lines without an item are kept as text. Nothing is posted to your accounts."))
        bottom.addStretch(1)
        bottom.addWidget(save)
        bottom.addWidget(cancel)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.warnings)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        layout.addLayout(bottom)
        self.update_totals()

    def _item_combo(self, r: int, selected) -> None:
        line = self.data["lines"][r]
        ranked = [c["id"] for c in line.get("candidates", []) if c["id"]]
        ordered = [i for i in self.items if i["id"] in ranked]
        ordered.sort(key=lambda i: ranked.index(i["id"]))
        ordered += [i for i in self.items if i["id"] not in ranked]
        box = QComboBox()
        fill_combo(box, ordered, lambda i: f"{i['code']}  {i['name']}", selected=selected,
                   blank="(no item — keep description)")
        box.currentIndexChanged.connect(lambda _i, r=r: self._picked(r))
        self.table.setCellWidget(r, ITEM, box)

    def _confidence(self, r: int, match: dict) -> None:
        text = REASONS.get(match["reason"], "")
        if match["reason"] == "description":
            text += f" ({round(match['score'] * 100)}%)"
        item = QTableWidgetItem(text)
        item.setForeground(QColor(GREEN if match["reason"] == "code" else GREY if match["id"] else RED))
        self.table.setItem(r, CONF, item)

    def _picked(self, r: int) -> None:
        box: QComboBox = self.table.cellWidget(r, ITEM)
        self._confidence(r, {"reason": "code", "score": 1, "id": box.currentData()} if box.currentData()
                         else {"reason": "none", "score": 0, "id": None})
        self.table.item(r, CONF).setText("Chosen by you" if box.currentData() else "No item")

    def update_totals(self) -> None:
        d = self.data
        lines_total = to_decimal(d["lines_total"])
        pdf_sub = to_decimal(d.get("subtotal"), None) if d.get("subtotal") is not None else None
        if pdf_sub is None:
            check = f"<span style='color:{GREY}'>No subtotal found on the PDF to check against</span>"
        elif pdf_sub == lines_total:
            check = f"<span style='color:{GREEN}'>✓ Lines agree with the PDF subtotal</span>"
        else:
            check = (f"<span style='color:{RED}'>✗ Lines add up to {fmt_money(lines_total)}, "
                     f"PDF subtotal is {fmt_money(pdf_sub)}</span>")
        parts = [f"PDF subtotal <b>{fmt_money(d.get('subtotal')) if d.get('subtotal') else '—'}</b>"]
        if d.get("tax") is not None:
            parts.append(f"{_w('GCT')} <b>{fmt_money(d['tax'])}</b>")
        if d.get("total") is not None:
            parts.append(f"Total <b>{fmt_money(d['total'])}</b>")
        self.totals.setText(" &nbsp; ".join(parts) + f" &nbsp; {check}")

    def new_customer(self) -> None:
        from client.ui.customers import CustomerDialog

        dlg = CustomerDialog(self.api, None, self, name=self.data.get("customer_name") or "")
        if dlg.exec() and dlg.saved:
            self.customers = self.api.get("/api/customers")
            fill_combo(self.customer, self.customers, lambda c: c["name"], selected=dlg.saved["id"],
                       blank="Choose a customer…")

    def new_item(self) -> None:
        from client.ui.items import ItemDialog

        r = self.table.currentRow()
        if r < 0:
            show_error(self, ValueError("Select a line first."), "Create item")
            return
        line = self.data["lines"][r]
        dlg = ItemDialog(self.api, None, self, code=line.get("code") or "", name=line["description"],
                         price=line["unit_price"])
        if dlg.exec() and dlg.saved:
            self.items = self.api.get("/api/items")
            for row in range(self.table.rowCount()):
                current = self.table.cellWidget(row, ITEM).currentData()
                self._item_combo(row, dlg.saved["id"] if row == r else current)
            self._picked(r)

    def body(self) -> dict:
        lines = []
        for r, line in enumerate(self.data["lines"]):
            lines.append({"item_id": self.table.cellWidget(r, ITEM).currentData(),
                          "description": line["description"], "quantity": line["quantity"],
                          "unit_price": line["unit_price"]})
        body = {"customer_id": self.customer.currentData(),
                "estimate_date": self.data.get("quote_date") or _today(),
                "reference": self.data.get("quote_number"),
                "source_filename": self.data["filename"],
                "lines": lines}
        if self.data.get("subtotal") is not None:
            body["expected_subtotal"] = self.data["subtotal"]
        return body

    def save(self) -> None:
        body = self.body()
        if body["customer_id"] is None:
            show_error(self, ValueError("Choose the customer, or create a new one."))
            return
        if not body["lines"]:
            show_error(self, ValueError("No lines were read from this PDF."))
            return
        try:
            self.saved = self.api.post("/api/estimates", body)
        except ApiError as exc:
            show_error(self, exc, "Could not save the estimate")
            return
        self.accept()


def _today() -> str:
    return date.today().isoformat()
