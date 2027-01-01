"""The Pi-hole page (PRD-0005): setup, reading, what is kept and what is shown."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.network.integrations import PiholeSource, read_pihole_if_due
from app.network.models import Integration, IntegrationTest, PiholeState
from app.network.monitor import tick
from app.network.pihole import Pihole, PiholeError

from .conftest import RecordingScanner, at, host, scan

BASE = "/api/v1/network/integrations/pihole"
PAGE = "/api/v1/network/pihole"
PASSWORD = "not-a-real-password"
CONFIG = {"url": "http://pihole.example"}
LAMP = "a4:cf:12:4f:2a:90"

SUMMARY = {
    "queries": {
        "total": 200,
        "blocked": 20,
        "percent_blocked": 10.0,
        "unique_domains": 80,
        "replies": {"SERVFAIL": 3, "REFUSED": 2, "NXDOMAIN": 9},
    },
    "clients": {"active": 5},
    "gravity": {"domains_being_blocked": 86000},
}
HISTORY = {
    "history": [{"timestamp": 1798700000, "total": 12, "blocked": 2, "cached": 7, "forwarded": 3}]
}
CLIENTS = {"clients": [{"ip": "192.168.1.20", "name": "", "count": 90}]}


def fake(
    seen: list[httpx.Request] | None = None, password: str = PASSWORD, expire: list | None = None
):
    """A Pi-hole that answers like version 6."""

    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        path = request.url.path
        if path == "/api/auth":
            if request.method == "DELETE":
                return httpx.Response(204)
            good = password.encode() in request.content
            return httpx.Response(
                200 if good else 401, json={"session": {"valid": good, "sid": "s1"}}
            )
        if expire:
            expire.pop()
            return httpx.Response(401, json={})
        if path == "/api/stats/summary":
            return httpx.Response(200, json=SUMMARY)
        if path == "/api/history":
            return httpx.Response(200, json=HISTORY)
        if path == "/api/stats/top_clients":
            return httpx.Response(200, json=CLIENTS)
        blocked = request.url.params.get("blocked") == "true"
        domain = "ads.example" if blocked else "example.com"
        return httpx.Response(200, json={"domains": [{"domain": domain, "count": 4}]})

    return httpx.MockTransport(answer)


def source(**options) -> PiholeSource:
    return PiholeSource(
        lambda url, password, verify: Pihole(url, password, verify, fake(**options))
    )


def save(client, **changes):
    body = {"enabled": True, "config": CONFIG, "password": PASSWORD} | changes
    return client.put(BASE, json=body)


def test_it_is_off_at_first(signed_in):
    assert signed_in.get(PAGE).json()["enabled"] is False


def test_the_page_needs_a_session(client):
    assert client.get(PAGE).status_code == 401


def test_the_password_is_stored_and_never_returned(signed_in, db):
    reply = save(signed_in, config={"url": "http://pihole.example/admin/"})

    assert reply.status_code == 200
    assert PASSWORD not in reply.text
    assert reply.json()["pihole"]["config"]["url"] == "http://pihole.example"
    assert db.get(Integration, "pihole").secret == PASSWORD


def test_a_new_address_needs_the_password_again(signed_in):
    save(signed_in)

    reply = save(signed_in, config={"url": "http://other.example"}, password=None)

    assert reply.status_code == 422


def test_one_session_is_used_for_every_question():
    seen: list[httpx.Request] = []
    pihole = Pihole("http://pihole.example", PASSWORD, transport=fake(seen))

    pihole.read()
    pihole.read()

    assert [r.method for r in seen].count("POST") == 1


def test_an_expired_session_signs_in_again():
    pihole = Pihole("http://pihole.example", PASSWORD, transport=fake(expire=[]))
    pihole.read()
    again = Pihole("http://pihole.example", PASSWORD, transport=fake(expire=[1]))
    again.sid = "old"

    assert again.read()["totals"]["lookups"] == 200


def test_a_wrong_password_says_so():
    pihole = Pihole("http://pihole.example", "wrong", transport=fake())

    with pytest.raises(PiholeError, match="did not accept the password"):
        pihole.read()


def test_figures_are_read_once_a_minute_and_shown_with_device_names(signed_in, confirmed):
    db = confirmed
    tick(db, RecordingScanner(scan(host(LAMP, "192.168.1.20"))), lambda: at(0))
    save(signed_in)
    pihole = source()

    assert read_pihole_if_due(db, pihole, at(0)) is True
    assert read_pihole_if_due(db, pihole, at(0) + timedelta(seconds=30)) is False
    assert read_pihole_if_due(db, pihole, at(0) + timedelta(seconds=60)) is True

    page = signed_in.get(PAGE).json()
    assert page["admin_url"] == "http://pihole.example/admin"
    assert page["figures"]["totals"]["failed"] == 5
    assert page["figures"]["blocked"] == [{"domain": "ads.example", "count": 4}]
    assert page["figures"]["looked_up"] == [{"domain": "example.com", "count": 4}]
    [busiest] = page["figures"]["clients"]
    assert busiest["device_id"] and busiest["name"]
    assert len(db.scalars(select(PiholeState)).all()) == 1


def test_a_failed_read_keeps_the_old_figures_and_says_why(signed_in, db):
    save(signed_in)
    read_pihole_if_due(db, source(), at(0))

    read_pihole_if_due(db, source(password="changed"), at(120))

    page = signed_in.get(PAGE).json()
    assert page["figures"]["totals"]["lookups"] == 200
    assert page["note"] == "Pi-hole did not accept the password"
    assert page["failing_since"] is not None


@pytest.mark.parametrize("how", ["off", "removed", "moved"])
def test_figures_are_forgotten_when_it_is_off_removed_or_moved(signed_in, db, how):
    save(signed_in)
    read_pihole_if_due(db, source(), at(0))

    if how == "off":
        save(signed_in, enabled=False, password=None)
    elif how == "removed":
        signed_in.delete(BASE)
    else:
        save(signed_in, config={"url": "http://other.example"})

    assert db.scalars(select(PiholeState)).all() == []


def test_off_means_nothing_is_asked(db):
    assert read_pihole_if_due(db, source(), at(0)) is False


def test_a_test_is_left_for_the_monitor(signed_in, db):
    reply = signed_in.post(f"{BASE}/test", json={"config": CONFIG, "password": PASSWORD})

    assert reply.status_code == 202
    assert PASSWORD not in reply.text
    assert db.scalars(select(IntegrationTest)).one().key == "pihole"
