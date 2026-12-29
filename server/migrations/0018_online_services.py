"""Stage 15a: emailing documents, bank feeds, and tax filing records.

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def _ts():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "email_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("to_address", sa.Text, nullable=False),
        sa.Column("cc", sa.Text),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("doc_type", sa.String(30)),
        sa.Column("doc_id", sa.Integer),
        sa.Column("doc_number", sa.String(40)),
        sa.Column("attachment", sa.String(200)),
        sa.Column("status", sa.String(10), nullable=False),  # sent | failed
        sa.Column("error", sa.Text),
        sa.Column("username", sa.String(32)),
    )
    op.create_index("ix_email_log_doc", "email_log", ["doc_type", "doc_id"])
    op.create_table(
        "bank_feeds",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("computer", sa.String(120), nullable=False),  # the computer whose folder is watched
        sa.Column("folder", sa.Text, nullable=False),
        sa.Column("pattern", sa.String(200), nullable=False, server_default="*.csv;*.ofx;*.qfx"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("last_checked", sa.DateTime(timezone=True)),
        sa.Column("last_result", sa.Text),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id")),
        _ts(),
    )
    op.create_table(
        "bank_feed_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("feed_id", sa.Integer, sa.ForeignKey("bank_feeds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("import_id", sa.Integer, sa.ForeignKey("statement_imports.id")),
        sa.Column("added", sa.Integer, nullable=False, server_default="0"),
        sa.Column("matched", sa.Integer, nullable=False, server_default="0"),
        sa.Column("result", sa.Text),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("feed_id", "sha256", name="uq_feed_file"),
    )
    op.create_table(
        "tax_filings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("return_type", sa.String(20), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),  # YYYY-MM or YYYY
        sa.Column("filed_on", sa.Date, nullable=False),
        sa.Column("reference", sa.String(80)),
        sa.Column("amount", sa.Numeric(14, 2)),
        sa.Column("notes", sa.Text),
        sa.Column("filed_by", sa.String(32)),
        _ts(),
        sa.UniqueConstraint("return_type", "period", name="uq_tax_filing"),
    )


def downgrade() -> None:
    op.drop_table("tax_filings")
    op.drop_table("bank_feed_files")
    op.drop_table("bank_feeds")
    op.drop_index("ix_email_log_doc", "email_log")
    op.drop_table("email_log")
