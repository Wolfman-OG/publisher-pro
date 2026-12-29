"""Stage 14c: intercompany transactions, vehicle mileage, and the accountant's copy.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "intercompany_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("link_id", sa.String(36), nullable=False, index=True),  # the same on both companies' copies
        sa.Column("counterpart_id", sa.String(80), nullable=False),  # the other company file
        sa.Column("counterpart_name", sa.String(200), nullable=False),
        sa.Column("counterpart_number", sa.String(20)),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),  # positive: they owe us more; negative: we owe them more
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("started_here", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "vehicles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("plate", sa.String(20)),
        sa.Column("notes", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )
    op.create_table(
        "mileage_rates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("effective_from", sa.Date, nullable=False, unique=True),
        sa.Column("cost_rate", sa.Numeric(10, 4), nullable=False),  # what a km costs the business
        sa.Column("billing_rate", sa.Numeric(10, 4), nullable=False),  # what a customer is charged per km
    )
    op.create_table(
        "mileage_trips",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("trip_date", sa.Date, nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id"), nullable=False),
        sa.Column("driver", sa.String(120)),
        sa.Column("start_odometer", sa.Numeric(12, 1)),
        sa.Column("end_odometer", sa.Numeric(12, 1)),
        sa.Column("distance", sa.Numeric(10, 1), nullable=False),
        sa.Column("purpose", sa.String(300), nullable=False),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id")),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id")),
        sa.Column("billable", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("invoice_id", sa.Integer, sa.ForeignKey("invoices.id")),
        sa.Column("notes", sa.Text),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
        sa.CheckConstraint("distance > 0", name="distance_positive"),
    )
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT count(*) FROM accounts")).scalar() and not conn.execute(
            sa.text("SELECT 1 FROM accounts WHERE system_key = 'intercompany'")).scalar():
        codes = {r[0] for r in conn.execute(sa.text("SELECT code FROM accounts"))}
        code = "1450"
        while code in codes:
            code = str(int(code) + 1)
        acc = sa.table("accounts", sa.column("code"), sa.column("name"), sa.column("type"), sa.column("subtype"),
                       sa.column("system_key"), sa.column("is_active"))
        op.bulk_insert(acc, [{"code": code, "name": "Intercompany Balances", "type": "asset",
                              "subtype": "current_asset", "system_key": "intercompany", "is_active": True}])


def downgrade() -> None:
    op.drop_table("mileage_trips")
    op.drop_table("mileage_rates")
    op.drop_table("vehicles")
    op.drop_table("intercompany_entries")
