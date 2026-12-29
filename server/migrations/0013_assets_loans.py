"""Stage 14b-1: the fixed asset register with depreciation, and loans.

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)
NEW_ACCOUNTS = [  # code, name, type, subtype, system key
    ("4950", "Gain or Loss on Disposal of Assets", "income", "other_income", "asset_disposal"),
    ("6950", "Interest Expense", "expense", "expense", "interest_expense"),
]


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "fixed_assets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(80)),
        sa.Column("serial_number", sa.String(80)),
        sa.Column("location", sa.String(120)),
        sa.Column("asset_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("depreciation_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("expense_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("purchase_date", sa.Date, nullable=False),
        sa.Column("cost", MONEY, nullable=False),
        sa.Column("salvage_value", MONEY, nullable=False, server_default="0"),
        sa.Column("method", sa.String(20), nullable=False, server_default="straight_line"),
        sa.Column("life_months", sa.Integer),
        sa.Column("rate_percent", sa.Numeric(7, 3)),
        sa.Column("depreciation_start", sa.Date, nullable=False),
        sa.Column("opening_depreciation", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("disposal_date", sa.Date),
        sa.Column("disposal_proceeds", MONEY),
        sa.Column("disposal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "depreciation_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "depreciation_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("depreciation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("asset_id", sa.Integer, sa.ForeignKey("fixed_assets.id"), nullable=False, index=True),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
    )
    op.create_table(
        "loans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("lender", sa.String(200)),
        sa.Column("vendor_id", sa.Integer, sa.ForeignKey("vendors.id")),
        sa.Column("liability_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("interest_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("principal", MONEY, nullable=False),
        sa.Column("annual_rate", sa.Numeric(7, 4), nullable=False),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("first_payment_date", sa.Date, nullable=False),
        sa.Column("term_months", sa.Integer, nullable=False),
        sa.Column("payment_amount", MONEY, nullable=False),
        sa.Column("opening_balance", MONEY),
        sa.Column("received_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text),
        _ts(),
    )
    op.create_table(
        "loan_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("loan_id", sa.Integer, sa.ForeignKey("loans.id"), nullable=False, index=True),
        sa.Column("payment_date", sa.Date, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("interest", MONEY, nullable=False),
        sa.Column("principal", MONEY, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("reference", sa.String(60)),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM accounts LIMIT 1")).first() is not None:
        taken = {r[0] for r in conn.execute(sa.text("SELECT code FROM accounts"))}
        keys = {r[0] for r in conn.execute(sa.text("SELECT system_key FROM accounts WHERE system_key IS NOT NULL"))}
        for code, name, type_, subtype, key in NEW_ACCOUNTS:
            if key in keys:
                continue
            while code in taken:
                code = str(int(code) + 1)
            conn.execute(sa.text("INSERT INTO accounts (code, name, type, subtype, system_key, is_active) "
                                 "VALUES (:c, :n, :t, :s, :k, true)"),
                         {"c": code, "n": name, "t": type_, "s": subtype, "k": key})
            taken.add(code)


def downgrade() -> None:
    for t in ("loan_payments", "loans", "depreciation_lines", "depreciation_runs", "fixed_assets"):
        op.drop_table(t)
