"""In-app PDF viewer for estimates and invoices: zoom, print, save.

Pages are drawn with pdfium (the PDF engine used by Chrome), which is already
part of the package, so no extra PDF program is needed.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from client.ui.common import (show_error, BLUE)

ZOOMS = [0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]


def render_page(pdf_bytes_doc, index: int, scale: float) -> QImage:
    """One page as a QImage. scale 1.0 = 72 dots per inch."""
    page = pdf_bytes_doc[index]
    try:
        image = page.render(scale=scale).to_pil().convert("RGB")
    finally:
        page.close()
    data = image.tobytes()
    return QImage(data, image.width, image.height, 3 * image.width, QImage.Format_RGB888).copy()


class PdfViewerDialog(QDialog):
    """Shows a PDF. Subclasses add document actions with add_action()."""

    def __init__(self, title: str, pdf_bytes: bytes, filename: str, parent=None) -> None:
        super().__init__(parent)
        import pypdfium2 as pdfium

        self.pdf_bytes = pdf_bytes
        self.filename = filename
        self.doc = pdfium.PdfDocument(pdf_bytes)
        self.zoom = 1.0
        self.fit_width = True
        self.setWindowTitle(title)
        self.resize(900, 1000)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)

        # Toolbar
        self.zoom_out = QPushButton("−")
        self.zoom_out.setToolTip("Zoom out")
        self.zoom_out.clicked.connect(lambda: self.step_zoom(-1))
        self.zoom_label = QLabel()
        self.zoom_label.setMinimumWidth(48)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_in = QPushButton("+")
        self.zoom_in.setToolTip("Zoom in")
        self.zoom_in.clicked.connect(lambda: self.step_zoom(1))
        fit = QPushButton("Fit width")
        fit.clicked.connect(self.set_fit_width)
        print_button = QPushButton("Print…")
        print_button.clicked.connect(self.print_pdf)
        save = QPushButton("Save PDF…")
        save.clicked.connect(self.save_pdf)
        for b in (self.zoom_out, self.zoom_in):
            b.setFixedWidth(34)

        bar = QHBoxLayout()
        bar.addWidget(self.zoom_out)
        bar.addWidget(self.zoom_label)
        bar.addWidget(self.zoom_in)
        bar.addWidget(fit)
        bar.addStretch(1)
        bar.addWidget(QLabel(f"{len(self.doc)} page{'s' if len(self.doc) != 1 else ''}"))
        bar.addStretch(1)
        bar.addWidget(print_button)
        bar.addWidget(save)

        # Pages, stacked on a grey background like a PDF reader.
        self.pages_widget = QWidget()
        self.pages_widget.setStyleSheet("background: #6b6b6b;")
        self.pages_layout = QVBoxLayout(self.pages_widget)
        self.pages_layout.setSpacing(14)
        self.pages_layout.setContentsMargins(14, 14, 14, 14)
        self.page_labels: list[QLabel] = []
        for _ in range(len(self.doc)):
            label = QLabel()
            label.setAlignment(Qt.AlignCenter)
            self.pages_layout.addWidget(label, 0, Qt.AlignHCenter)
            self.page_labels.append(label)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.pages_widget)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignHCenter)

        # Action row (document buttons added by subclasses) + Close.
        self.actions_row = QHBoxLayout()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.actions_row.addWidget(self.info, 1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.scroll, 1)
        layout.addLayout(self.actions_row)
        self.actions_row.addWidget(self.close_button)
        # Re-fit shortly after the window size settles (also after it first opens).
        self._refit = QTimer(self)
        self._refit.setSingleShot(True)
        self._refit.setInterval(60)
        self._refit.timeout.connect(self._refit_now)
        self.render_pages()

    # -- actions ---------------------------------------------------------------
    def add_action(self, text: str, handler) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(handler)
        self.actions_row.insertWidget(self.actions_row.count() - 1, button)
        return button

    # -- zoom ------------------------------------------------------------------
    def _fit_zoom(self) -> float:
        if len(self.doc) == 0:
            return 1.0
        page_width_pts = self.doc[0].get_width()
        available = max(200, self.scroll.viewport().width() - 2 * 14 - 20)  # margins + scrollbar
        return max(0.3, min(3.0, available / page_width_pts))

    def step_zoom(self, direction: int) -> None:
        current = self.zoom
        if direction > 0:
            self.zoom = next((z for z in ZOOMS if z > current + 0.01), ZOOMS[-1])
        else:
            self.zoom = next((z for z in reversed(ZOOMS) if z < current - 0.01), ZOOMS[0])
        self.fit_width = False
        self.render_pages()

    def set_fit_width(self) -> None:
        self.fit_width = True
        self.render_pages()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        if hasattr(self, "_refit"):
            self._refit.start()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        self._refit.start()

    def _refit_now(self) -> None:
        if self.fit_width and abs(self._fit_zoom() - self.zoom) > 0.005:
            self.render_pages()

    def render_pages(self) -> None:
        if self.fit_width:
            self.zoom = self._fit_zoom()
        ratio = self.devicePixelRatioF() or 1.0
        for i, label in enumerate(self.page_labels):
            image = render_page(self.doc, i, self.zoom * ratio)
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(ratio)
            label.setPixmap(pixmap)
            # Keep the page at full size; the scroll area scrolls instead of squeezing it.
            label.setFixedSize(round(image.width() / ratio), round(image.height() / ratio))
        self.zoom_label.setText(f"{round(self.zoom * 100)}%")

    # -- print and save --------------------------------------------------------
    def print_pdf(self) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(self.filename)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(f"Print {self.filename}")
        if dialog.exec() != QDialog.Accepted:
            return
        self.print_to(printer)

    def print_to(self, printer: QPrinter) -> None:
        dpi = min(printer.resolution(), 300)
        painter = QPainter()
        if not painter.begin(printer):
            show_error(self, RuntimeError("The printer could not be started."), "Print")
            return
        try:
            for i in range(len(self.doc)):
                if i > 0:
                    printer.newPage()
                image = render_page(self.doc, i, dpi / 72)
                target = painter.viewport()
                size = image.size().scaled(target.size(), Qt.KeepAspectRatio)
                painter.setViewport(QRect(target.x(), target.y(), size.width(), size.height()))
                painter.setWindow(image.rect())
                painter.drawImage(0, 0, image)
                painter.setViewport(target)
        finally:
            painter.end()

    def save_pdf(self) -> None:
        target, _ = QFileDialog.getSaveFileName(self, "Save PDF", str(Path.home() / self.filename),
                                                "PDF files (*.pdf)")
        if not target:
            return
        try:
            Path(target).write_bytes(self.pdf_bytes)
        except OSError as exc:
            show_error(self, exc, "Could not save the PDF")

    def done(self, result: int) -> None:
        try:
            self.doc.close()
        except Exception:  # noqa: BLE001 - already closed
            pass
        super().done(result)


class InvoiceViewer(PdfViewerDialog):
    """The invoice as it prints, with the things you can do to it."""

    def __init__(self, api, invoice: dict, parent=None) -> None:
        from client.ui.common import GREEN, RED, esc, fmt_money

        self.api = api
        self.invoice = invoice
        self.changed = False
        pdf = api.get_bytes(f"/api/invoices/{invoice['id']}/pdf")
        super().__init__(f"Invoice {invoice['number']} — {invoice['customer_name']}", pdf,
                         f"{invoice['number']}.pdf", parent)
        colour = {"paid": GREEN, "void": RED}.get(invoice["status"], BLUE)
        self.info.setText(f"<b style='color:{colour}'>{invoice['status'].upper()}</b> &nbsp; "
                          f"{esc(invoice['customer_name'])} &nbsp; Balance <b>{fmt_money(invoice['balance'])}</b>")
        if invoice["status"] == "open":
            self.pay_button = self.add_action("Receive payment…", self.receive_payment)
        if invoice["status"] != "void":
            self.add_action("Void…", self.void)
        self.add_action("Details", self.details)

    def receive_payment(self) -> None:
        from client.ui.payment_form import ReceivePaymentDialog

        if ReceivePaymentDialog(self.api, customer_id=self.invoice["customer_id"],
                                invoice_id=self.invoice["id"], parent=self).exec():
            self.changed = True
            self.accept()

    def void(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        from client.api_client import ApiError

        reason, ok = QInputDialog.getText(self, "Void invoice",
                                          f"Void invoice {self.invoice['number']}? Its posting is cancelled.\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"/api/invoices/{self.invoice['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
            return
        self.changed = True
        self.accept()

    def details(self) -> None:
        from client.ui.invoice_form import InvoiceDialog

        dlg = InvoiceDialog(self.api, self.invoice, self, from_viewer=True)
        dlg.exec()
        if dlg.changed:
            self.changed = True
            self.accept()


def show_invoice(parent, api, invoice_id: int) -> bool:
    """Open an invoice in the viewer. Returns True if it was changed (paid, voided)."""
    from client.api_client import ApiError

    try:
        invoice = api.get(f"/api/invoices/{invoice_id}")
        viewer = InvoiceViewer(api, invoice, parent)
    except ApiError as exc:
        show_error(parent, exc, "Could not open the invoice")
        return False
    viewer.exec()
    return viewer.changed


def show_pdf(parent, api, path: str, title: str, filename: str, **params) -> None:
    from client.api_client import ApiError

    try:
        data = api.get_bytes(path, **params)
    except ApiError as exc:
        show_error(parent, exc, "Could not make the PDF")
        return
    PdfViewerDialog(title, data, filename, parent).exec()

