"""Stage 9: stock tracking on items, stock movements, inventory adjustments,
and the Inventory Adjustments account.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.add_column("items", sa.Column("track_stock", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("items", sa.Column("asset_account_id", sa.Integer, sa.ForeignKey("accounts.id")))
    op.add_column("items", sa.Column("quantity_on_hand", sa.Numeric(14, 4), nullable=False, server_default="0"))
    op.add_column("items", sa.Column("stock_value", MONEY, nullable=False, server_default="0"))
    op.add_column("items", sa.Column("average_cost", sa.Numeric(14, 4), nullable=False, server_default="0"))
    op.add_column("items", sa.Column("reorder_point", sa.Numeric(14, 4)))
    op.add_column("items", sa.Column("reorder_qty", sa.Numeric(14, 4)))
    op.add_column("items", sa.Column("preferred_vendor_id", sa.Integer, sa.ForeignKey("vendors.id")))

    op.create_table(
        "inventory_adjustments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("adjustment_date", sa.Date, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("reason", sa.String(60)),
        sa.Column("memo", sa.Text),
        sa.Column("total_value", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "inventory_adjustment_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("adjustment_id", sa.Integer, sa.ForeignKey("inventory_adjustments.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("qty_before", sa.Numeric(14, 4), nullable=False),
        sa.Column("qty_change", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 4), nullable=False),
        sa.Column("value", MONEY, nullable=False),
    )
    op.create_table(
        "stock_moves",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("move_date", sa.Date, nullable=False),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("value", MONEY, nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 4), nullable=False),
        sa.Column("qty_after", sa.Numeric(14, 4), nullable=False),
        sa.Column("value_after", MONEY, nullable=False),
        sa.Column("source_type", sa.String(20), nullable=False),
        sa.Column("source_id", sa.Integer, nullable=False),
        sa.Column("source_line_id", sa.Integer),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("memo", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_stock_moves_item_id", "stock_moves", ["item_id"])
    op.create_index("ix_stock_moves_source", "stock_moves", ["source_type", "source_id"])

    # The account adjustments post to, for companies created before this version.
    conn = op.get_bind()
    has = conn.execute(sa.text("SELECT 1 FROM accounts WHERE system_key = 'inventory_adjustment'")).first()
    if has is None and conn.execute(sa.text("SELECT 1 FROM accounts LIMIT 1")).first() is not None:
        code = "5100"
        taken = {r[0] for r in conn.execute(sa.text("SELECT code FROM accounts"))}
        n = 5100
        while code in taken:
            n += 10
            code = str(n)
        conn.execute(sa.text("INSERT INTO accounts (code, name, type, subtype, system_key, is_active) "
                             "VALUES (:c, 'Inventory Adjustments', 'expense', 'cost_of_sales', "
                             "'inventory_adjustment', true)"), {"c": code})


def downgrade() -> None:
    op.drop_table("stock_moves")
    op.drop_table("inventory_adjustment_lines")
    op.drop_table("inventory_adjustments")
    for col in ("preferred_vendor_id", "reorder_qty", "reorder_point", "average_cost", "stock_value",
                "quantity_on_hand", "asset_account_id", "track_stock"):
        op.drop_column("items", col)
