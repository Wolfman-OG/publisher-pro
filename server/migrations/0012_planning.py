"""Stage 14a: planning. Jobs on purchase lines, timesheets and ledger lines (job
costing), job estimates, and budgets.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)
JOB_TABLES = ("journal_lines", "purchase_order_lines", "bill_lines", "expense_lines", "timesheet_entries")


def upgrade() -> None:
    for t in JOB_TABLES:
        op.add_column(t, sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id"), nullable=True))
        op.create_index(f"ix_{t}_job_id", t, ["job_id"])
    op.add_column("jobs", sa.Column("estimated_income", MONEY, nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("estimated_cost", MONEY, nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("start_date", sa.Date))
    op.add_column("jobs", sa.Column("end_date", sa.Date))
    op.create_table(
        "budgets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("fiscal_year", sa.Integer, nullable=False),
        sa.Column("notes", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "budget_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("budget_id", sa.Integer, sa.ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("month", sa.Integer, nullable=False),   # 1-12: month of the financial year
        sa.Column("amount", MONEY, nullable=False, server_default="0"),
        sa.UniqueConstraint("budget_id", "account_id", "month"),
    )
    # Invoices and sales receipts already had a job: tag their income and cost lines in the ledger.
    for table in ("invoices", "sales_receipts"):
        source = table[:-1]
        op.execute(f"""
            UPDATE journal_lines jl SET job_id = d.job_id
            FROM journal_entries je, {table} d, accounts a
            WHERE jl.entry_id = je.id AND je.source_type = '{source}' AND je.source_id = d.id
              AND d.job_id IS NOT NULL AND a.id = jl.account_id AND a.type IN ('income', 'expense')""")


def downgrade() -> None:
    op.drop_table("budget_lines")
    op.drop_table("budgets")
    for c in ("end_date", "start_date", "estimated_cost", "estimated_income"):
        op.drop_column("jobs", c)
    for t in JOB_TABLES:
        op.drop_index(f"ix_{t}_job_id", t)
        op.drop_column(t, "job_id")
