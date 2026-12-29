"""Stage 14b-2: foreign currency.

Currencies and exchange rates; a currency on customers, suppliers and bank
accounts; invoices, payments, bills, bill payments, expenses and transfers in
another currency (posted in the home currency at the document's rate, with
realised exchange gains and losses); and month-end revaluation.

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)
RATE = sa.Numeric(18, 6)
NEW_ACCOUNTS = [
    ("4960", "Foreign Exchange Gain or Loss", "income", "other_income", "exchange_gain_loss"),
    ("4970", "Unrealised Foreign Exchange Gain or Loss", "income", "other_income", "exchange_unrealised"),
]
DOCS = ("invoices", "payments", "bills", "bill_payments", "expenses")


def upgrade() -> None:
    op.create_table(
        "currencies",
        sa.Column("code", sa.String(3), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("symbol", sa.String(8), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "exchange_rates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("currency", sa.String(3), sa.ForeignKey("currencies.code"), nullable=False),
        sa.Column("rate_date", sa.Date, nullable=False),
        sa.Column("rate", RATE, nullable=False),  # home currency per 1 unit
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("currency", "rate_date", name="uq_exchange_rate_day"),
        sa.CheckConstraint("rate > 0", name="rate_positive"),
    )
    op.create_table(
        "revaluations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("revalue_date", sa.Date, nullable=False),
        sa.Column("rates", sa.JSON, nullable=False),
        sa.Column("total", MONEY, nullable=False, server_default="0"),
        sa.Column("journal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("reversal_entry_id", sa.Integer, sa.ForeignKey("journal_entries.id")),
        sa.Column("status", sa.String(10), nullable=False, server_default="posted"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    conn = op.get_bind()
    home = conn.execute(sa.text("SELECT currency FROM company ORDER BY id LIMIT 1")).scalar() or "JMD"
    from server.seed import load_currencies

    load_currencies(conn, home.upper())

    for t in ("customers", "vendors", "accounts"):
        op.add_column(t, sa.Column("currency", sa.String(3), sa.ForeignKey("currencies.code")))
    for t in DOCS:
        op.add_column(t, sa.Column("currency", sa.String(3), sa.ForeignKey("currencies.code")))
        op.add_column(t, sa.Column("exchange_rate", RATE, nullable=False, server_default="1"))
    for t in ("invoices", "bills"):  # the home-currency value booked, and how much of it payments cleared
        op.add_column(t, sa.Column("home_total", MONEY, nullable=False, server_default="0"))
        op.add_column(t, sa.Column("home_paid", MONEY, nullable=False, server_default="0"))
        op.execute(f"UPDATE {t} SET home_total = total, home_paid = amount_paid")
    for t in ("payment_allocations", "bill_payment_allocations"):
        op.add_column(t, sa.Column("home_amount", MONEY))
        op.execute(f"UPDATE {t} SET home_amount = amount")
    op.add_column("bank_transfers", sa.Column("to_amount", MONEY))  # what arrived, when the currencies differ
    op.add_column("journal_lines", sa.Column("currency", sa.String(3)))
    op.add_column("journal_lines", sa.Column("foreign_amount", MONEY))  # debit positive, credit negative

    acc = sa.table("accounts", sa.column("code"), sa.column("name"), sa.column("type"), sa.column("subtype"),
                   sa.column("system_key"), sa.column("is_active"))
    have = {r[0] for r in conn.execute(sa.text("SELECT system_key FROM accounts WHERE system_key IS NOT NULL"))}
    codes = {r[0] for r in conn.execute(sa.text("SELECT code FROM accounts"))}
    add = []
    for code, name, typ, sub, key in NEW_ACCOUNTS:
        if key in have:
            continue
        c = code
        while c in codes:
            c = str(int(c) + 1)
        codes.add(c)
        add.append({"code": c, "name": name, "type": typ, "subtype": sub, "system_key": key, "is_active": True})
    if add and conn.execute(sa.text("SELECT count(*) FROM accounts")).scalar():
        op.bulk_insert(acc, add)


def downgrade() -> None:
    op.drop_column("journal_lines", "foreign_amount")
    op.drop_column("journal_lines", "currency")
    op.drop_column("bank_transfers", "to_amount")
    for t in ("payment_allocations", "bill_payment_allocations"):
        op.drop_column(t, "home_amount")
    for t in ("invoices", "bills"):
        op.drop_column(t, "home_paid")
        op.drop_column(t, "home_total")
    for t in DOCS:
        op.drop_column(t, "exchange_rate")
        op.drop_column(t, "currency")
    for t in ("customers", "vendors", "accounts"):
        op.drop_column(t, "currency")
    op.drop_table("revaluations")
    op.drop_table("exchange_rates")
    op.drop_table("currencies")
