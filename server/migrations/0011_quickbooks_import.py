"""Stage 12: QuickBooks Desktop import sessions, the record of what each
QuickBooks record became, and the read-only QuickBooks archive.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.create_table(
        "migration_sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source", sa.String(40), nullable=False, server_default="QuickBooks Desktop 2024"),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("cutover_date", sa.Date),
        sa.Column("date_order", sa.String(8)),
        sa.Column("settings", JSONB, nullable=False, server_default="{}"),
        sa.Column("progress", JSONB, nullable=False, server_default="{}"),
        sa.Column("result", JSONB, nullable=False, server_default="{}"),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "migration_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("migration_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("parsed", JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "migration_records",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("migration_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("qb_key", sa.String(400), nullable=False),
        sa.Column("app_id", sa.Integer),
        sa.UniqueConstraint("session_id", "kind", "qb_key"),
    )
    op.create_table(
        "qb_archive_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("migration_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trans_no", sa.String(30), nullable=False),
        sa.Column("txn_type", sa.String(40)),
        sa.Column("txn_date", sa.Date, nullable=False),
        sa.Column("num", sa.String(60)),
        sa.Column("name", sa.String(300)),
        sa.Column("memo", sa.Text),
        sa.Column("amount", MONEY, nullable=False, server_default="0"),
    )
    op.create_index("ix_qb_archive_entries_txn_date", "qb_archive_entries", ["txn_date"])
    op.create_table(
        "qb_archive_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("entry_id", sa.Integer, sa.ForeignKey("qb_archive_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_no", sa.Integer, nullable=False),
        sa.Column("account", sa.String(300), nullable=False),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id")),
        sa.Column("name", sa.String(300)),
        sa.Column("memo", sa.Text),
        sa.Column("debit", MONEY, nullable=False, server_default="0"),
        sa.Column("credit", MONEY, nullable=False, server_default="0"),
    )
    op.create_index("ix_qb_archive_lines_entry_id", "qb_archive_lines", ["entry_id"])


def downgrade() -> None:
    op.drop_table("qb_archive_lines")
    op.drop_table("qb_archive_entries")
    op.drop_table("migration_records")
    op.drop_table("migration_files")
    op.drop_table("migration_sessions")
