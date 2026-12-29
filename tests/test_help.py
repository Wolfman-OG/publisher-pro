"""The user guide: every page and picture is packaged, the viewer opens, searches and saves a PDF."""

from __future__ import annotations

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import qapp  # noqa: E402,F401


def test_pages_and_pictures_exist():
    from client.ui.help import HELP_DIR, contents

    pages = contents()
    assert len(pages) >= 12 and pages[0]["file"] == "index.html"
    titles = [p["title"] for p in pages]
    assert "Payroll" in titles and "Getting started" in titles
    for p in pages:
        html = (HELP_DIR / p["file"]).read_text(encoding="utf-8")
        for img in re.findall(r'src="(images/[^"]+)"', html):
            assert (HELP_DIR / img).exists(), img
        for link in re.findall(r'href="([a-z-]+\.html)', html):
            assert (HELP_DIR / link).exists(), link


def test_viewer(qapp, tmp_path):  # noqa: F811
    from client.ui.help import HelpDialog

    dlg = HelpDialog(page="payroll.html")
    assert dlg.list.currentItem().text() == "Payroll"
    assert "NIS" in dlg.view.toPlainText()
    dlg.search.setText("reconcile")
    assert 0 < dlg.list.count() < len(dlg.pages)
    dlg.search.setText("")
    assert dlg.list.count() == len(dlg.pages)
    out = dlg.save_pdf(str(tmp_path / "guide.pdf"))
    data = open(out, "rb").read()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page") > 20
    if os.environ.get("PUBLISHER_PRO_SCREENSHOT_DIR"):
        os.makedirs(os.environ["PUBLISHER_PRO_SCREENSHOT_DIR"], exist_ok=True)
        dlg.show_page("payroll.html")
        dlg.show()
        qapp.processEvents()
        dlg.grab().save(os.path.join(os.environ["PUBLISHER_PRO_SCREENSHOT_DIR"], "user_guide.png"))
        import shutil

        shutil.copy(out, os.path.join(os.environ["PUBLISHER_PRO_SCREENSHOT_DIR"], "guide.pdf"))
