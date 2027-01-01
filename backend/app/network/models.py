"""The Network module's records: devices, their addresses, checks, states, No data and activity.

Migration `0004` creates these tables; the invariants below are mirrored there.
"""

import uuid
from datetime import datetime
from ipaddress import IPv4Address
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

REVIEW_STATES = ("new", "kept", "not_recognized")
DEVICE_STATES = ("up", "down", "online", "away")
CHECK_OUTCOMES = ("ok", "gateway_silent")
NO_DATA_REASONS = ("monitor_off", "gateway_silent")
ACTIVITY_KINDS = (
    "device_new",
    "ip_changed",
    "state_changed",
    "no_data",
    # Changes Chris makes (migration 0005).
    "device_kept",
    "device_changed",
    "device_merged",
    "device_not_recognized",
    "device_muted",
    "device_removed",
    # A Not recognized device back after more than its down-after time (migration 0006).
    "device_rejoined",
    # Discord could not be reached for a while (PRD-0002 R54), migration 0011.
    "discord_unreachable",
    # An alert marked a false alarm, undoable like a change (PRD-0002 R55), migration 0012.
    "alert_false_alarm",
    # The daily summary was written (PRD-0002 R54), migration 0014.
    "daily_summary",
    # The DNS check changed state, and its alerts were muted (PRD-0003), migration 0016.
    "dns_changed",
    "dns_muted",
    "health_changed",
    # An outage or poor connection began or ended (PRD-0007), migration 0020.
    "wan_changed",
)
# `test` is Send test (R55), migration 0008; it belongs to no Activity entry.
# `dns_failing` and `dns_working` are about the DNS check, not a device, migration 0016.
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
    "wan_down",
    "wan_router",
    "wan_poor",
    "wan_over",
)
# The two ways the DNS check fails (PRD-0003 R15): the server answers but cannot look up
# internet names, or it does not answer at all.
DNS_FAILURES = ("internet_failing", "not_answering")
DNS_STATES = ("working", *DNS_FAILURES)
INTEGRATION_KEYS = ("dns", "unifi", "pihole", "influxdb", "wan", "router")
WAN_EVENTS = ("internet_down", "router_unreachable", "poor")
# `discord`: a button pressed in the Discord channel (PRD-0002 R52), migration 0012.
ACTIVITY_SOURCES = ("monitor", "web", "chat", "discord")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MonitorState(Base):
    """The one row describing the monitor itself: its heartbeat, last check and range."""

    __tablename__ = "network_monitor_state"
    __table_args__ = (
        UniqueConstraint("singleton", name="network_monitor_state_singleton_key"),
        CheckConstraint("singleton", name="network_monitor_state_singleton_true"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    singleton: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Last time the monitor loop was alive; a gap longer than two check intervals is No data.
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The range worked out from the monitor's own address, offered at first start (R1).
    range_found: Mapped[str | None] = mapped_column(String(18))
    range_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When retention last deleted old history (R61), migration 0008.
    retention_ran_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the UniFi controller was last read, migration 0015. Null means never.
    wifi_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeviceType(Base):
    """A type the owner can give a device (PRD-0004). Migration `0017`. A device without one
    shows as Other, which is not a row here."""

    __tablename__ = "network_device_types"
    __table_args__ = (Index("network_device_types_name_key", text("lower(name)"), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Device(Base):
    """One thing on the network. Identified by its addresses' hardware addresses, never an IP."""

    __tablename__ = "network_devices"
    __table_args__ = (
        CheckConstraint(_in("review_state", REVIEW_STATES), name="network_devices_review_state"),
        CheckConstraint(_in("state", DEVICE_STATES), name="network_devices_state"),
        CheckConstraint(
            "down_after_minutes IS NULL OR down_after_minutes BETWEEN 1 AND 1440",
            name="network_devices_down_after_minutes",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Chris's name and notes. The monitor never writes either (R37).
    name: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    # Null shows as Other (PRD-0004), migration 0017.
    type_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "network_device_types.id", ondelete="SET NULL", name="network_devices_type_id_fkey"
        ),
        index=True,
    )
    review_state: Mapped[str] = mapped_column(String(16))
    watched: Mapped[bool]
    # Null means the `down_after_minutes` setting applies.
    down_after_minutes: Mapped[int | None] = mapped_column(Integer)
    muted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Last check the device answered.
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # First check it missed since it last answered; null while it answers.
    first_missed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Address(Base):
    """A hardware address. It belongs to exactly one device; a device has one or more."""

    __tablename__ = "network_addresses"
    __table_args__ = (
        UniqueConstraint("hardware_address", name="network_addresses_hardware_address_key"),
        CheckConstraint(
            "hardware_address ~ '^([0-9a-f]{2}:){5}[0-9a-f]{2}$'",
            name="network_addresses_hardware_address_format",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("network_devices.id", ondelete="CASCADE"), index=True
    )
    # Lower case, colon separated.
    hardware_address: Mapped[str] = mapped_column(String(17))
    is_private: Mapped[bool]
    maker: Mapped[str | None] = mapped_column(String(200))
    reported_name: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[IPv4Address] = mapped_column(INET)
    # The WiFi network it was on when it last answered, migration 0015. Null when it was not a
    # WiFi client then, or no controller is set up.
    ssid: Mapped[str | None] = mapped_column(String(32))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IpHistory(Base):
    """An IP address a hardware address answered from, and when."""

    __tablename__ = "network_ip_history"
    __table_args__ = (
        CheckConstraint("last_seen_at >= first_seen_at", name="network_ip_history_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    address_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("network_addresses.id", ondelete="CASCADE"), index=True
    )
    ip_address: Mapped[IPv4Address] = mapped_column(INET)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Check(Base):
    """One pass over the confirmed range."""

    __tablename__ = "network_checks"
    __table_args__ = (
        CheckConstraint(_in("outcome", CHECK_OUTCOMES), name="network_checks_outcome"),
        CheckConstraint("finished_at >= started_at", name="network_checks_order"),
        CheckConstraint("devices_answering >= 0", name="network_checks_devices_answering"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    network_range: Mapped[str] = mapped_column(String(18))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    devices_answering: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StatePeriod(Base):
    """A stretch of time one device spent in one state. Outages are the `down` periods."""

    __tablename__ = "network_state_periods"
    __table_args__ = (
        CheckConstraint(_in("state", DEVICE_STATES), name="network_state_periods_state"),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="network_state_periods_order"
        ),
        # One open period per device.
        Index(
            "network_state_periods_one_open",
            "device_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("network_devices.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(8))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NoDataPeriod(Base):
    """A stretch when the monitor was off or could not reach the router (R19, R20)."""

    __tablename__ = "network_no_data_periods"
    __table_args__ = (
        CheckConstraint(_in("reason", NO_DATA_REASONS), name="network_no_data_periods_reason"),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="network_no_data_periods_order"
        ),
        # At most one open period per reason.
        Index(
            "network_no_data_periods_one_open",
            "reason",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    reason: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Activity(Base):
    """One entry in Activity: a state change, a new device, an IP change, a No data period."""

    __tablename__ = "network_activity"
    __table_args__ = (
        CheckConstraint(_in("kind", ACTIVITY_KINDS), name="network_activity_kind"),
        CheckConstraint(_in("source", ACTIVITY_SOURCES), name="network_activity_source"),
        CheckConstraint(
            "undoes_id IS NULL OR undoes_id <> id", name="network_activity_undoes_other"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("network_devices.id", ondelete="CASCADE"), index=True
    )
    no_data_period_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("network_no_data_periods.id", ondelete="CASCADE"), index=True
    )
    detail: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The change this entry undid (R65), migration 0007.
    undoes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "network_activity.id", ondelete="SET NULL", name="network_activity_undoes_id_fkey"
        ),
        index=True,
    )
    # The alert a change was made from: the alert whose Discord button made it, or the alert
    # a false alarm marks (PRD-0002 R26, R52), migration 0012.
    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("network_alerts.id", ondelete="SET NULL", name="network_activity_alert_id_fkey"),
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Alert(Base):
    """An alert considered for one Activity entry: sent, or not sent with the reason (R58).

    Migration `0006` creates the table and mirrors these invariants.
    """

    __tablename__ = "network_alerts"
    __table_args__ = (
        UniqueConstraint("activity_id", name="network_alerts_activity_id_key"),
        CheckConstraint(_in("kind", ALERT_KINDS), name="network_alerts_kind"),
        CheckConstraint(
            "(sent_at IS NULL) <> (reason_not_sent IS NULL)", name="network_alerts_sent_or_reason"
        ),
        CheckConstraint(
            "channel_posted_at IS NULL OR sent_at IS NOT NULL", name="network_alerts_posted_if_sent"
        ),
        CheckConstraint(
            "false_alarm_at IS NULL OR sent_at IS NOT NULL",
            name="network_alerts_false_alarm_if_sent",
        ),
        CheckConstraint(
            "(kind = 'repeated') = (combined_count IS NOT NULL)",
            name="network_alerts_combined_count",
        ),
        CheckConstraint(
            "combined_count IS NULL OR combined_count >= 2", name="network_alerts_count"
        ),
        Index("ix_network_alerts_sent_at", "sent_at"),
        # Migration 0008: test alerts and quiet hours.
        CheckConstraint(
            "(kind = 'test') = (activity_id IS NULL)", name="network_alerts_test_has_no_activity"
        ),
        CheckConstraint(
            "held_at IS NULL OR sent_at IS NOT NULL", name="network_alerts_held_if_sent"
        ),
        CheckConstraint(
            "summary_at IS NULL OR held_at IS NOT NULL", name="network_alerts_summary_if_held"
        ),
        Index(
            "ix_network_alerts_waiting_for_summary",
            "held_at",
            postgresql_where=text("held_at IS NOT NULL AND summary_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Null only for a test alert (R55).
    activity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("network_activity.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(16))
    # What the alert says (R52), whether or not it was sent.
    text: Mapped[str] = mapped_column(Text)
    # The change it is about: when the device counted as down, came back or joined.
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When it went to chat; null when it was not sent.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_not_sent: Mapped[str | None] = mapped_column(Text)
    # When the notification channel accepted it; `channel_note` says why it did not.
    channel_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    channel_note: Mapped[str | None] = mapped_column(Text)
    # Outages in the trailing 60 minutes, for a combined alert (R22).
    combined_count: Mapped[int | None] = mapped_column(Integer)
    false_alarm_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Sent to chat during quiet hours with its phone notification held (R54), and when the
    # end-of-quiet-hours summary took it.
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # While set, a phone notification that could not leave the house is tried again until then
    # (PRD-0003 R27), migration 0016. Only alerts about DNS are.
    retry_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Integration(Base):
    """An optional outside source the owner set up in Settings (PRD-0003 R1 to R10).

    A row whose `config` is null was removed: it only remembers that, so that values in the
    environment are not taken over again.
    """

    __tablename__ = "network_integrations"
    __table_args__ = (
        CheckConstraint(_in("key", INTEGRATION_KEYS), name="network_integrations_key"),
        CheckConstraint(
            "config IS NOT NULL OR (NOT enabled AND secret IS NULL)",
            name="network_integrations_removed_is_off",
        ),
    )

    key: Mapped[str] = mapped_column(String(16), primary_key=True)
    enabled: Mapped[bool]
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The password. Never in a reply or a log (R4).
    secret: Mapped[str | None] = mapped_column(Text)
    secret_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Taken over from environment variables and not yet saved in Settings (R9).
    from_environment: Mapped[bool]
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failing_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IntegrationTest(Base):
    """One press of Test (R5). The api writes it and the monitor runs it, because the monitor
    is what reads integrations and it may reach other addresses than the api can. The secret
    is cleared as soon as the test has run, and the row goes with the next test."""

    __tablename__ = "network_integration_tests"
    __table_args__ = (
        CheckConstraint(_in("key", INTEGRATION_KEYS), name="network_integration_tests_key"),
        CheckConstraint(
            "(finished_at IS NULL) = (ok IS NULL) AND (finished_at IS NULL) = (text IS NULL)",
            name="network_integration_tests_finished",
        ),
        CheckConstraint(
            "finished_at IS NULL OR secret IS NULL", name="network_integration_tests_secret"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(16))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    secret: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool | None]
    text: Mapped[str | None] = mapped_column(Text)


class PiholeState(Base):
    """The one row of Pi-hole figures (PRD-0005 R10): the latest read only, never a history."""

    __tablename__ = "network_pihole_state"
    __table_args__ = (CheckConstraint("singleton", name="network_pihole_state_singleton_true"),)

    singleton: Mapped[bool] = mapped_column(primary_key=True, default=True)
    figures: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HealthState(Base):
    """The one row of Device Health readings (PRD-0006): the latest, never a history."""

    __tablename__ = "network_health_state"
    __table_args__ = (CheckConstraint("singleton", name="network_health_state_singleton_true"),)

    singleton: Mapped[bool] = mapped_column(primary_key=True, default=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_reading_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Silence is counted from here, so time the monitor was off does not count.
    watching_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set while the "readings stopped" alert stands.
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WanPing(Base):
    """What one target's pings did in one minute (PRD-0007 R7), migration 0020. `total_ms` is
    the sum over those answered, so minutes can be added up."""

    __tablename__ = "network_wan_pings"
    __table_args__ = (CheckConstraint("lost BETWEEN 0 AND sent", name="network_wan_pings_lost"),)

    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    target: Mapped[str] = mapped_column(String(45), primary_key=True)
    is_router: Mapped[bool]
    sent: Mapped[int] = mapped_column(Integer)
    lost: Mapped[int] = mapped_column(Integer)
    total_ms: Mapped[float] = mapped_column(Float)


class WanSpeed(Base):
    """One finished speed test (R8)."""

    __tablename__ = "network_wan_speeds"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    down_mbps: Mapped[float] = mapped_column(Float)
    up_mbps: Mapped[float] = mapped_column(Float)


class WanRouter(Base):
    """Bytes a second on the router's internet port since the read before (R9)."""

    __tablename__ = "network_wan_router"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    received: Mapped[float] = mapped_column(Float)
    sent: Mapped[float] = mapped_column(Float)
    # Percent in use, and {port: [received, sent]} for the ports that carried anything
    # (R21, R22), migration 0021. Null when the router does not say.
    cpu: Mapped[float | None] = mapped_column(Float)
    memory: Mapped[float | None] = mapped_column(Float)
    ports: Mapped[dict[str, list[float]] | None] = mapped_column(JSONB(none_as_null=True))


class WanEvent(Base):
    """A stretch of no internet, no router or a poor connection (R10). One open at a time."""

    __tablename__ = "network_wan_events"
    __table_args__ = (
        CheckConstraint(_in("kind", WAN_EVENTS), name="network_wan_events_kind"),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="network_wan_events_order"
        ),
        Index(
            "network_wan_events_one_open",
            text("(ended_at IS NULL)"),
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WanState(Base):
    """The one row of the latest WAN readings, and the speed test's turn."""

    __tablename__ = "network_wan_state"
    __table_args__ = (CheckConstraint("singleton", name="network_wan_state_singleton_true"),)

    singleton: Mapped[bool] = mapped_column(primary_key=True, default=True)
    # The last round of pings: [{target, is_router, sent, lost, ms}].
    latest: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The router's last counters, for the next read to take the difference from.
    router: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    router_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    speed_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set while a speed test runs.
    speed_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    speed_tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the last speed test gave no result.
    speed_note: Mapped[str | None] = mapped_column(Text)


class DnsState(Base):
    """The one row describing the DNS check: its state and what the last checks found."""

    __tablename__ = "network_dns_state"
    __table_args__ = (
        UniqueConstraint("singleton", name="network_dns_state_singleton_key"),
        CheckConstraint("singleton", name="network_dns_state_singleton_true"),
        CheckConstraint(
            f"state IS NULL OR {_in('state', DNS_STATES)}", name="network_dns_state_state"
        ),
        CheckConstraint("failed_checks >= 0", name="network_dns_state_failed_checks"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    singleton: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Null until enough checks have run to say.
    state: Mapped[str | None] = mapped_column(String(16))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Each question's last result: how long the answer took, or since when there is none.
    server_ms: Mapped[int | None] = mapped_column(Integer)
    server_failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    internet_ms: Mapped[int | None] = mapped_column(Integer)
    internet_failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Failed checks in a row; how the latest failed, how many in a row failed that way, and
    # when the first of those was.
    failed_checks: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failing_kind_checks: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failing_kind: Mapped[str | None] = mapped_column(String(16))
    failing_kind_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    muted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DnsPeriod(Base):
    """A stretch of time DNS was failing in one way. `failing_from` is when DNS stopped working:
    it is earlier than `started_at` when the way it fails changed."""

    __tablename__ = "network_dns_periods"
    __table_args__ = (
        CheckConstraint(_in("state", DNS_FAILURES), name="network_dns_periods_state"),
        CheckConstraint(
            "started_at >= failing_from AND (ended_at IS NULL OR ended_at >= started_at)",
            name="network_dns_periods_order",
        ),
        Index(
            "network_dns_periods_one_open",
            text("(ended_at IS NULL)"),
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    state: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    failing_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
