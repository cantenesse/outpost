"""AC1: the device list's R34 columns, its filters and its search; and the overview counts."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.network.checks import run_check
from app.network.devices import read_overview, set_watched

from .conftest import GATEWAY, at, configure, device_for, host, scan

URL = "/api/v1/network/devices"
ROUTER = GATEWAY.hardware_address
PRINTER = "00:80:77:42:42:42"
NAS = "00:11:32:aa:20:10"
TV = "a8:23:fe:70:70:70"
SENSOR = "a4:cf:12:4f:2a:90"
STRANGER = "7c:9e:bd:55:01:3a"

PRINTER_HERE = host(PRINTER, "192.168.1.42", "Brother", "BRN008077")
NAS_HERE = host(NAS, "192.168.1.10", "Synology", "DS920")
TV_HERE = host(TV, "192.168.1.70", "LG")
SENSOR_HERE = host(SENSOR, "192.168.1.83", "Espressif", "esp-4f2a")
STRANGER_HERE = host(STRANGER, "192.168.1.112")


def ago(minutes: float) -> datetime:
    return datetime.now(UTC) - timedelta(minutes=minutes)


@pytest.fixture
def network(confirmed, signed_in):
    """A printer that is Down, a NAS that is Up, a TV that is Away, the router Online, a New
    sensor and a Not recognized stranger, all from real checks over the last half hour."""
    db = confirmed
    run_check(db, scan(PRINTER_HERE, NAS_HERE, TV_HERE, STRANGER_HERE), ago(30))
    kept = (
        (PRINTER, "Office printer"),
        (NAS, "Basement NAS"),
        (TV, "Living room TV"),
        (ROUTER, "Router"),
    )
    for mac, name in kept:
        device = device_for(db, mac)
        device.name = name
        device.review_state = "kept"
    for mac in (PRINTER, NAS):
        set_watched(db, device_for(db, mac), True, ago(30))
    device_for(db, STRANGER).review_state = "not_recognized"
    for minutes in (20, 10, 1):
        run_check(db, scan(NAS_HERE, SENSOR_HERE), ago(minutes))
    db.flush()
    return signed_in


def rows_by_name(body: dict) -> dict[str, dict]:
    return {row["name"] or row["hardware_address"]: row for row in body["devices"]}


def names(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [row["name"] or row["hardware_address"] for row in response.json()["devices"]]


def test_the_list_returns_each_devices_columns(network):
    response = network.get(URL)

    assert response.status_code == 200
    rows = rows_by_name(response.json())
    printer = rows["Office printer"]
    assert printer["state"] == "down"
    assert printer["ip_address"] == "192.168.1.42"
    assert printer["hardware_address"] == PRINTER
    assert printer["maker"] == "Brother"
    assert printer["reported_name"] == "BRN008077"
    assert printer["watched"] is True
    assert datetime.fromisoformat(printer["last_seen_at"]) < ago(25)
    assert 0 < printer["uptime_7d"] < 100
    assert rows["Basement NAS"]["uptime_7d"] == 100.0
    # Uptime is for watched devices only (R18).
    assert rows["Living room TV"]["watched"] is False
    assert rows["Living room TV"]["uptime_7d"] is None
    assert rows[SENSOR]["maker"] == "Espressif"
    assert rows[SENSOR]["review_state"] == "new"


def test_a_watched_device_that_missed_the_last_check_says_so_while_still_up(network, db):
    nas = device_for(db, NAS)
    nas.down_after_minutes = 60
    run_check(db, scan(SENSOR_HERE), ago(0))
    db.flush()

    missed = rows_by_name(network.get(URL).json())["Basement NAS"]
    assert (missed["state"], missed["answered_last_check"]) == ("up", False)
    assert datetime.fromisoformat(missed["last_seen_at"]) < ago(0.5)

    run_check(db, scan(NAS_HERE, SENSOR_HERE), ago(0))
    db.flush()

    back = rows_by_name(network.get(URL).json())["Basement NAS"]
    assert (back["state"], back["answered_last_check"]) == ("up", True)


def test_devices_that_need_attention_are_listed_first(network):
    assert names(network.get(URL)) == [
        "Office printer",
        STRANGER,
        SENSOR,
        "Basement NAS",
        "Living room TV",
        "Router",
    ]


@pytest.mark.parametrize(
    ("device_filter", "expected"),
    [
        ("watched", ["Office printer", "Basement NAS"]),
        ("down", ["Office printer"]),
        ("away", [STRANGER, "Living room TV"]),
        ("new", [SENSOR]),
        ("not_recognized", [STRANGER]),
    ],
)
def test_each_filter_shows_only_its_devices(network, device_filter, expected):
    assert names(network.get(URL, params={"filter": device_filter})) == expected


def test_the_list_counts_what_each_filter_would_show(network):
    counts = network.get(URL, params={"q": "printer"}).json()["counts"]

    assert counts == {
        "all": 6,
        "watched": 2,
        "down": 1,
        "away": 2,
        "new": 1,
        "not_recognized": 1,
    }


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("print", ["Office printer"]),
        ("BASEMENT", ["Basement NAS"]),
        ("192.168.1.7", ["Living room TV"]),
        ("192.168.1.112", [STRANGER]),
        ("A4-CF-12", [SENSOR]),
        ("aa:20:10", ["Basement NAS"]),
        ("esp-4f2a", [SENSOR]),
        ("nothing like it", []),
    ],
)
def test_search_matches_name_ip_and_hardware_address(network, query, expected):
    assert names(network.get(URL, params={"q": query})) == expected


def test_search_treats_wildcards_as_text(network):
    assert names(network.get(URL, params={"q": "%"})) == []


def test_search_and_filter_combine(network):
    assert names(network.get(URL, params={"q": "192.168.1.1"})) == [
        STRANGER,
        "Basement NAS",
        "Router",
    ]
    assert names(network.get(URL, params={"filter": "watched", "q": "192.168.1.1"})) == [
        "Basement NAS"
    ]
    assert names(network.get(URL, params={"filter": "down", "q": "nas"})) == []


def test_an_unknown_filter_is_rejected(network):
    response = network.get(URL, params={"filter": "broken"})

    assert response.status_code == 422


def test_the_list_needs_a_session(client):
    assert client.get(URL).status_code == 401


def test_an_empty_network_lists_nothing(signed_in):
    body = signed_in.get(URL).json()

    assert body["devices"] == []
    assert body["counts"]["all"] == 0


# --- Overview ------------------------------------------------------------------------------


def test_the_overview_counts_watched_new_and_not_recognized_devices(network):
    response = network.get("/api/v1/network/overview")

    assert response.status_code == 200
    body = response.json()
    assert body["watched"] == 2
    assert body["watched_up"] == 1
    assert body["watched_down"] == 1
    assert body["new"] == 1
    assert body["not_recognized"] == 1


def test_the_overview_lists_down_devices_with_when_they_went_down(network, confirmed):
    body = network.get("/api/v1/network/overview").json()

    [printer] = body["down_now"]
    assert printer["name"] == "Office printer"
    assert printer["ip_address"] == "192.168.1.42"
    # The outage starts at the first missed check, 20 minutes ago.
    since = datetime.fromisoformat(printer["down_since"])
    assert ago(21) < since < ago(19)
    assert printer["outages_7d"] == 1


def stranger_seen_at(db, seconds: float) -> None:
    """A Not recognized device whose last answer was at `at(seconds)`."""
    run_check(db, scan(STRANGER_HERE), at(seconds))
    device_for(db, STRANGER).review_state = "not_recognized"
    db.flush()


def test_not_recognized_today_counts_only_devices_seen_since_midnight(confirmed):
    # T0 is 12:00 UTC; midnight was 12 hours before.
    stranger_seen_at(confirmed, -12 * 3600)
    assert read_overview(confirmed, at(0), ZoneInfo("UTC")).not_recognized_today == 1

    device_for(confirmed, STRANGER).last_seen_at = at(-12 * 3600 - 1)
    confirmed.flush()
    overview = read_overview(confirmed, at(0), ZoneInfo("UTC"))
    assert overview.not_recognized_today == 0
    assert overview.not_recognized == 1


def test_today_follows_the_time_zone_given(confirmed):
    # At T0 it is 04:00 in Los Angeles, whose midnight was 08:00 UTC, so 07:00 UTC is the
    # day before there and today in UTC.
    stranger_seen_at(confirmed, -5 * 3600)  # 07:00 UTC

    assert read_overview(confirmed, at(0), ZoneInfo("UTC")).not_recognized_today == 1
    assert (
        read_overview(confirmed, at(0), ZoneInfo("America/Los_Angeles")).not_recognized_today == 0
    )


def test_the_overview_accepts_the_browsers_time_zone(network):
    response = network.get("/api/v1/network/overview", params={"tz": "America/Los_Angeles"})

    assert response.status_code == 200


def test_the_overview_rejects_an_unknown_time_zone(network):
    response = network.get("/api/v1/network/overview", params={"tz": "Mars/Olympus"})

    assert response.status_code == 422


def test_the_overview_needs_a_session(client):
    assert client.get("/api/v1/network/overview").status_code == 401


def test_watch_new_devices_counts_them_as_watched(confirmed, signed_in):
    configure(confirmed, watch_new_devices=True)
    run_check(confirmed, scan(SENSOR_HERE), ago(1))

    body = signed_in.get("/api/v1/network/overview").json()

    # The router and the sensor.
    assert (body["watched"], body["watched_up"], body["new"]) == (2, 2, 2)
