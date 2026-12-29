"""Database tables. Every module that defines tables is imported here so that
Base.metadata knows about all of them."""

from server.models.base import Base  # noqa: F401
from server.models.core import AppSetting, AuditEntry, Company, Session, User  # noqa: F401
from server.models.ledger import (  # noqa: F401
    Account,
    JournalEntry,
    JournalLine,
    Sequence,
    TaxCode,
    TaxRate,
)
from server.models.lists import Customer, Item  # noqa: F401
from server.models.estimates import Estimate, EstimateLine  # noqa: F401
from server.models.sales import Invoice, InvoiceLine, Payment, PaymentAllocation  # noqa: F401
from server.models.sales2 import (  # noqa: F401
    CreditApplication,
    CreditNote,
    CreditNoteLine,
    Job,
    PriceLevel,
    PriceLevelItem,
    RecurringInvoice,
    Refund,
    SalesOrder,
    SalesOrderLine,
    SalesReceipt,
    SalesReceiptLine,
)
from server.models.purchasing import (  # noqa: F401
    Bill,
    BillLine,
    BillPayment,
    BillPaymentAllocation,
    Expense,
    ExpenseLine,
    PurchaseOrder,
    PurchaseOrderLine,
    Vendor,
    VendorType,
    Offset,
    OffsetLine,
)
from server.models.tools import Attachment, CustomField  # noqa: F401
from server.models.payroll import (  # noqa: F401
    Employee,
    PayrollRate,
    PayRun,
    PayRunLine,
    StatutoryPayment,
    TimesheetEntry,
)
from server.models.inventory import InventoryAdjustment, InventoryAdjustmentLine, StockMove  # noqa: F401
from server.models.banking import (  # noqa: F401
    BankDeposit,
    BankDepositLine,
    BankTransfer,
    Reconciliation,
    StatementImport,
    StatementLine,
)
from server.models.migration import (  # noqa: F401
    MigrationFile,
    MigrationRecord,
    MigrationSession,
    QbArchiveEntry,
    QbArchiveLine,
)
from server.models.planning import Budget, BudgetLine  # noqa: F401
from server.models.assets import DepreciationLine, DepreciationRun, FixedAsset, Loan, LoanPayment  # noqa: F401
from server.models.currency import Currency, ExchangeRate, Revaluation  # noqa: F401
from server.models.extras import IntercompanyEntry, MileageRate, MileageTrip, Vehicle  # noqa: F401
from server.models.inventory2 import (AssemblyBuild, CostLayer, CostLayerUse, ItemComponent, ItemUnit, StockLot,  # noqa: F401
                                       StockMoveLot, StockTransfer, StockTransferLine, Warehouse)
from server.models.online import BankFeed, BankFeedFile, EmailLog, TaxFiling  # noqa: F401
from server.models.addons import ApiKey, WebhookDelivery, WebhookEndpoint  # noqa: F401
