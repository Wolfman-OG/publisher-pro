"""Main window. Stage 1 shows the company and user; later stages add modules."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QPushButton,
    QTabBar,
    QTabWidget,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from client.api_client import ApiClient, ApiError
from client.ui import ICON_PATH
from client.ui.common import (can, AMBER, GREEN, RED)
from client.ui.country import profile as country_profile
from client.ui.country import w as _w
from client.ui.widgets import show_password_toggle
from shared import APP_NAME, __version__

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


class ChangePasswordDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None, required: bool = False) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Choose your password" if required else "Change password")
        self.current = QLineEdit(echoMode=QLineEdit.Password)
        self.new = QLineEdit(echoMode=QLineEdit.Password)
        self.confirm = QLineEdit(echoMode=QLineEdit.Password)
        form = QFormLayout()
        form.addRow("Current password", self.current)
        form.addRow("New password", self.new)
        form.addRow("Confirm new password", self.confirm)
        form.addRow("", show_password_toggle(self.current, self.new, self.confirm))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        if required:
            note = QLabel("You're using a temporary password. Choose your own to continue.\n"
                          "At least 8 characters, with a letter and a number.")
            note.setWordWrap(True)
            layout.addWidget(note)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _save(self) -> None:
        if self.new.text() != self.confirm.text():
            QMessageBox.warning(self, "Change password", "The new passwords do not match.")
            return
        try:
            self.api.change_password(self.current.text(), self.new.text())
        except ApiError as exc:
            QMessageBox.warning(self, "Change password", exc.message)
            return
        QMessageBox.information(self, "Change password", "Your password has been changed.")
        self.accept()


class HomePanel(QWidget):
    """Start page: company details and shortcuts to the common jobs."""

    def __init__(self, window: "MainWindow", company: dict) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 28)
        heading = QLabel(f"<h1>{html.escape(company.get('name', ''))}</h1>")
        heading.setObjectName("company_heading")
        details = QFormLayout()
        from client.ui.setup_wizard import COUNTRIES

        tax_id = next((c[3] for c in COUNTRIES if c[0] == company.get("country", "JM")), "TRN")
        details.addRow(f"{tax_id}:", QLabel(company.get("trn") or "—"))
        details.addRow("Home currency:", QLabel(company.get("currency", "")))
        fy = company.get("fiscal_year_start_month") or 1
        details.addRow("Financial year starts:", QLabel(MONTHS[fy - 1]))
        layout.addWidget(heading)
        layout.addLayout(details)
        layout.addSpacing(18)

        grid = QGridLayout()
        shortcuts = [
            ("Import quote PDF", "import_pdf", "Turn a quote PDF into an estimate", "estimates.edit"),
            ("New estimate", "new_estimate", "Prepare a quote for a customer", "estimates.edit"),
            ("New invoice", "new_invoice", "Bill a customer", "invoices.post"),
            ("Receive payment", "receive_payment", "Record money received", "payments.post"),
            ("Open invoices", "open_invoices", "See who owes what", "read"),
            ("Back up now", "backup_now", "Make a copy of your data", "backup.create"),
        ]
        shortcuts = [s[:3] for s in shortcuts if can(window.api, s[3])]
        for n, (label, action, tip) in enumerate(shortcuts):
            b = QPushButton(label)
            b.setObjectName(f"home_{action}")
            b.setMinimumHeight(56)
            b.setToolTip(tip)
            b.clicked.connect(getattr(window, action))
            grid.addWidget(b, n // 3, n % 3)
        layout.addLayout(grid)
        layout.addStretch(1)


class MainWindow(QMainWindow):
    logged_out = Signal()
    closed = Signal()

    def __init__(self, api: ApiClient) -> None:
        super().__init__()
        self.api = api
        company = api.company or {}
        user = api.user or {}
        self.setWindowTitle(f"{company.get('name', '')} — {APP_NAME}")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.resize(1180, 760)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(self._tab_shown)
        self.panels: dict[str, QWidget] = {}
        self.tabs.addTab(HomePanel(self, company), "Home")
        self.tabs.tabBar().setTabButton(0, QTabBar.RightSide, None)  # Home can't be closed
        from client.ui.licence import ReminderBar

        self.reminder_bar = ReminderBar(self.show_licence)
        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self.reminder_bar)
        central_layout.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self.country = country_profile(api, refresh=True)
        self._build_menus(user)

        self.server_label = QLabel()
        role = {"admin": "Administrator", "accountant": "Accountant", "sales": "Sales clerk",
                "viewer": "Viewer"}.get(user.get("role", ""), "")
        self.statusBar().addWidget(QLabel(f"Logged in as {user.get('full_name', '')} "
                                          f"({user.get('username', '')}, {role})"))
        self.reorder_label = QLabel()
        self.reorder_label.setStyleSheet(f"color: {RED};")
        self.reorder_label.linkActivated.connect(lambda *_: self.reorder_list())
        self.statusBar().addPermanentWidget(self.reorder_label)
        self.update_label = QLabel()
        self.update_label.linkActivated.connect(lambda *_: self.check_updates())
        self.update_label.hide()
        self.statusBar().addPermanentWidget(self.update_label)
        self.statusBar().addPermanentWidget(self.server_label)
        from client.ui.extras import banner_text, copy_status

        self.copy_label = QLabel()
        self.copy_label.setStyleSheet(f"color: {AMBER}; font-weight: bold;")
        self.statusBar().addWidget(self.copy_label)
        self.copy_label.setText(banner_text(copy_status(self.api)))
        self.check_reorder()
        self._check_server()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._check_server)
        self._timer.start(30_000)
        self.check_licence()
        from client.ui.updates import AutoUpdateCheck

        self._auto_update = AutoUpdateCheck(self._update_found)
        from client.ui.online import FeedWatcher

        self._feeds = FeedWatcher(self.api, self._feed_lines, parent=self)

    # -- Stage 15b -------------------------------------------------------------
    def _filing_label(self) -> str:
        if self.country["code"] == "JM":
            return "&Tax Filing (GCT, S01, S02)"
        return f"&Tax Filing ({self.country['tax_word']}, PAYE, NIS)"

    def company_country(self) -> None:
        from client.ui.country_ui import CountryDialog

        if CountryDialog(self.api, self).exec():
            QMessageBox.information(self, "Country", "The country was changed. Sign in again to see the changes "
                                                     "everywhere in the app.")

    # -- Stage 15c -------------------------------------------------------------
    def industry_setup(self) -> None:
        from client.ui.industries import IndustrySetupDialog

        IndustrySetupDialog(self.api, self).exec()

    def addon_access(self) -> None:
        from client.ui.addons import AddonAccessDialog

        AddonAccessDialog(self.api, self).exec()

    # -- Stage 15a -------------------------------------------------------------
    def _feed_lines(self, added: int, matched: int) -> None:
        self.statusBar().showMessage(f"Bank feeds: {added} new statement line(s) brought in, {matched} matched. "
                                     "Open Banking > Match Bank Statement to finish.", 30_000)

    def check_bank_feeds(self) -> None:
        self.show_panel("bank_feeds")
        panel = self.tabs.currentWidget()
        if hasattr(panel, "check_now"):
            panel.check_now()

    def email_settings(self) -> None:
        from client.ui.online import EmailSettingsDialog

        EmailSettingsDialog(self.api, self).exec()

    def send_reminders(self) -> None:
        from client.ui.online import RemindersDialog

        RemindersDialog(self.api, self).exec()

    # -- menus ----------------------------------------------------------------
    def _menu(self, title: str, entries) -> None:
        menu = self.menuBar().addMenu(title)
        for entry in entries:
            if entry is None:
                menu.addSeparator()
                continue
            label, handler, *rest = entry
            shortcut = [r for r in rest if r and not r.islower()]
            permission = next((r for r in rest if r and r.islower()), None)
            if permission and not can(self.api, permission):
                continue  # this role can't use it
            action = QAction(label, self)
            if shortcut:
                action.setShortcut(shortcut[0])
            action.triggered.connect(handler)
            menu.addAction(action)

    def _build_menus(self, user: dict) -> None:
        self._menu("&File", [
            ("&New Company…", self.new_company, "settings.manage"),
            ("S&witch Company…", self.log_out),
            None,
            ("&Search…", self.open_search, "Ctrl+F"),
            ("&Import Lists…", self.import_lists, "lists.edit"),
            ("Import from &QuickBooks Desktop…", self.import_quickbooks, "settings.manage"),
            None,
            ("Pre&ferences…", self.open_preferences),
            ("Change &password…", lambda: ChangePasswordDialog(self.api, self).exec()),
            ("&Log out", self.log_out),
            None,
            ("E&xit", self.close, "Ctrl+Q"),
        ])
        self._menu("&Lists", [
            ("&Customers", lambda: self.show_panel("customers")),
            ("&Suppliers", lambda: self.show_panel("vendors")),
            ("Supplier &Types", lambda: self.show_panel("vendor_types")),
            ("&Vehicles", lambda: self.show_panel("vehicles")),
            ("&Warehouses", lambda: self.show_panel("warehouses")),
            ("&Items", lambda: self.show_panel("items")),
            ("&Jobs", lambda: self.show_panel("jobs")),
            ("&Price Levels", lambda: self.show_panel("price_levels")),
            None,
            ("Chart of &Accounts", lambda: self.show_panel("accounts")),
            (_w("&GCT Codes"), lambda: self.show_panel("tax_codes")),
            ("C&urrencies and Exchange Rates…", self.currencies),
        ])
        self._menu("&Sales", [
            ("&Import Quote PDF…", self.import_pdf, "Ctrl+I", "estimates.edit"),
            ("&Estimates", lambda: self.show_panel("estimates")),
            ("New E&stimate…", self.new_estimate, "estimates.edit"),
            ("Sales &Orders", lambda: self.show_panel("sales_orders")),
            None,
            ("In&voices", lambda: self.show_panel("invoices")),
            ("&New Invoice…", self.new_invoice, "Ctrl+N", "invoices.post"),
            ("Recurring &Invoices", lambda: self.show_panel("recurring")),
            None,
            ("Sales Re&ceipts", lambda: self.show_panel("sales_receipts")),
            ("New Sales Rec&eipt…", self.new_sales_receipt, "invoices.post"),
            ("Cre&dit Notes", lambda: self.show_panel("credit_notes")),
            None,
            ("&Receive Payment…", self.receive_payment, "Ctrl+R", "payments.post"),
            ("&Payments Received", lambda: self.show_panel("payments")),
            ("Customer Credits and Re&funds…", self.customer_credits),
            ("&Open Invoices", self.open_invoices),
            None,
            ("Send Overdue Re&minders…", self.send_reminders, "invoices.post"),
        ])
        self._menu("&Purchases", [
            ("&Suppliers", lambda: self.show_panel("vendors")),
            None,
            ("Purchase &Orders", lambda: self.show_panel("purchase_orders")),
            ("New Purchase O&rder…", lambda: self.new_doc("purchase_orders"), "purchases.post"),
            None,
            ("&Bills", lambda: self.show_panel("bills")),
            ("&Enter Bill…", lambda: self.new_doc("bills"), "Ctrl+B", "purchases.post"),
            ("&Pay Bills…", self.pay_bills, "purchases.post"),
            ("Bill Pa&yments", lambda: self.show_panel("bill_payments")),
            None,
            ("&Write Cheque…", self.write_cheque, "Ctrl+W", "purchases.post"),
            ("E&xpenses and Cheques", lambda: self.show_panel("expenses")),
            None,
            ("&Unpaid Bills", lambda: self.show_panel("unpaid_bills")),
            None,
            ("&Invoice a Supplier…", self.invoice_supplier, "invoices.post"),
            ("O&ffset Supplier Balances…", self.new_offset, "purchases.post"),
            ("Offse&ts", lambda: self.show_panel("offsets")),
        ])
        self._menu("&Banking", [
            ("Bank &Register", lambda: self.show_panel("register")),
            None,
            ("&Transfer Between Accounts…", self.bank_transfer, "banking.post"),
            ("Make &Deposit…", self.bank_deposit, "banking.post"),
            None,
            ("&Import Bank Statement…", self.import_statement, "banking.post"),
            ("&Match Bank Statement…", self.match_statement, "banking.post"),
            ("Re&concile…", self.reconcile, "banking.post"),
            None,
            ("Bank &Feeds", lambda: self.show_panel("bank_feeds")),
            ("Check Bank Feeds &Now", self.check_bank_feeds, "banking.post"),
        ])
        self._menu("&Inventory", [
            ("&Stock on Hand", lambda: self.show_panel("stock")),
            ("&Adjust Stock / Count…", self.adjust_stock, "inventory.adjust"),
            ("Stock A&djustments", lambda: self.show_panel("adjustments")),
            None,
            ("&Warehouses", lambda: self.show_panel("warehouses")),
            ("&Transfer Stock…", self.transfer_stock, "inventory.adjust"),
            ("Stock Trans&fers", lambda: self.show_panel("stock_transfers")),
            None,
            ("&Build Assemblies…", self.build_assemblies, "inventory.adjust"),
            ("Assembly B&uilds", lambda: self.show_panel("builds")),
            None,
            ("&Lots and Serial Numbers", lambda: self.show_panel("lots")),
            ("Print Barcode &Labels…", self.barcode_labels),
            ("&Costing Method…", self.costing_method, "settings.manage"),
            None,
            ("&Reorder List…", self.reorder_list),
        ])
        if can(self.api, "payroll.view"):
            self._menu("Pa&yroll", [
                ("&Employees", lambda: self.show_panel("employees")),
                ("&Timesheets", lambda: self.show_panel("timesheets")),
                None,
                ("&Pay Runs", lambda: self.show_panel("pay_runs")),
                ("&New Pay Run…", lambda: self.new_doc("pay_runs"), "payroll.run"),
                ("Pay &Statutory Deductions (S01)…" if self.country["code"] == "JM" else "Pay &Statutory Deductions…",
                 self.pay_statutory, "payroll.approve"),
                None,
                ("Pay &Calculator…", self.pay_calculator),
                ("Payroll Se&ttings and Rates…", self.payroll_settings),
            ])
        if can(self.api, "journal.view"):
            self._menu("&Accounting", [
                ("&Journal Entries", lambda: self.show_panel("journal")),
                ("&New Journal Entry…", self.new_journal_entry, "journal.post"),
                None,
                ("&Budgets", lambda: self.show_panel("budgets"), "reports.view"),
                ("&Fixed Assets", lambda: self.show_panel("fixed_assets"), "reports.view"),
                ("&Run Depreciation…", self.run_depreciation, "journal.post"),
                ("&Loans", lambda: self.show_panel("loans"), "reports.view"),
                None,
                ("Revalue &Foreign Currency…", self.revalue_currency, "journal.post"),
                None,
                ("&Mileage", lambda: self.show_panel("mileage")),
                ("&Intercompany", lambda: self.show_panel("intercompany")),
                None,
                (self._filing_label(), lambda: self.show_panel("tax_filing"), "reports.view"),
            ])
        rep = lambda key: (lambda: self.open_report(key))  # noqa: E731
        self._menu("&Reports", [
            ("Report &Centre", lambda: self.show_panel("report_centre"), "reports.view"),
            None,
            ("&Profit and Loss", rep("profit_and_loss"), "reports.view"),
            ("&Balance Sheet", rep("balance_sheet"), "reports.view"),
            ("Cash &Flow", rep("cash_flow"), "reports.view"),
            ("&General Ledger", rep("general_ledger"), "reports.view"),
            ("&Trial Balance", rep("trial_balance"), "reports.view"),
            None,
            ("Sales by &Customer", rep("sales_by_customer"), "reports.view"),
            ("Sales by &Item", rep("sales_by_item"), "reports.view"),
            ("Customer Balances by &Age", rep("ar_ageing"), "reports.view"),
            ("Customer &Statement…", self.customer_statement),
            ("&Open Invoices", self.open_invoices),
            None,
            ("Purchases by &Supplier", rep("purchases_by_vendor"), "reports.view"),
            ("&Unpaid Bills", lambda: self.show_panel("unpaid_bills")),
            None,
            ("Stock &Value", rep("stock_valuation"), "reports.view"),
            ("Stock &Movement", rep("stock_movement"), "reports.view"),
            ("Stock by &Warehouse", rep("stock_by_warehouse"), "reports.view"),
            ("Lots and Seria&l Numbers", rep("lots_and_serials"), "reports.view"),
            None,
            (_w("GCT Su&mmary"), rep("gct_summary"), "reports.view"),
            (_w("GCT &Detail"), rep("gct_detail"), "reports.view"),
            None,
            ("Payroll &Register", rep("payroll_register"), "payroll.view"),
            ("Statutory Deductions (S0&1)" if self.country["code"] == "JM" else "Monthly Statutory &Deductions",
             rep("s01_figures"), "payroll.view"),
            ("Employee &Year Totals (P24)", rep("employee_year_totals"), "payroll.view"),
            None,
            ("&Job Profitability", rep("job_profitability"), "reports.view"),
            ("Budget vs &Actual", rep("budget_vs_actual"), "reports.view"),
            ("Cash Flow &Forecast", rep("cash_flow_forecast"), "reports.view"),
            ("Fi&xed Asset Register", rep("fixed_asset_register"), "reports.view"),
            ("Loa&ns", rep("loans_summary"), "reports.view"),
            ("Foreign C&urrency Balances", rep("foreign_balances"), "reports.view"),
            ("E&xchange Gains and Losses", rep("exchange_gains"), "reports.view"),
            ("Intercompany Ba&lances", rep("intercompany_balances"), "reports.view"),
            ("Mileage by &Vehicle", rep("mileage_by_vehicle"), "reports.view"),
            ("Mileage by Cus&tomer", rep("mileage_by_customer"), "reports.view"),
            None,
            ("QuickBooks &Archive", lambda: self.show_panel("qb_archive"), "reports.view"),
        ])
        if can(self.api, "backup.create") or can(self.api, "users.manage") or can(self.api, "audit.view"):
            self._menu("&Company", [
                ("&Users", lambda: self.show_panel("users"), "users.manage"),
                ("&Audit Log", lambda: self.show_panel("audit"), "audit.view"),
                None,
                ("&Form Settings (logo)…", self.form_settings, "settings.manage"),
                ("&Custom Fields…", self.custom_fields, "settings.manage"),
                ("&Network Sharing…", self.network_sharing, "settings.manage"),
                ("&Email Settings…", self.email_settings, "settings.manage"),
                ("Countr&y and Tax Office…", self.company_country, "settings.manage"),
                ("&Industry Setup…", self.industry_setup, "settings.manage"),
                ("Add-on &Access…", self.addon_access, "settings.manage"),
                ("Email &Log", lambda: self.show_panel("email_log")),
                ("&Backup and Restore", lambda: self.show_panel("backup"), "backup.create"),
                ("Back &up now", self.backup_now, "backup.create"),
                None,
                ("Accountant's &Copy…", self.accountant_copy, "settings.manage"),
                ("&Open a Client's Accountant's Copy…", self.open_client_copy, "settings.manage"),
                None,
                *([("&Delete This Company…", self.delete_company, "settings.manage")]
                  if self.api.company_id != "main" else []),
            ])
        from PySide6.QtWidgets import QLineEdit

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search everything…  (Ctrl+F)")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMinimumWidth(260)
        self.search_box.returnPressed.connect(lambda: self.open_search(self.search_box.text()))
        self.menuBar().setCornerWidget(self.search_box)
        help_menu = self.menuBar().addMenu("&Help")
        guide = QAction("&User Guide", self)
        guide.setShortcut("F1")
        guide.triggered.connect(self.user_guide)
        help_menu.addAction(guide)
        help_menu.addSeparator()
        for label, handler in (("Check for &Updates…", self.check_updates), ("&Licence…", self.show_licence),
                               ("Save &Diagnostics…", self.save_diagnostics)):
            act = QAction(label, self)
            act.triggered.connect(handler)
            help_menu.addAction(act)
        help_menu.addSeparator()
        about = QAction(f"&About {APP_NAME}", self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

    # -- tabs -----------------------------------------------------------------
    def _factories(self):
        from client.ui.accounts import AccountsPanel, TaxCodesPanel
        from client.ui.audit_log import AuditLogPanel
        from client.ui.users import UsersPanel
        from client.ui.backup import BackupPanel
        from client.ui.customers import CustomersPanel
        from client.ui.estimate_form import EstimatesPanel
        from client.ui.invoice_form import InvoicesPanel
        from client.ui.items import ItemsPanel
        from client.ui.journal import JournalPanel
        from client.ui.open_invoices import OpenInvoicesPanel
        from client.ui.payment_form import PaymentsPanel
        from client.ui.trial_balance import TrialBalancePanel
        from client.ui.banking import RegisterPanel
        from client.ui.inventory import AdjustmentsPanel, StockPanel
        from client.ui.purchasing import (BillPaymentsPanel, BillsPanel, ExpensesPanel, PurchaseOrdersPanel,
                                          UnpaidBillsPanel, VendorsPanel)
        from client.ui.sales2 import (CreditNotesPanel, JobsPanel, PriceLevelsPanel, RecurringPanel,
                                      SalesOrdersPanel, SalesReceiptsPanel)

        return {
            "customers": ("Customers", lambda: CustomersPanel(self.api)),
            "items": ("Items", lambda: ItemsPanel(self.api)),
            "accounts": ("Chart of Accounts", lambda: AccountsPanel(self.api)),
            "tax_codes": (_w("GCT Codes"), lambda: TaxCodesPanel(self.api)),
            "estimates": ("Estimates", lambda: EstimatesPanel(self.api, open_invoice=self._invoice_made,
                                                              open_order=self._order_made)),
            "sales_orders": ("Sales Orders", lambda: SalesOrdersPanel(self.api, open_invoice=self._invoice_made)),
            "sales_receipts": ("Sales Receipts", lambda: SalesReceiptsPanel(self.api)),
            "credit_notes": ("Credit Notes", lambda: CreditNotesPanel(self.api)),
            "recurring": ("Recurring", lambda: RecurringPanel(self.api)),
            "jobs": ("Jobs", lambda: JobsPanel(self.api)),
            "vendors": ("Suppliers", lambda: VendorsPanel(self.api)),
            "purchase_orders": ("Purchase Orders", lambda: PurchaseOrdersPanel(self.api)),
            "bills": ("Bills", lambda: BillsPanel(self.api)),
            "bill_payments": ("Bill Payments", lambda: BillPaymentsPanel(self.api)),
            "expenses": ("Expenses", lambda: ExpensesPanel(self.api)),
            "unpaid_bills": ("Unpaid Bills", lambda: UnpaidBillsPanel(self.api)),
            "register": ("Bank Register", lambda: RegisterPanel(self.api)),
            "stock": ("Stock on Hand", lambda: StockPanel(self.api)),
            "fixed_assets": ("Fixed Assets", lambda: __import__("client.ui.assets", fromlist=["x"]).FixedAssetsPanel(self.api)),
            "loans": ("Loans", lambda: __import__("client.ui.assets", fromlist=["x"]).LoansPanel(self.api)),
            "vendor_types": ("Supplier Types", lambda: __import__("client.ui.suppliers", fromlist=["x"]).VendorTypesPanel(self.api)),
            "offsets": ("Offsets", lambda: __import__("client.ui.suppliers", fromlist=["x"]).OffsetsPanel(self.api)),
            "bank_feeds": ("Bank Feeds", lambda: __import__("client.ui.online", fromlist=["x"]).BankFeedsPanel(self.api)),
            "tax_filing": ("Tax Filing", lambda: __import__("client.ui.online", fromlist=["x"]).TaxFilingPanel(self.api)),
            "email_log": ("Email Log", lambda: __import__("client.ui.online", fromlist=["x"]).EmailLogPanel(self.api)),
            "vehicles": ("Vehicles", lambda: __import__("client.ui.extras", fromlist=["x"]).VehiclesPanel(self.api)),
            "mileage": ("Mileage", lambda: __import__("client.ui.extras", fromlist=["x"]).MileagePanel(self.api)),
            "intercompany": ("Intercompany",
                             lambda: __import__("client.ui.extras", fromlist=["x"]).IntercompanyPanel(self.api)),
            "warehouses": ("Warehouses", lambda: __import__("client.ui.inventory2", fromlist=["x"]).WarehousesPanel(self.api)),
            "stock_transfers": ("Stock Transfers",
                                lambda: __import__("client.ui.inventory2", fromlist=["x"]).TransfersPanel(self.api)),
            "builds": ("Assembly Builds", lambda: __import__("client.ui.inventory2", fromlist=["x"]).BuildsPanel(self.api)),
            "lots": ("Lots and Serial Numbers", lambda: __import__("client.ui.inventory2", fromlist=["x"]).LotsPanel(self.api)),
            "budgets": ("Budgets", lambda: __import__("client.ui.planning", fromlist=["x"]).BudgetsPanel(self.api)),
            "qb_archive": ("QuickBooks Archive", lambda: __import__("client.ui.migration", fromlist=["x"]).ArchivePanel(self.api)),
            "employees": ("Employees", lambda: __import__("client.ui.payroll", fromlist=["x"]).EmployeesPanel(self.api)),
            "timesheets": ("Timesheets", lambda: __import__("client.ui.payroll", fromlist=["x"]).TimesheetsPanel(self.api)),
            "pay_runs": ("Pay Runs", lambda: __import__("client.ui.payroll", fromlist=["x"]).PayRunsPanel(self.api)),
            "report_centre": ("Reports", lambda: __import__("client.ui.reports", fromlist=["x"]).ReportCentre(
                self.api, self.open_report)),
            "adjustments": ("Stock Adjustments", lambda: AdjustmentsPanel(self.api)),
            "price_levels": ("Price Levels", lambda: PriceLevelsPanel(self.api)),
            "invoices": ("Invoices", lambda: InvoicesPanel(self.api)),
            "payments": ("Payments", lambda: PaymentsPanel(self.api)),
            "open_invoices": ("Open Invoices", lambda: OpenInvoicesPanel(self.api)),
            "journal": ("Journal", lambda: JournalPanel(self.api)),
            "trial_balance": ("Trial Balance", lambda: TrialBalancePanel(self.api)),
            "backup": ("Backup", lambda: BackupPanel(self.api)),
            "users": ("Users", lambda: UsersPanel(self.api)),
            "audit": ("Audit Log", lambda: AuditLogPanel(self.api)),
        }

    def show_panel(self, key: str) -> QWidget:
        panel = self.panels.get(key)
        if panel is None or self.tabs.indexOf(panel) < 0:
            title, factory = self._factories()[key]
            panel = factory()
            panel.setObjectName(f"panel_{key}")
            self.panels[key] = panel
            self.tabs.addTab(panel, title)
        self.tabs.setCurrentWidget(panel)
        return panel

    def _close_tab(self, index: int) -> None:
        if index == 0:
            return
        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        widget.deleteLater()

    def _tab_shown(self, index: int) -> None:
        widget = self.tabs.widget(index)
        if hasattr(widget, "refresh") and index > 0:
            widget.refresh()  # show changes made from other tabs

    def _refresh_open(self, *keys: str) -> None:
        for key in keys:
            panel = self.panels.get(key)
            if panel is not None and self.tabs.indexOf(panel) >= 0:
                panel.refresh()

    # -- actions --------------------------------------------------------------
    def import_pdf(self) -> None:
        from client.ui.pdf_import import import_quote_pdf

        if import_quote_pdf(self, self.api):
            self.show_panel("estimates").refresh()

    def new_estimate(self) -> None:
        from client.ui.estimate_form import EstimateDialog

        if EstimateDialog(self.api, None, self).exec():
            self.show_panel("estimates").refresh()

    def new_invoice(self) -> None:
        self.show_panel("invoices").on_new()

    def _invoice_made(self, invoice: dict) -> None:
        panel = self.show_panel("invoices")
        panel.refresh()
        panel.open(invoice["id"])

    # -- reports and tools ---------------------------------------------------------------
    def open_report(self, key: str, params: dict | None = None) -> None:
        from client.ui.reports import ReportView

        if not hasattr(self, "_report_defs"):
            self._report_defs = {r["key"]: r for r in self.api.get("/api/reports")}
        d = self._report_defs[key]
        tab_key = (f"report:{key}:{(params or {}).get('account_id', '')}:{(params or {}).get('job_id', '')}:"
                   f"{(params or {}).get('loan_id', '')}")
        panel = self.panels.get(tab_key)
        if panel is not None and self.tabs.indexOf(panel) >= 0 and params is None:
            self.tabs.setCurrentWidget(panel)
            return
        if panel is not None and self.tabs.indexOf(panel) >= 0:
            self.tabs.removeTab(self.tabs.indexOf(panel))
        panel = ReportView(self.api, d, params, open_report=self.open_report)
        panel.refresh = panel.run
        panel.setObjectName(f"panel_{tab_key}")
        self.panels[tab_key] = panel
        title = d["title"]
        if params and params.get("account_id"):
            acc = next((a for a in self.api.get("/api/accounts") if a["id"] == params["account_id"]), None)
            if acc:
                title = f"Ledger: {acc['code']} {acc['name']}"
        if params and params.get("job_id") and key == "job_detail":
            job = next((j for j in self.api.get("/api/jobs") if j["id"] == params["job_id"]), None)
            if job:
                title = f"Job: {job['name']}"
        self.tabs.addTab(panel, title)
        self.tabs.setCurrentWidget(panel)

    def pay_statutory(self) -> None:
        from client.ui.payroll import StatutoryPaymentDialog

        StatutoryPaymentDialog(self.api, self).exec()

    def pay_calculator(self) -> None:
        from client.ui.payroll import PayCalculatorDialog

        PayCalculatorDialog(self.api, self).exec()

    def payroll_settings(self) -> None:
        from client.ui.payroll import PayrollSettingsDialog

        PayrollSettingsDialog(self.api, self).exec()

    def open_search(self, text: str = "") -> None:
        from client.ui.search import SearchDialog

        SearchDialog(self.api, text or "", self).exec()

    def import_lists(self) -> None:
        from client.ui.list_import import ImportDialog

        if ImportDialog(self.api, self).exec():
            self._refresh_open("customers", "vendors", "items")

    def form_settings(self) -> None:
        from client.ui.form_settings import FormSettingsDialog

        FormSettingsDialog(self.api, self).exec()

    def custom_fields(self) -> None:
        from client.ui.custom_fields import CustomFieldsDialog

        CustomFieldsDialog(self.api, self).exec()

    # -- inventory -------------------------------------------------------------------------
    def check_reorder(self) -> None:
        """Low-stock alert in the status bar."""
        try:
            low = self.api.get("/api/inventory/reorder")
        except Exception:  # noqa: BLE001 - the alert is a nicety, never a blocker
            low = []
        self.reorder_label.setText(f"<a href='#' style='color:{RED}'>{len(low)} item(s) need reordering</a>"
                                   if low else "")

    def adjust_stock(self) -> None:
        from client.ui.inventory import AdjustmentDialog

        if AdjustmentDialog(self.api, self).exec():
            self._refresh_open("stock", "adjustments")
            self.check_reorder()

    def reorder_list(self) -> None:
        from client.ui.inventory import ReorderDialog

        if ReorderDialog(self.api, self).exec():
            self._refresh_open("purchase_orders", "stock")
        self.check_reorder()

    # -- purchases and banking ------------------------------------------------------------
    def new_doc(self, key: str) -> None:
        self.show_panel(key).on_new()

    def pay_bills(self) -> None:
        from client.ui.purchasing import PayBillsDialog

        if PayBillsDialog(self.api, parent=self).exec():
            self._refresh_open("bills", "bill_payments", "vendors", "unpaid_bills", "register")

    def write_cheque(self) -> None:
        from client.ui.purchasing import ExpenseDialog

        dlg = ExpenseDialog(self.api, None, self, cheque=True)
        dlg.exec()
        if dlg.changed:
            self._refresh_open("expenses", "register")

    def _bank_account(self):
        panel = self.panels.get("register")
        return panel.account.currentData() if panel is not None and self.tabs.indexOf(panel) >= 0 else None

    def bank_transfer(self) -> None:
        from client.ui.banking import TransferDialog

        if TransferDialog(self.api, self._bank_account(), self).exec():
            self._refresh_open("register")

    def bank_deposit(self) -> None:
        from client.ui.banking import DepositDialog

        if DepositDialog(self.api, self._bank_account(), self).exec():
            self._refresh_open("register")

    def import_statement(self) -> None:
        from client.ui.banking import import_statement_file, StatementLinesDialog
        from PySide6.QtWidgets import QInputDialog

        accounts = self.api.get("/api/banking/accounts")
        labels = [f"{a['code']}  {a['name']}" for a in accounts]
        current = next((i for i, a in enumerate(accounts) if a["id"] == self._bank_account()), 0)
        choice, ok = QInputDialog.getItem(self, "Import bank statement", "Which account is the statement for?",
                                          labels, current, False)
        if not ok:
            return
        account_id = accounts[labels.index(choice)]["id"]
        if import_statement_file(self, self.api, account_id):
            StatementLinesDialog(self.api, account_id, self).exec()
            self._refresh_open("register")

    def match_statement(self) -> None:
        from client.ui.banking import StatementLinesDialog

        StatementLinesDialog(self.api, self._bank_account(), self).exec()
        self._refresh_open("register")

    def reconcile(self) -> None:
        from client.ui.banking import start_reconciliation

        start_reconciliation(self, self.api, self._bank_account())
        self._refresh_open("register")

    def _order_made(self, order: dict) -> None:
        self.show_panel("sales_orders").refresh()

    def new_sales_receipt(self) -> None:
        panel = self.show_panel("sales_receipts")
        panel.on_new()

    def customer_credits(self) -> None:
        from client.ui.sales2 import CustomerCreditsDialog

        dlg = CustomerCreditsDialog(self.api, parent=self)
        dlg.exec()
        if dlg.changed:
            self._refresh_open("invoices", "customers", "open_invoices", "payments")

    def customer_statement(self) -> None:
        from client.ui.sales2 import StatementDialog

        StatementDialog(self.api, parent=self).exec()

    def receive_payment(self) -> None:
        from client.ui.payment_form import ReceivePaymentDialog

        if ReceivePaymentDialog(self.api, parent=self).exec():
            self._refresh_open("invoices", "payments", "open_invoices", "customers")

    def open_invoices(self) -> None:
        self.show_panel("open_invoices")

    def new_journal_entry(self) -> None:
        from client.ui.journal import JournalEntryDialog

        if JournalEntryDialog(self.api, self).exec():
            self.show_panel("journal").refresh()

    def network_sharing(self) -> None:
        from client.ui.network import NetworkSharingDialog

        NetworkSharingDialog(self.api, self).exec()

    def new_company(self) -> None:
        from client.ui.companies import NewCompanyDialog, remember_company

        dlg = NewCompanyDialog(self.api, self)
        if dlg.exec() and dlg.created:
            if QMessageBox.question(self, "Company created",
                                    f"{dlg.created['name']} has been created.\n\nSwitch to it now?",
                                    QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
                remember_company(dlg.created["id"])
                self.log_out()

    def delete_company(self) -> None:
        from client.ui.companies import delete_current_company

        if delete_current_company(self, self.api):
            self.api.token = None  # the company's sessions went with it
            self.log_out()

    def backup_now(self) -> None:
        self.show_panel("backup").on_new()

    # -- status ---------------------------------------------------------------
    def _check_server(self) -> None:
        try:
            self.api.health()
            self.server_label.setText("Server: connected")
            self.server_label.setStyleSheet(f"color: {GREEN};")
            if hasattr(self, "reorder_label"):
                self.check_reorder()
        except ApiError as exc:
            self.server_label.setText("Server: not reachable")
            self.server_label.setStyleSheet(f"color: {RED};")
            self.server_label.setToolTip(exc.message)

    def transfer_stock(self) -> None:
        from client.ui.inventory2 import TransferDialog

        TransferDialog(self.api, None, self).exec()

    def build_assemblies(self) -> None:
        from client.ui.inventory2 import BuildDialog

        BuildDialog(self.api, None, self).exec()

    def barcode_labels(self) -> None:
        from client.ui.inventory2 import LabelsDialog

        LabelsDialog(self.api, [], self).exec()

    def costing_method(self) -> None:
        from client.ui.inventory2 import CostingDialog

        CostingDialog(self.api, self).exec()

    def accountant_copy(self) -> None:
        from client.ui.extras import AccountantCopyDialog, banner_text, copy_status

        AccountantCopyDialog(self.api, self).exec()
        self.copy_label.setText(banner_text(copy_status(self.api)))

    def open_client_copy(self) -> None:
        from client.ui.companies import remember_company
        from client.ui.extras import open_client_copy

        made = open_client_copy(self, self.api)
        if made and QMessageBox.question(
                self, "Accountant's copy opened",
                f"Opened as a company of its own: {made['name']}.\n\nLog in with your usual username and password. "
                "Switch to it now?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            remember_company(made["id"])
            self.log_out()

    def invoice_supplier(self) -> None:
        from client.ui.suppliers import invoice_supplier

        invoice_supplier(self, self.api)

    def new_offset(self) -> None:
        from client.ui.suppliers import ChooseSupplierDialog, OffsetDialog

        pick = ChooseSupplierDialog(self.api, self)
        pick.setWindowTitle("Offset - choose the supplier")
        if pick.exec():
            OffsetDialog(self.api, pick.vendor_id, self).exec()

    def currencies(self) -> None:
        from client.ui.currency import CurrenciesDialog

        CurrenciesDialog(self.api, self).exec()

    def revalue_currency(self) -> None:
        from client.ui.currency import RevaluationDialog

        RevaluationDialog(self.api, self).exec()

    def run_depreciation(self) -> None:
        from client.ui.assets import RunDepreciationDialog

        RunDepreciationDialog(self.api, self).exec()

    def import_quickbooks(self) -> None:
        from client.ui.migration import ImportWizard

        dlg = ImportWizard(self.api, self)
        dlg.exec()
        if dlg.finished_import:
            self.show_panel("qb_archive")

    def user_guide(self) -> None:
        from client.ui.help import show_help

        show_help(self)

    def _about(self) -> None:
        from client.ui.updates import AboutDialog

        AboutDialog(self.api, APP_NAME, QIcon(str(ICON_PATH)), self).exec()

    # -- licence and updates (stage 13) ----------------------------------------------
    def show_licence(self) -> None:
        from client.ui.licence import LicenceDialog

        LicenceDialog(self.api, self).exec()
        self.check_licence()

    def check_licence(self) -> None:
        try:
            st = self.api.get("/api/licence")
        except ApiError:
            return
        self.reminder_bar.show_reminder(st.get("reminder"))

    def check_updates(self) -> None:
        from client.ui.updates import UpdateDialog

        UpdateDialog(self, release=getattr(self, "update_found", None)).exec()

    def _update_found(self, release) -> None:
        self.update_found = release
        self.update_label.setText(f"<a href='update'>Update {release.version} available</a>")
        self.update_label.show()

    def save_diagnostics(self) -> None:
        from client.ui.updates import save_diagnostics_dialog

        save_diagnostics_dialog(self.api, self)

    def open_preferences(self):
        from client.ui.preferences import PreferencesDialog

        PreferencesDialog(self).exec()

    def log_out(self) -> None:
        self.api.logout()
        self._timer.stop()
        self._logging_out = True
        self.close()
        self.logged_out.emit()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._timer.stop()
        super().closeEvent(event)
        if not getattr(self, "_logging_out", False):
            self.api.logout()
            self.closed.emit()
