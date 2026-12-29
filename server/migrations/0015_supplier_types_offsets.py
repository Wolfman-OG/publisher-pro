"""Supplier types, invoicing suppliers (a supplier linked to a customer record),
and offsetting what a supplier owes us against what we owe them.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.create_table(
        "vendor_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.add_column("vendors", sa.Column("vendor_type_id", sa.Integer, sa.ForeignKey("vendor_types.id")))
    op.add_column("vendors", sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), unique=True))
    op.create_table(
        "offsets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id"), nullable=False),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("offset_date", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount > 0", name="offset_positive"),
    )
    op.create_table(
        "offset_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("offset_id", sa.Integer, sa.ForeignKey("offsets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_id", sa.Integer, sa.ForeignKey("invoices.id")),
        sa.Column("bill_id", sa.Integer, sa.ForeignKey("bills.id")),
        sa.Column("amount", MONEY, nullable=False),
        sa.CheckConstraint("(invoice_id IS NULL) <> (bill_id IS NULL)", name="one_document"),
    )
    from server.seed import load_vendor_types

    load_vendor_types(op.get_bind())


def downgrade() -> None:
    op.drop_table("offset_lines")
    op.drop_table("offsets")
    op.drop_column("vendors", "customer_id")
    op.drop_column("vendors", "vendor_type_id")
    op.drop_table("vendor_types")
