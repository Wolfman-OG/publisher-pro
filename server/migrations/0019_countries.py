"""Stage 15b: the company's country (Jamaica, Trinidad and Tobago, Barbados or Guyana).

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("company", sa.Column("country", sa.String(2), nullable=False, server_default="JM"))
    conn = op.get_bind()
    have = conn.execute(sa.text("SELECT count(*) FROM currencies WHERE code = 'GYD'")).scalar()
    if not have:
        conn.execute(sa.text("INSERT INTO currencies (code, name, symbol, is_active) "
                             "VALUES ('GYD', 'Guyanese dollar', 'G$', false)"))


def downgrade() -> None:
    op.drop_column("company", "country")
