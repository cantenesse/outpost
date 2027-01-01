"""Integrations in Settings (PRD-0003 R1 to R10): saving, secrets, Test, UniFi's move from the
environment, and that one that is off does nothing."""

import logging
from ipaddress import IPv4Address
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings
from app.network import integrations
from app.network.dns_query import DnsResult
from app.network.integrations import (
    UnifiSource,
    note_result,
    read_integrations,
    run_tests,
    take_over_environment,
)
from app.network.models import Address, Integration, IntegrationTest
from app.network.monitor import tick
from app.network.wifi import UnifiWifi

from .conftest import RecordingScanner, at, host, scan

BASE = "/api/v1/network/integrations"
PASSWORD = "not-a-real-password"
UNIFI = {"url": "https://unifi.example:8443", "username": "outpost"}
DNS = {"server": "192.168.1.53"}
LAMP = "a4:cf:12:4f:2a:90"


def save_unifi(client, **changes):
    body = {"enabled": True, "config": UNIFI, "password": PASSWORD} | changes
    return client.put(f"{BASE}/unifi", json=body)


def settings(**values: object) -> Settings:
    return Settings(database_url="postgresql://unused", **values)


ENVIRONMENT = settings(
    unifi_url="https://unifi.example", unifi_username="outpost", unifi_password=PASSWORD
)


def test_every_integration_is_off_at_first(signed_in):
    body = signed_in.get(BASE).json()

    assert {key: (read["enabled"], read["status"]) for key, read in body.items()} == {
        "dns": (False, "off"),
        "unifi": (False, "off"),
        "pihole": (False, "off"),
        "influxdb": (False, "off"),
        "wan": (False, "off"),
        "router": (False, "off"),
    }


def test_the_routes_need_a_session(client):
    for method, path in (
        ("GET", BASE),
        ("PUT", f"{BASE}/dns"),
        ("PUT", f"{BASE}/unifi"),
        ("DELETE", f"{BASE}/dns"),
        ("POST", f"{BASE}/dns/test"),
        ("POST", f"{BASE}/unifi/test"),
        ("GET", f"{BASE}/tests/{uuid4()}"),
        ("POST", "/api/v1/network/dns/mute"),
    ):
        assert client.request(method, path).status_code == 401, path


@pytest.mark.parametrize(
    "config",
    [
        {"server": "dns.example"},
        {"server": "192.168.1.53", "internet_name": "localhost"},
        {"server": "192.168.1.53", "internet_name": "exa mple.com"},
        {"server": "192.168.1.53", "failed_checks": 0},
        {"server": "192.168.1.53", "page_url": "javascript:alert(1)"},
        {"server": "192.168.1.53", "backup_server": "one.one.one.one"},
        {},
    ],
)
def test_dns_settings_that_cannot_work_are_refused(signed_in, config):
    reply = signed_in.put(f"{BASE}/dns", json={"enabled": True, "config": config})

    assert reply.status_code == 422


@pytest.mark.parametrize(
    "url", ["unifi.example", "ftp://unifi.example", "https://unifi.example:99999", "https://[bad"]
)
def test_a_controller_address_that_cannot_be_opened_is_refused(signed_in, url):
    assert save_unifi(signed_in, config=UNIFI | {"url": url}).status_code == 422


def test_a_test_that_breaks_says_so_and_the_monitor_goes_on(signed_in, db, monkeypatch):
    def broken(server, name):
        raise RuntimeError("bug")

    monkeypatch.setattr(integrations, "probe", broken)
    signed_in.post(f"{BASE}/dns/test", json={"config": DNS})
    row = db.scalars(select(IntegrationTest)).one()

    run_tests(db, row.requested_at)

    assert (row.ok, row.text) == (False, "The test could not be run.")


def test_blank_optional_dns_settings_are_none(signed_in):
    config = DNS | {"page_url": " ", "backup_server": ""}
    reply = signed_in.put(f"{BASE}/dns", json={"enabled": True, "config": config})

    saved = reply.json()["dns"]["config"]
    assert (saved["page_url"], saved["backup_server"]) == (None, None)


def test_a_password_is_never_returned_or_logged(signed_in, db, caplog):
    caplog.set_level(logging.DEBUG)
    replies = [
        save_unifi(signed_in),
        signed_in.get(BASE),
        signed_in.post(f"{BASE}/unifi/test", json={"config": UNIFI}),
        signed_in.get("/api/v1/network/settings"),
        # Refused, with the password in what was sent.
        save_unifi(signed_in, config=UNIFI | {"url": "unifi"}),
        save_unifi(signed_in, password=PASSWORD * 20),
        save_unifi(signed_in, password=[PASSWORD]),
        signed_in.put(f"{BASE}/unifi", json={"password": PASSWORD}),
        signed_in.post(f"{BASE}/unifi/test", json=[PASSWORD]),
    ]

    assert [r.status_code for r in replies] == [200, 200, 202, 200] + [422] * 5
    assert all(PASSWORD not in r.text for r in replies)
    assert PASSWORD not in caplog.text
    assert replies[1].json()["unifi"]["secret_saved_at"] is not None


def test_saving_without_a_password_keeps_the_stored_one(signed_in, db):
    save_unifi(signed_in)

    assert save_unifi(signed_in, config=UNIFI | {"site": "cabin"}, password=None).is_success

    assert db.get_one(Integration, "unifi").secret == PASSWORD


def test_a_stored_password_is_not_sent_to_a_new_address(signed_in, db):
    save_unifi(signed_in)
    elsewhere = UNIFI | {"url": "https://elsewhere.example"}

    saved = save_unifi(signed_in, config=elsewhere, password=None)
    tested = signed_in.post(f"{BASE}/unifi/test", json={"config": elsewhere})

    assert (saved.status_code, tested.status_code) == (422, 422)
    assert saved.json()["detail"] == "Enter the password again for the new address"
    assert db.scalars(select(IntegrationTest)).all() == []


def test_unifi_needs_a_password(signed_in):
    assert save_unifi(signed_in, password=None).json()["detail"] == "Enter the password"


def test_remove_deletes_the_settings_and_the_secret(signed_in, db):
    save_unifi(signed_in)

    body = signed_in.delete(f"{BASE}/unifi").json()

    assert (body["unifi"]["config"], body["unifi"]["status"]) == (None, "off")
    db.expire_all()
    assert db.get_one(Integration, "unifi").secret is None


# --- Test ------------------------------------------------------------------------------------


def test_the_monitor_runs_a_test_of_values_that_are_not_saved(signed_in, db, monkeypatch):
    monkeypatch.setattr(integrations, "probe", lambda server, name: DnsResult(4, 18))
    asked = signed_in.post(f"{BASE}/dns/test", json={"config": DNS}).json()
    assert asked["finished"] is False
    row = db.scalars(select(IntegrationTest)).one()

    assert run_tests(db, row.requested_at) == 1

    done = signed_in.get(f"{BASE}/tests/{asked['id']}").json()
    assert (done["ok"], done["text"]) == (
        True,
        "The server answered in 4 ms. Internet names answered in 18 ms.",
    )
    assert signed_in.get(BASE).json()["dns"]["config"] is None


@pytest.mark.parametrize(
    ("result", "text"),
    [
        (DnsResult(None, None), "The server at 192.168.1.53 did not answer."),
        (
            DnsResult(4, None),
            "The server answered in 4 ms. It could not look up names under example.com.",
        ),
    ],
)
def test_a_dns_test_says_what_failed(signed_in, db, monkeypatch, result, text):
    monkeypatch.setattr(integrations, "probe", lambda server, name: result)
    signed_in.post(f"{BASE}/dns/test", json={"config": DNS})
    row = db.scalars(select(IntegrationTest)).one()

    run_tests(db, row.requested_at)

    assert (row.ok, row.text) == (False, text)


class Controller:
    def __init__(self) -> None:
        self.login = 200
        self.hosts: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        if request.url.path == "/api/login":
            return httpx.Response(self.login)
        return httpx.Response(200, json={"data": [{"mac": LAMP, "essid": "IoT"}]})


@pytest.fixture
def controller(monkeypatch) -> Controller:
    stub = Controller()

    def connect(url, username, password, site="default", verify_tls=True):
        client = httpx.Client(base_url=url, transport=httpx.MockTransport(stub.handle))
        return UnifiWifi(client, username, password, site)

    monkeypatch.setattr(integrations, "connect_unifi", connect)
    return stub


@pytest.mark.parametrize(
    ("login", "ok", "text"),
    [
        (200, True, "Signed in. The controller lists 1 device on WiFi."),
        (400, False, "Not read: the controller answered 400 to the sign-in."),
    ],
)
def test_a_unifi_test_signs_in_and_forgets_the_password(signed_in, db, controller, login, ok, text):
    controller.login = login
    signed_in.post(f"{BASE}/unifi/test", json={"config": UNIFI, "password": PASSWORD})
    row = db.scalars(select(IntegrationTest)).one()

    run_tests(db, row.requested_at)

    assert (row.ok, row.text, row.secret) == (ok, text, None)


def test_a_test_the_monitor_was_too_late_for_is_dropped(signed_in, db, controller):
    signed_in.post(f"{BASE}/unifi/test", json={"config": UNIFI, "password": PASSWORD})
    row = db.scalars(select(IntegrationTest)).one()

    assert run_tests(db, row.requested_at + integrations.TEST_EXPIRES * 2) == 0

    assert (db.scalars(select(IntegrationTest)).all(), controller.hosts) == ([], [])


# --- UniFi ------------------------------------------------------------------------------------


def test_unifi_in_the_environment_keeps_working_without_the_owner(db):
    take_over_environment(db, ENVIRONMENT, at(0))

    read = read_integrations(db).unifi
    assert (read.enabled, read.from_environment) == (True, True)
    assert read.config is not None and read.config.url == "https://unifi.example"
    assert UnifiSource().current(db) is not None


def test_a_change_in_the_environment_is_taken_over_until_settings_are_saved(signed_in, db):
    take_over_environment(db, ENVIRONMENT, at(0))
    changed = settings(
        unifi_url="https://unifi.example", unifi_username="outpost", unifi_password="another"
    )
    take_over_environment(db, changed, at(60))
    assert db.get_one(Integration, "unifi").secret == "another"

    save_unifi(signed_in)
    take_over_environment(db, changed, at(120))

    db.expire_all()
    assert db.get_one(Integration, "unifi").secret == PASSWORD


def test_unifi_removed_in_settings_does_not_come_back_from_the_environment(signed_in, db):
    take_over_environment(db, ENVIRONMENT, at(0))
    signed_in.delete(f"{BASE}/unifi")

    take_over_environment(db, ENVIRONMENT, at(60))

    assert read_integrations(db).unifi.config is None


def test_an_environment_without_a_full_account_sets_nothing_up(db):
    take_over_environment(db, settings(), at(0))
    take_over_environment(db, settings(unifi_url="https://unifi.example"), at(0))

    assert db.scalars(select(Integration)).all() == []


def test_unifi_is_read_after_a_check_only_while_it_is_on(confirmed, signed_in, controller):
    db, source = confirmed, UnifiSource()
    scanner = RecordingScanner(scan(host(LAMP, "192.168.1.83")))
    tick(db, scanner, lambda: at(0), source.current(db))
    assert controller.hosts == []

    save_unifi(signed_in)
    tick(db, scanner, lambda: at(60), source.current(db))
    address = db.scalars(select(Address).where(Address.hardware_address == LAMP)).one()
    assert (address.ssid, read_integrations(db).unifi.status) == ("IoT", "working")

    save_unifi(signed_in, enabled=False)
    asked = len(controller.hosts)
    tick(db, scanner, lambda: at(120), source.current(db))
    db.expire_all()
    assert len(controller.hosts) == asked
    assert (address.ssid, address.ip_address) == (None, IPv4Address("192.168.1.83"))
    assert signed_in.get("/api/v1/network/devices").json()["wifi_read_at"] is None


def test_settings_says_why_unifi_is_failing_and_new_settings_are_tried_at_once(
    confirmed, signed_in, controller
):
    db, source = confirmed, UnifiSource()
    controller.login = 400
    save_unifi(signed_in)
    scanner = RecordingScanner(scan())
    tick(db, scanner, lambda: at(0), source.current(db))
    tick(db, scanner, lambda: at(60), source.current(db))

    read = read_integrations(db).unifi
    assert (read.status, read.failing_since) == ("failing", at(0))
    assert read.note == "the controller answered 400 to the sign-in"

    controller.login = 200
    save_unifi(signed_in, password="the-right-one")
    tick(db, scanner, lambda: at(120), source.current(db))
    assert read_integrations(db).unifi.status == "working"


def test_the_client_is_kept_while_the_settings_stay_the_same(signed_in, db, controller):
    save_unifi(signed_in)
    source = UnifiSource()
    first = source.current(db)
    note_result(db, "unifi", None, at(0))

    assert source.current(db) is first
