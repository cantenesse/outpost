"""Device types (PRD-0004).

`network_device_types` holds the types the owner can choose from; `network_devices.type_id`
points at one. A device without a type shows as Other, which is not a row. The table starts
with five types the owner can rename, reorder or delete.

Revision ID: 0017
Revises: 0016
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

STARTING_TYPES = ("Infrastructure", "Machines", "Personal", "Media", "IoT")


def upgrade() -> None:
    types = op.create_table(
        "network_device_types",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "network_device_types_name_key",
        "network_device_types",
        [sa.text("lower(name)")],
        unique=True,
    )
    op.bulk_insert(
        types,
        [{"id": uuid.uuid4(), "name": n, "position": i} for i, n in enumerate(STARTING_TYPES)],
    )
    op.add_column("network_devices", sa.Column("type_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "network_devices_type_id_fkey",
        "network_devices",
        "network_device_types",
        ["type_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_network_devices_type_id", "network_devices", ["type_id"])


def downgrade() -> None:
    op.drop_index("ix_network_devices_type_id", "network_devices")
    op.drop_constraint("network_devices_type_id_fkey", "network_devices", type_="foreignkey")
    op.drop_column("network_devices", "type_id")
    op.drop_table("network_device_types")
