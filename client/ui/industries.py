"""Stage 15c screens: choosing an industry setup (in the setup wizard and New Company) and
Company > Industry Setup… to add one later."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget,
                               QSizePolicy, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, esc, rich, show_error


def fetch_industries(api: ApiClient) -> list[dict]:
    try:
        return api._request("GET", "/api/industries")
    except (ApiError, Exception):  # noqa: BLE001 - an older server: no industry choice
        return []


class IndustryPicker(QWidget):
    """A list of industries with a line about the one chosen, and 'add example items'."""

    def __init__(self, industries: list[dict], parent=None, current: Optional[str] = None) -> None:
        super().__init__(parent)
        self.industries = industries
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        self.combo.setObjectName("industry")
        for d in industries:
            self.combo.addItem(d["name"], d["code"])
        lay.addWidget(self.combo)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        self.about.setStyleSheet(f"color: {GREY};")
        self.about.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay.addWidget(self.about)
        self.examples = QCheckBox("Add example items for this kind of business (prices left at zero)")
        self.examples.setChecked(True)
        lay.addWidget(self.examples)
        self.combo.currentIndexChanged.connect(self._changed)
        if current:
            self.combo.setCurrentIndex(max(self.combo.findData(current), 0))
        self._changed()

    def _changed(self, *_):
        d = self.chosen()
        if not d:
            self.about.setText("")
            return
        extra = []
        if d.get("accounts"):
            extra.append(f"{d['accounts']} accounts")
        if d.get("items"):
            extra.append(f"{d['items']} example items")
        if d.get("custom_fields"):
            extra.append(f"{d['custom_fields']} custom fields")
        self.about.setText(d["description"] + (" Adds " + ", ".join(extra) + "." if extra else ""))
        self.examples.setEnabled(bool(d.get("items")))

    def chosen(self) -> Optional[dict]:
        code = self.combo.currentData()
        return next((d for d in self.industries if d["code"] == code), None)

    def values(self) -> dict:
        if not self.industries:
            return {}
        return {"industry": self.combo.currentData(), "industry_examples": self.examples.isChecked()}


class IndustrySetupDialog(QDialog):
    """Company > Industry Setup…: add an industry's accounts, example items and custom fields."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.result_data: Optional[dict] = None
        self.setWindowTitle("Industry setup")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        try:
            current = api.get("/api/industry").get("industry")
        except ApiError:
            current = None
        intro = rich("Add a ready start for your kind of business: extra accounts, example items and custom "
                     "fields. Only what isn't there yet is added; nothing you have is changed or removed."
                     + (f" <b>Set up as:</b> {esc(next((d['name'] for d in fetch_industries(api) if d['code'] == current), current))}."
                        if current else ""))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.picker = IndustryPicker(fetch_industries(api), self, current)
        lay.addWidget(self.picker)
        lay.addWidget(QLabel("<b>What it adds</b>"))
        row = QHBoxLayout()
        self.accounts, self.items, self.fields = QListWidget(), QListWidget(), QListWidget()
        for title, w in (("Accounts", self.accounts), ("Example items", self.items), ("Custom fields", self.fields)):
            box = QVBoxLayout()
            box.addWidget(QLabel(title))
            box.addWidget(w)
            row.addLayout(box)
        lay.addLayout(row, 1)
        self.tips = rich("")
        self.tips.setWordWrap(True)
        lay.addWidget(self.tips)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Close)
        self.apply_button = buttons.button(QDialogButtonBox.Ok)
        self.apply_button.setText("Add to my company")
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.picker.combo.currentIndexChanged.connect(self.preview)
        self.preview()

    def preview(self, *_):
        code = self.picker.combo.currentData()
        for w in (self.accounts, self.items, self.fields):
            w.clear()
        if not code:
            return
        try:
            d = self.api.get(f"/api/industries/{code}")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accounts.addItems([f"{a['code']}  {a['name']}" for a in d["accounts"]])
        self.items.addItems([i["name"] for i in d["items"]])
        self.fields.addItems([f"{f['name']} ({f['applies_to']})" for f in d["custom_fields"]])
        self.tips.setText("<b>Tips</b><ul>" + "".join(f"<li>{esc(t)}</li>" for t in d["tips"]) + "</ul>")

    def apply(self) -> None:
        v = self.picker.values()
        try:
            self.result_data = r = self.api.post("/api/industries/apply",
                                                 {"industry": v["industry"], "examples": v["industry_examples"]})
        except ApiError as exc:
            show_error(self, exc, "Could not add the industry setup")
            return
        a = r["added"]
        text = (f"<b>{esc(r['name'])}</b>: added {len(a['accounts'])} accounts, {len(a['items'])} items and "
                f"{len(a['custom_fields'])} custom fields.")
        if r["skipped"]:
            text += "<br>Left as they were: " + "; ".join(esc(s) for s in r["skipped"][:6])
        text += "<ul>" + "".join(f"<li>{esc(t)}</li>" for t in r["tips"]) + "</ul>"
        self.tips.setText(text)
        self.apply_button.setEnabled(False)
