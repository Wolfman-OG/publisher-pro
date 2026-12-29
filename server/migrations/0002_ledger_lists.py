"""Stage 2: chart of accounts, GCT codes, journal, customers, items.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("subtype", sa.String(40), nullable=False),
        sa.Column("system_key", sa.String(40), unique=True),
        sa.Column("description", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
        sa.CheckConstraint(
            "type IN ('asset','liability','equity','income','expense')", name="ck_accounts_type"
        ),
    )

    op.create_table(
        "tax_codes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(10), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.CheckConstraint("kind IN ('taxable','zero','exempt')", name="ck_tax_codes_kind"),
    )
    op.create_table(
        "tax_rates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("effective_from", sa.Date, nullable=False),
        sa.Column("rate", sa.Numeric(7, 4), nullable=False),
        sa.UniqueConstraint("tax_code_id", "effective_from", name="uq_tax_rates_code_date"),
        sa.CheckConstraint("rate >= 0 AND rate < 100", name="ck_tax_rates_range"),
    )

    op.create_table(
        "customers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("contact_name", sa.String(120)),
        sa.Column("email", sa.String(200)),
        sa.Column("phone", sa.String(50)),
        sa.Column("address", sa.Text),
        sa.Column("trn", sa.String(20)),
        sa.Column("terms_days", sa.Integer, nullable=False, server_default="30"),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id")),
        sa.Column("notes", sa.Text),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )
    op.create_index("ix_customers_name", "customers", ["name"])

    op.create_table(
        "items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="product"),
        sa.Column("unit", sa.String(20), nullable=False, server_default="each"),
        sa.Column("price", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("income_account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("tax_code_id", sa.Integer, sa.ForeignKey("tax_codes.id"), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )

    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("number", sa.String(20), nullable=False, unique=True),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("memo", sa.Text),
        sa.Column("source_type", sa.String(20), nullable=False, server_default="journal"),
        sa.Column("source_id", sa.Integer),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("reverses_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("void_reason", sa.Text),
        sa.Column("voided_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
        sa.CheckConstraint("status IN ('posted','void')", name="ck_journal_entries_status"),
    )
    op.create_index("ix_journal_entries_date", "journal_entries", ["entry_date"])

    op.create_table(
        "journal_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("entry_id", sa.Integer, sa.ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("debit", MONEY, nullable=False, server_default="0"),
        sa.Column("credit", MONEY, nullable=False, server_default="0"),
        sa.Column("description", sa.Text),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id")),
        sa.CheckConstraint("debit >= 0 AND credit >= 0", name="ck_journal_lines_non_negative"),
        sa.CheckConstraint("(debit = 0) <> (credit = 0)", name="ck_journal_lines_one_side"),
    )
    op.create_index("ix_journal_lines_entry", "journal_lines", ["entry_id"])
    op.create_index("ix_journal_lines_account", "journal_lines", ["account_id"])

    op.create_table(
        "sequences",
        sa.Column("name", sa.String(20), primary_key=True),
        sa.Column("prefix", sa.String(10), nullable=False),
        sa.Column("next_value", sa.Integer, nullable=False, server_default="1"),
    )

    # Default Jamaican chart of accounts and GCT codes.
    from server.seed import load_defaults

    load_defaults(op.get_bind())


def downgrade() -> None:
    for table in ("sequences", "journal_lines", "journal_entries", "items", "customers",
                  "tax_rates", "tax_codes", "accounts"):
        op.drop_table(table)
