"""Stage 14d: advanced inventory: warehouses and transfers, units of measure,
lots and serial numbers, barcodes, FIFO cost layers, and assemblies.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)
QTY = sa.Numeric(14, 4)
DOC_LINES = ("estimate_lines", "sales_order_lines", "invoice_lines", "sales_receipt_lines", "credit_note_lines",
             "purchase_order_lines", "bill_lines", "expense_lines")
WH_DOCS = ("invoices", "sales_receipts", "credit_notes", "bills", "expenses", "inventory_adjustments")


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "warehouses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("code", sa.String(20)),
        sa.Column("address", sa.Text),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )
    conn = op.get_bind()
    main = conn.execute(sa.text("SELECT id FROM warehouses WHERE is_default LIMIT 1")).scalar() or conn.execute(
        sa.text("INSERT INTO warehouses (name, code, is_default) VALUES ('Main warehouse', 'MAIN', true) "
                "RETURNING id")).scalar()
    op.add_column("stock_moves", sa.Column("warehouse_id", sa.Integer, sa.ForeignKey("warehouses.id")))
    op.execute(f"UPDATE stock_moves SET warehouse_id = {int(main)}")
    op.create_index("ix_stock_moves_item_warehouse", "stock_moves", ["item_id", "warehouse_id"])
    for t in WH_DOCS:
        op.add_column(t, sa.Column("warehouse_id", sa.Integer, sa.ForeignKey("warehouses.id")))

    op.add_column("items", sa.Column("barcode", sa.String(60), unique=True))
    op.add_column("items", sa.Column("tracking", sa.String(10), nullable=False, server_default="none"))
    op.create_table(
        "item_units",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(30), nullable=False),
        sa.Column("factor", QTY, nullable=False),  # base units in one of these
        sa.Column("barcode", sa.String(60), unique=True),
        sa.Column("price", sa.Numeric(14, 4)),
        sa.Column("cost", sa.Numeric(14, 4)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("item_id", "name", name="uq_item_unit_name"),
        sa.CheckConstraint("factor > 0", name="unit_factor_positive"),
    )
    for t in DOC_LINES:
        op.add_column(t, sa.Column("unit_id", sa.Integer, sa.ForeignKey("item_units.id")))
        op.add_column(t, sa.Column("unit_factor", QTY, nullable=False, server_default="1"))

    op.create_table(
        "cost_layers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False, index=True),
        sa.Column("move_id", sa.Integer, sa.ForeignKey("stock_moves.id")),
        sa.Column("layer_date", sa.Date, nullable=False),
        sa.Column("qty_in", QTY, nullable=False),
        sa.Column("qty_remaining", QTY, nullable=False),
        sa.Column("unit_cost", QTY, nullable=False),
        sa.Column("value_remaining", MONEY, nullable=False),
        _ts(),
    )
    op.create_table(
        "cost_layer_uses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("move_id", sa.Integer, sa.ForeignKey("stock_moves.id"), nullable=False, index=True),
        sa.Column("layer_id", sa.Integer, sa.ForeignKey("cost_layers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quantity", QTY, nullable=False),
        sa.Column("value", MONEY, nullable=False),
    )
    op.create_table(
        "stock_lots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("lot_number", sa.String(60), nullable=False),
        sa.Column("expiry_date", sa.Date),
        _ts(),
        sa.UniqueConstraint("item_id", "lot_number", name="uq_item_lot"),
    )
    op.create_table(
        "stock_move_lots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("move_id", sa.Integer, sa.ForeignKey("stock_moves.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("lot_id", sa.Integer, sa.ForeignKey("stock_lots.id"), nullable=False, index=True),
        sa.Column("quantity", QTY, nullable=False),  # + in, - out
    )
    op.create_table(
        "item_components",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("assembly_id", sa.Integer, sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("component_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("quantity", QTY, nullable=False),
        sa.CheckConstraint("quantity > 0", name="component_qty_positive"),
        sa.UniqueConstraint("assembly_id", "component_id", name="uq_assembly_component"),
    )
    op.create_table(
        "assembly_builds",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("build_date", sa.Date, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("quantity", QTY, nullable=False),
        sa.Column("warehouse_id", sa.Integer, sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("total_cost", MONEY, nullable=False, server_default="0"),
        sa.Column("memo", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "stock_transfers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("transfer_date", sa.Date, nullable=False),
        sa.Column("from_warehouse_id", sa.Integer, sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("to_warehouse_id", sa.Integer, sa.ForeignKey("warehouses.id"), nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "stock_transfer_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("transfer_id", sa.Integer, sa.ForeignKey("stock_transfers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("quantity", QTY, nullable=False),
        sa.Column("lots", sa.Text),
    )


def downgrade() -> None:
    for t in ("stock_transfer_lines", "stock_transfers", "assembly_builds", "item_components", "stock_move_lots",
              "stock_lots", "cost_layer_uses", "cost_layers"):
        op.drop_table(t)
    for t in DOC_LINES:
        op.drop_column(t, "unit_factor")
        op.drop_column(t, "unit_id")
    op.drop_table("item_units")
    op.drop_column("items", "tracking")
    op.drop_column("items", "barcode")
    for t in WH_DOCS:
        op.drop_column(t, "warehouse_id")
    op.drop_index("ix_stock_moves_item_warehouse", "stock_moves")
    op.drop_column("stock_moves", "warehouse_id")
    op.drop_table("warehouses")
