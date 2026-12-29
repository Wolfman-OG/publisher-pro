"""Stage 8: vendors, purchase orders, bills, bill payments, expenses, bank
transfers, other deposits, statement import and reconciliation.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def _by():
    return sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"))


def _doc():
    return [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("memo", sa.Text),
        sa.Column("subtotal", MONEY, nullable=False, server_default="0"),
        sa.Column("tax_total", MONEY, nullable=False, server_default="0"),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        _by(), _ts(),
    ]


def _lines(parent_col, parent_table, *extra):
    return [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(parent_col, sa.Integer, sa.ForeignKey(f"{parent_table}.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id")),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(14, 4), nullable=False),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id"), nullable=False),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=False, server_default="0"),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("tax_amount", MONEY, nullable=False, server_default="0"),
        *extra,
    ]


def upgrade() -> None:
    op.create_table(
        "vendors",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("contact_name", sa.String(120)),
        sa.Column("email", sa.String(200)),
        sa.Column("phone", sa.String(60)),
        sa.Column("address", sa.Text),
        sa.Column("trn", sa.String(20)),
        sa.Column("terms_days", sa.Integer, nullable=False, server_default="30"),
        sa.Column("default_account_id", sa.Integer, sa.ForeignKey("accounts.id")),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id")),
        sa.Column("print_name", sa.String(200)),
        sa.Column("notes", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )
    op.create_index("ix_vendors_name_lower", "vendors", [sa.text("lower(name)")], unique=True)
    op.add_column("items", sa.Column("cost", sa.Numeric(14, 4), nullable=False, server_default="0"))
    op.add_column("items", sa.Column("expense_account_id", sa.Integer, sa.ForeignKey("accounts.id")))

    op.create_table(
        "purchase_orders", *_doc(),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("order_date", sa.Date, nullable=False),
        sa.Column("expected_date", sa.Date),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("reference", sa.String(60)),
        sa.Column("ship_to", sa.Text),
    )
    op.create_table("purchase_order_lines", *_lines(
        "purchase_order_id", "purchase_orders",
        sa.Column("quantity_billed", sa.Numeric(14, 4), nullable=False, server_default="0")))

    op.create_table(
        "bills", *_doc(),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("vendor_ref", sa.String(60)),
        sa.Column("bill_date", sa.Date, nullable=False),
        sa.Column("due_date", sa.Date, nullable=False),
        sa.Column("purchase_order_id", sa.Integer, sa.ForeignKey("purchase_orders.id")),
        sa.Column("amount_paid", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
    )
    op.create_index("ix_bills_vendor", "bills", ["vendor_id", "status"])
    op.create_table("bill_lines", *_lines(
        "bill_id", "bills",
        sa.Column("purchase_order_line_id", sa.Integer, sa.ForeignKey("purchase_order_lines.id"))))

    op.create_table(
        "bill_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("payment_date", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("cheque_number", sa.String(20)),
        sa.Column("reference", sa.String(60)),
        sa.Column("memo", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        _by(), _ts(),
    )
    op.create_table(
        "bill_payment_allocations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("payment_id", sa.Integer, sa.ForeignKey("bill_payments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bill_id", sa.Integer, sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
    )
    op.create_table(
        "expenses", *_doc(),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id")),
        sa.Column("payee_name", sa.String(200)),
        sa.Column("expense_date", sa.Date, nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("cheque_number", sa.String(20)),
        sa.Column("reference", sa.String(60)),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
    )
    op.create_table("expense_lines", *_lines("expense_id", "expenses"))

    # -- banking --
    op.create_table(
        "bank_transfers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("transfer_date", sa.Date, nullable=False),
        sa.Column("from_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("to_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        _by(), _ts(),
    )
    op.create_table(
        "bank_deposits",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("deposit_date", sa.Date, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("received_from", sa.String(200)),
        sa.Column("memo", sa.Text),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        _by(), _ts(),
    )
    op.create_table(
        "bank_deposit_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("deposit_id", sa.Integer, sa.ForeignKey("bank_deposits.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("amount", MONEY, nullable=False),
    )
    op.create_table(
        "reconciliations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("statement_date", sa.Date, nullable=False),
        sa.Column("statement_balance", MONEY, nullable=False),
        sa.Column("opening_balance", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft"),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        _by(), _ts(),
    )
    op.create_table(
        "statement_imports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_format", sa.String(10), nullable=False),
        sa.Column("line_count", sa.Integer, nullable=False, server_default="0"),
        _by(), _ts(),
    )
    op.add_column("journal_lines", sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id")))
    op.add_column("journal_lines", sa.Column("reconciliation_id", sa.Integer,
                                             sa.ForeignKey("reconciliations.id", ondelete="SET NULL")))
    op.create_index("ix_journal_lines_vendor", "journal_lines", ["vendor_id"])
    op.create_table(
        "statement_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("import_id", sa.Integer, sa.ForeignKey("statement_imports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("txn_date", sa.Date, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("reference", sa.String(60)),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("fingerprint", sa.String(80), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="new"),
        sa.Column("journal_line_id", sa.Integer, sa.ForeignKey("journal_lines.id", ondelete="SET NULL")),
        sa.UniqueConstraint("account_id", "fingerprint", name="uq_statement_lines_fingerprint"),
    )


def downgrade() -> None:
    op.drop_table("statement_lines")
    op.drop_index("ix_journal_lines_vendor", "journal_lines")
    op.drop_column("journal_lines", "reconciliation_id")
    op.drop_column("journal_lines", "vendor_id")
    for t in ("statement_imports", "reconciliations", "bank_deposit_lines", "bank_deposits", "bank_transfers",
              "expense_lines", "expenses", "bill_payment_allocations", "bill_payments", "bill_lines", "bills",
              "purchase_order_lines", "purchase_orders"):
        op.drop_table(t)
    op.drop_column("items", "expense_account_id")
    op.drop_column("items", "cost")
    op.drop_table("vendors")
