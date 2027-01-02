"""Stage 15c screens: Company > Add-on Access. Keys that let other programs use Publisher Pro, and
webhooks that tell them when things happen."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, date_edit, esc, get_date, rich, set_date, show_error, AMBER)

STATE = {"active": ("Active", GREEN), "expired": ("Expired", RED), "revoked": ("Revoked", GREY)}
DELIVERY = {"sent": ("Sent", GREEN), "pending": ("Waiting", AMBER), "failed": ("Gave up", RED)}


def _when(iso: Optional[str]) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return iso


def _cell(text, color: Optional[str] = None, data=None) -> QTableWidgetItem:
    item = QTableWidgetItem("" if text is None else str(text))
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if color:
        item.setForeground(Qt.GlobalColor.black)
        from PySide6.QtGui import QColor

        item.setForeground(QColor(color))
    if data is not None:
        item.setData(Qt.UserRole, data)
    return item


def _table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


class SecretDialog(QDialog):
    """Shows a key or signing secret once, with a Copy button."""

    def __init__(self, title: str, label: str, secret: str, extra: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.addWidget(rich(f"<b>{esc(label)}</b>"))
        self.field = QLineEdit(secret)
        self.field.setReadOnly(True)
        self.field.setObjectName("secret")
        row = QHBoxLayout()
        row.addWidget(self.field, 1)
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(secret))
        row.addWidget(copy)
        lay.addLayout(row)
        warn = rich(f"<span style='color:{RED}'>Copy it now and keep it somewhere safe: Publisher Pro doesn't "
                    "keep a copy and can't show it again.</span>" + (f"<br><br>{extra}" if extra else ""))
        warn.setWordWrap(True)
        lay.addWidget(warn)
        ok = QDialogButtonBox(QDialogButtonBox.Ok)
        ok.accepted.connect(self.accept)
        lay.addWidget(ok)


class KeyDialog(QDialog):
    """A new key, or changes to one."""

    def __init__(self, api: ApiClient, info: dict, key: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.info, self.key = api, info, key
        self.created: Optional[dict] = None
        self.setWindowTitle("Change add-on key" if key else "New add-on key")
        self.setMinimumSize(620, 640)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(key["name"] if key else "")
        self.name.setPlaceholderText("What uses it, for example: Web shop, Till 1, Power Automate")
        form.addRow("Add-on name *", self.name)
        self.preset = QComboBox()
        for p in info["presets"]:
            self.preset.addItem(p["label"], p["key"])
        self.preset.addItem("Choose what it may do…", "custom")
        form.addRow("It may", self.preset)
        lay.addLayout(form)
        self.perms = QListWidget()
        self.perms.setObjectName("permissions")
        for p in info["permissions"]:
            it = QListWidgetItem(p["label"][:1].upper() + p["label"][1:])
            it.setData(Qt.UserRole, p["key"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.perms.addItem(it)
        lay.addWidget(self.perms, 1)
        never = rich(f"<span style='color:{GREY}'>A key can never add users, change company settings or make or "
                     "restore backups.</span>")
        never.setWordWrap(True)
        lay.addWidget(never)
        form2 = QFormLayout()
        self.ips = QLineEdit(", ".join(key["allowed_ips"]) if key else "")
        self.ips.setPlaceholderText("Any computer (or list addresses, for example 192.168.1.20, 192.168.1.0/24)")
        form2.addRow("Only from", self.ips)
        self.limit = QSpinBox()
        self.limit.setRange(1, 6000)
        self.limit.setValue(key["rate_limit"] if key else 120)
        self.limit.setSuffix(" requests a minute")
        form2.addRow("At most", self.limit)
        exp_row = QHBoxLayout()
        self.expires = QCheckBox("Stops working after")
        self.expiry = date_edit(date(date.today().year + 1, date.today().month, 1))
        exp_row.addWidget(self.expires)
        exp_row.addWidget(self.expiry)
        exp_row.addStretch(1)
        if key and key.get("expires_at"):
            self.expires.setChecked(True)
            set_date(self.expiry, datetime.fromisoformat(key["expires_at"]).astimezone().date())
        self.expiry.setEnabled(self.expires.isChecked())
        self.expires.toggled.connect(self.expiry.setEnabled)
        form2.addRow("", self._wrap(exp_row))
        self.notes = QPlainTextEdit(key.get("notes") or "" if key else "")
        self.notes.setFixedHeight(54)
        form2.addRow("Notes", self.notes)
        lay.addLayout(form2)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Save" if key else "Make the key")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.preset.currentIndexChanged.connect(self._preset)
        if key:
            self._check(set(key["permissions"]))
            match = next((i for i, p in enumerate(info["presets"]) if set(p["permissions"]) == set(key["permissions"])),
                         None)
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(match if match is not None else self.preset.count() - 1)
            self.preset.blockSignals(False)
        else:
            self._preset()
        self.perms.itemChanged.connect(self._ticked)

    @staticmethod
    def _wrap(layout) -> QWidget:
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _check(self, keys: set) -> None:
        self.perms.blockSignals(True)
        for i in range(self.perms.count()):
            it = self.perms.item(i)
            it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in keys else Qt.Unchecked)
        self.perms.blockSignals(False)

    def _preset(self, *_):
        code = self.preset.currentData()
        p = next((p for p in self.info["presets"] if p["key"] == code), None)
        if p:
            self._check(set(p["permissions"]))

    def _ticked(self, *_):
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.count() - 1)
        self.preset.blockSignals(False)

    def permissions(self) -> list[str]:
        return [self.perms.item(i).data(Qt.UserRole) for i in range(self.perms.count())
                if self.perms.item(i).checkState() == Qt.Checked]

    def body(self) -> dict:
        exp = None
        if self.expires.isChecked():
            exp = datetime.combine(get_date(self.expiry), time(23, 59)).astimezone().astimezone(timezone.utc).isoformat()
        return {"name": self.name.text().strip(), "permissions": self.permissions(),
                "allowed_ips": [x.strip() for x in self.ips.text().replace(";", ",").split(",") if x.strip()],
                "rate_limit": self.limit.value(), "expires_at": exp, "notes": self.notes.toPlainText().strip() or None}

    def save(self) -> None:
        try:
            if self.key:
                self.created = self.api.put(f"/api/addons/keys/{self.key['id']}", self.body())
            else:
                self.created = self.api.post("/api/addons/keys", self.body())
        except ApiError as exc:
            show_error(self, exc, "Could not save the key")
            return
        self.accept()


class WebhookDialog(QDialog):
    def __init__(self, api: ApiClient, events: list[str], hook: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api, self.hook = api, hook
        self.saved: Optional[dict] = None
        self.setWindowTitle("Change webhook" if hook else "New webhook")
        self.setMinimumSize(560, 560)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(hook["name"] if hook else "")
        self.name.setPlaceholderText("What it tells, for example: Web shop")
        form.addRow("Name *", self.name)
        self.url = QLineEdit(hook["url"] if hook else "")
        self.url.setPlaceholderText("https://…")
        form.addRow("Address *", self.url)
        self.active = QCheckBox("On")
        self.active.setChecked(hook["is_active"] if hook else True)
        form.addRow("", self.active)
        lay.addLayout(form)
        lay.addWidget(QLabel("Tell it when:"))
        chosen = set(hook["events"]) if hook else {"invoice.post", "payment.post"}
        self.all = QCheckBox("Anything happens in the books (*)")
        self.all.setChecked("*" in chosen)
        lay.addWidget(self.all)
        self.events = QListWidget()
        self.events.setObjectName("events")
        for e in events:
            it = QListWidgetItem(e)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if e in chosen else Qt.Unchecked)
            self.events.addItem(it)
        lay.addWidget(self.events, 1)
        self.other = QLineEdit(", ".join(sorted(chosen - set(events) - {"*"})))
        self.other.setPlaceholderText("Other events, for example item.*, bill.void")
        lay.addWidget(self.other)
        self.events.setEnabled(not self.all.isChecked())
        self.all.toggled.connect(lambda on: self.events.setEnabled(not on))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def chosen(self) -> list[str]:
        if self.all.isChecked():
            return ["*"]
        out = [self.events.item(i).text() for i in range(self.events.count())
               if self.events.item(i).checkState() == Qt.Checked]
        return out + [x.strip() for x in self.other.text().split(",") if x.strip()]

    def save(self) -> None:
        body = {"name": self.name.text().strip(), "url": self.url.text().strip(), "events": self.chosen(),
                "is_active": self.active.isChecked()}
        try:
            self.saved = (self.api.put(f"/api/addons/webhooks/{self.hook['id']}", body) if self.hook
                          else self.api.post("/api/addons/webhooks", body))
        except ApiError as exc:
            show_error(self, exc, "Could not save the webhook")
            return
        self.accept()


class AddonAccessDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None, interactive: bool = True) -> None:
        super().__init__(parent)
        self.api = api
        self.interactive = interactive   # tests turn off the pop-ups
        self.setWindowTitle("Add-on access")
        self.resize(1080, 640)
        self.info = api.get("/api/addons/permissions")
        lay = QVBoxLayout(self)
        intro = rich("Let other programs work with these books: a web shop, a till, Power Automate or your own "
                     "script. Each gets its <b>own key</b>, allowed to do only what you tick, and everything it "
                     "does is in the audit log under its name. <b>Webhooks</b> tell a program when something "
                     "happens. See <i>Help &gt; User Guide &gt; Add-ons and industry setups</i>.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._keys_tab(), "Keys")
        self.tabs.addTab(self._hooks_tab(), "Webhooks")
        lay.addWidget(self.tabs, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self.refresh()

    # -- keys ------------------------------------------------------------------------------------
    def _keys_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        for text, fn in (("New key…", self.new_key), ("Change…", self.change_key), ("Revoke", self.revoke_key)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.keys = _table(["Add-on", "Key", "May", "Only from", "Last used", "Uses", "Expires", "State"], 2)
        self.keys.doubleClicked.connect(lambda *_: self.change_key())
        lay.addWidget(self.keys, 1)
        self.connect_help = rich("")
        self.connect_help.setWordWrap(True)
        self.connect_help.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.connect_help)
        return w

    def _may(self, perms: list[str]) -> str:
        for p in self.info["presets"]:
            if set(p["permissions"]) == set(perms):
                return p["label"]
        labels = {p["key"]: p["label"] for p in self.info["permissions"]}
        return "; ".join(labels.get(p, p) for p in perms)

    def refresh(self) -> None:
        try:
            self.key_rows = self.api.get("/api/addons/keys")
            self.hook_rows = self.api.get("/api/addons/webhooks")
        except ApiError as exc:
            show_error(self, exc)
            return
        self.keys.setRowCount(0)
        for k in self.key_rows:
            r = self.keys.rowCount()
            self.keys.insertRow(r)
            label, colour = STATE[k["state"]]
            for c, v in enumerate([k["name"], k["prefix"] + "…", self._may(k["permissions"]),
                                   ", ".join(k["allowed_ips"]) or "Any", _when(k["last_used_at"]) or "Not yet",
                                   k["use_count"], _when(k["expires_at"]) or "Never"]):
                self.keys.setItem(r, c, _cell(v, data=k["id"] if c == 0 else None))
            self.keys.setItem(r, 7, _cell(label, colour))
        company = self.api.company_id or "main"
        self.connect_help.setText(
            f"<span style='color:{GREY}'>An add-on connects to <b>{esc(self.api.base_url)}</b> (this computer; "
            "from another computer, turn on Company &gt; Network Sharing) and sends <code>Authorization: Bearer "
            "&lt;key&gt;</code>" + ("" if company == "main" else f" and <code>X-Company: {esc(company)}</code>")
            + ". Its first call can be <code>GET /api/addons/whoami</code>.</span>")
        self.hooks.setRowCount(0)
        for h in self.hook_rows:
            r = self.hooks.rowCount()
            self.hooks.insertRow(r)
            vals = [h["name"], h["url"], ", ".join(h["events"]), "On" if h["is_active"] else "Off",
                    _when(h["last_success_at"]) or "Not yet", h["failures_in_a_row"], h.get("pending", 0)]
            for c, v in enumerate(vals):
                colour = RED if c == 5 and h["failures_in_a_row"] else None
                self.hooks.setItem(r, c, _cell(v, colour, data=h["id"] if c == 0 else None))
        self.show_deliveries()

    def _selected(self, table: QTableWidget, rows: list[dict]) -> Optional[dict]:
        r = table.currentRow()
        if r < 0:
            return None
        hid = table.item(r, 0).data(Qt.UserRole)
        return next((x for x in rows if x["id"] == hid), None)

    def new_key(self) -> Optional[dict]:
        dlg = KeyDialog(self.api, self.info, parent=self)
        if not self.interactive:
            return dlg
        if dlg.exec() and dlg.created:
            self.show_key(dlg.created)
            self.refresh()
        return dlg.created

    def show_key(self, created: dict) -> SecretDialog:
        company = created.get("company_id") or "main"
        extra = (f"Server: <b>{esc(self.api.base_url)}</b>" +
                 ("" if company == "main" else f"<br>Company (send as <code>X-Company</code>): <b>{esc(company)}</b>"))
        dlg = SecretDialog("Add-on key", f"The key for {created['name']}:", created["key"], extra, self)
        if self.interactive:
            dlg.exec()
        return dlg

    def change_key(self) -> None:
        k = self._selected(self.keys, self.key_rows)
        if not k or k["state"] == "revoked":
            return
        dlg = KeyDialog(self.api, self.info, k, self)
        if dlg.exec():
            self.refresh()

    def revoke_key(self, confirm: bool = True) -> None:
        k = self._selected(self.keys, self.key_rows)
        if not k or k["state"] == "revoked":
            return
        if confirm and QMessageBox.question(self, "Revoke key", f"Stop {k['name']}'s key ({k['prefix']}…) working? "
                                            "This can't be undone; the add-on will need a new key.") != QMessageBox.Yes:
            return
        try:
            self.api._request("DELETE", f"/api/addons/keys/{k['id']}")
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()

    # -- webhooks --------------------------------------------------------------------------------
    def _hooks_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        for text, fn in (("New webhook…", self.new_hook), ("Change…", self.change_hook), ("Send test", self.test_hook),
                         ("New secret…", self.new_secret), ("Delete", self.delete_hook)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.hooks = _table(["Name", "Address", "Events", "", "Last delivered", "Failed in a row", "Waiting"], 1)
        self.hooks.itemSelectionChanged.connect(self.show_deliveries)
        split.addWidget(self.hooks)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Deliveries</b> (kept 30 days)"))
        top.addStretch(1)
        retry = QPushButton("Send again")
        retry.clicked.connect(lambda: self.retry_delivery())
        top.addWidget(retry)
        bl.addLayout(top)
        self.deliveries = _table(["Event", "What happened", "When", "Tries", "Answer", "State"], 1)
        bl.addWidget(self.deliveries)
        split.addWidget(bottom)
        lay.addWidget(split, 1)
        return w

    def show_deliveries(self) -> None:
        self.deliveries.setRowCount(0)
        h = self._selected(self.hooks, getattr(self, "hook_rows", []))
        if not h:
            return
        try:
            rows = self.api.get(f"/api/addons/webhooks/{h['id']}/deliveries")
        except ApiError:
            return
        self.delivery_rows = rows
        for d in rows:
            r = self.deliveries.rowCount()
            self.deliveries.insertRow(r)
            label, colour = DELIVERY[d["status"]]
            answer = str(d["last_status"]) if d["last_status"] else (d["last_error"] or "")[:80]
            for c, v in enumerate([d["event"], d["summary"], _when(d["sent_at"] or d["created_at"]), d["attempts"],
                                   answer]):
                self.deliveries.setItem(r, c, _cell(v, data=d["id"] if c == 0 else None))
            self.deliveries.setItem(r, 5, _cell(label, colour))

    def new_hook(self) -> Optional[dict]:
        dlg = WebhookDialog(self.api, self.info["events"], parent=self)
        if not self.interactive:
            return dlg
        if dlg.exec() and dlg.saved:
            self._show_secret(dlg.saved)
            self.refresh()
        return dlg.saved

    def _show_secret(self, saved: dict) -> SecretDialog:
        dlg = SecretDialog("Webhook signing secret", f"The signing secret for {saved['name']}:", saved["secret"],
                           "The add-on uses it to check that each delivery really came from Publisher Pro "
                           "(the X-Publisher-Pro-Signature header).", self)
        if self.interactive:
            dlg.exec()
        return dlg

    def change_hook(self) -> None:
        h = self._selected(self.hooks, self.hook_rows)
        if h and WebhookDialog(self.api, self.info["events"], h, self).exec():
            self.refresh()

    def test_hook(self) -> Optional[dict]:
        h = self._selected(self.hooks, self.hook_rows)
        if not h:
            return None
        try:
            r = self.api.post(f"/api/addons/webhooks/{h['id']}/test", {})
        except ApiError as exc:
            show_error(self, exc)
            return None
        if self.interactive:
            if r["ok"]:
                QMessageBox.information(self, "Send test", f"{h['name']} answered {r['last_status']}: it works.")
            else:
                QMessageBox.warning(self, "Send test", f"{h['name']} didn't take it: {r['last_error'] or ''}\n\n"
                                    "It will be tried again by itself.")
        self.refresh()
        return r

    def new_secret(self) -> None:
        h = self._selected(self.hooks, self.hook_rows)
        if not h or QMessageBox.question(self, "New secret", f"Make a new signing secret for {h['name']}? The add-on "
                                         "must be given the new one.") != QMessageBox.Yes:
            return
        try:
            self._show_secret(self.api.post(f"/api/addons/webhooks/{h['id']}/new-secret", {}))
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()

    def delete_hook(self) -> None:
        h = self._selected(self.hooks, self.hook_rows)
        if not h or QMessageBox.question(self, "Delete webhook", f"Delete {h['name']}?") != QMessageBox.Yes:
            return
        try:
            self.api._request("DELETE", f"/api/addons/webhooks/{h['id']}")
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()

    def retry_delivery(self) -> None:
        r = self.deliveries.currentRow()
        if r < 0:
            return
        try:
            self.api.post(f"/api/addons/deliveries/{self.deliveries.item(r, 0).data(Qt.UserRole)}/retry", {})
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()
