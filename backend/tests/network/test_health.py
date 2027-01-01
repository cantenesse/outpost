"""Device Health (PRD-0006): reading InfluxDB, what is kept, and the alerts."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.network.health import read_health_if_due
from app.network.influx import Influx, InfluxError
from app.network.models import Activity, Alert, HealthState, Integration

from .conftest import at

BASE = "/api/v1/network/integrations/influxdb"
PAGE = "/api/v1/network/device-health"
TOKEN = "not-a-real-token"
CONFIG = {
    "url": "http://influx.example:8086",
    "org": "home",
    "bucket": "network",
    "host": "pi",
}


class FakeInflux:
    """An InfluxDB whose latest reading is at `heard`."""

    def __init__(self) -> None:
        self.heard = at(0)
        self.down = False
        self.queries: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.headers["Authorization"] != f"Token {TOKEN}":
            return httpx.Response(401)
        if self.down:
            raise httpx.ConnectError("refused")
        flux = request.content.decode()
        self.queries.append(flux)
        when = self.heard.isoformat().replace("+00:00", "Z")
        head = ",result,table,_time,_value,_field,_measurement\r\n"
        if "derivative" in flux:
            rows = [f"{when},100,bytes_recv,net", f"{when},50,bytes_sent,net"]
        else:
            rows = [f"{when},95,usage_idle,cpu", f"{when},60,used_percent,mem"]
            if "last()" in flux:
                rows += [f"{when},25,used_percent,disk", f"{when},3600,uptime,system"]
        return httpx.Response(200, text=head + "".join(f",,0,{row}\r\n" for row in rows) + "\r\n")

    def make(self, config, token) -> Influx:
        return Influx(
            config.url,
            token,
            config.org,
            config.bucket,
            config.host,
            config.interface,
            transport=httpx.MockTransport(self.answer),
        )

    def read(self, db, seconds: int) -> bool:
        return read_health_if_due(db, lambda: at(seconds), make=self.make)


def save(client, config=None, **changes):
    body = {"enabled": True, "config": CONFIG | (config or {}), "password": TOKEN} | changes
    return client.put(BASE, json=body)


def alerts(db) -> list[str]:
    return [a.kind for a in db.scalars(select(Alert).order_by(Alert.changed_at))]


def test_the_page_needs_a_session(client):
    assert client.get(PAGE).status_code == 401


def test_it_is_off_at_first_and_asks_nothing(signed_in, db):
    assert signed_in.get(PAGE).json()["enabled"] is False
    assert FakeInflux().read(db, 0) is False


def test_the_token_is_stored_and_never_returned(signed_in, db):
    reply = save(signed_in)

    assert reply.status_code == 200
    assert TOKEN not in reply.text
    assert db.get(Integration, "influxdb").secret == TOKEN


@pytest.mark.parametrize("bad", [{"alert_minutes": 1}, {"alert_minutes": 61}, {"host": "${x}"}])
def test_settings_that_cannot_work_are_refused(signed_in, bad):
    assert save(signed_in, bad).status_code == 422


def test_readings_are_shown_for_the_chosen_range(signed_in, db):
    save(signed_in)
    fake = FakeInflux()
    assert fake.read(db, 0) is True
    assert fake.read(db, 30) is False

    page = signed_in.get(PAGE, params={"span": "7d"}).json()

    assert page["current"] == {"cpu": 5.0, "memory": 60.0, "disk": 25.0, "uptime": 3600.0}
    assert page["use"][0]["cpu"] == 5.0
    assert page["net"][0] == page["net"][0] | {"received": 100.0, "sent": 50.0}
    assert [s["name"] for s in page["status"]] == ["Telegraf", "InfluxDB", "Pi-hole"]
    assert signed_in.get(PAGE, params={"span": "2y"}).status_code == 422


def test_longer_ranges_are_read_less_often(signed_in, db):
    save(signed_in)
    fake = FakeInflux()
    fake.read(db, 0)
    fake.queries.clear()

    fake.read(db, 60)

    assert not any("-24h) |> filter" in q and "aggregate" in q for q in fake.queries)
    assert not any("-7d)" in q for q in fake.queries)


def test_one_alert_when_readings_stop_and_one_when_they_return(signed_in, db):
    save(signed_in, {"alert_minutes": 3})
    fake = FakeInflux()
    for minute in range(3):
        fake.read(db, minute * 60)
    assert alerts(db) == []

    for minute in range(3, 7):
        fake.read(db, minute * 60)
    assert alerts(db) == ["health_stopped"]

    fake.heard = at(7 * 60)
    fake.read(db, 7 * 60)
    fake.read(db, 8 * 60)

    assert alerts(db) == ["health_stopped", "health_returned"]
    assert len(db.scalars(select(Activity).where(Activity.kind == "health_changed")).all()) == 2


def test_the_alert_says_when_influxdb_does_not_answer(signed_in, db):
    save(signed_in, {"alert_minutes": 2})
    fake = FakeInflux()
    fake.read(db, 0)
    fake.down = True

    fake.read(db, 60)
    fake.read(db, 120)

    assert "InfluxDB could not be reached" in db.scalars(select(Alert)).one().text
    page = signed_in.get(PAGE).json()
    assert page["current"]["disk"] == 25.0
    assert page["failing_since"] is not None


def test_time_the_monitor_was_off_does_not_count(signed_in, db):
    save(signed_in)
    fake = FakeInflux()
    fake.read(db, 0)
    fake.down = True

    fake.read(db, int(timedelta(hours=2).total_seconds()))

    assert alerts(db) == []


def test_turning_it_off_forgets_the_readings(signed_in, db):
    save(signed_in)
    FakeInflux().read(db, 0)

    save(signed_in, enabled=False, password=None)

    assert db.scalars(select(HealthState)).all() == []


def test_a_wrong_token_says_so(db):
    fake = FakeInflux()
    client = Influx(
        "http://x", "wrong", "o", "b", "h", "eth0", transport=httpx.MockTransport(fake.answer)
    )

    with pytest.raises(InfluxError, match="did not accept the token"):
        client.current()
