"""Router CPU, memory and traffic per port for the WAN module (PRD-0007 R21, R22).

One row a minute holds them all, so a router with many ports adds no rows.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

TABLE = "network_wan_router"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("cpu", sa.Float(), nullable=True))
    op.add_column(TABLE, sa.Column("memory", sa.Float(), nullable=True))
    op.add_column(TABLE, sa.Column("ports", JSONB(), nullable=True))


def downgrade() -> None:
    for column in ("ports", "memory", "cpu"):
        op.drop_column(TABLE, column)
