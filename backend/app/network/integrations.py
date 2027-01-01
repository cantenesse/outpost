"""Integrations: optional outside sources the owner sets up in Settings (PRD-0003 R1 to R10).

Every one is off until it is turned on, and nothing is contacted for one that is off (R2).
Each has a settings model here, one row in `network_integrations`, and the same way to be
saved, tested, turned off and removed, so another one adds a model and what it does.

- **Secrets** (R4) are stored with the row, never returned, and never logged. A stored one is
  only ever sent to the address it was saved for: a new address needs it entered again.
- **Test** (R5) is run by the monitor, not the api. The monitor is what reads integrations,
  and with host networking it can reach addresses the api cannot. The api writes a row, the
  monitor runs it on its next pass, and Settings reads the result.
- **UniFi from the environment** (R9): the monitor copies `UNIFI_*` into the row at start, and
  again when they change, until the owner saves UniFi in Settings. From then on, or once it
  is removed, the environment is ignored.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from ipaddress import ip_address
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.network.dns_query import probe
from app.network.dns_state import STATE_TITLES, dns_state, open_failure
from app.network.influx import Influx, InfluxError
from app.network.models import (
    Address,
    HealthState,
    Integration,
    IntegrationTest,
    MonitorState,
    PiholeState,
    WanEvent,
    WanRouter,
    WanState,
)
from app.network.pihole import Pihole, PiholeError
from app.network.ping import PingError, ping_all
from app.network.snmp import COMMUNITY, SnmpError, read_router
from app.network.wifi import UnifiWifi, connect_unifi

log = logging.getLogger(__name__)

type Key = Literal["dns", "unifi", "pihole", "influxdb", "wan", "router"]
type Status = Literal["off", "waiting", "working", "failing"]

SECRET_MAX = 200
# A Test the monitor has not run by then is dropped: the owner has long stopped waiting.
TEST_EXPIRES = timedelta(minutes=2)


def _web_address(value: str, what: str) -> str:
    value = value.strip().rstrip("/")
    try:
        parts = urlsplit(value)
        httpx.URL(value)
        usable = parts.port != 0
    except (ValueError, httpx.InvalidURL) as error:
        raise ValueError(f"This is not {what} that can be opened") from error
    if (
        not usable
        or parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or len(value) > 500
    ):
        raise ValueError(f"Use {what} that starts with http:// or https://")
    return value


def _ip(value: str) -> str:
    try:
        return str(ip_address(value.strip()))
    except ValueError as error:
        raise ValueError("Use an IP address, such as 192.168.1.2") from error


class DnsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # An address, not a name: a name would need DNS (R11).
    server: str
    internet_name: str = "example.com"
    # Failed checks in a row before it counts as failing (R16).
    failed_checks: StrictInt = Field(3, ge=1, le=60)
    # The server's own page, linked from the card (R22).
    page_url: str | None = None
    # Where alerts look up ntfy and Discord while the home's DNS fails (R27). Null: nowhere.
    backup_server: str | None = "1.1.1.1"

    @field_validator("server")
    @classmethod
    def _server(cls, value: str) -> str:
        return _ip(value)

    @field_validator("backup_server")
    @classmethod
    def _backup(cls, value: str | None) -> str | None:
        return None if value is None or not value.strip() else _ip(value)

    @field_validator("internet_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip().rstrip(".").lower()
        labels = value.split(".")
        # Outpost puts its own label in front, so leave room for it.
        if (
            len(labels) < 2
            or len(value) > 200
            or any(
                not label
                or len(label) > 63
                or not all(c.isascii() and (c.isalnum() or c == "-") for c in label)
                for label in labels
            )
        ):
            raise ValueError("Use a name on the internet, such as example.com")
        return value

    @field_validator("page_url")
    @classmethod
    def _page(cls, value: str | None) -> str | None:
        return None if value is None or not value.strip() else _web_address(value, "a link")


class UnifiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    username: str = Field(min_length=1, max_length=200)
    site: str = Field("default", min_length=1, max_length=100)
    # Off accepts the controller's own self-signed certificate.
    verify_tls: StrictBool = True

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _web_address(value, "an address")

    @field_validator("username", "site", mode="before")
    @classmethod
    def _trim(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class PiholeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    # Off accepts Pi-hole's own self-signed certificate.
    verify_tls: StrictBool = True

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        # The page people open ends in /admin; the API is beside it, not under it.
        return _web_address(value, "an address").removesuffix("/admin")


class InfluxConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    org: str = Field(min_length=1, max_length=100)
    bucket: str = Field(min_length=1, max_length=100)
    # The `host` tag Telegraf puts on the machine's readings.
    host: str = Field(min_length=1, max_length=100)
    interface: str = Field("eth0", min_length=1, max_length=32)
    alert_minutes: int = Field(5, ge=2, le=60, strict=True)
    verify_tls: StrictBool = True

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _web_address(value, "an address")

    @field_validator("org", "bucket", "host", "interface")
    @classmethod
    def _plain(cls, value: str) -> str:
        # These go into a query; `${` would be worked out inside it.
        value = value.strip()
        if not value or not value.isprintable() or "${" in value:
            raise ValueError("Enter a plain name.")
        return value


class WanConfig(BaseModel):
    """What the WAN module pings, when it alerts and when it tests the speed (PRD-0007)."""

    model_config = ConfigDict(extra="forbid")

    # Null: the router the monitor finds from its own route.
    router: str | None = None
    # Outside the home. It is down only when none of them answers.
    targets: list[str] = Field(["1.1.1.1", "8.8.8.8"], min_length=1, max_length=3)
    latency_ms: StrictInt = Field(100, ge=5, le=5000)
    loss_percent: StrictInt = Field(5, ge=1, le=90)
    poor_minutes: StrictInt = Field(5, ge=2, le=60)
    # Hours between speed tests. Null: only when asked.
    speed_hours: StrictInt | None = Field(6, ge=1, le=168)

    @field_validator("router")
    @classmethod
    def _router(cls, value: str | None) -> str | None:
        return None if value is None or not value.strip() else _ip(value)

    @field_validator("targets")
    @classmethod
    def _targets(cls, value: list[str]) -> list[str]:
        found = [_ip(v) for v in value]
        if len(set(found)) != len(found):
            raise ValueError("Enter each address once")
        return found


class RouterConfig(BaseModel):
    """The router's own figures, read over SNMP (PRD-0007 R4)."""

    model_config = ConfigDict(extra="forbid")

    url: str
    # The port the internet comes in on, as the router names it.
    port: str = Field("eth0", min_length=1, max_length=64)

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _ip(value)

    @field_validator("port")
    @classmethod
    def _port(cls, value: str) -> str:
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("Enter the port's name, such as eth0")
        return value


class IntegrationInvalid(Exception):
    """What was sent cannot be saved or tested; the text says why."""


class IntegrationNotFound(Exception):
    pass


class DnsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: DnsConfig


class DnsSave(DnsBody):
    enabled: StrictBool


class UnifiBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: UnifiConfig
    # Left out or blank keeps the stored password.
    password: str | None = Field(None, max_length=SECRET_MAX)


class UnifiSave(UnifiBody):
    enabled: StrictBool


class PiholeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: PiholeConfig
    # Left out or blank keeps the stored password.
    password: str | None = Field(None, max_length=SECRET_MAX)


class PiholeSave(PiholeBody):
    enabled: StrictBool


class InfluxBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: InfluxConfig
    # The token. Left out or blank keeps the stored one.
    password: str | None = Field(None, max_length=SECRET_MAX)


class InfluxSave(InfluxBody):
    enabled: StrictBool


class WanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: WanConfig


class WanSave(WanBody):
    enabled: StrictBool


class RouterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: RouterConfig
    # The SNMP community. Left out or blank keeps the stored one.
    password: str | None = Field(None, max_length=SECRET_MAX)

    @field_validator("password")
    @classmethod
    def _community(cls, value: str | None) -> str | None:
        if value and not COMMUNITY.fullmatch(value):
            raise ValueError("The community cannot have spaces, quotes or backslashes")
        return value


class RouterSave(RouterBody):
    enabled: StrictBool


class IntegrationRead[C: BaseModel](BaseModel):
    """What Settings shows (R1, R6). Never the secret: only when it was saved."""

    enabled: bool
    # Null until it is set up, and after Remove.
    config: C | None
    secret_saved_at: datetime | None
    from_environment: bool
    status: Status
    last_ok_at: datetime | None
    failing_since: datetime | None
    note: str | None


class IntegrationsRead(BaseModel):
    dns: IntegrationRead[DnsConfig]
    unifi: IntegrationRead[UnifiConfig]
    pihole: IntegrationRead[PiholeConfig]
    influxdb: IntegrationRead[InfluxConfig]
    wan: IntegrationRead[WanConfig]
    router: IntegrationRead[RouterConfig]


class TestRead(BaseModel):
    __test__ = False  # Not a pytest class.

    id: UUID
    finished: bool
    ok: bool | None
    text: str | None


# --- Reading ---------------------------------------------------------------------------------


def _row(session: Session, key: Key, lock: bool = False) -> Integration | None:
    statement = select(Integration).where(Integration.key == key)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return session.scalar(statement)


def _status(row: Integration) -> Status:
    if not row.enabled:
        return "off"
    if row.failing_since is not None:
        return "failing"
    return "working" if row.last_ok_at is not None else "waiting"


def _read[C: BaseModel](row: Integration | None, model: type[C]) -> IntegrationRead[C]:
    if row is None or row.config is None:
        return IntegrationRead(
            enabled=False,
            config=None,
            secret_saved_at=None,
            from_environment=False,
            status="off",
            last_ok_at=None,
            failing_since=None,
            note=None,
        )
    return IntegrationRead(
        enabled=row.enabled,
        config=model.model_validate(row.config),
        secret_saved_at=row.secret_saved_at,
        from_environment=row.from_environment,
        status=_status(row),
        last_ok_at=row.last_ok_at,
        failing_since=row.failing_since if row.enabled else None,
        note=row.failing_note if row.enabled else None,
    )


def read_integrations(session: Session) -> IntegrationsRead:
    return IntegrationsRead(
        dns=_read(_row(session, "dns"), DnsConfig),
        unifi=_read(_row(session, "unifi"), UnifiConfig),
        pihole=_read(_row(session, "pihole"), PiholeConfig),
        influxdb=_read(_row(session, "influxdb"), InfluxConfig),
        wan=_read(_row(session, "wan"), WanConfig),
        router=_read(_row(session, "router"), RouterConfig),
    )


def dns_config(session: Session, lock: bool = False) -> DnsConfig | None:
    """The DNS check's settings while it is on; None while it is off."""
    row = _row(session, "dns", lock)
    if row is None or not row.enabled or row.config is None:
        return None
    return DnsConfig.model_validate(row.config)


# --- Changing --------------------------------------------------------------------------------


def _store(
    session: Session, key: Key, enabled: bool, config: BaseModel, now: datetime
) -> tuple[Integration, dict[str, Any] | None, bool]:
    """Write the row; returns it with the settings and switch it had before."""
    row = _row(session, key, lock=True)
    if row is None:
        row = Integration(key=key, enabled=False, from_environment=False)
        session.add(row)
    before, was_on = row.config, bool(row.enabled)
    row.config = config.model_dump(mode="json")
    row.enabled = enabled
    row.from_environment = False
    row.updated_at = now
    return row, before, was_on


def _forget_status(row: Integration) -> None:
    row.last_ok_at = row.failing_since = row.failing_note = None


def save_dns(session: Session, body: DnsSave, now: datetime) -> IntegrationsRead:
    row, before, was_on = _store(session, "dns", body.enabled, body.config, now)
    asks = ("server", "internet_name")
    config = row.config or {}
    if not (was_on and body.enabled) or any((before or {}).get(k) != config[k] for k in asks):
        # Results for another server, or from before it was off, say nothing about this one.
        _forget_status(row)
        reset_dns(session, now)
    session.flush()
    return read_integrations(session)


def reset_dns(session: Session, now: datetime) -> None:
    """Start the check afresh. An open failure ends without an alert: nobody saw it end."""
    failure = open_failure(session)
    if failure is not None:
        failure.ended_at = max(now, failure.started_at)
    state = dns_state(session)
    state.state = state.checked_at = None
    state.server_ms = state.internet_ms = None
    state.server_failing_since = state.internet_failing_since = None
    state.failed_checks = state.failing_kind_checks = 0
    state.failing_kind = state.failing_kind_since = None
    state.updated_at = now
    session.flush()


def _password(
    row: Integration | None,
    config: UnifiConfig | PiholeConfig | InfluxConfig | RouterConfig,
    sent: str | None,
) -> str:
    """The password to use: the one sent, else the stored one if the address is the same."""
    if sent:
        return sent
    if row is None or row.secret is None:
        raise IntegrationInvalid("Enter the password")
    if (row.config or {}).get("url") != config.url:
        raise IntegrationInvalid("Enter the password again for the new address")
    return row.secret


def save_unifi(session: Session, body: UnifiSave, now: datetime) -> IntegrationsRead:
    password = _password(_row(session, "unifi", lock=True), body.config, body.password)
    row, _, _ = _store(session, "unifi", body.enabled, body.config, now)
    if row.secret != password:
        row.secret, row.secret_saved_at = password, now
    _forget_status(row)
    if not body.enabled:
        _forget_wifi(session)
    session.flush()
    return read_integrations(session)


def save_pihole(session: Session, body: PiholeSave, now: datetime) -> IntegrationsRead:
    password = _password(_row(session, "pihole", lock=True), body.config, body.password)
    row, before, _ = _store(session, "pihole", body.enabled, body.config, now)
    if row.secret != password:
        row.secret, row.secret_saved_at = password, now
    _forget_status(row)
    # Figures from another server, or kept while it is off, are not shown.
    if not body.enabled or (before or {}).get("url") != body.config.url:
        _forget_pihole(session)
    else:
        session.execute(update(PiholeState).values(tried_at=None))
    session.flush()
    return read_integrations(session)


def save_influx(session: Session, body: InfluxSave, now: datetime) -> IntegrationsRead:
    token = _password(_row(session, "influxdb", lock=True), body.config, body.password)
    row, before, _ = _store(session, "influxdb", body.enabled, body.config, now)
    if row.secret != token:
        row.secret, row.secret_saved_at = token, now
    _forget_status(row)
    old = before or {}
    moved = any(old.get(k) != getattr(body.config, k) for k in ("url", "org", "bucket", "host"))
    if not body.enabled or moved:
        _forget_health(session)
    else:
        # Read again now, with every range, so a new interface shows at once.
        session.execute(update(HealthState).values(tried_at=None, data={}))
    session.flush()
    return read_integrations(session)


def influx_row(session: Session) -> tuple[InfluxConfig, str] | None:
    """The saved settings and token while InfluxDB is on."""
    row = _row(session, "influxdb")
    if row is None or not row.enabled or row.config is None or row.secret is None:
        return None
    return InfluxConfig.model_validate(row.config), row.secret


def wan_config(session: Session, lock: bool = False) -> WanConfig | None:
    """The WAN module's settings while it is on; None while it is off."""
    row = _row(session, "wan", lock)
    if row is None or not row.enabled or row.config is None:
        return None
    return WanConfig.model_validate(row.config)


def save_wan(session: Session, body: WanSave, now: datetime) -> IntegrationsRead:
    row, before, was_on = _store(session, "wan", body.enabled, body.config, now)
    config = row.config or {}
    moved = any((before or {}).get(k) != config[k] for k in ("router", "targets"))
    if not (was_on and body.enabled) or moved:
        _forget_status(row)
        _forget_wan(session, now)
    session.flush()
    return read_integrations(session)


def _forget_wan(session: Session, now: datetime) -> None:
    """Start the pings afresh. An open event ends without an alert: nobody saw it end."""
    session.execute(
        update(WanEvent)
        .where(WanEvent.ended_at.is_(None))
        .values(ended_at=func.greatest(now, WanEvent.started_at))
    )
    session.execute(update(WanState).values(latest=None, checked_at=None, speed_requested_at=None))


def router_row(session: Session) -> tuple[RouterConfig, str] | None:
    """The saved settings and community while the router is read and the WAN module is on."""
    row = _row(session, "router")
    if row is None or not row.enabled or row.config is None or row.secret is None:
        return None
    if wan_config(session) is None:
        return None
    return RouterConfig.model_validate(row.config), row.secret


def save_router(session: Session, body: RouterSave, now: datetime) -> IntegrationsRead:
    community = _password(_row(session, "router", lock=True), body.config, body.password)
    row, before, _ = _store(session, "router", body.enabled, body.config, now)
    if row.secret != community:
        row.secret, row.secret_saved_at = community, now
    _forget_status(row)
    if not body.enabled or before != row.config:
        _forget_router(session)
    session.flush()
    return read_integrations(session)


def _forget_router(session: Session) -> None:
    """Traffic of another router or port is not this one's."""
    session.execute(update(WanState).values(router=None, router_read_at=None))
    session.execute(delete(WanRouter))


def _forget_health(session: Session) -> None:
    session.execute(delete(HealthState))


def _forget_pihole(session: Session) -> None:
    session.execute(delete(PiholeState))


def _forget_wifi(session: Session) -> None:
    """With UniFi off, no page shows a WiFi network (R2). They are filled in again by the
    first check after it is turned on."""
    session.execute(update(MonitorState).values(wifi_read_at=None))
    session.execute(update(Address).where(Address.ssid.is_not(None)).values(ssid=None))


def remove_integration(session: Session, key: Key, now: datetime) -> IntegrationsRead:
    """Delete the settings and the secret (R8). Past records stay."""
    row = _row(session, key, lock=True)
    if row is not None:
        row.enabled = False
        row.config = row.secret = row.secret_saved_at = None
        row.from_environment = False
        row.updated_at = now
        _forget_status(row)
        if key == "dns":
            reset_dns(session, now)
        elif key == "influxdb":
            _forget_health(session)
        elif key == "pihole":
            _forget_pihole(session)
        elif key == "wan":
            _forget_wan(session, now)
        elif key == "router":
            _forget_router(session)
        else:
            _forget_wifi(session)
        session.execute(delete(IntegrationTest).where(IntegrationTest.key == key))
        session.flush()
    return read_integrations(session)


def note_result(session: Session, key: Key, problem: str | None, now: datetime) -> None:
    """Record on the row whether a read worked (R6); `problem` says why it did not."""
    row = _row(session, key)
    if row is None or not row.enabled:
        return
    if problem is None:
        row.last_ok_at, row.failing_since, row.failing_note = now, None, None
    else:
        row.failing_since = row.failing_since or now
        row.failing_note = problem
    session.flush()


def note_dns_state(
    session: Session, state: str | None, since: datetime | None, now: datetime
) -> None:
    """The DNS check's status is its state, so a single failed check does not flip it."""
    if state == "working":
        note_result(session, "dns", None, now)
    elif state is not None:
        note_result(session, "dns", f"{STATE_TITLES[state]}.", since or now)


# --- UniFi -----------------------------------------------------------------------------------


def take_over_environment(session: Session, settings: Settings, now: datetime) -> None:
    """Copy `UNIFI_*` into the row until the owner sets UniFi up in Settings (R9)."""
    row = _row(session, "unifi", lock=True)
    if row is not None and not row.from_environment:
        return
    password = settings.unifi_password.get_secret_value()
    if not settings.unifi_url or not settings.unifi_username or not password:
        if settings.unifi_url:
            log.warning("UNIFI_URL also needs UNIFI_USERNAME and UNIFI_PASSWORD; WiFi is not read")
        if row is not None:
            session.delete(row)
            session.flush()
        return
    try:
        config = UnifiConfig(
            url=settings.unifi_url,
            username=settings.unifi_username,
            site=settings.unifi_site,
            verify_tls=settings.unifi_verify_tls,
        ).model_dump(mode="json")
    except ValueError:
        log.warning("UNIFI_URL or UNIFI_USERNAME is not valid; WiFi is not read")
        return
    if row is None:
        row = Integration(key="unifi", enabled=True, from_environment=True)
        session.add(row)
    elif row.config == config and row.secret == password:
        return
    row.config, row.secret, row.secret_saved_at = config, password, now
    row.updated_at = now
    _forget_status(row)
    session.flush()
    log.info("UniFi settings taken over from the environment")


class UnifiSource:
    """The controller client for the saved settings. It is kept between checks, so the
    session and the wait after a failure last, and replaced when the settings change."""

    def __init__(self) -> None:
        self.made_for: tuple[dict[str, Any], str] | None = None
        self.wifi: UnifiWifi | None = None

    def current(self, session: Session) -> UnifiWifi | None:
        row = _row(session, "unifi")
        if row is None or not row.enabled or row.config is None or row.secret is None:
            self.made_for = self.wifi = None
            return None
        wanted = (dict(row.config), row.secret)
        if self.wifi is None or self.made_for != wanted:
            config = UnifiConfig.model_validate(row.config)
            self.wifi = connect_unifi(
                config.url, config.username, row.secret, config.site, config.verify_tls
            )
            self.made_for = wanted
        return self.wifi


# --- Pi-hole ---------------------------------------------------------------------------------

PIHOLE_EVERY = timedelta(seconds=60)

type PiholeMaker = Callable[[str, str, bool], Pihole]


class PiholeSource:
    """The Pi-hole client for the saved settings, kept between reads so its session is."""

    def __init__(self, make: PiholeMaker = Pihole) -> None:
        self.make = make
        self.made_for: tuple[dict[str, Any], str] | None = None
        self.client: Pihole | None = None

    def current(self, session: Session) -> Pihole | None:
        row = _row(session, "pihole")
        wanted = None
        if row is not None and row.enabled and row.config is not None and row.secret is not None:
            wanted = (dict(row.config), row.secret)
        if wanted != self.made_for:
            if self.client is not None:
                self.client.close()
            self.client, self.made_for = None, wanted
            if wanted is not None:
                config = PiholeConfig.model_validate(wanted[0])
                self.client = self.make(config.url, wanted[1], config.verify_tls)
        return self.client


def read_pihole_if_due(session: Session, source: PiholeSource, now: datetime) -> bool:
    """Read the figures once a minute while Pi-hole is on. A failed read keeps the old ones
    and says why (R8)."""
    client = source.current(session)
    if client is None:
        return False
    state = session.get(PiholeState, True)
    if state is None:
        state = PiholeState(singleton=True)
        session.add(state)
    elif state.tried_at is not None and now - state.tried_at < PIHOLE_EVERY:
        return False
    state.tried_at = now
    try:
        state.figures = client.read()
    except PiholeError as error:
        note_result(session, "pihole", str(error), now)
    else:
        state.read_at = now
        note_result(session, "pihole", None, now)
    session.flush()
    return True


# --- Test ------------------------------------------------------------------------------------


def request_test(
    session: Session,
    key: Key,
    body: DnsBody | UnifiBody | PiholeBody | InfluxBody | WanBody | RouterBody,
    now: datetime,
) -> TestRead:
    """Ask the monitor to try the values on screen. Saves nothing and sends no alert (R5)."""
    secret = None
    if isinstance(body, UnifiBody | PiholeBody | InfluxBody | RouterBody):
        secret = _password(_row(session, key), body.config, body.password)
    session.execute(delete(IntegrationTest).where(IntegrationTest.key == key))
    row = IntegrationTest(
        key=key, config=body.config.model_dump(mode="json"), secret=secret, requested_at=now
    )
    session.add(row)
    session.flush()
    return _read_test(row)


def _read_test(row: IntegrationTest) -> TestRead:
    return TestRead(id=row.id, finished=row.finished_at is not None, ok=row.ok, text=row.text)


def read_test(session: Session, test_id: UUID) -> TestRead:
    row = session.get(IntegrationTest, test_id)
    if row is None:
        raise IntegrationNotFound
    return _read_test(row)


def _test_dns(config: DnsConfig) -> tuple[bool, str]:
    result = probe(config.server, config.internet_name)
    if result.server_ms is None:
        return False, f"The server at {config.server} did not answer."
    itself = f"The server answered in {result.server_ms} ms."
    if result.internet_ms is None:
        return False, f"{itself} It could not look up names under {config.internet_name}."
    return True, f"{itself} Internet names answered in {result.internet_ms} ms."


def _test_unifi(config: UnifiConfig, password: str) -> tuple[bool, str]:
    wifi = connect_unifi(config.url, config.username, password, config.site, config.verify_tls)
    found = wifi.read()
    if found is None:
        return False, f"Not read: {wifi.problem}."
    devices = f"{len(found)} device{'s' if len(found) != 1 else ''}"
    return True, f"Signed in. The controller lists {devices} on WiFi."


def _test_pihole(config: PiholeConfig, password: str) -> tuple[bool, str]:
    client = Pihole(config.url, password, config.verify_tls)
    try:
        totals = client.read()["totals"]
    except PiholeError as error:
        return False, f"{error}."
    finally:
        client.close()
    return True, f"Signed in. Pi-hole answered {totals['lookups']:,} lookups in the last 24 hours."


def _test_influx(config: InfluxConfig, token: str) -> tuple[bool, str]:
    client = Influx(
        config.url,
        token,
        config.org,
        config.bucket,
        config.host,
        config.interface,
        config.verify_tls,
    )
    try:
        heard = client.current()["at"]
    except InfluxError as error:
        return False, f"{error}."
    finally:
        client.close()
    if heard is None:
        return False, f"Signed in, but there are no readings from {config.host} in the last day."
    return True, f"Signed in. Readings from {config.host} are there."


def _test_wan(config: WanConfig) -> tuple[bool, str]:
    addresses = [*([config.router] if config.router else []), *config.targets]
    try:
        answers = ping_all(addresses)
    except PingError as error:
        return False, f"{error}."
    said = [
        f"{a.address} answered in {a.ms:.0f} ms" if a.ms is not None else f"{a.address} is silent"
        for a in answers
    ]
    return all(a.ms is not None for a in answers), f"{'; '.join(said)}."


def _test_router(config: RouterConfig, community: str) -> tuple[bool, str]:
    try:
        read_router(config.url, community, config.port)
    except SnmpError as error:
        return False, f"{error}."
    return True, f"The router answered, and {config.port} is there."


def _run_test(row: IntegrationTest) -> tuple[bool, str]:
    if row.key == "dns":
        return _test_dns(DnsConfig.model_validate(row.config))
    if row.key == "wan":
        return _test_wan(WanConfig.model_validate(row.config))
    if row.key == "router":
        return _test_router(RouterConfig.model_validate(row.config), row.secret or "")
    if row.key == "influxdb":
        return _test_influx(InfluxConfig.model_validate(row.config), row.secret or "")
    if row.key == "pihole":
        return _test_pihole(PiholeConfig.model_validate(row.config), row.secret or "")
    return _test_unifi(UnifiConfig.model_validate(row.config), row.secret or "")


def run_tests(session: Session, now: datetime) -> int:
    """Run the Tests that are waiting. The monitor calls this on every pass."""
    waiting = session.scalars(
        select(IntegrationTest)
        .where(IntegrationTest.finished_at.is_(None))
        .with_for_update(skip_locked=True)
    ).all()
    ran = 0
    for row in waiting:
        if now - row.requested_at > TEST_EXPIRES:
            session.delete(row)
            continue
        try:
            row.ok, row.text = _run_test(row)
        except Exception as error:
            # The monitor goes on whatever a test does. The error may name what is private.
            log.warning("test of %s broke: %s", row.key, type(error).__name__)
            row.ok, row.text = False, "The test could not be run."
        row.secret, row.finished_at = None, now
        ran += 1
    session.flush()
    return ran
