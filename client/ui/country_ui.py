"""Company > Country and Tax Office: which country's tax and payroll rules the company uses."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, esc, rich, show_error
from client.ui.country import profile


class CountryDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Country and tax office")
        self.resize(620, 0)
        self.p = profile(api, refresh=True)
        self.country = QComboBox()
        for c in self.p.get("choices", []):
            self.country.addItem(c["name"], c["code"])
        self.country.setCurrentIndex(max(0, self.country.findData(self.p["code"])))
        self.country.setEnabled(bool(self.p.get("can_change")))
        self.country.currentIndexChanged.connect(self._changed)
        self.info = rich("")
        self.info.setWordWrap(True)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow("Country", self.country)
        lay.addLayout(form)
        note = QLabel("The country decides the home currency, what sales tax is called and its codes, the payroll "
                      "deductions, and the returns in Accounting > Tax Filing. "
                      + ("It can be changed until the company has its first transaction."
                         if self.p.get("can_change") else
                         "It can't be changed now, because the company has transactions."))
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {GREY};")
        lay.addWidget(note)
        lay.addWidget(self.info)
        lay.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        if self.p.get("can_change"):
            self.save_button = box.addButton("Use this country", QDialogButtonBox.AcceptRole)
            box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._show(self.p)

    def _show(self, p: dict) -> None:
        pay = p.get("payroll") or {}
        deductions = ", ".join(pay.get("labels", {}).get(k, k) for k in pay.get("keys", []))
        returns = "".join(f"<li>{esc(r['name'])} ({r['frequency'].replace('bimonthly', 'every two months')})</li>"
                          for r in p.get("returns", []))
        self.info.setText(f"<p><b>Tax office:</b> {esc(p['authority_name'])} ({esc(p['authority'])}), "
                          f"filed through {esc(p['portal'])}<br><b>Home currency:</b> {esc(p['currency'])}<br>"
                          f"<b>Sales tax:</b> {esc(p['tax_name'])} ({esc(p['tax_word'])})<br>"
                          f"<b>Tax number:</b> {esc(p['tax_id'])}<br><b>Payroll:</b> {esc(deductions)}</p>"
                          f"<p><b>Returns:</b></p><ul>{returns}</ul>")

    def _changed(self) -> None:
        code = self.country.currentData()
        if code == self.p["code"]:
            self._show(self.p)
        else:
            self.info.setText(f"<p>Choose <b>Use this country</b> to set the company up for "
                              f"<b>{esc(self.country.currentText())}</b>: its currency, sales tax codes, "
                              "payroll rules and returns.</p>")

    def save(self) -> None:
        code = self.country.currentData()
        if code == self.p["code"]:
            self.reject()
            return
        try:
            self.p = self.api.put("/api/country", {"code": code})
        except ApiError as exc:
            show_error(self, exc)
            return
        profile(self.api, refresh=True)
        self.accept()
