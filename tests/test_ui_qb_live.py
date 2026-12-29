"""Stage 5 screens: reading the company straight from QuickBooks Desktop in the import wizard
(Windows), here with a stand-in QuickBooks answering from the sample company. Saves the
screenshots for the user guide and the delivery like the other screen tests."""

from __future__ import annotations

import os
from datetime import date

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_read_from_quickbooks_then_import(qapp, ui_api, monkeypatch, quiet_messages):  # noqa: F811
    from client.ui.migration import ImportWizard, ReadQuickBooksDialog
    from tests.samples import qb2024
    from tests.samples.qb_fake import FakeRequestProcessor, dispatch

    rp = FakeRequestProcessor()
    monkeypatch.setattr(ImportWizard, "qb_live", True)
    monkeypatch.setattr(ImportWizard, "qb_dispatch", staticmethod(dispatch(rp)))
    size = (1120, 740)
    wiz = ImportWizard(ui_api)
    wiz.go(1)
    assert not wiz.read_qb_button.isHidden()
    dlg = ReadQuickBooksDialog(qb2024.CUTOVER, wiz)
    assert dlg.values() == (qb2024.CUTOVER, date(1990, 1, 1), "")
    dlg.all_history.setChecked(False)
    assert dlg.history_from.isEnabled() and dlg.values()[1] == date(2026, 1, 1)
    snap(qapp, dlg, "qb_live_dialog", (620, 260))
    dlg.close()

    assert wiz.read_from_quickbooks((qb2024.CUTOVER, date(1990, 1, 1), ""))
    assert not quiet_messages
    assert wiz.files.rowCount() == 6 and "All the files are here" in wiz.missing.text()
    assert wiz.s["check"]["ok"] and wiz.next.isEnabled()
    assert wiz.s["cutover_date"] == qb2024.CUTOVER.isoformat()
    snap(qapp, wiz, "qb_live_files", size)

    wiz._next()
    wiz._next()
    wiz._next()
    assert wiz.stack.currentIndex() == 4
    wiz.run_to_end()
    assert wiz.stack.currentIndex() == 5
    assert wiz.s["result"]["ok"] and "Everything matches QuickBooks" in wiz.verdict.text()
    wiz.close()


def test_quickbooks_not_open_is_explained(qapp, ui_api, monkeypatch, quiet_messages):  # noqa: F811
    from client.ui.migration import ImportWizard
    from tests.samples import qb2024
    from tests.samples.qb_fake import FakeRequestProcessor, dispatch

    monkeypatch.setattr(ImportWizard, "qb_live", True)
    monkeypatch.setattr(ImportWizard, "qb_dispatch", staticmethod(dispatch(FakeRequestProcessor(fail="not_running"))))
    wiz = ImportWizard(ui_api)
    assert not wiz.read_from_quickbooks((qb2024.CUTOVER, date(2026, 1, 1), ""))
    assert quiet_messages and "isn't open" in str(quiet_messages[-1])
    assert wiz.files.rowCount() == 0
    wiz.close()


def test_button_hidden_off_windows(qapp, ui_api):  # noqa: F811
    from client.ui.migration import ImportWizard

    wiz = ImportWizard(ui_api)
    if not ImportWizard.qb_live:
        assert wiz.read_qb_button.isHidden()
    wiz.close()
