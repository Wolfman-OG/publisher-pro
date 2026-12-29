"""Data formats exchanged between the client and the server."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
MIN_PASSWORD_LENGTH = 8


def normalise_username(value: str) -> str:
    value = (value or "").strip().lower()
    if not USERNAME_RE.match(value):
        raise ValueError(
            "Username must be 2-32 characters: letters, numbers, dot, dash or underscore"
        )
    return value


def check_password_strength(value: str) -> str:
    if len(value or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if value.strip() != value:
        raise ValueError("Password must not start or end with a space")
    if not (re.search(r"[A-Za-z]", value) and re.search(r"\d", value)):
        raise ValueError("Password must contain at least one letter and one number")
    return value


def normalise_trn(v: Optional[str]) -> Optional[str]:
    """Jamaican TRN: 9 digits, shown as 123-456-789. Empty means none."""
    if v is None or not v.strip():
        return None
    digits = re.sub(r"[\s-]", "", v)
    if not re.fullmatch(r"\d{9}", digits):
        raise ValueError("TRN must be 9 digits")
    return f"{digits[0:3]}-{digits[3:6]}-{digits[6:9]}"


class HealthOut(BaseModel):
    status: str
    version: str
    database: str


class SetupStatusOut(BaseModel):
    needs_setup: bool


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    trn: Optional[str] = Field(default=None, max_length=20)
    address: Optional[str] = Field(default=None, max_length=500)
    phone: Optional[str] = Field(default=None, max_length=50)
    email: Optional[str] = Field(default=None, max_length=200)
    currency: str = Field(default="JMD", min_length=3, max_length=3)
    country: str = Field(default="JM", min_length=2, max_length=2)
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12)
    industry: Optional[str] = Field(default=None, max_length=30)   # Stage 15c: an industry setup to add
    industry_examples: bool = True                                 # ... with its example items

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Company name is required")
        return v

    @field_validator("trn")
    @classmethod
    def _check_trn(cls, v: Optional[str]) -> Optional[str]:
        return normalise_trn(v)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, v: str) -> str:
        return v.upper()


class AdminIn(BaseModel):
    username: str
    full_name: str = Field(min_length=1, max_length=200)
    password: str

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        return normalise_username(v)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_strength(v)


class SetupIn(BaseModel):
    company: CompanyIn
    admin: AdminIn


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    trn: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    currency: str
    country: str = "JM"
    fiscal_year_start_month: int
    industry: Optional[str] = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    full_name: str
    is_admin: bool
    role: str = "admin"
    is_active: bool = True
    must_change_password: bool = False
    permissions: list = []
    last_login_at: Optional[datetime] = None


class LoginIn(BaseModel):
    username: str
    password: str


class LoginOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut
    company: CompanyOut


class MeOut(BaseModel):
    user: UserOut
    company: CompanyOut


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_strength(v)


class ErrorOut(BaseModel):
    detail: str


# ---------------------------------------------------------------------------
# Stage 2: ledger and lists. Money travels as strings ("1234.50") to keep cents exact.
# ---------------------------------------------------------------------------
from datetime import date as _date  # noqa: E402
from decimal import Decimal  # noqa: E402
from typing import List, Literal  # noqa: E402

AccountType = Literal["asset", "liability", "equity", "income", "expense"]


class AccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    type: AccountType
    subtype: str = Field(min_length=1, max_length=40)
    description: Optional[str] = None
    currency: Optional[str] = Field(default=None, max_length=3)
    is_active: bool = True

    @field_validator("code", "name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Required")
        return v


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    type: str
    subtype: str
    system_key: Optional[str] = None
    description: Optional[str] = None
    currency: Optional[str] = None
    is_active: bool
    balance: Optional[Decimal] = None


class TaxRateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    effective_from: _date
    rate: Decimal


class TaxCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["taxable", "zero", "exempt"]
    rate: Decimal = Decimal("0")
    effective_from: _date = _date(2000, 1, 1)


class TaxCodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    kind: str
    is_active: bool
    current_rate: Optional[Decimal] = None
    rates: List[TaxRateOut] = []


class TaxRateIn(BaseModel):
    effective_from: _date
    rate: Decimal


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    trn: Optional[str] = None
    terms_days: int = Field(default=30, ge=0, le=365)
    tax_code_id: Optional[int] = None
    price_level_id: Optional[int] = None
    currency: Optional[str] = Field(default=None, max_length=3)
    notes: Optional[str] = None
    custom: dict = {}
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Customer name is required")
        return v

    @field_validator("trn")
    @classmethod
    def _trn(cls, v: Optional[str]) -> Optional[str]:
        return normalise_trn(v)


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    trn: Optional[str] = None
    terms_days: int
    tax_code_id: Optional[int] = None
    price_level_id: Optional[int] = None
    currency: Optional[str] = None
    notes: Optional[str] = None
    is_active: bool
    custom: dict = {}
    balance: Optional[Decimal] = None
    foreign_balance: Optional[Decimal] = None


class ItemUnitIn(BaseModel):
    id: Optional[int] = None
    name: str = Field(min_length=1, max_length=30)
    factor: Decimal = Field(gt=0)
    barcode: Optional[str] = Field(default=None, max_length=60)
    price: Optional[Decimal] = Field(default=None, ge=0)
    cost: Optional[Decimal] = Field(default=None, ge=0)


class ComponentIn(BaseModel):
    component_id: int
    quantity: Decimal = Field(gt=0)


class ItemIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["service", "product", "assembly"] = "product"
    unit: str = Field(default="each", min_length=1, max_length=20)
    price: Decimal = Field(default=Decimal("0"), ge=0)
    income_account_id: Optional[int] = None
    tax_code_id: Optional[int] = None
    cost: Decimal = Field(default=Decimal("0"), ge=0)
    expense_account_id: Optional[int] = None
    track_stock: bool = False
    asset_account_id: Optional[int] = None
    reorder_point: Optional[Decimal] = Field(default=None, ge=0)
    reorder_qty: Optional[Decimal] = Field(default=None, gt=0)
    preferred_vendor_id: Optional[int] = None
    barcode: Optional[str] = Field(default=None, max_length=60)
    tracking: Literal["none", "lot", "serial"] = "none"
    units: Optional[List[ItemUnitIn]] = None  # None: leave them as they are
    components: Optional[List[ComponentIn]] = None  # assemblies: what one is made of
    custom: dict = {}
    is_active: bool = True

    @field_validator("code", "name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Required")
        return v


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    kind: str
    unit: str
    price: Decimal
    income_account_id: int
    tax_code_id: int
    cost: Decimal = Decimal("0")
    expense_account_id: Optional[int] = None
    track_stock: bool = False
    asset_account_id: Optional[int] = None
    reorder_point: Optional[Decimal] = None
    reorder_qty: Optional[Decimal] = None
    preferred_vendor_id: Optional[int] = None
    quantity_on_hand: Decimal = Decimal("0")
    stock_value: Decimal = Decimal("0")
    average_cost: Decimal = Decimal("0")
    barcode: Optional[str] = None
    tracking: str = "none"
    units: list = []
    components: list = []
    custom: dict = {}
    is_active: bool


class JournalLineIn(BaseModel):
    account_id: int
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    description: Optional[str] = None
    customer_id: Optional[int] = None
    job_id: Optional[int] = None


class JournalEntryIn(BaseModel):
    entry_date: _date
    memo: Optional[str] = None
    lines: List[JournalLineIn]


class JournalLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    account_id: int
    account_code: str = ""
    account_name: str = ""
    debit: Decimal
    credit: Decimal
    description: Optional[str] = None
    customer_id: Optional[int] = None
    job_id: Optional[int] = None


class JournalEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: str
    entry_date: _date
    memo: Optional[str] = None
    source_type: str
    source_id: Optional[int] = None
    status: str
    reverses_id: Optional[int] = None
    reversed_by: Optional[str] = None
    void_reason: Optional[str] = None
    total: Decimal = Decimal("0")
    lines: List[JournalLineOut] = []


class VoidIn(BaseModel):
    reason: str = ""


class ReverseIn(BaseModel):
    reverse_date: _date
    memo: Optional[str] = None


class TrialBalanceRow(BaseModel):
    account_id: int
    code: str
    name: str
    type: str
    debit: Decimal
    credit: Decimal


class TrialBalanceOut(BaseModel):
    as_of: _date
    rows: List[TrialBalanceRow]
    total_debit: Decimal
    total_credit: Decimal


# ---------------------------------------------------------------------------
# Stage 3: PDF import and estimates
# ---------------------------------------------------------------------------

class DocLineIn(BaseModel):
    item_id: Optional[int] = None
    description: str = Field(min_length=1)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    tax_code_id: Optional[int] = None
    unit_id: Optional[int] = None  # another unit of the item (a box of 12); quantity and price are per that unit
    lots: Optional[str] = Field(default=None, max_length=4000)  # lot or serial numbers (tracked items)


class DocLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    item_id: Optional[int] = None
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_code_id: int
    tax_rate: Decimal
    amount: Decimal
    tax_amount: Decimal
    unit_id: Optional[int] = None
    unit_factor: Decimal = Decimal("1")


class EstimateIn(BaseModel):
    customer_id: int
    job_id: Optional[int] = None
    estimate_date: _date
    expiry_date: Optional[_date] = None
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    source_filename: Optional[str] = None
    lines: List[DocLineIn] = Field(min_length=1)
    # From an imported PDF: the subtotal printed on it, checked against the lines.
    expected_subtotal: Optional[Decimal] = None


class EstimateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: str
    customer_id: int
    customer_name: str = ""
    job_id: Optional[int] = None
    estimate_date: _date
    expiry_date: Optional[_date] = None
    status: str
    reference: Optional[str] = None
    memo: Optional[str] = None
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    source_filename: Optional[str] = None
    invoice_id: Optional[int] = None
    lines: List[DocLineOut] = []


class StatusIn(BaseModel):
    status: str


class PdfIn(BaseModel):
    filename: str = "quote.pdf"
    content_base64: str


class MatchOut(BaseModel):
    id: Optional[int] = None
    label: str = ""
    score: float = 0
    reason: str = "none"


class ExtractedLineOut(BaseModel):
    code: Optional[str] = None
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    match: MatchOut
    candidates: List[MatchOut] = []


class ExtractOut(BaseModel):
    filename: str
    layout: str
    quote_number: Optional[str] = None
    quote_date: Optional[_date] = None
    customer_name: Optional[str] = None
    customer_match: MatchOut
    lines: List[ExtractedLineOut]
    subtotal: Optional[Decimal] = None
    tax: Optional[Decimal] = None
    total: Optional[Decimal] = None
    lines_total: Decimal
    warnings: List[str] = []


# ---------------------------------------------------------------------------
# Stage 4: invoices, payments, backups
# ---------------------------------------------------------------------------

class InvoiceIn(BaseModel):
    customer_id: int
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    job_id: Optional[int] = None
    invoice_date: _date
    due_date: Optional[_date] = None
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)  # foreign currency: home per 1 unit
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    lines: List[DocLineIn] = Field(min_length=1)


class InvoiceFromEstimateIn(BaseModel):
    invoice_date: Optional[_date] = None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: str
    customer_id: int
    customer_name: str = ""
    invoice_date: _date
    due_date: _date
    status: str
    estimate_id: Optional[int] = None
    estimate_number: Optional[str] = None
    job_name: Optional[str] = None
    sales_order_id: Optional[int] = None
    job_id: Optional[int] = None
    reference: Optional[str] = None
    memo: Optional[str] = None
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    amount_paid: Decimal
    balance: Decimal
    currency: Optional[str] = None
    exchange_rate: Decimal = Decimal("1")
    home_total: Optional[Decimal] = None
    home_balance: Optional[Decimal] = None
    days_overdue: int = 0
    journal_entry_id: Optional[int] = None
    journal_number: Optional[str] = None
    lines: List[DocLineOut] = []
    payments: List["PaymentRef"] = []


class PaymentRef(BaseModel):
    payment_id: int
    number: str
    payment_date: _date
    amount: Decimal


class AllocationIn(BaseModel):
    invoice_id: int
    amount: Decimal = Field(gt=0)


class PaymentIn(BaseModel):
    customer_id: int
    payment_date: _date
    amount: Decimal = Field(gt=0)
    method: Literal["cash", "cheque", "bank_transfer", "card", "other"]
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)  # foreign currency: home per 1 unit
    deposit_account_id: Optional[int] = None
    allocations: List[AllocationIn] = []  # any amount not applied stays as a customer credit


class AllocationOut(BaseModel):
    invoice_id: int
    invoice_number: str
    amount: Decimal


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: str
    customer_id: int
    customer_name: str = ""
    payment_date: _date
    amount: Decimal
    method: str
    reference: Optional[str] = None
    memo: Optional[str] = None
    deposit_account_id: int
    currency: Optional[str] = None
    exchange_rate: Decimal = Decimal("1")
    status: str
    journal_entry_id: Optional[int] = None
    allocations: List[AllocationOut] = []


class BackupOut(BaseModel):
    name: str
    size: int
    created_at: datetime
    kind: str


class BackupUploadIn(BaseModel):
    filename: str
    content_base64: str


InvoiceOut.model_rebuild()


# ---------------------------------------------------------------------------
# Stage 6a: users, audit log, settings
# ---------------------------------------------------------------------------
Role = Literal["admin", "accountant", "sales", "viewer"]


class UserCreateIn(BaseModel):
    username: str
    full_name: str = Field(min_length=1, max_length=200)
    role: Role
    password: str

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        return normalise_username(v)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_strength(v)


class UserUpdateIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    role: Role
    is_active: bool = True


class PasswordResetIn(BaseModel):
    password: str

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_strength(v)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    username: Optional[str] = None
    action: str
    entity: str
    entity_id: Optional[int] = None
    summary: str
    details: Optional[dict] = None


class BackupScheduleIn(BaseModel):
    enabled: bool = True
    time: str = Field(default="18:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    keep: int = Field(default=14, ge=1, le=365)


class BackupScheduleOut(BackupScheduleIn):
    last_run: Optional[datetime] = None
    last_result: Optional[str] = None
    next_run: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Stage 7: sales completion
# ---------------------------------------------------------------------------

class JobIn(BaseModel):
    customer_id: int
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    status: Literal["active", "closed"] = "active"
    estimated_income: Decimal = Field(default=Decimal("0"), ge=0)
    estimated_cost: Decimal = Field(default=Decimal("0"), ge=0)
    start_date: Optional[_date] = None
    end_date: Optional[_date] = None


class SalesOrderIn(BaseModel):
    customer_id: int
    job_id: Optional[int] = None
    order_date: _date
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    lines: List[DocLineIn] = Field(min_length=1)


class SourceLineQty(BaseModel):
    line_id: int
    quantity: Decimal = Field(ge=0)
    lots: Optional[str] = Field(default=None, max_length=4000)


class InvoiceFromSourceIn(BaseModel):
    source_type: Literal["estimate", "sales_order"]
    source_id: int
    invoice_date: Optional[_date] = None
    lines: Optional[List[SourceLineQty]] = None   # quantity per line, or
    percent: Optional[Decimal] = None             # a percentage of every line, or neither: all that's left


class SalesReceiptIn(BaseModel):
    customer_id: int
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    job_id: Optional[int] = None
    receipt_date: _date
    method: Literal["cash", "cheque", "bank_transfer", "card", "other"]
    deposit_account_id: Optional[int] = None
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    lines: List[DocLineIn] = Field(min_length=1)


class CreditNoteIn(BaseModel):
    customer_id: int
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    credit_date: _date
    invoice_id: Optional[int] = None
    apply_to_invoice: bool = True
    restock: bool = True  # returned items on the credit note go back into stock
    memo: Optional[str] = None
    lines: List[DocLineIn] = Field(min_length=1)


class ApplyCreditIn(BaseModel):
    source_type: Literal["payment", "credit_note"]
    source_id: int
    invoice_id: int
    amount: Decimal = Field(gt=0)
    applied_date: Optional[_date] = None


class RefundIn(BaseModel):
    customer_id: int
    source_type: Literal["payment", "credit_note"]
    source_id: int
    amount: Decimal = Field(gt=0)
    refund_date: _date
    method: Literal["cash", "cheque", "bank_transfer", "card", "other"]
    account_id: Optional[int] = None
    reference: Optional[str] = Field(default=None, max_length=60)


class PriceLevelItemIn(BaseModel):
    item_id: int
    price: Decimal = Field(ge=0)


class PriceLevelIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    percent: Decimal = Field(default=Decimal("0"), gt=-100, lt=1000)
    is_active: bool = True
    items: List[PriceLevelItemIn] = []


class RecurringIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    customer_id: int
    job_id: Optional[int] = None
    frequency: Literal["weekly", "monthly", "quarterly", "yearly"]
    next_date: _date
    end_date: Optional[_date] = None
    memo: Optional[str] = None
    is_active: bool = True
    lines: List[DocLineIn] = Field(min_length=1)


# -- Stage 8: purchasing and banking -------------------------------------------------------

Method = Literal["cash", "cheque", "bank_transfer", "card", "other"]


class VendorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    trn: Optional[str] = None
    terms_days: int = Field(default=30, ge=0, le=365)
    default_account_id: Optional[int] = None
    tax_code_id: Optional[int] = None
    print_name: Optional[str] = None
    vendor_type_id: Optional[int] = None
    currency: Optional[str] = Field(default=None, max_length=3)
    notes: Optional[str] = None
    custom: dict = {}
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Enter a name")
        return v

    @field_validator("trn")
    @classmethod
    def _trn(cls, v: Optional[str]) -> Optional[str]:
        return normalise_trn(v)


class PurchaseLineIn(BaseModel):
    item_id: Optional[int] = None
    account_id: Optional[int] = None
    description: str = ""
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_price: Decimal = Field(ge=0)
    tax_code_id: Optional[int] = None
    job_id: Optional[int] = None
    unit_id: Optional[int] = None
    lots: Optional[str] = Field(default=None, max_length=4000)


class PurchaseOrderIn(BaseModel):
    vendor_id: int
    order_date: _date
    expected_date: Optional[_date] = None
    reference: Optional[str] = Field(default=None, max_length=60)
    ship_to: Optional[str] = None
    memo: Optional[str] = None
    lines: List[PurchaseLineIn] = Field(min_length=1)


class BillIn(BaseModel):
    vendor_id: int
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    vendor_ref: Optional[str] = Field(default=None, max_length=60)
    bill_date: _date
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)  # foreign currency: home per 1 unit
    due_date: Optional[_date] = None
    memo: Optional[str] = None
    lines: List[PurchaseLineIn] = Field(min_length=1)


class BillFromOrderIn(BaseModel):
    purchase_order_id: int
    warehouse_id: Optional[int] = None
    bill_date: _date
    due_date: Optional[_date] = None
    vendor_ref: Optional[str] = Field(default=None, max_length=60)
    lines: Optional[List[SourceLineQty]] = None  # None: everything left


class BillAllocationIn(BaseModel):
    bill_id: int
    amount: Decimal = Field(gt=0)


class BillPaymentIn(BaseModel):
    vendor_id: int
    payment_date: _date
    method: Method = "cheque"
    account_id: Optional[int] = None
    cheque_number: Optional[str] = Field(default=None, max_length=20)
    reference: Optional[str] = Field(default=None, max_length=60)
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)  # foreign currency: home per 1 unit
    memo: Optional[str] = None
    allocations: List[BillAllocationIn] = Field(min_length=1)


class ExpenseIn(BaseModel):
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    vendor_id: Optional[int] = None
    payee_name: Optional[str] = Field(default=None, max_length=200)
    expense_date: _date
    method: Method = "cheque"
    account_id: Optional[int] = None
    cheque_number: Optional[str] = Field(default=None, max_length=20)
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)  # foreign currency: home per 1 unit
    reference: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    lines: List[PurchaseLineIn] = Field(min_length=1)


class TransferIn(BaseModel):
    transfer_date: _date
    from_account_id: int
    to_account_id: int
    amount: Decimal = Field(gt=0)
    to_amount: Optional[Decimal] = Field(default=None, gt=0)  # what arrives, when the currencies differ
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)
    memo: Optional[str] = None


class DepositLineIn(BaseModel):
    account_id: int
    description: Optional[str] = None
    amount: Decimal = Field(gt=0)


class DepositIn(BaseModel):
    account_id: int
    deposit_date: _date
    received_from: Optional[str] = Field(default=None, max_length=200)
    memo: Optional[str] = None
    lines: List[DepositLineIn] = Field(min_length=1)


class ReconcileStartIn(BaseModel):
    account_id: int
    statement_date: _date
    statement_balance: Decimal


class ClearIn(BaseModel):
    line_ids: List[int]
    cleared: bool = True


class StatementMatchIn(BaseModel):
    journal_line_id: int


class StatementCreateIn(BaseModel):
    account_id: int                      # what it was for (expense) or where it came from (deposit)
    tax_code_id: Optional[int] = None    # money out only: the GCT included in the amount
    vendor_id: Optional[int] = None
    memo: Optional[str] = None


class StatementUploadIn(BaseModel):
    account_id: int
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(max_length=20_000_000)


# -- Stage 9: inventory ---------------------------------------------------------------------

class AdjustmentLineIn(BaseModel):
    item_id: int
    counted: Optional[Decimal] = None     # the quantity counted, or
    change: Optional[Decimal] = None      # how much more (+) or less (-)
    unit_cost: Optional[Decimal] = None   # for stock coming in; default the average cost
    lots: Optional[str] = Field(default=None, max_length=4000)


class AdjustmentIn(BaseModel):
    warehouse_id: Optional[int] = None  # where the stock comes from or goes to (default: the main warehouse)
    adjustment_date: _date
    account_id: Optional[int] = None      # default Inventory Adjustments
    reason: Optional[str] = Field(default=None, max_length=60)
    memo: Optional[str] = None
    lines: List[AdjustmentLineIn] = Field(min_length=1)


class ReorderLineIn(BaseModel):
    item_id: int
    vendor_id: Optional[int] = None
    quantity: Decimal = Field(ge=0)


class ReorderIn(BaseModel):
    order_date: _date
    lines: List[ReorderLineIn] = Field(min_length=1)


# -- Stage 10: forms, tools ------------------------------------------------------------------

class FormSettingsIn(BaseModel):
    accent: str = "#1f6f5c"
    invoice_footer: Optional[str] = None
    estimate_footer: Optional[str] = None
    payment_instructions: Optional[str] = None
    show_item_codes: bool = True
    logo_base64: Optional[str] = Field(default=None, max_length=3_000_000)
    remove_logo: bool = False


class CustomFieldIn(BaseModel):
    applies_to: Literal["customer", "vendor", "item"]
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["text", "number", "date", "choice"] = "text"
    choices: List[str] = []
    position: int = 0
    is_active: bool = True


class AttachmentIn(BaseModel):
    owner_type: str
    owner_id: int
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(max_length=14_000_000)
    note: Optional[str] = None


class ImportIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(max_length=20_000_000)
    mapping: Optional[dict] = None        # field -> column heading; None: guess from the headings
    mode: Literal["skip", "update"] = "skip"


# -- Stage 11: payroll -----------------------------------------------------------------------

class EmployeeIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    trn: Optional[str] = None
    nis_number: Optional[str] = Field(default=None, max_length=20)
    job_title: Optional[str] = Field(default=None, max_length=100)
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    date_of_birth: Optional[_date] = None
    hire_date: Optional[_date] = None
    leave_date: Optional[_date] = None
    pay_frequency: Literal["weekly", "fortnightly", "monthly"] = "monthly"
    pay_type: Literal["salary", "hourly"] = "salary"
    annual_salary: Decimal = Field(default=Decimal("0"), ge=0)
    hourly_rate: Decimal = Field(default=Decimal("0"), ge=0)
    standard_hours: Decimal = Field(default=Decimal("40"), gt=0, le=80)
    overtime_multiplier: Decimal = Field(default=Decimal("1.5"), ge=1, le=3)
    pension_percent: Decimal = Decimal("0")
    employer_pension_percent: Decimal = Decimal("0")
    exemptions: dict = {}
    recurring: list = []
    bank_name: Optional[str] = None
    bank_account: Optional[str] = Field(default=None, max_length=40)
    notes: Optional[str] = None
    is_active: bool = True

    @field_validator("trn")
    @classmethod
    def _trn(cls, v: Optional[str]) -> Optional[str]:
        return normalise_trn(v)


class TimesheetIn(BaseModel):
    employee_id: int
    work_date: _date
    hours: Decimal = Decimal("0")
    overtime_hours: Decimal = Decimal("0")
    note: Optional[str] = None
    job_id: Optional[int] = None


class PayRunIn(BaseModel):
    frequency: Literal["weekly", "fortnightly", "monthly"]
    period_start: _date
    period_end: _date
    pay_date: _date
    notes: Optional[str] = None


class PayLineIn(BaseModel):
    hours: Optional[Decimal] = None
    overtime_hours: Optional[Decimal] = None
    extras: Optional[list] = None


class ApproveIn(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)


class PayIn(BaseModel):
    account_id: int
    payment_date: _date


class PayrollSettingsIn(BaseModel):
    company_pays_heart: bool = True
    employer_trn: Optional[str] = None
    nis_employer_number: Optional[str] = None
    accounts: dict = {}


class PayrollRateIn(BaseModel):
    kind: str = Field(min_length=2, max_length=30)   # one of the company's country pack's rate kinds
    effective_from: _date
    values: dict
    source: Optional[str] = None


class StatutoryPaymentIn(BaseModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    payment_date: _date
    account_id: int
    reference: Optional[str] = Field(default=None, max_length=60)
    amounts: Optional[dict] = None   # default: everything still due for the month


# -- Stage 12: QuickBooks import --------------------------------------------------------------

class MigrationFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str


class MigrationSettingsIn(BaseModel):
    cutover_date: Optional[_date] = None
    date_order: Optional[Literal["dmy", "mdy"]] = None
    accounts: Optional[dict] = None       # QuickBooks account -> {"action": "map"|"create", ...}
    tax_codes: Optional[dict] = None      # QuickBooks sales tax code -> tax code id
    options: Optional[dict] = None


# -- Stage 13: licence ------------------------------------------------------------------------

class LicenceIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


# -- Stage 14a: budgets -----------------------------------------------------------------------

class BudgetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    fiscal_year: int = Field(ge=2000, le=2100)
    copy_from: Literal["none", "last_year", "budget"] = "none"
    from_budget_id: Optional[int] = None
    increase_percent: Decimal = Decimal("0")


class BudgetRowIn(BaseModel):
    account_id: int
    months: List[Decimal] = Field(min_length=12, max_length=12)


class BudgetUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    notes: Optional[str] = None
    is_active: Optional[bool] = None
    rows: Optional[List[BudgetRowIn]] = None


# -- Stage 14b-1: fixed assets and loans ------------------------------------------------------

class FixedAssetIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, max_length=80)
    serial_number: Optional[str] = Field(default=None, max_length=80)
    location: Optional[str] = Field(default=None, max_length=120)
    asset_account_id: int
    depreciation_account_id: int
    expense_account_id: int
    purchase_date: _date
    cost: Decimal = Field(gt=0)
    salvage_value: Decimal = Field(default=Decimal("0"), ge=0)
    method: Literal["straight_line", "reducing_balance"] = "straight_line"
    life_months: Optional[int] = Field(default=None, gt=0, le=1200)
    rate_percent: Optional[Decimal] = Field(default=None, gt=0, le=100)
    depreciation_start: Optional[_date] = None
    opening_depreciation: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = None


class DepreciationRunIn(BaseModel):
    through: _date


class DisposeIn(BaseModel):
    disposal_date: _date
    proceeds: Decimal = Field(default=Decimal("0"), ge=0)
    account_id: Optional[int] = None


class LoanIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    lender: Optional[str] = Field(default=None, max_length=200)
    vendor_id: Optional[int] = None
    liability_account_id: int
    interest_account_id: int
    principal: Decimal = Field(gt=0)
    annual_rate: Decimal = Field(ge=0, le=100)
    start_date: _date
    first_payment_date: _date
    term_months: int = Field(gt=0, le=600)
    payment_amount: Optional[Decimal] = Field(default=None, gt=0)
    opening_balance: Optional[Decimal] = Field(default=None, gt=0)
    received_into_account_id: Optional[int] = None
    notes: Optional[str] = None


class LoanPaymentIn(BaseModel):
    payment_date: _date
    account_id: int
    amount: Optional[Decimal] = Field(default=None, gt=0)
    interest: Optional[Decimal] = Field(default=None, ge=0)
    reference: Optional[str] = Field(default=None, max_length=60)


class VendorTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    is_active: bool = True


class OffsetInvoiceIn(BaseModel):
    invoice_id: int
    amount: Decimal = Field(gt=0)


class OffsetBillIn(BaseModel):
    bill_id: int
    amount: Decimal = Field(gt=0)


class OffsetIn(BaseModel):
    offset_date: _date
    memo: Optional[str] = None
    invoices: List[OffsetInvoiceIn] = Field(min_length=1)
    bills: List[OffsetBillIn] = Field(min_length=1)
