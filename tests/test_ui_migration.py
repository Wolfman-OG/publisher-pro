"""Stage 12 screens: the QuickBooks import wizard from start to finish, and the
QuickBooks Archive. Saves screenshots for the user guide when PUBLISHER_PRO_HELP_SHOTS
is set (and for the stage delivery when PUBLISHER_PRO_SCREENSHOT_DIR is set)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def snap(qapp, widget, name, size=None, guide=True):  # noqa: F811
    if size:
        widget.resize(*size)
    widget.show()
    qapp.processEvents()
    image = widget.grab()
    if guide and os.environ.get("PUBLISHER_PRO_HELP_SHOTS"):
        from tests.test_help_screenshots import save

        save(image, name)  # into the user guide's pictures, made smaller
    folder = os.environ.get("PUBLISHER_PRO_SCREENSHOT_DIR")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        image.save(str(Path(folder) / f"{name}.png"))


def test_import_wizard_and_archive(qapp, ui_api, tmp_path, monkeypatch):  # noqa: F811
    from client.ui.main_window import MainWindow
    from client.ui.migration import ArchiveEntryDialog, ArchivePanel, ImportWizard
    from server.migration import loader
    from tests.samples import qb2024

    api = ui_api
    folder = tmp_path / "QuickBooks exports"
    folder.mkdir()
    for name, data in qb2024.files().items():
        (folder / name).write_bytes(data)
    size = (1120, 740)

    wiz = ImportWizard(api)
    assert wiz.stack.currentIndex() == 0
    snap(qapp, wiz, "qb_wizard_intro", size)

    # Add the lists and trial balance first: the check asks for the rest.
    first = [str(folder / n) for n in ("Port Antonio Hardware lists.IIF", "Trial Balance Nov 2026.xlsx")]
    wiz.choose_files(first)
    assert wiz.stack.currentIndex() == 1 and not wiz.next.isEnabled()
    assert "Open Invoices" in wiz.missing.text()
    snap(qapp, wiz, "qb_wizard_files_missing", size)
    wiz.choose_files([str(p) for p in folder.iterdir() if str(p) not in first])
    assert wiz.s["check"]["ok"] and wiz.next.isEnabled()
    assert wiz.files.rowCount() == 6 and "All the files are here" in wiz.missing.text()
    snap(qapp, wiz, "qb_wizard_files", size)

    wiz._next()
    assert wiz.stack.currentIndex() == 2
    rows = {r[0]: r for r in wiz._acc_rows}
    assert rows["Accounts Receivable"][1].currentText().startswith("1100")
    assert rows["Utilities:Electricity"][1].currentData() == "new" and rows["Utilities:Electricity"][2].text() == "6210"
    # Put NCB into the app's own chequing account.
    combo = rows["NCB Chequing"][1]
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemText(i).startswith("1010")))
    snap(qapp, wiz, "qb_wizard_accounts", (1300, 740))
    wiz.resize(*size)
    wiz._next()
    assert wiz.stack.currentIndex() == 3 and len(wiz._tax_rows) == 2
    snap(qapp, wiz, "qb_wizard_gct", size)
    wiz._next()
    assert wiz.stack.currentIndex() == 4 and wiz.start_button.text() == "Start the import"
    assert wiz.s["settings"]["accounts"]["NCB Chequing"]["action"] == "map"

    # Start, then stop part way (as if the computer were turned off) ...
    wiz.s = api.post(f"/api/migration/{wiz.s['id']}/start")
    monkeypatch.setattr(loader, "BATCH", 1)
    wiz.running = True
    wiz.step(seconds=0.2)
    wiz.stop_import()
    wiz.reload()
    wiz.go(4)
    assert wiz.s["status"] == "loading", wiz.s["progress"]
    assert wiz.start_button.text() == "Carry on" and wiz.start_button.isEnabled()
    snap(qapp, wiz, "qb_wizard_import_stopped", size)
    # ... and carry on later in a new window.
    monkeypatch.setattr(loader, "BATCH", 200)
    wiz.close()
    wiz = ImportWizard(api)
    assert wiz.stack.currentIndex() == 4
    wiz.run_to_end()
    assert wiz.stack.currentIndex() == 5
    assert wiz.s["result"]["ok"] and "Everything matches QuickBooks" in wiz.verdict.text()
    assert wiz.check_tabs.count() == 4
    snap(qapp, wiz, "qb_wizard_check", size)
    wiz.check_tabs.setCurrentIndex(3)
    snap(qapp, wiz, "qb_wizard_check_stock", size)
    out = tmp_path / "comparison.xlsx"
    wiz.comparison_excel(str(out))
    assert out.read_bytes()[:2] == b"PK"
    wiz.finish(confirm=False)
    assert wiz.finished_import

    # The archive
    win = MainWindow(api)
    win.resize(1180, 720)
    panel = win.show_panel("qb_archive")
    assert isinstance(panel, ArchivePanel) and panel.table.rowCount() == 132
    panel.search.setText("JPS")
    panel.refresh()
    assert 0 < panel.table.rowCount() < 132
    panel.search.setText("")
    panel.refresh()
    win.show()
    qapp.processEvents()
    snap(qapp, win, "qb_archive")
    row = next(i for i, e in enumerate(panel.entries) if e["type"] == "Invoice")
    dlg = ArchiveEntryDialog(api, panel.entries[row]["id"])
    assert dlg.entry["lines"]
    snap(qapp, dlg, "qb_archive_entry")
    # The imported books
    win.show_panel("customers")
    qapp.processEvents()
    snap(qapp, win, "qb_imported_customers")
    win.open_report("balance_sheet")
    view = win.tabs.currentWidget()
    qapp.processEvents()
    snap(qapp, win, "qb_imported_balance_sheet", guide=False)
    win.close()
