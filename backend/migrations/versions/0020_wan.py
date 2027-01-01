"""The WAN module (PRD-0007).

- `wan` and `router` become integrations that can be set up and tested.
- `network_wan_pings`, `network_wan_speeds` and `network_wan_router`: what was measured.
- `network_wan_events`: outages and poor connections; `network_wan_state`: one row, the latest.
- Activity gains `wan_changed`; alerts gain `wan_down`, `wan_router`, `wan_poor`, `wan_over`.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

TABLES = ("network_integrations", "network_integration_tests")
KEYS = ("dns", "unifi", "pihole", "influxdb")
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
    "health_changed",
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
    "health_stopped",
    "health_returned",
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


def _time(name: str, nullable: bool = True, **more: bool) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **more)


def upgrade() -> None:
    _kinds(
        (*KEYS, "wan", "router"),
        (*ACTIVITY_KINDS, "wan_changed"),
        (*ALERT_KINDS, "wan_down", "wan_router", "wan_poor", "wan_over"),
    )
    op.create_table(
        "network_wan_pings",
        _time("minute", nullable=False, primary_key=True),
        sa.Column("target", sa.String(45), primary_key=True),
        sa.Column("is_router", sa.Boolean(), nullable=False),
        sa.Column("sent", sa.Integer(), nullable=False),
        sa.Column("lost", sa.Integer(), nullable=False),
        sa.Column("total_ms", sa.Float(), nullable=False),
        sa.CheckConstraint("lost BETWEEN 0 AND sent", name="network_wan_pings_lost"),
    )
    op.create_table(
        "network_wan_speeds",
        _time("at", nullable=False, primary_key=True),
        sa.Column("down_mbps", sa.Float(), nullable=False),
        sa.Column("up_mbps", sa.Float(), nullable=False),
    )
    op.create_table(
        "network_wan_router",
        _time("at", nullable=False, primary_key=True),
        sa.Column("received", sa.Float(), nullable=False),
        sa.Column("sent", sa.Float(), nullable=False),
    )
    op.create_table(
        "network_wan_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        _time("started_at", nullable=False, index=True),
        _time("ended_at"),
        sa.CheckConstraint(
            "kind IN ('internet_down', 'router_unreachable', 'poor')",
            name="network_wan_events_kind",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="network_wan_events_order"
        ),
    )
    op.create_index(
        "network_wan_events_one_open",
        "network_wan_events",
        [sa.text("(ended_at IS NULL)")],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "network_wan_state",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.Column("latest", JSONB(), nullable=True),
        _time("checked_at"),
        sa.Column("router", JSONB(), nullable=True),
        _time("router_read_at"),
        _time("speed_requested_at"),
        _time("speed_started_at"),
        _time("speed_tried_at"),
        sa.Column("speed_note", sa.Text(), nullable=True),
        sa.CheckConstraint("singleton", name="network_wan_state_singleton_true"),
    )


def downgrade() -> None:
    for table in ("state", "events", "router", "speeds", "pings"):
        op.drop_table(f"network_wan_{table}")
    op.execute("DELETE FROM network_activity WHERE kind = 'wan_changed'")
    op.execute("DELETE FROM network_alerts WHERE kind LIKE 'wan%'")
    for table in TABLES:
        op.execute(f"DELETE FROM {table} WHERE key IN ('wan', 'router')")
    _kinds(KEYS, ACTIVITY_KINDS, ALERT_KINDS)
