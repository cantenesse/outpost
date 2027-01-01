"""Device Health (PRD-0006): keep the latest readings, say when they stop, and what the page
shows."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.network.alerts import AlertRules, default_notifier, send_alert
from app.network.influx import WINDOWS, Influx, InfluxError
from app.network.integrations import (
    InfluxConfig,
    influx_row,
    note_result,
    read_integrations,
)
from app.network.models import Activity, HealthState
from app.network.notifier import Notifier
from app.network.settings import read_settings
from app.network.words import clock_on

EVERY = timedelta(seconds=60)
# The longer ranges barely move in a minute, so the machine is not asked as often.
RANGE_EVERY = {
    "1h": EVERY,
    "6h": EVERY,
    "24h": timedelta(minutes=5),
    "7d": timedelta(minutes=15),
}
# A longer silence from the monitor itself means nothing was being watched.
WATCH_GAP = timedelta(minutes=3)

type Span = Literal["1h", "6h", "24h", "7d"]
type InfluxMaker = Callable[[InfluxConfig, str], Influx]


def make_influx(config: InfluxConfig, token: str) -> Influx:
    return Influx(
        config.url,
        token,
        config.org,
        config.bucket,
        config.host,
        config.interface,
        config.verify_tls,
    )


def read_health_if_due(
    session: Session,
    clock_now: Callable[[], datetime],
    notifier: Notifier | None = None,
    make: InfluxMaker = make_influx,
) -> bool:
    """Once a minute while InfluxDB is on: read, record, and send the alerts."""
    saved = influx_row(session)
    if saved is None:
        return False
    config, token = saved
    now = clock_now()
    state = session.get(HealthState, True)
    if state is None:
        state = HealthState(singleton=True, data={}, watching_since=now)
        session.add(state)
    elif state.tried_at is not None:
        if now - state.tried_at < EVERY:
            return False
        if now - state.tried_at > WATCH_GAP:
            state.watching_since = now
    state.tried_at = now

    client = make(config, token)
    problem = None
    data = dict(state.data)
    try:
        current = client.current()
        heard = current.pop("at")
        if heard is not None:
            state.last_reading_at = datetime.fromisoformat(heard)
            data["current"] = current
        ranges = dict(data.get("ranges", {}))
        for span in WINDOWS:
            last = ranges.get(span)
            if last is None or now - datetime.fromisoformat(last["read_at"]) >= RANGE_EVERY[span]:
                ranges[span] = {"read_at": now.isoformat(), **client.history(span)}
        data["ranges"] = ranges
        state.read_at = now
    except InfluxError as error:
        problem = str(error)
    finally:
        client.close()
    state.data = data
    note_result(session, "influxdb", problem, now)
    _alerts(session, config, state, problem, now, notifier or default_notifier())
    session.flush()
    return True


def _alerts(
    session: Session,
    config: InfluxConfig,
    state: HealthState,
    problem: str | None,
    now: datetime,
    notifier: Notifier,
) -> None:
    delay = timedelta(minutes=config.alert_minutes)
    heard = state.last_reading_at
    if state.stopped_at is None:
        since = max(heard or state.watching_since, state.watching_since)
        if now - since < delay:
            return
        state.stopped_at = now
        why = (
            f"{problem}."
            if problem
            else "InfluxDB answers, so check Telegraf and the machine itself."
        )
        last = f"The last reading was at {clock_on(heard, now)}. " if heard else ""
        text = f"No readings from {config.host} for {config.alert_minutes} minutes. {last}{why}"
        kind, change = "health_stopped", "stopped"
    elif heard is not None and now - heard < delay:
        state.stopped_at = None
        text = f"Readings from {config.host} are arriving again."
        kind, change = "health_returned", "returned"
    else:
        return
    entry = Activity(
        at=now, kind="health_changed", detail=text, source="monitor", after={"state": change}
    )
    session.add(entry)
    session.flush()
    rules = AlertRules(settings=read_settings(session).values, notifier=notifier, observed_at=now)
    send_alert(session, rules, entry, kind, text, now, now, retry=True)


# --- The page --------------------------------------------------------------------------------


class Current(BaseModel):
    cpu: float | None
    memory: float | None
    disk: float | None
    uptime: float | None


class Use(BaseModel):
    at: datetime
    cpu: float
    memory: float


class Net(BaseModel):
    at: datetime
    received: float
    sent: float


class Status(BaseModel):
    name: str
    state: Literal["working", "failing", "waiting", "off"]
    note: str | None = None


class HealthPage(BaseModel):
    enabled: bool
    machine: str | None = None
    interface: str | None = None
    read_at: datetime | None = None
    last_reading_at: datetime | None = None
    failing_since: datetime | None = None
    note: str | None = None
    status: list[Status] = []
    current: Current | None = None
    use: list[Use] = []
    net: list[Net] = []


def read_health_page(session: Session, span: Span, now: datetime) -> HealthPage:
    all_integrations = read_integrations(session)
    influx, pihole = all_integrations.influxdb, all_integrations.pihole
    if not influx.enabled or influx.config is None:
        return HealthPage(enabled=False)
    state = session.get(HealthState, True)
    data: dict[str, Any] = state.data if state is not None else {}
    heard = state.last_reading_at if state is not None else None
    delay = timedelta(minutes=influx.config.alert_minutes)
    if heard is None:
        telegraf = "waiting"
    else:
        telegraf = "working" if now - heard < delay else "failing"
    database = "failing" if influx.failing_since else "waiting"
    if database == "waiting" and state is not None and state.read_at is not None:
        database = "working"
    if not pihole.enabled:
        dns = "off"
    elif pihole.failing_since:
        dns = "failing"
    else:
        dns = "working" if pihole.last_ok_at else "waiting"
    wanted = data.get("ranges", {}).get(span, {})
    return HealthPage(
        enabled=True,
        machine=influx.config.host,
        interface=influx.config.interface,
        read_at=state.read_at if state is not None else None,
        last_reading_at=heard,
        failing_since=influx.failing_since,
        note=influx.note,
        status=[
            Status(name="Telegraf", state=telegraf),
            Status(name="InfluxDB", state=database, note=influx.note),
            Status(name="Pi-hole", state=dns, note=pihole.note),
        ],
        current=data.get("current"),
        use=wanted.get("use", []),
        net=wanted.get("net", []),
    )
