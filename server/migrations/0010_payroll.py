"""Stage 11: payroll (employees, timesheets, pay runs, payslips, rates added
in the app, statutory payments) and the extra payroll accounts.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)
NEW_ACCOUNTS = [
    ("2250", "Net Wages Payable", "liability", "current_liability"),
    ("2260", "Pension Contributions Payable", "liability", "current_liability"),
    ("2270", "Other Payroll Deductions Payable", "liability", "current_liability"),
    ("6020", "Employer Pension Contributions", "expense", "expense"),
]


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "employees",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("first_name", sa.String(80), nullable=False),
        sa.Column("last_name", sa.String(80), nullable=False),
        sa.Column("trn", sa.String(20)),
        sa.Column("nis_number", sa.String(20)),
        sa.Column("job_title", sa.String(100)),
        sa.Column("address", sa.Text),
        sa.Column("phone", sa.String(60)),
        sa.Column("email", sa.String(200)),
        sa.Column("date_of_birth", sa.Date),
        sa.Column("hire_date", sa.Date),
        sa.Column("leave_date", sa.Date),
        sa.Column("pay_frequency", sa.String(12), nullable=False, server_default="monthly"),
        sa.Column("pay_type", sa.String(10), nullable=False, server_default="salary"),
        sa.Column("annual_salary", MONEY, nullable=False, server_default="0"),
        sa.Column("hourly_rate", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("standard_hours", sa.Numeric(8, 2), nullable=False, server_default="40"),
        sa.Column("overtime_multiplier", sa.Numeric(5, 2), nullable=False, server_default="1.5"),
        sa.Column("pension_percent", sa.Numeric(6, 3), nullable=False, server_default="0"),
        sa.Column("employer_pension_percent", sa.Numeric(6, 3), nullable=False, server_default="0"),
        sa.Column("exemptions", JSONB, nullable=False, server_default="{}"),
        sa.Column("recurring", JSONB, nullable=False, server_default="[]"),
        sa.Column("bank_name", sa.String(100)),
        sa.Column("bank_account", sa.String(40)),
        sa.Column("notes", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )
    op.create_table(
        "pay_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("frequency", sa.String(12), nullable=False),
        sa.Column("period_start", sa.Date, nullable=False),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("pay_date", sa.Date, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft"),
        sa.Column("notes", sa.Text),
        sa.Column("total_gross", MONEY, nullable=False, server_default="0"),
        sa.Column("total_net", MONEY, nullable=False, server_default="0"),
        sa.Column("total_employer", MONEY, nullable=False, server_default="0"),
        sa.Column("approved_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("reviewed_by_accountant", sa.String(120)),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("payment_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "pay_run_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pay_run_id", sa.Integer, sa.ForeignKey("pay_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", sa.Integer, sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("hours", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("overtime_hours", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("basic", MONEY, nullable=False, server_default="0"),
        sa.Column("overtime", MONEY, nullable=False, server_default="0"),
        sa.Column("extras", JSONB, nullable=False, server_default="[]"),
        sa.Column("earnings", JSONB, nullable=False, server_default="[]"),
        sa.Column("deductions", JSONB, nullable=False, server_default="[]"),
        sa.Column("employer", JSONB, nullable=False, server_default="[]"),
        sa.Column("gross", MONEY, nullable=False, server_default="0"),
        sa.Column("non_taxable", MONEY, nullable=False, server_default="0"),
        sa.Column("statutory_income", MONEY, nullable=False, server_default="0"),
        sa.Column("total_deductions", MONEY, nullable=False, server_default="0"),
        sa.Column("net", MONEY, nullable=False, server_default="0"),
        sa.Column("employer_total", MONEY, nullable=False, server_default="0"),
        sa.Column("warnings", JSONB, nullable=False, server_default="[]"),
    )
    op.create_table(
        "timesheet_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("employee_id", sa.Integer, sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("work_date", sa.Date, nullable=False),
        sa.Column("hours", sa.Numeric(6, 2), nullable=False, server_default="0"),
        sa.Column("overtime_hours", sa.Numeric(6, 2), nullable=False, server_default="0"),
        sa.Column("note", sa.Text),
        sa.Column("pay_run_id", sa.Integer, sa.ForeignKey("pay_runs.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
    )
    op.create_index("ix_timesheet_entries_employee_id", "timesheet_entries", ["employee_id"])
    op.create_table(
        "payroll_rates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("country", sa.String(2), nullable=False, server_default="JM"),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("effective_from", sa.Date, nullable=False),
        sa.Column("values", JSONB, nullable=False),
        sa.Column("source", sa.Text),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "statutory_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("payment_date", sa.Date, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amounts", JSONB, nullable=False),
        sa.Column("total", MONEY, nullable=False),
        sa.Column("reference", sa.String(60)),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM accounts LIMIT 1")).first() is not None:
        taken = {r[0] for r in conn.execute(sa.text("SELECT code FROM accounts"))}
        names = {r[0].lower() for r in conn.execute(sa.text("SELECT name FROM accounts"))}
        for code, name, type_, subtype in NEW_ACCOUNTS:
            if name.lower() in names:
                continue
            c = code
            while c in taken:
                c = str(int(c) + 1)
            taken.add(c)
            conn.execute(sa.text("INSERT INTO accounts (code, name, type, subtype, is_active) "
                                 "VALUES (:c, :n, :t, :s, true)"), {"c": c, "n": name, "t": type_, "s": subtype})


def downgrade() -> None:
    for t in ("statutory_payments", "payroll_rates", "timesheet_entries", "pay_run_lines", "pay_runs", "employees"):
        op.drop_table(t)
