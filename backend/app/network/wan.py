"""The WAN module (PRD-0007): is the internet working, and if not, is it the router?

Three jobs run beside the monitor's scan loop, each in its own thread (`start_wan`), so none
of them delays a device check:

- **Pings** every 30 seconds, to the router and to each outside address. `judge` turns them
  into events, and each event into one alert when it begins and one when it ends.
- **The router's figures** every minute, while they are set up.
- **The speed test**, when it is due or asked for.

An outage begins once every outside address has been silent for 2 minutes: it is the router's
when the router is silent too, and the internet's otherwise. A router that ignores pings while
the internet works is no outage. A connection is poor when every outside address is slow or
loses pings throughout the set time, so one address having a bad day raises nothing.

The pings are judged in memory. After a restart they start afresh, and an event that was open
stays open until new ones say it is over.
"""

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Float, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import engine
from app.network.alerts import AlertRules, default_notifier, send_alert
from app.network.dns_state import server_device
from app.network.integrations import (
    WanConfig,
    note_result,
    read_integrations,
    router_row,
    wan_config,
)
from app.network.models import (
    Activity,
    Device,
    WanEvent,
    WanPing,
    WanRouter,
    WanSpeed,
    WanState,
)
from app.network.notifier import Notifier
from app.network.ping import Answer, PingError, ping_all
from app.network.settings import read_settings
from app.network.snmp import RouterRead, SnmpError, read_router
from app.network.speed import Speed, SpeedError, measure_speed
from app.network.words import clock, clock_on, length

log = logging.getLogger(__name__)

PING_SECONDS = 30
ROUTER_SECONDS = 60
SPEED_LOOK_SECONDS = 5
DOWN_FOR = timedelta(minutes=2)
# Rounds that must answer before an outage is over, so one lucky ping does not end it.
BACK_ROUNDS = 2
# Rounds further apart than this do not belong together: nobody was looking in between.
ROUND_GAP = timedelta(minutes=2)
# The page's figures are old after this long without a round.
STALE = timedelta(minutes=3)
# A speed test still marked as running after this was cut short.
SPEED_LIMIT = timedelta(minutes=2)
# Counters further apart than this say nothing about the traffic now.
COUNTER_GAP = timedelta(minutes=5)

type EventKind = Literal["internet_down", "router_unreachable", "poor"]
type Pinger = Callable[[Sequence[str]], list[Answer]]


@dataclass(frozen=True)
class Round:
    at: datetime
    # None when the router's address is not known.
    router: Answer | None
    outside: tuple[Answer, ...]

    @property
    def outage(self) -> EventKind | None:
        if any(a.ms is not None for a in self.outside):
            return None
        if self.router is not None and self.router.ms is None:
            return "router_unreachable"
        return "internet_down"


@dataclass(frozen=True)
class Verdict:
    """What the latest round changed: the open event ends, another begins, or both."""

    ended_at: datetime | None = None
    begins: EventKind | None = None
    began_at: datetime | None = None


NOTHING = Verdict()


def _over(rounds: Sequence[Round], target: int, config: WanConfig) -> bool:
    """Whether one outside address was slow or lost too many pings over `rounds`."""
    latency, loss = _quality([r.outside[target] for r in rounds])
    return latency is None or latency > config.latency_ms or loss > config.loss_percent


def _quality(answers: Sequence[Answer]) -> tuple[float | None, float]:
    sent = sum(a.sent for a in answers)
    got = sum(a.sent - a.lost for a in answers)
    total = sum((a.ms or 0) * (a.sent - a.lost) for a in answers)
    return (total / got if got else None), (100 * (sent - got) / sent if sent else 0)


def judge(rounds: Sequence[Round], config: WanConfig, open_kind: EventKind | None) -> Verdict:
    """Decide from the rounds so far, oldest first, given the event that is open."""
    now, outage = rounds[-1].at, rounds[-1].outage
    if outage is not None:
        silent = _trailing(rounds, lambda r: r.outage is not None)
        same = _trailing(rounds, lambda r: r.outage == outage)
        if open_kind in ("internet_down", "router_unreachable"):
            if open_kind != outage and now - same[0].at >= DOWN_FOR:
                return Verdict(ended_at=same[0].at, begins=outage, began_at=same[0].at)
            return NOTHING
        if now - silent[0].at < DOWN_FOR:
            return NOTHING
        began = silent[0].at
        return Verdict(ended_at=began if open_kind else None, begins=outage, began_at=began)
    if open_kind in ("internet_down", "router_unreachable"):
        back = _trailing(rounds, lambda r: r.outage is None)
        return Verdict(ended_at=back[0].at) if len(back) >= BACK_ROUNDS else NOTHING

    span = timedelta(minutes=config.poor_minutes)
    window = [r for r in rounds if now - r.at <= span]
    # Rounds are never exactly 30 seconds apart.
    if now - window[0].at < span - timedelta(seconds=PING_SECONDS + 5) or len(window) < 3:
        return NOTHING
    targets = range(len(config.targets))
    if open_kind == "poor":
        if all(_over(window, t, config) for t in targets):
            return NOTHING
        return Verdict(ended_at=now)
    # Bad in every third of the time, so a short blip is not taken for a poor connection.
    size = len(window) / 3
    thirds = [window[round(i * size) : round((i + 1) * size)] for i in range(3)]
    if all(_over(part, t, config) for part in thirds for t in targets):
        return Verdict(begins="poor", began_at=window[0].at)
    return NOTHING


def _trailing(rounds: Sequence[Round], wanted: Callable[[Round], bool]) -> list[Round]:
    found: list[Round] = []
    for one in reversed(rounds):
        if not wanted(one):
            break
        found.insert(0, one)
    return found


# --- Recording -------------------------------------------------------------------------------


def _state(session: Session) -> WanState:
    session.execute(insert(WanState).values(singleton=True).on_conflict_do_nothing())
    return session.get_one(WanState, True)


def open_event(session: Session) -> WanEvent | None:
    return session.scalar(select(WanEvent).where(WanEvent.ended_at.is_(None)))


class Watch:
    """The pings, and what they mean. `gateway` is the router the monitor found itself."""

    def __init__(self, gateway: str | None, pinger: Pinger = ping_all) -> None:
        self.gateway = gateway
        self.pinger = pinger
        self.rounds: deque[Round] = deque(maxlen=150)
        self.made_for: tuple[str | None, list[str]] | None = None

    def round(
        self, session: Session, clock_now: Callable[[], datetime], notifier: Notifier | None = None
    ) -> bool:
        """Ping once, record it and send the alerts it raises. False while the module is off."""
        config = wan_config(session)
        if config is None:
            self.rounds.clear()
            return False
        router = config.router or self.gateway
        # The pings take seconds; hold no transaction open meanwhile.
        session.commit()
        at = clock_now()
        try:
            answers = self.pinger([*([router] if router else []), *config.targets])
        except PingError as error:
            note_result(session, "wan", str(error), at)
            return True
        # Saved meanwhile with other settings: these answers are not about those.
        if wan_config(session, lock=True) != config:
            return True
        made_for = (router, config.targets)
        if self.made_for != made_for or (self.rounds and at - self.rounds[-1].at > ROUND_GAP):
            self.rounds.clear()
            self.made_for = made_for
        first = answers[0] if router else None
        latest = Round(at, first, tuple(answers[1:] if router else answers))
        self.rounds.append(latest)
        _record(session, latest)
        note_result(session, "wan", None, at)
        self._act(session, config, router, notifier or default_notifier())
        session.flush()
        return True

    def _act(
        self, session: Session, config: WanConfig, router: str | None, notifier: Notifier
    ) -> None:
        event = open_event(session)
        now = self.rounds[-1].at
        kind: Any = event.kind if event is not None else None
        verdict = judge(self.rounds, config, kind)
        if event is not None and verdict.ended_at is not None:
            event.ended_at = max(verdict.ended_at, event.started_at)
            session.flush()
            if verdict.begins is None:
                _alert(session, notifier, "wan_over", "working", _end_words(event, now), now)
                # What came before is over and judged.
                while self.rounds[0].at < event.ended_at:
                    self.rounds.popleft()
        if verdict.begins is None or verdict.began_at is None:
            return
        session.add(WanEvent(kind=verdict.begins, started_at=verdict.began_at))
        reason = None
        if verdict.begins == "internet_down":
            alert = "wan_down"
            still = f"The router at {router} still answers, but nothing" if router else "Nothing"
            text = f"The internet is down. {still} outside has since {clock(verdict.began_at)}."
        elif verdict.begins == "router_unreachable":
            alert = "wan_router"
            text = (
                f"The router is not answering. Nothing has come back from {router} since "
                f"{clock(verdict.began_at)}, so the internet is out too."
            )
            if _router_alerted(session, router):
                reason = "No alert. The router's own Down alert covers it."
        else:
            alert = "wan_poor"
            window = [r for r in self.rounds if r.at >= verdict.began_at]
            latency, loss = _quality([a for r in window for a in r.outside])
            took = f"answers took {latency:.0f} ms and " if latency is not None else ""
            text = (
                f"The internet connection is poor. Over the last {config.poor_minutes} minutes "
                f"{took}{loss:.0f}% of pings were lost."
            )
        _alert(session, notifier, alert, verdict.begins, text, now, reason)


def _router_alerted(session: Session, router: str | None) -> bool:
    """Whether the router, as a watched device, is Down and so already raised its alert."""
    known = server_device(session, router) if router else None
    device = session.get(Device, known.id) if known else None
    return device is not None and device.watched and device.state == "down"


def _end_words(event: WanEvent, now: datetime) -> str:
    ended = event.ended_at or now
    lasted = f"{length(ended - event.started_at)}, from {clock_on(event.started_at, now)}"
    if event.kind == "internet_down":
        return f"The internet is back. It was down for {lasted}."
    if event.kind == "router_unreachable":
        return f"The router is back, and so is the internet. They were out for {lasted}."
    return f"The internet connection is good again. It was poor for {lasted}."


def _alert(
    session: Session,
    notifier: Notifier,
    kind: str,
    state: str,
    text: str,
    now: datetime,
    reason: str | None = None,
) -> None:
    entry = Activity(
        at=now, kind="wan_changed", detail=text, source="monitor", after={"state": state}
    )
    session.add(entry)
    session.flush()
    rules = AlertRules(settings=read_settings(session).values, notifier=notifier, observed_at=now)
    # Nothing leaves the house during an outage, so it is tried again (R16).
    send_alert(session, rules, entry, kind, text, now, now, reason_not_sent=reason, retry=True)


def _record(session: Session, latest: Round) -> None:
    answers = [(a, False) for a in latest.outside]
    if latest.router is not None:
        answers.insert(0, (latest.router, True))
    minute = latest.at.replace(second=0, microsecond=0)
    for answer, is_router in answers:
        new = insert(WanPing).values(
            minute=minute,
            target=answer.address,
            is_router=is_router,
            sent=answer.sent,
            lost=answer.lost,
            total_ms=(answer.ms or 0) * (answer.sent - answer.lost),
        )
        session.execute(
            new.on_conflict_do_update(
                index_elements=[WanPing.minute, WanPing.target],
                set_={
                    "sent": WanPing.sent + new.excluded.sent,
                    "lost": WanPing.lost + new.excluded.lost,
                    "total_ms": WanPing.total_ms + new.excluded.total_ms,
                },
            )
        )
    state = _state(session)
    state.checked_at = latest.at
    state.latest = [
        {
            "address": a.address,
            "is_router": is_router,
            "loss": 100 * a.lost / a.sent if a.sent else 0,
            "ms": a.ms,
        }
        for a, is_router in answers
    ]


type RouterReader = Callable[[str, str, str], RouterRead]


def read_router_figures(
    session: Session, clock_now: Callable[[], datetime], read: RouterReader = read_router
) -> bool:
    saved = router_row(session)
    if saved is None:
        return False
    config, community = saved
    session.commit()
    problem, figures = None, None
    try:
        figures = read(config.url, community, config.port)
    except SnmpError as error:
        problem = str(error)
    now = clock_now()
    if router_row(session) != saved:
        return True
    note_result(session, "router", problem, now)
    if figures is None:
        return True
    state = _state(session)
    before, read_at = state.router, state.router_read_at
    cpu = figures.cpu
    if before is not None and read_at is not None and timedelta(0) < now - read_at <= COUNTER_GAP:
        seconds = (now - read_at).total_seconds()
        received = figures.received - before["received"]
        sent = figures.sent - before["sent"]
        # Lower counters mean the router restarted in between.
        if received >= 0 and sent >= 0:
            if cpu is None:
                cpu = _cpu(before.get("idle"), figures.idle, seconds)
            session.add(
                WanRouter(
                    at=now,
                    received=received / seconds,
                    sent=sent / seconds,
                    cpu=cpu,
                    memory=figures.memory,
                    ports=_port_rates(before.get("ports") or {}, figures.ports, seconds),
                )
            )
    state.router = {
        "uptime": figures.uptime_seconds,
        "received": figures.received,
        "sent": figures.sent,
        "errors": figures.errors,
        "cpu": cpu,
        "memory": figures.memory,
        "idle": figures.idle,
        "ports": figures.ports,
    }
    state.router_read_at = now
    session.flush()
    return True


def _cpu(
    before: Sequence[int] | None, after: tuple[int, int] | None, seconds: float
) -> float | None:
    """Percent in use between two reads, from the ticks not spent idle (100 a second each)."""
    if before is None or after is None or after[0] < before[0]:
        return None
    return min(100.0, max(0.0, 100 - (after[0] - before[0]) / (seconds * after[1])))


def _port_rates(
    before: dict[str, Sequence[int]], after: dict[str, tuple[int, int]], seconds: float
) -> dict[str, list[float]]:
    """Bytes a second for each port that carried anything. An unplugged one is left out."""
    rates = {}
    for name, now in after.items():
        then = before.get(name)
        if then is None or now[0] < then[0] or now[1] < then[1] or list(now) == list(then):
            continue
        rates[name] = [
            round((now[0] - then[0]) / seconds, 1),
            round((now[1] - then[1]) / seconds, 1),
        ]
    return rates


def request_speed_test(session: Session, now: datetime) -> bool:
    if wan_config(session) is None:
        return False
    _state(session).speed_requested_at = now
    session.flush()
    return True


def run_speed_test_if_due(
    session: Session,
    clock_now: Callable[[], datetime],
    measure: Callable[[], Speed] = measure_speed,
) -> bool:
    config = wan_config(session)
    if config is None:
        return False
    state = _state(session)
    now = clock_now()
    tried = state.speed_tried_at
    due = config.speed_hours is not None and (
        tried is None or now - tried >= timedelta(hours=config.speed_hours)
    )
    event = open_event(session)
    down = event is not None and event.kind != "poor"
    if state.speed_requested_at is None and (not due or down):
        return False
    state.speed_requested_at, state.speed_started_at = None, now
    # Shown as running on the page while it does.
    session.commit()
    speed, problem = None, None
    try:
        speed = measure()
    except SpeedError as error:
        problem = str(error)
    except Exception as error:
        log.warning("speed test broke: %s", type(error).__name__)
        problem = "The speed test could not be run"
    state = _state(session)
    state.speed_started_at, state.speed_tried_at, state.speed_note = None, clock_now(), problem
    if speed is not None:
        session.add(WanSpeed(at=clock_now(), down_mbps=speed.down_mbps, up_mbps=speed.up_mbps))
    session.flush()
    return True


# --- Running ---------------------------------------------------------------------------------


def start_wan(gateway: str | None, clock_now: Callable[[], datetime]) -> None:
    """Start the three jobs. Each goes on whatever happens in it."""
    watch = Watch(gateway)
    jobs: list[tuple[str, int, Callable[[Session], object]]] = [
        ("WAN pings", PING_SECONDS, lambda s: watch.round(s, clock_now)),
        ("Router figures", ROUTER_SECONDS, lambda s: read_router_figures(s, clock_now)),
        ("Speed test", SPEED_LOOK_SECONDS, lambda s: run_speed_test_if_due(s, clock_now)),
    ]
    for name, seconds, work in jobs:
        threading.Thread(target=_repeat, args=(name, seconds, work), daemon=True).start()


def _repeat(name: str, seconds: int, work: Callable[[Session], object]) -> None:
    while True:
        began = time.monotonic()
        try:
            with Session(engine()) as session:
                work(session)
                session.commit()
        except Exception as error:
            # The type only: the text could name what is private.
            log.warning("%s not recorded: %s", name, type(error).__name__)
        time.sleep(max(1.0, seconds - (time.monotonic() - began)))


# --- The page --------------------------------------------------------------------------------

# How far back each range goes, and how long one point on a graph is.
SPANS = {
    "1h": (timedelta(hours=1), timedelta(minutes=1)),
    "6h": (timedelta(hours=6), timedelta(minutes=1)),
    "24h": (timedelta(hours=24), timedelta(minutes=2)),
    "7d": (timedelta(days=7), timedelta(minutes=10)),
}
# Speed tests are hours apart, so a shorter graph would be empty.
SPEED_SPAN = timedelta(days=7)
EVENTS_SHOWN = 20


class Target(BaseModel):
    address: str
    is_router: bool
    ms: float | None
    loss: float


class PingLine(BaseModel):
    """One target's history, one value for each of the page's `times`; null without pings."""

    address: str
    is_router: bool
    ms: list[float | None]
    loss: list[float | None]


class SpeedRead(BaseModel):
    at: datetime
    down_mbps: float
    up_mbps: float


class Line(BaseModel):
    """One line on a graph, with the highest minute in each point so that bursts show. The
    average is over every minute, not over those."""

    values: list[float | None]
    now: float | None
    average: float | None
    highest: float | None


class PortTraffic(BaseModel):
    name: str
    received: Line
    sent: Line


class RouterFigures(BaseModel):
    port: str
    read_at: datetime | None
    uptime: float | None
    errors: int | None
    cpu: float | None
    memory: float | None
    times: list[datetime]
    received: Line
    sent: Line
    cpu_line: Line
    memory_line: Line
    # Every port that carried anything, the internet port included, by name.
    ports: list[PortTraffic]
    failing_since: datetime | None
    note: str | None


class EventRead(BaseModel):
    kind: str
    started_at: datetime
    ended_at: datetime | None


class WanPage(BaseModel):
    enabled: bool
    state: Literal[
        "waiting", "working", "silent", "poor", "internet_down", "router_unreachable", "no_data"
    ] = "waiting"
    since: datetime | None = None
    checked_at: datetime | None = None
    note: str | None = None
    targets: list[Target] = []
    times: list[datetime] = []
    pings: list[PingLine] = []
    speed_hours: int | None = None
    speed_running: bool = False
    speed_note: str | None = None
    speeds: list[SpeedRead] = []
    # Null while the router's figures are not set up.
    router: RouterFigures | None = None
    events: list[EventRead] = []


def _pings(
    session: Session, start: datetime, now: datetime, step: timedelta, shown: dict[str, bool]
) -> tuple[list[datetime], list[PingLine]]:
    bucket = func.date_bin(step, WanPing.minute, start).label("bucket")
    got = func.sum(WanPing.sent - WanPing.lost)
    rows = session.execute(
        select(
            WanPing.target,
            bucket,
            cast(func.sum(WanPing.total_ms), Float) / func.nullif(got, 0),
            100.0 * func.sum(WanPing.lost) / func.nullif(func.sum(WanPing.sent), 0),
        )
        .where(WanPing.minute >= start)
        .group_by(WanPing.target, bucket)
    ).all()
    times = []
    at = start
    while at <= now:
        times.append(at)
        at += step
    ms = {(t, b): v for t, b, v, _ in rows}
    loss = {(t, b): v for t, b, _, v in rows}
    if rows:
        # Before the first ping there is nothing to draw, nor in a minute just begun.
        measured = [b for _, b, _, _ in rows]
        times = [t for t in times if min(measured) <= t <= max(measured)]
    else:
        times = []
    lines = [
        PingLine(
            address=address,
            is_router=is_router,
            ms=[ms.get((address, t)) for t in times],
            loss=[
                None if (v := loss.get((address, t))) is None else round(float(v), 1) for t in times
            ],
        )
        for address, is_router in shown.items()
    ]
    return times, lines


def _line(points: Sequence[tuple[int, float | None]], length: int) -> Line:
    """Put each minute's value in its point. A single empty point between two is joined up:
    the router is read about once a minute, so now and then a minute has no read."""
    values: list[float | None] = [None] * length
    seen = [(i, v) for i, v in points if v is not None]
    for i, value in seen:
        known = values[i]
        values[i] = value if known is None else max(known, value)
    for i in range(1, length - 1):
        if values[i] is None and values[i - 1] is not None:
            values[i] = values[i + 1]
    every = [v for _, v in seen]
    return Line(
        values=[None if v is None else round(v, 1) for v in values],
        now=every[-1] if every else None,
        average=sum(every) / len(every) if every else None,
        highest=max(every, default=None),
    )


def _by_number(name: str) -> list[tuple[int, str]]:
    """eth2 before eth10."""
    return [(int(part), "") if part.isdigit() else (-1, part) for part in re.split(r"(\d+)", name)]


def _router(
    session: Session, state: WanState | None, start: datetime, step: timedelta
) -> RouterFigures | None:
    read = read_integrations(session).router
    if not read.enabled or read.config is None:
        return None
    rows = session.execute(
        select(
            WanRouter.at,
            WanRouter.received,
            WanRouter.sent,
            WanRouter.cpu,
            WanRouter.memory,
            WanRouter.ports,
        )
        .where(WanRouter.at >= start)
        .order_by(WanRouter.at)
    ).all()
    points = [(r.at - start) // step for r in rows]
    first = points[0] if points else 0
    length = points[-1] - first + 1 if points else 0
    points = [p - first for p in points]

    def line(values: list[float | None]) -> Line:
        return _line(list(zip(points, values, strict=True)), length)

    names = sorted({name for r in rows for name in r.ports or {}}, key=_by_number)
    figures = (state.router if state is not None else None) or {}
    return RouterFigures(
        port=read.config.port,
        read_at=state.router_read_at if state is not None else None,
        uptime=figures.get("uptime"),
        errors=figures.get("errors"),
        cpu=figures.get("cpu"),
        memory=figures.get("memory"),
        times=[start + (first + i) * step for i in range(length)],
        received=line([r.received for r in rows]),
        sent=line([r.sent for r in rows]),
        cpu_line=line([r.cpu for r in rows]),
        memory_line=line([r.memory for r in rows]),
        ports=[
            PortTraffic(
                name=name,
                # A port left out of a minute carried nothing in it.
                received=line([_rate(r.ports, name, 0) for r in rows]),
                sent=line([_rate(r.ports, name, 1) for r in rows]),
            )
            for name in names
        ],
        failing_since=read.failing_since,
        note=read.note,
    )


def _rate(ports: dict[str, list[float]] | None, name: str, way: int) -> float | None:
    if ports is None:
        return None
    return ports[name][way] if name in ports else 0.0


def read_wan_page(session: Session, span: str, now: datetime) -> WanPage:
    config = wan_config(session)
    if config is None:
        return WanPage(enabled=False)
    state = session.get(WanState, True)
    checked = state.checked_at if state is not None else None
    event = open_event(session)
    back, step = SPANS[span]
    # On the minute, so that a point holds the same pings on every read of the page.
    start = _floor(now - back, step)
    targets = [Target(**t) for t in (state.latest if state is not None else None) or []]
    times, lines = _pings(session, start, now, step, {t.address: t.is_router for t in targets})
    running = state.speed_started_at if state is not None else None
    page = WanPage(
        enabled=True,
        checked_at=checked,
        note=read_integrations(session).wan.note,
        targets=targets,
        times=times,
        pings=lines,
        speed_hours=config.speed_hours,
        speed_running=state is not None
        and (
            state.speed_requested_at is not None
            or (running is not None and now - running < SPEED_LIMIT)
        ),
        speed_note=state.speed_note if state is not None else None,
        speeds=[
            SpeedRead(at=s.at, down_mbps=s.down_mbps, up_mbps=s.up_mbps)
            for s in session.scalars(
                select(WanSpeed).where(WanSpeed.at >= now - SPEED_SPAN).order_by(WanSpeed.at)
            )
        ],
        router=_router(session, state, start, step),
        events=[
            EventRead(kind=e.kind, started_at=e.started_at, ended_at=e.ended_at)
            for e in session.scalars(
                select(WanEvent).order_by(WanEvent.started_at.desc()).limit(EVENTS_SHOWN)
            )
        ],
    )
    if checked is None:
        page.state = "waiting"
    elif now - checked > STALE:
        page.state, page.since = "no_data", checked
    elif event is not None:
        kind: Any = event.kind
        page.state, page.since = kind, event.started_at
    elif targets and all(t.ms is None for t in targets if not t.is_router):
        # Not long enough to call it an outage.
        page.state = "silent"
    else:
        page.state = "working"
    return page


def _floor(at: datetime, step: timedelta) -> datetime:
    epoch = datetime(2000, 1, 1, tzinfo=at.tzinfo)
    return epoch + ((at - epoch) // step) * step
