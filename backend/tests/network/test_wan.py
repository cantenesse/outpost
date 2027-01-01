"""The WAN module (PRD-0007): pings, events and alerts, the router, the speed test, the page."""

import http.client
import subprocess
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from sqlalchemy import func, select

from app.network import speed
from app.network.models import (
    Activity,
    Alert,
    Integration,
    WanEvent,
    WanPing,
    WanRouter,
    WanSpeed,
    WanState,
)
from app.network.ping import Answer, PingError, ping
from app.network.retention import delete_old_history
from app.network.snmp import RouterRead, SnmpError, read_router
from app.network.speed import Speed, SpeedError, measure_speed
from app.network.wan import Watch, read_router_figures, read_wan_page, run_speed_test_if_due

from .conftest import at

WAN = "/api/v1/network/integrations/wan"
ROUTER = "/api/v1/network/integrations/router"
PAGE = "/api/v1/network/wan"
COMMUNITY = "not-a-real-community"
CONFIG = {"router": "192.168.1.1", "targets": ["1.1.1.1", "8.8.8.8"]}


class Line:
    """A connection whose addresses answer as they are told to."""

    def __init__(self, db) -> None:
        self.db = db
        self.silent: set[str] = set()
        self.ms = 10.0
        self.lost = 0
        self.broken = False
        self.watch = Watch("192.168.1.1", self.ping)
        self.now = 0

    def ping(self, addresses) -> list[Answer]:
        if self.broken:
            raise PingError("Ping could not be run")
        return [
            Answer(a, 5, 5, None)
            if a in self.silent
            else Answer(a, 5, self.lost, self.ms if a != "192.168.1.1" else 1.0)
            for a in addresses
        ]

    def run(self, seconds: int) -> None:
        for _ in range(seconds // 30):
            self.watch.round(self.db, lambda: at(self.now))
            self.now += 30


@pytest.fixture
def line(signed_in, db) -> Line:
    save(signed_in)
    return Line(db)


def save(client, url=WAN, config=None, **changes):
    return client.put(url, json={"enabled": True, "config": CONFIG | (config or {})} | changes)


def alerts(db) -> list[str]:
    return [a.kind for a in db.scalars(select(Alert).order_by(Alert.changed_at))]


def last_text(db) -> str:
    return db.scalars(select(Alert).order_by(Alert.changed_at.desc())).first().text


def events(db) -> list[tuple[str, float, float | None]]:
    return [
        (
            e.kind,
            (e.started_at - at(0)).total_seconds(),
            None if e.ended_at is None else (e.ended_at - at(0)).total_seconds(),
        )
        for e in db.scalars(select(WanEvent).order_by(WanEvent.started_at))
    ]


ALL = {"1.1.1.1", "8.8.8.8"}


def test_it_is_off_at_first_and_pings_nothing(signed_in, db):
    line = Line(db)
    assert line.watch.round(db, lambda: at(0)) is False
    assert signed_in.get(PAGE).json()["enabled"] is False
    assert signed_in.get("/api/v1/network/monitor").json()["wan"] is False
    assert signed_in.post(f"{PAGE}/speed-test").status_code == 409


def test_the_page_needs_a_session(client):
    assert client.get(PAGE).status_code == 401
    assert client.post(f"{PAGE}/speed-test").status_code == 401


def test_a_working_connection_raises_nothing(line, db, signed_in):
    line.run(1200)

    assert alerts(db) == []
    assert signed_in.get("/api/v1/network/monitor").json()["wan"] is True
    page = read_wan_page(db, "1h", at(1200))
    assert page.state == "working"
    assert [(t.address, t.is_router, t.ms) for t in page.targets] == [
        ("192.168.1.1", True, 1.0),
        ("1.1.1.1", False, 10.0),
        ("8.8.8.8", False, 10.0),
    ]
    assert page.pings[1].ms[0] == 10.0
    assert page.pings[1].loss[0] == 0
    assert len(page.times) == len(page.pings[0].ms) == 20


def test_two_rounds_share_a_minute(line, db):
    line.run(60)
    row = db.get(WanPing, (at(0), "1.1.1.1"))
    assert (row.sent, row.lost, row.total_ms) == (10, 0, 100.0)


def test_the_internet_is_down_after_two_minutes_and_one_alert_says_so(line, db):
    line.run(300)
    line.silent = ALL
    line.run(120)
    assert alerts(db) == []
    assert read_wan_page(db, "1h", at(line.now)).state == "silent"
    line.run(300)
    assert alerts(db) == ["wan_down"]
    assert last_text(db).startswith("The internet is down. The router at 192.168.1.1 still")
    assert read_wan_page(db, "1h", at(line.now)).state == "internet_down"

    line.silent = set()
    line.run(30)
    assert alerts(db) == ["wan_down"]
    line.run(30)

    assert alerts(db) == ["wan_down", "wan_over"]
    assert last_text(db).startswith("The internet is back. It was down for 7 minutes")
    assert events(db) == [("internet_down", 300, 720)]
    line.run(900)
    assert len(alerts(db)) == 2
    kinds = db.scalars(select(Activity.after).where(Activity.kind == "wan_changed")).all()
    assert sorted(k["state"] for k in kinds) == ["internet_down", "working"]


def test_a_silent_router_replaces_the_internet_alert(line, db):
    line.silent = {*ALL, "192.168.1.1"}
    line.run(300)
    assert alerts(db) == ["wan_router"]


def test_one_silent_address_is_no_outage(line, db):
    line.silent = {"1.1.1.1", "192.168.1.1"}
    line.run(1200)
    assert alerts(db) == []


def test_an_outage_that_turns_out_to_be_the_router(line, db):
    line.silent = set(ALL)
    line.run(300)
    line.silent = {*ALL, "192.168.1.1"}
    line.run(300)
    assert alerts(db) == ["wan_down", "wan_router"]
    assert events(db) == [("internet_down", 0, 300), ("router_unreachable", 300, None)]


def test_a_slow_connection_is_poor_until_it_is_not(line, db):
    line.ms = 250.0
    line.run(270)
    assert alerts(db) == []
    line.run(60)
    assert alerts(db) == ["wan_poor"]
    assert "answers took 250 ms" in last_text(db)
    line.ms = 10.0
    line.run(600)
    assert alerts(db) == ["wan_poor", "wan_over"]


def test_lost_pings_make_it_poor(line, db):
    line.lost = 1
    line.run(330)
    assert alerts(db) == ["wan_poor"]
    assert "20% of pings were lost" in last_text(db)


def test_a_blip_is_not_a_poor_connection(line, db):
    line.run(300)
    line.silent = ALL
    line.run(60)
    line.silent = set()
    line.run(600)
    assert alerts(db) == []


def test_a_poor_connection_that_dies_is_an_outage(line, db):
    line.ms = 250.0
    line.run(330)
    line.silent = ALL
    line.run(180)
    assert alerts(db) == ["wan_poor", "wan_down"]
    assert events(db)[0] == ("poor", 0, 330)


def test_a_gap_in_watching_is_not_an_outage(line, db):
    line.silent = ALL
    line.run(60)
    line.now += 3600
    line.run(60)
    assert alerts(db) == []


def test_an_event_open_at_a_restart_still_ends(line, db):
    line.silent = ALL
    line.run(300)
    again = Line(db)
    again.now = line.now + 600
    again.run(60)
    assert alerts(db) == ["wan_down", "wan_over"]


def test_new_addresses_end_an_open_event_quietly(line, db, signed_in):
    line.silent = ALL
    line.run(300)
    save(signed_in, config={"targets": ["9.9.9.9"]})
    assert events(db)[0][2] is not None
    assert alerts(db) == ["wan_down"]


def test_ping_that_cannot_run_is_no_outage(line, db):
    line.broken = True
    line.run(600)
    assert alerts(db) == []
    assert db.get(Integration, "wan").failing_note == "Ping could not be run"


def test_old_figures_are_not_passed_off_as_new(line, db):
    line.run(60)
    assert read_wan_page(db, "1h", at(600)).state == "no_data"


@pytest.mark.parametrize(
    "bad",
    [
        {"targets": []},
        {"targets": ["1.1.1.1"] * 2},
        {"targets": ["example.com"]},
        {"router": "-f"},
        {"loss_percent": 0},
        {"speed_hours": 0},
    ],
)
def test_settings_that_cannot_work_are_refused(signed_in, bad):
    assert save(signed_in, config=bad).status_code == 422


# --- Ping ------------------------------------------------------------------------------------


def said(out="", err="", code=0):
    return lambda argv, *_: subprocess.CompletedProcess(argv, code, out, err)


def test_what_ping_says_is_read():
    some = (
        "5 packets transmitted, 3 received, 40% packet loss, time 812ms\n"
        "rtt min/avg/max/mdev = 7.1/8.25/9.0/0.1 ms\n"
    )
    assert ping("1.1.1.1", said(some)) == Answer("1.1.1.1", 5, 2, 8.25)
    none = "5 packets transmitted, 0 received, +5 errors, 100% packet loss, time 812ms\n"
    assert ping("1.1.1.1", said(none, code=1)) == Answer("1.1.1.1", 5, 5, None)
    no_way = said(err="ping: connect: Network is unreachable", code=2)
    assert ping("1.1.1.1", no_way).ms is None
    with pytest.raises(PingError):
        ping("1.1.1.1", said(err="ping: socket: Operation not permitted", code=2))


# --- The router ------------------------------------------------------------------------------


def router(signed_in, **changes):
    body = {"config": {"url": "192.168.1.1", "port": "eth0"}, "password": COMMUNITY} | changes
    return signed_in.put(ROUTER, json={"enabled": True} | body)


def test_the_community_is_stored_and_never_returned(signed_in, db):
    reply = router(signed_in)
    assert reply.status_code == 200
    assert COMMUNITY not in reply.text
    assert db.get(Integration, "router").secret == COMMUNITY
    moved = router(signed_in, config={"url": "192.168.1.2"}, password=None)
    assert moved.status_code == 422
    assert router(signed_in, password="a b").status_code == 422


def test_traffic_is_the_difference_between_two_reads(signed_in, db):
    router(signed_in)
    reads = iter(
        [
            RouterRead(1000.0, 1000, 500, 0),
            RouterRead(1060.0, 61_000, 30_500, 2),
            # It restarted: lower counters say nothing about traffic.
            RouterRead(5.0, 10, 10, 0),
        ]
    )

    def read(*_):
        return next(reads)

    assert read_router_figures(db, lambda: at(0), read) is False, "the WAN module is off"
    save(signed_in)
    for seconds in (0, 60, 120):
        read_router_figures(db, lambda s=seconds: at(s), read)

    rows = db.scalars(select(WanRouter)).all()
    assert [(r.received, r.sent) for r in rows] == [(1000.0, 500.0)]
    page = read_wan_page(db, "1h", at(120))
    assert (page.router.uptime, page.router.errors) == (5.0, 0)


def test_a_failed_read_keeps_the_last_figures(signed_in, db):
    save(signed_in)
    router(signed_in)
    read_router_figures(db, lambda: at(0), lambda *_: RouterRead(9.0, 1, 1, 0))

    def fail(*_):
        raise SnmpError("The router did not answer")

    read_router_figures(db, lambda: at(60), fail)
    found = read_wan_page(db, "1h", at(60)).router
    assert (found.uptime, found.note, found.read_at) == (9.0, "The router did not answer", at(0))


PORT = ".1.3.6.1.2.1.31.1.1.1"
ROUTER_SAYS = {
    f"{PORT}.1.1": "lo",
    f"{PORT}.1.4": "eth0",
    f"{PORT}.1.5": "eth1",
    ".1.3.6.1.2.1.1.3.0": "12300",
    f"{PORT}.6.4": "1965035582031",
    f"{PORT}.10.4": "7",
    f"{PORT}.6.5": "50",
    f"{PORT}.10.5": "60",
    ".1.3.6.1.2.1.2.2.1.14.4": "1",
    ".1.3.6.1.2.1.2.2.1.20.4": "2",
    ".1.3.6.1.4.1.2021.11.53.0": "9000",
    ".1.3.6.1.4.1.2021.11.67.0": "4",
    ".1.3.6.1.4.1.2021.4.5.0": "1000",
    ".1.3.6.1.4.1.2021.4.6.0": "500",
    ".1.3.6.1.4.1.2021.4.14.0": "50",
    ".1.3.6.1.4.1.2021.4.15.0": "50",
}


def snmp(argv, folder, says=ROUTER_SAYS):
    assert COMMUNITY not in " ".join(argv)
    asked = argv[argv.index("192.168.1.1") + 1 :]
    if argv[0] == "snmpwalk":
        found = {oid: v for oid, v in says.items() if oid.startswith(asked[0] + ".")}
        out = "".join(f'{oid} "{v}"\n' for oid, v in found.items())
        out = out or f"{asked[0]} No Such Object available on this agent at this OID\n"
    else:
        none = "No Such Object available on this agent at this OID"
        out = "".join(f"{oid} {says.get(oid, none)}\n" for oid in asked)
    return subprocess.CompletedProcess(argv, 0, out, "")


def test_the_64_bit_counters_are_read_with_every_port_and_the_memory():
    assert read_router("192.168.1.1", COMMUNITY, "eth0", snmp) == RouterRead(
        123.0,
        1965035582031,
        7,
        3,
        memory=40.0,
        idle=(9000, 4),
        ports={"eth0": (1965035582031, 7), "eth1": (50, 60)},
    )


def test_the_processors_own_figures_are_used_when_there_are_some():
    load = ".1.3.6.1.2.1.25.3.3.1.2"
    says = ROUTER_SAYS | {f"{load}.1": "10", f"{load}.2": "30"}
    found = read_router("192.168.1.1", COMMUNITY, "eth0", lambda a, f: snmp(a, f, says))
    assert found.cpu == 20


def test_ports_cpu_and_memory_are_kept_for_the_graphs(signed_in, db):
    save(signed_in)
    router(signed_in)
    counts = {"eth10": (0, 0), "eth2": (0, 0), "eth3": (5, 5)}
    for minute, (moved, idle) in enumerate([(0, 0), (6000, 12_000), (606_000, 18_000)]):
        ports = counts | {"eth10": (moved, 0), "eth2": (0, moved)}
        figures = RouterRead(9.0 + minute, moved, 0, 0, memory=40, idle=(idle, 4), ports=ports)
        read_router_figures(db, lambda m=minute: at(m * 60), lambda *_, f=figures: f)

    found = read_wan_page(db, "24h", at(130)).router

    # The unplugged port carried nothing, and eth2 comes before eth10.
    assert [p.name for p in found.ports] == ["eth2", "eth10"]
    assert found.cpu == 75.0
    assert (found.memory, found.memory_line.now) == (40, 40)
    # Two minutes share a point or not; the highest is kept, and the average is over both.
    assert max(v for v in found.received.values if v is not None) == 10_000
    assert (found.received.now, found.received.average) == (10_000, 5050)
    assert (found.ports[1].received.highest, found.ports[0].sent.highest) == (10_000, 10_000)


def test_a_minute_without_a_read_is_joined_up_and_a_longer_gap_is_not(signed_in, db):
    save(signed_in)
    router(signed_in)
    for minute in (0, 2, 6):
        db.add(WanRouter(at=at(minute * 60), received=minute + 1.0, sent=0))
    db.flush()
    found = read_wan_page(db, "1h", at(400)).router
    assert found.received.values == [1, 3, 3, None, None, None, 7]
    assert len(found.times) == 7


def test_an_unknown_port_names_the_ones_there_are():
    with pytest.raises(SnmpError, match="Its ports: lo, eth0"):
        read_router("192.168.1.1", COMMUNITY, "eth9", snmp)


# --- The speed test --------------------------------------------------------------------------


def test_a_speed_test_runs_when_due_or_asked_for(signed_in, db):
    save(signed_in)
    ran = []

    def measure():
        ran.append(db.scalar(select(WanState.speed_started_at)))
        return Speed(930.0, 910.0)

    def look(hours):
        return run_speed_test_if_due(db, lambda: at(hours * 3600), measure)

    assert look(0) is True
    assert ran == [at(0)], "shown as running meanwhile"
    assert look(5) is False
    assert look(6) is True
    save(signed_in, config={"speed_hours": None})
    assert look(100) is False
    assert signed_in.post(f"{PAGE}/speed-test").json()["speed_running"] is True
    assert look(101) is True
    assert db.scalar(select(func.count()).select_from(WanSpeed)) == 3


def test_a_failed_speed_test_says_why(signed_in, db):
    save(signed_in)

    def fail():
        raise SpeedError("Cloudflare answered 403")

    run_speed_test_if_due(db, lambda: at(0), fail)
    page = read_wan_page(db, "1h", at(1))
    assert (page.speed_note, page.speeds, page.speed_running) == (
        "Cloudflare answered 403",
        [],
        False,
    )


class Server(BaseHTTPRequestHandler):
    """Cloudflare's speed test, which refuses a download of 100 MB or more."""

    protocol_version = "HTTP/1.1"
    status = 200

    def do_GET(self):
        asked = int(self.path.rpartition("=")[2])
        self.send_response(403 if asked >= 100_000_000 else self.status)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        try:
            self.wfile.write(bytes(1_000_000))
        except OSError:
            self.close_connection = True

    def do_POST(self):
        left = int(self.headers["Content-Length"])
        while left and (got := self.rfile.read(min(left, 65536))):
            left -= len(got)
        self.send_response(self.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    Thread(target=httpd.serve_forever, daemon=True).start()
    yield lambda: http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
    httpd.shutdown()
    httpd.server_close()


def test_the_speed_is_measured_both_ways(server, monkeypatch):
    monkeypatch.setattr(speed, "UP_BYTES", 1_000_000)
    found = measure_speed(server, warm_up=0.05, measure=0.2)
    assert found.down_mbps > 1
    assert found.up_mbps > 1


def test_being_refused_is_not_a_speed(server, monkeypatch):
    monkeypatch.setattr(Server, "status", 429)
    with pytest.raises(SpeedError, match="too many"):
        measure_speed(server, warm_up=0.05, measure=0.1)


def test_history_follows_the_retention_setting(line, db):
    line.run(60)
    db.add(WanEvent(kind="poor", started_at=at(0), ended_at=at(60)))
    db.add(WanSpeed(at=at(0), down_mbps=1, up_mbps=1))
    db.flush()
    delete_old_history(db, at(0) + timedelta(days=400))
    for model in (WanPing, WanSpeed, WanEvent):
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_new_devices_are_counted_for_the_header(signed_in, db):
    assert signed_in.get("/api/v1/network/monitor").json()["new_devices"] == 0
