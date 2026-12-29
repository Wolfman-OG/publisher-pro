"""Help > User Guide: the how-to guide with screenshots, shown inside the app.

The pages are HTML files in client/help (built from docs/help by
scripts/build_help.py), listed in client/help/contents.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QPageLayout, QPageSize, QTextDocument
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget)

HELP_DIR = Path(__file__).resolve().parents[1] / "help"


def contents() -> list[dict]:
    try:
        return json.loads((HELP_DIR / "contents.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def page_text(file: str) -> str:
    try:
        raw = (HELP_DIR / file).read_text(encoding="utf-8")
    except OSError:
        return ""
    raw = re.sub(r"<style>.*?</style>", " ", raw, flags=re.S)
    return re.sub(r"<[^>]+>", " ", raw)


class HelpDialog(QDialog):
    def __init__(self, parent=None, page: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("User Guide")
        self.resize(1100, 760)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.pages = contents()
        self._texts = {p["file"]: page_text(p["file"]).lower() for p in self.pages}

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the guide…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._chosen)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(self.search)
        lv.addWidget(self.list)

        self.view = QTextBrowser()
        self.view.setSearchPaths([str(HELP_DIR)])
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.view)
        split.setSizes([260, 840])

        buttons = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.clicked.connect(self.view.backward)
        self.view.backwardAvailable.connect(self.back.setEnabled)
        self.back.setEnabled(False)
        save = QPushButton("Save as PDF…")
        save.clicked.connect(lambda: self.save_pdf())
        browser = QPushButton("Open in web browser")
        browser.clicked.connect(self.open_in_browser)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(self.back)
        buttons.addStretch(1)
        buttons.addWidget(save)
        buttons.addWidget(browser)
        buttons.addWidget(close)

        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addLayout(buttons)
        self.filter("")
        if page:
            self.show_page(page)

    # -- contents and search ---------------------------------------------------------------------
    def filter(self, text: str) -> None:
        words = [w for w in text.lower().split() if w]
        current = self.view.source().fileName() if not self.view.source().isEmpty() else None
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.pages:
            if words and not all(w in self._texts[p["file"]] or w in p["title"].lower() for w in words):
                continue
            item = QListWidgetItem(p["title"])
            item.setData(Qt.UserRole, p["file"])
            self.list.addItem(item)
        self.list.blockSignals(False)
        if self.list.count():
            row = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.UserRole) == current), 0)
            self.list.setCurrentRow(row)
            if current != self.list.item(row).data(Qt.UserRole):
                self._chosen(self.list.item(row))
        if words and self.list.count():
            self.view.find(words[0])

    def _chosen(self, item, _previous=None) -> None:
        if item is not None:
            self.view.setSource(QUrl.fromLocalFile(str(HELP_DIR / item.data(Qt.UserRole))))

    def show_page(self, file: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == file:
                self.list.setCurrentRow(i)
                return

    def _link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        name = url.fileName() or self.view.source().fileName()
        self.show_page(name)
        if url.fragment():
            self.view.scrollToAnchor(url.fragment())

    # -- print and export -------------------------------------------------------------------------
    def whole_guide(self) -> QTextDocument:
        parts = []
        for p in self.pages:
            html = (HELP_DIR / p["file"]).read_text(encoding="utf-8")
            body = re.search(r"<body>(.*)</body>", html, re.S)
            part = body.group(1) if body else html
            # Pictures by full path: a document being printed doesn't follow relative links.
            parts.append(part.replace('src="images/', f'src="{(HELP_DIR / "images").as_posix()}/').replace('width="640"', 'width="520"'))
        style = re.search(r"<style>(.*?)</style>", (HELP_DIR / self.pages[0]["file"]).read_text(encoding="utf-8"), re.S)
        doc = QTextDocument()
        doc.setDefaultStyleSheet(style.group(1) if style else "")
        doc.setBaseUrl(QUrl.fromLocalFile(str(HELP_DIR) + "/"))
        doc.setHtml("<html><body>" + "<br style='page-break-before: always'>".join(
            f"<div style='page-break-before: always'>{p}</div>" if i else p for i, p in enumerate(parts))
            + "</body></html>")
        return doc

    def save_pdf(self, path: str | None = None) -> str | None:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save the user guide", str(Path.home() / "Publisher Pro User Guide.pdf"),
                                                  "PDF (*.pdf)")
            if not path:
                return None
        from PySide6.QtGui import QPdfWriter

        writer = QPdfWriter(path)
        writer.setPageSize(QPageSize(QPageSize.A4))
        writer.setPageMargins(__import__("PySide6.QtCore", fromlist=["QMarginsF"]).QMarginsF(15, 15, 15, 15),
                              QPageLayout.Millimeter)
        writer.setResolution(110)
        writer.setTitle("Publisher Pro User Guide")
        self.whole_guide().print_(writer)
        return path

    def open_in_browser(self) -> None:
        source = self.view.source()
        QDesktopServices.openUrl(source if not source.isEmpty() else QUrl.fromLocalFile(str(HELP_DIR / "index.html")))


def show_help(parent=None, page: str | None = None) -> None:
    HelpDialog(parent, page).exec()
