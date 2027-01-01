"""The Pi-hole page (PRD-0005).

- `pihole` becomes an integration that can be set up and tested.
- `network_pihole_state`: one row, the latest figures and when they were read. No history.

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

TABLES = ("network_integrations", "network_integration_tests")


def _keys(*keys: str) -> None:
    condition = "key IN (" + ", ".join(f"'{key}'" for key in keys) + ")"
    for table in TABLES:
        op.drop_constraint(f"{table}_key", table, type_="check")
        op.create_check_constraint(f"{table}_key", table, condition)


def upgrade() -> None:
    _keys("dns", "unifi", "pihole")
    op.create_table(
        "network_pihole_state",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.Column("figures", JSONB(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tried_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("singleton", name="network_pihole_state_singleton_true"),
    )


def downgrade() -> None:
    op.drop_table("network_pihole_state")
    for table in TABLES:
        op.execute(f"DELETE FROM {table} WHERE key = 'pihole'")
    _keys("dns", "unifi")
