"""Stage 7: jobs, sales orders, part-invoicing, sales receipts, credit notes,
refunds, price levels, recurring invoices.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def _doc_lines(parent_col, parent_table, income=False, invoiced=False):
    cols = [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(parent_col, sa.Integer, sa.ForeignKey(f"{parent_table}.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id")),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(14, 4), nullable=False),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id"), nullable=False),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=False, server_default="0"),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("tax_amount", MONEY, nullable=False, server_default="0"),
    ]
    if income:
        cols.append(sa.Column("income_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False))
    if invoiced:
        cols.append(sa.Column("quantity_invoiced", sa.Numeric(14, 4), nullable=False, server_default="0"))
    return cols


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        _ts(),
    )
    op.create_table(
        "price_levels",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(60), nullable=False, unique=True),
        sa.Column("percent", sa.Numeric(6, 2), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("percent > -100 AND percent < 1000", name="ck_price_levels_percent"),
    )
    op.create_table(
        "price_level_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("price_level_id", sa.Integer, sa.ForeignKey("price_levels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("price", sa.Numeric(14, 4), nullable=False),
        sa.UniqueConstraint("price_level_id", "item_id", name="uq_price_level_items"),
    )
    op.add_column("customers", sa.Column("price_level_id", sa.Integer, sa.ForeignKey("price_levels.id")))

    op.add_column("estimates", sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")))
    op.add_column("estimate_lines", sa.Column("quantity_invoiced", sa.Numeric(14, 4), nullable=False, server_default="0"))
    # Estimates already turned into invoices count as fully invoiced.
    op.execute("""UPDATE estimate_lines SET quantity_invoiced = quantity
                  WHERE estimate_id IN (SELECT id FROM estimates WHERE status = 'converted')""")

    op.create_table(
        "sales_orders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")),
        sa.Column("estimate_id", sa.Integer, sa.ForeignKey("estimates.id")),
        sa.Column("order_date", sa.Date, nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("reference", sa.String(60)),
        sa.Column("memo", sa.Text),
        sa.Column("subtotal", MONEY, nullable=False, server_default="0"),
        sa.Column("tax_total", MONEY, nullable=False, server_default="0"),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
        sa.CheckConstraint("status IN ('open','partial','closed','cancelled')", name="ck_sales_orders_status"),
    )
    op.create_table("sales_order_lines", *_doc_lines("order_id", "sales_orders", invoiced=True))

    op.add_column("invoices", sa.Column("sales_order_id", sa.Integer, sa.ForeignKey("sales_orders.id")))
    op.add_column("invoices", sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")))
    op.add_column("invoice_lines", sa.Column("estimate_line_id", sa.Integer, sa.ForeignKey("estimate_lines.id")))
    op.add_column("invoice_lines", sa.Column("sales_order_line_id", sa.Integer, sa.ForeignKey("sales_order_lines.id")))

    op.create_table(
        "sales_receipts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")),
        sa.Column("receipt_date", sa.Date, nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("reference", sa.String(60)),
        sa.Column("memo", sa.Text),
        sa.Column("deposit_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("subtotal", MONEY, nullable=False, server_default="0"),
        sa.Column("tax_total", MONEY, nullable=False, server_default="0"),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table("sales_receipt_lines", *_doc_lines("receipt_id", "sales_receipts", income=True))

    op.create_table(
        "credit_notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("invoice_id", sa.Integer, sa.ForeignKey("invoices.id")),
        sa.Column("credit_date", sa.Date, nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("subtotal", MONEY, nullable=False, server_default="0"),
        sa.Column("tax_total", MONEY, nullable=False, server_default="0"),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table("credit_note_lines", *_doc_lines("credit_note_id", "credit_notes", income=True))
    op.create_table(
        "credit_applications",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("credit_note_id", sa.Integer, sa.ForeignKey("credit_notes.id"), nullable=False),
        sa.Column("invoice_id", sa.Integer, sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("applied_date", sa.Date, nullable=False),
        _ts(),
        sa.CheckConstraint("amount > 0", name="ck_credit_applications_positive"),
    )
    op.create_table(
        "refunds",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("refund_date", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("source_type", sa.String(12), nullable=False),
        sa.Column("source_id", sa.Integer, nullable=False),
        sa.Column("reference", sa.String(60)),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
        sa.CheckConstraint("amount > 0", name="ck_refunds_positive"),
    )
    op.create_table(
        "recurring_invoices",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")),
        sa.Column("frequency", sa.String(12), nullable=False),
        sa.Column("next_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date),
        sa.Column("lines", JSONB, nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("last_invoice_id", sa.Integer, sa.ForeignKey("invoices.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
        sa.CheckConstraint("frequency IN ('weekly','monthly','quarterly','yearly')", name="ck_recurring_frequency"),
    )


def downgrade() -> None:
    for t in ("recurring_invoices", "refunds", "credit_applications", "credit_note_lines", "credit_notes",
              "sales_receipt_lines", "sales_receipts"):
        op.drop_table(t)
    for col in ("sales_order_line_id", "estimate_line_id"):
        op.drop_column("invoice_lines", col)
    for col in ("job_id", "sales_order_id"):
        op.drop_column("invoices", col)
    op.drop_table("sales_order_lines")
    op.drop_table("sales_orders")
    op.drop_column("estimate_lines", "quantity_invoiced")
    op.drop_column("estimates", "job_id")
    op.drop_column("customers", "price_level_id")
    op.drop_table("price_level_items")
    op.drop_table("price_levels")
    op.drop_table("jobs")
