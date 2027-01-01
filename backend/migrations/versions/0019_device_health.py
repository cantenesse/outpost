"""Device Health (PRD-0006).

- `influxdb` becomes an integration that can be set up and tested.
- `network_health_state`: one row, the latest readings. No history: InfluxDB keeps that.
- Activity gains `health_changed`; alerts gain `health_stopped` and `health_returned`.

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TABLES = ("network_integrations", "network_integration_tests")
ACTIVITY_KINDS = (
    "device_new",
    "ip_changed",
    "state_changed",
    "no_data",
    "device_kept",
    "device_changed",
    "device_merged",
    "device_not_recognized",
    "device_muted",
    "device_removed",
    "device_rejoined",
    "discord_unreachable",
    "alert_false_alarm",
    "daily_summary",
    "dns_changed",
    "dns_muted",
)
ALERT_KINDS = (
    "down",
    "up",
    "new_device",
    "rejoin",
    "repeated",
    "test",
    "dns_failing",
    "dns_working",
)


def _check(table: str, name: str, column: str, values: tuple[str, ...]) -> None:
    op.drop_constraint(name, table, type_="check")
    listed = ", ".join(f"'{value}'" for value in values)
    op.create_check_constraint(name, table, f"{column} IN ({listed})")


def _kinds(keys: tuple[str, ...], activity: tuple[str, ...], alerts: tuple[str, ...]) -> None:
    for table in TABLES:
        _check(table, f"{table}_key", "key", keys)
    _check("network_activity", "network_activity_kind", "kind", activity)
    _check("network_alerts", "network_alerts_kind", "kind", alerts)


def upgrade() -> None:
    _kinds(
        ("dns", "unifi", "pihole", "influxdb"),
        (*ACTIVITY_KINDS, "health_changed"),
        (*ALERT_KINDS, "health_stopped", "health_returned"),
    )
    op.create_table(
        "network_health_state",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.Column("data", JSONB(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tried_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reading_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("watching_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("singleton", name="network_health_state_singleton_true"),
    )


def downgrade() -> None:
    op.drop_table("network_health_state")
    op.execute("DELETE FROM network_activity WHERE kind = 'health_changed'")
    op.execute("DELETE FROM network_alerts WHERE kind LIKE 'health%'")
    for table in TABLES:
        op.execute(f"DELETE FROM {table} WHERE key = 'influxdb'")
    _kinds(("dns", "unifi", "pihole"), ACTIVITY_KINDS, ALERT_KINDS)
