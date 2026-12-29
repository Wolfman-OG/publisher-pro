"""Stage 15c screens: choosing an industry, Company > Industry Setup and Company > Add-on Access,
with screenshots for the user guide and the delivery."""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_industry_screens(qapp, ui_api, quiet_messages):  # noqa: F811
    from client.ui.industries import IndustrySetupDialog, fetch_industries
    from client.ui.setup_wizard import CompanyPage

    found = fetch_industries(ui_api)
    assert len(found) >= 12
    page = CompanyPage(found)
    page.name.setText("Ocho Rios Hardware Ltd")
    page.industry.combo.setCurrentIndex(page.industry.combo.findData("hardware"))
    assert "Adds" in page.industry.about.text()
    v = page.values()
    assert v["industry"] == "hardware" and v["industry_examples"] is True
    snap(qapp, page, "setup_industry", (600, 520))

    dlg = IndustrySetupDialog(ui_api)
    dlg.picker.combo.setCurrentIndex(dlg.picker.combo.findData("retail"))
    assert dlg.accounts.count() == 10 and dlg.fields.count() == 3
    snap(qapp, dlg, "industry_setup", (760, 600))
    dlg.apply()
    assert dlg.result_data["added"]["accounts"] and not dlg.apply_button.isEnabled()
    assert "Sales Receipts" in dlg.tips.text()
    snap(qapp, dlg, "industry_setup_done", (760, 600))
    assert ui_api.get("/api/industry")["industry"] == "retail"
    dlg.close()


def test_addon_access_screens(qapp, ui_api, live_server, quiet_messages):  # noqa: F811
    from PySide6.QtCore import Qt

    from client.api_client import ApiClient, ApiError
    from client.ui.addons import AddonAccessDialog

    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    size = (1080, 640)
    try:
        win = AddonAccessDialog(ui_api, interactive=False)
        kd = win.new_key()
        kd.name.setText("Web shop")
        kd.preset.setCurrentIndex(kd.preset.findData("sales"))
        assert "invoices.post" in kd.permissions() and "journal.post" not in kd.permissions()
        snap(qapp, kd, "addon_new_key", (640, 660))
        kd.save()
        created = kd.created
        assert created["key"].startswith("pp_")
        shown = win.show_key(created)
        assert shown.field.text() == created["key"]
        snap(qapp, shown, "addon_key_shown", (660, 260))
        # a second, read-only key for a report tool, then revoked
        kd2 = win.new_key()
        kd2.name.setText("Power BI reports")
        kd2.preset.setCurrentIndex(kd2.preset.findData("read"))
        kd2.save()
        win.refresh()
        assert win.keys.rowCount() == 2

        # the add-on uses its key
        shop = ApiClient(live_server)
        shop.token = created["key"]
        me = shop.get("/api/addons/whoami")
        assert me["addon"] == "Web shop"
        shop.post("/api/customers", {"name": "Online order: K. Brown", "email": "kbrown@example.com"})
        with pytest.raises(ApiError):
            shop.get("/api/users")

        # webhooks
        hd = win.new_hook()
        hd.name.setText("Web shop")
        hd.url.setText(f"http://127.0.0.1:{srv.server_port}/publisher-pro")
        for i in range(hd.events.count()):
            if hd.events.item(i).text() in ("customer.create", "invoice.post", "payment.post"):
                hd.events.item(i).setCheckState(Qt.Checked)
        snap(qapp, hd, "addon_new_webhook", (560, 580))
        hd.save()
        assert hd.saved["secret"].startswith("whsec_")
        win.refresh()
        win.hooks.selectRow(0)
        r = win.test_hook()
        assert r["ok"] and got[-1]["event"] == "ping"
        ui_api.post("/api/customers", {"name": "Walk-in: S. Grant"})
        win.refresh()
        win.hooks.selectRow(0)
        assert win.deliveries.rowCount() == 2
        win.tabs.setCurrentIndex(1)
        snap(qapp, win, "addon_webhooks", size)
        win.tabs.setCurrentIndex(0)
        win.keys.selectRow(0)     # Power BI reports
        win.revoke_key(confirm=False)
        win.refresh()
        states = [win.keys.item(r, 7).text() for r in range(win.keys.rowCount())]
        assert "Revoked" in states and "Active" in states
        assert win.keys.item(0, 5).text() not in ("", "0") or win.keys.item(1, 5).text() not in ("", "0")
        snap(qapp, win, "addon_access", size)
        win.close()
    finally:
        srv.shutdown()
        srv.server_close()
