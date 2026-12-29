"""Who owes what: open invoices, oldest due first."""

from __future__ import annotations

from client.ui.common import RED, RIGHT, Column, ListPanel, fmt_date, fmt_money


class OpenInvoicesPanel(ListPanel):
    new_permission = "payments.post"
    title = "Open Invoices"
    new_label = "Receive payment"
    inactive_toggle = False

    def columns(self):
        return [
            Column("Customer", lambda r: r["customer_name"], stretch=True),
            Column("Invoice", lambda r: r["number"]),
            Column("Date", lambda r: fmt_date(r["invoice_date"])),
            Column("Due", lambda r: fmt_date(r["due_date"])),
            Column("Days overdue", lambda r: r["days_overdue"] or "", RIGHT,
                   color=lambda r: RED if r["days_overdue"] else None),
            Column("Total", lambda r: fmt_money(r["total"]), RIGHT),
            Column("Balance", lambda r: fmt_money(r["balance"]), RIGHT),
        ]

    def load(self):
        return self.api.get("/api/invoices", status="open")

    def summary(self, rows):
        total = sum((float(r["balance"]) for r in rows), 0.0)
        overdue = sum((float(r["balance"]) for r in rows if r["days_overdue"]), 0.0)
        return f"{len(rows)} invoices · {fmt_money(total)} owing · {fmt_money(overdue)} overdue"

    def add_buttons(self, layout):
        self.edit_button.setText("Open invoice")

    def on_new(self):
        from client.ui.payment_form import ReceivePaymentDialog

        row = self.selected()
        dlg = ReceivePaymentDialog(self.api, customer_id=row["customer_id"] if row else None,
                                   invoice_id=row["id"] if row else None, parent=self)
        if dlg.exec():
            self.refresh()

    def on_edit(self, row):
        from client.ui.pdf_viewer import show_invoice

        if show_invoice(self, self.api, row["id"]):
            self.refresh()

