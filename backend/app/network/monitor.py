"""The `monitor` service: `python -m app.network.monitor`.

At start it works out the range from its own address and records it, then loops: write the
heartbeat, wait while the range is unconfirmed (R1), and run a check once per check
interval (R7). A heartbeat gap longer than two check intervals is recorded as one No data
period (R20). Once a day it deletes history older than the retention setting (R61); the
summary of alerts held for quiet hours is posted by the first check after they end (R54).
The compose health check reads a heartbeat file with `--healthcheck`.
"""

import logging
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.network.checks import (
    close_no_data,
    monitor_state,
    record_closed_no_data,
    run_check,
)
from app.network.models import Address, NoDataPeriod
from app.network.retention import run_retention_if_due
from app.network.scanner import (
    ArpScanner,
    FakeScanner,
    HostNetwork,
    Scanner,
    read_host_network,
)
from app.network.settings import read_settings

log = logging.getLogger("app.network.monitor")

HEARTBEAT = Path("/tmp/outpost-monitor-heartbeat")
BEAT_SECONDS = 5
STALE_SECONDS = 30
# A heartbeat older than this many check intervals means the monitor was off.
GAP_INTERVALS = 2
# A device silent for longer than this is only looked for by the whole-range sweep.
KNOWN_FOR = timedelta(days=1)

type Clock = Callable[[], datetime]
type TickResult = Literal["waiting", "idle", "checked"]


def is_alive(heartbeat: Path, now: float, stale_after: float = STALE_SECONDS) -> bool:
    try:
        return now - heartbeat.stat().st_mtime < stale_after
    except FileNotFoundError:
        return False


def utc_now() -> datetime:
    return datetime.now(UTC)


def heartbeat_gap(check_interval_seconds: int) -> timedelta:
    return timedelta(seconds=GAP_INTERVALS * check_interval_seconds)


def note_heartbeat(session: Session, now: datetime) -> NoDataPeriod | None:
    """Write the heartbeat; if the last one is too old, record the gap as No data."""
    state = monitor_state(session)
    interval = read_settings(session).values.check_interval_seconds
    last = state.heartbeat_at
    period = None
    if last is not None and now - last > heartbeat_gap(interval):
        # A router-silent period still open ended when the monitor stopped.
        close_no_data(session, "gateway_silent", last)
        period = record_closed_no_data(session, "monitor_off", last, now)
    state.heartbeat_at = now
    state.updated_at = now
    return period


def startup(session: Session, now: datetime, host: HostNetwork | None) -> None:
    """Record the range found from the monitor's own address and any time it was off."""
    state = monitor_state(session)
    if host is not None and host.network is not None:
        state.range_found = str(host.network)
    note_heartbeat(session, now)


def recently_seen(session: Session, now: datetime) -> dict[str, IPv4Address]:
    """The addresses that answered in the last day, for the scanner to ask again if missed."""
    rows = session.execute(
        select(Address.hardware_address, Address.ip_address).where(
            Address.last_seen_at >= now - KNOWN_FOR
        )
    )
    return {row.hardware_address: IPv4Address(row.ip_address) for row in rows}


def tick(session: Session, scanner: Scanner, clock: Clock) -> TickResult:
    """One pass of the loop. Scans only when the range is confirmed and a check is due."""
    now = clock()
    note_heartbeat(session, now)
    run_retention_if_due(session, now)
    settings = read_settings(session).values
    if settings.network_range is None:
        return "waiting"
    state = monitor_state(session)
    interval = timedelta(seconds=settings.check_interval_seconds)
    if state.last_check_started_at is not None and now - state.last_check_started_at < interval:
        return "idle"
    scan = scanner.scan(IPv4Network(settings.network_range), recently_seen(session, now))
    run_check(session, scan, clock(), started_at=now)
    return "checked"


def build_scanner(host: HostNetwork | None) -> Scanner:
    settings = get_settings()
    if settings.scanner == "fake":
        return FakeScanner(Path(settings.fake_network_file))
    if host is None:
        log.warning("no default route found; arp-scan will pick an interface itself")
        return ArpScanner(interface=None, gateway=None)
    return ArpScanner(interface=host.interface, gateway=host.gateway)


def find_host_network() -> HostNetwork | None:
    try:
        return read_host_network(Path(get_settings().route_table_file).read_text())
    except OSError as error:
        log.warning("cannot read the route table: %s", error)
        return None


def run(heartbeat: Path = HEARTBEAT) -> None:
    logging.basicConfig(level=logging.INFO, format="monitor: %(message)s")
    host = find_host_network()
    scanner = build_scanner(host)
    # The api applies migrations on start; until it has, the tables may not exist yet.
    while True:
        heartbeat.touch()
        try:
            with Session(engine()) as session, session.begin():
                startup(session, utc_now(), host)
            break
        except SQLAlchemyError as error:
            log.warning("database not ready: %s", type(error).__name__)
            time.sleep(BEAT_SECONDS)
    log.info("started; range found %s", host.network if host else "nothing")
    last: TickResult | None = None
    while True:
        heartbeat.touch()
        try:
            with Session(engine()) as session, session.begin():
                result = tick(session, scanner, utc_now)
            if result == "waiting" and last != "waiting":
                log.info("waiting for the network range to be confirmed")
            if result == "checked" and last != "checked":
                log.info("checking")
            if result != "idle":
                last = result
        except SQLAlchemyError as error:
            log.warning("check not recorded: %s", error)
        time.sleep(BEAT_SECONDS)


def main(argv: list[str]) -> int:
    if "--healthcheck" in argv:
        return 0 if is_alive(HEARTBEAT, time.time()) else 1
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
