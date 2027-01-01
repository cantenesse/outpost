"""AC3: keep one or several devices only with a name, merge a hardware address into a kept
device that keeps its history, and keep a Not recognized device listed with its times on the
network (R3, R24–R30)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.network.checks import run_check
from app.network.models import Activity, Address, Device, StatePeriod

from .conftest import GATEWAY, device_for, host, periods, scan

REVIEW = "/api/v1/network/review"
KEEP = "/api/v1/network/review/keep"
PRINTER = "00:80:77:42:42:42"
SENSOR = "a4:cf:12:4f:2a:90"
PHONE = "da:31:7b:02:c4:6e"  # locally administered: a private address
STRANGER = "7c:9e:bd:55:01:3a"
PRINTER_HERE = host(PRINTER, "192.168.1.42", "Brother", "BRN008077")
SENSOR_HERE = host(SENSOR, "192.168.1.83", "Espressif", "esp-4f2a")
PHONE_HERE = host(PHONE, "192.168.1.97")
STRANGER_HERE = host(STRANGER, "192.168.1.112")


def ago(minutes: float) -> datetime:
    return datetime.now(UTC) - timedelta(minutes=minutes)


@pytest.fixture
def first_scan(confirmed, signed_in):
    """The first scan, 10 minutes ago, found the router, the printer, a sensor and a phone."""
    run_check(confirmed, scan(PRINTER_HERE, SENSOR_HERE, PHONE_HERE), ago(10))
    # Release the savepoint, as a request would, so a request that fails and rolls back
    # leaves the scan in place.
    confirmed.commit()
    return signed_in


def review_ids(client) -> dict[str, str]:
    body = client.get(REVIEW).json()
    return {d["addresses"][0]["hardware_address"]: d["id"] for d in body["devices"]}


def test_review_lists_what_the_monitor_saw_for_each_new_device(first_scan):
    response = first_scan.get(REVIEW)

    assert response.status_code == 200
    body = response.json()
    assert body["first_scan"] is True
    assert body["new"] == 4
    sensor = next(d for d in body["devices"] if d["addresses"][0]["hardware_address"] == SENSOR)
    assert sensor["review_state"] == "new"
    assert sensor["on_network_now"] is True
    assert sensor["addresses"][0] == {
        "hardware_address": SENSOR,
        "is_private": False,
        "maker": "Espressif",
        "reported_name": "esp-4f2a",
        "ssid": None,
        "ip_address": "192.168.1.83",
    }
    assert datetime.fromisoformat(sensor["first_seen_at"]) < ago(9)
    phone = next(d for d in body["devices"] if d["addresses"][0]["hardware_address"] == PHONE)
    # Unknown maker and name are left empty, never guessed (R6); private address flagged (R25).
    assert phone["addresses"][0]["maker"] is None
    assert phone["addresses"][0]["reported_name"] is None
    assert phone["addresses"][0]["is_private"] is True


def test_keeping_several_devices_names_and_watches_them_in_one_step(first_scan, confirmed):
    ids = review_ids(first_scan)

    response = first_scan.post(
        KEEP,
        json={
            "devices": [
                {"id": ids[GATEWAY.hardware_address], "name": " Router ", "watched": True},
                {"id": ids[PRINTER], "name": "Office printer", "watched": True},
                {"id": ids[SENSOR], "name": "Garage sensor", "watched": False},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert [d["addresses"][0]["hardware_address"] for d in body["devices"]] == [PHONE]
    assert body["first_scan"] is False
    router = device_for(confirmed, GATEWAY.hardware_address)
    printer = device_for(confirmed, PRINTER)
    sensor = device_for(confirmed, SENSOR)
    assert (router.name, router.review_state, router.watched) == ("Router", "kept", True)
    assert (printer.name, printer.watched, printer.state) == ("Office printer", True, "up")
    assert (sensor.name, sensor.watched, sensor.state) == ("Garage sensor", False, "online")
    entry = confirmed.scalars(
        select(Activity).where(Activity.device_id == printer.id, Activity.kind == "device_kept")
    ).one()
    assert entry.source == "web"
    assert entry.before == {"review_state": "new", "name": None, "watched": False}
    assert entry.after == {"review_state": "kept", "name": "Office printer", "watched": True}


def test_watching_a_kept_device_starts_an_up_period(first_scan, confirmed):
    first_scan.post(
        KEEP,
        json={"devices": [{"id": review_ids(first_scan)[PRINTER], "name": "P", "watched": True}]},
    )

    states = [state for state, _, _ in periods(confirmed, device_for(confirmed, PRINTER))]
    assert states == ["online", "up"]


@pytest.mark.parametrize("name", ["", "   "])
def test_a_device_cannot_be_kept_without_a_name(first_scan, confirmed, name):
    response = first_scan.post(
        KEEP,
        json={"devices": [{"id": review_ids(first_scan)[SENSOR], "name": name, "watched": True}]},
    )

    assert response.status_code == 422
    assert device_for(confirmed, SENSOR).review_state == "new"


def test_keeping_needs_watched_to_be_chosen(first_scan):
    response = first_scan.post(
        KEEP, json={"devices": [{"id": review_ids(first_scan)[SENSOR], "name": "Sensor"}]}
    )

    assert response.status_code == 422


def test_keeping_nothing_is_rejected(first_scan):
    assert first_scan.post(KEEP, json={"devices": []}).status_code == 422


def test_one_unknown_device_keeps_none_of_them(first_scan, confirmed):
    response = first_scan.post(
        KEEP,
        json={
            "devices": [
                {"id": review_ids(first_scan)[SENSOR], "name": "Sensor", "watched": False},
                {"id": str(uuid4()), "name": "Ghost", "watched": False},
            ]
        },
    )

    assert response.status_code == 404
    assert device_for(confirmed, SENSOR).review_state == "new"


def test_a_kept_device_cannot_be_kept_again(first_scan):
    item = {"id": review_ids(first_scan)[SENSOR], "name": "Sensor", "watched": False}
    assert first_scan.post(KEEP, json={"devices": [item]}).status_code == 200

    response = first_scan.post(KEEP, json={"devices": [item]})

    assert response.status_code == 409


def test_review_needs_a_session(client):
    assert client.get(REVIEW).status_code == 401
    assert client.post(KEEP, json={"devices": []}).status_code == 401


# --- Merge -----------------------------------------------------------------------------------


@pytest.fixture
def kept_printer(first_scan, confirmed) -> Device:
    """The printer kept, watched, with its own down-after time and notes."""
    printer = device_for(confirmed, PRINTER)
    first_scan.post(
        KEEP, json={"devices": [{"id": str(printer.id), "name": "Office printer", "watched": True}]}
    )
    printer.down_after_minutes = 10
    printer.notes = "Upstairs office"
    confirmed.flush()
    return printer


def test_merging_adds_the_hardware_address_and_keeps_the_devices_history(
    first_scan, confirmed, kept_printer
):
    history_before = periods(confirmed, kept_printer)
    phone = device_for(confirmed, PHONE)

    response = first_scan.post(
        f"/api/v1/network/devices/{phone.id}/merge", json={"into_device_id": str(kept_printer.id)}
    )

    assert response.status_code == 200
    assert PHONE not in {d["addresses"][0]["hardware_address"] for d in response.json()["devices"]}
    confirmed.expire_all()
    printer = confirmed.get_one(Device, kept_printer.id)
    assert (printer.name, printer.watched, printer.down_after_minutes, printer.notes) == (
        "Office printer",
        True,
        10,
        "Upstairs office",
    )
    assert periods(confirmed, printer) == history_before
    owned = confirmed.scalars(
        select(Address.hardware_address).where(Address.device_id == printer.id)
    ).all()
    assert sorted(owned) == sorted([PRINTER, PHONE])
    assert confirmed.get(Device, phone.id) is None
    assert not confirmed.scalars(select(StatePeriod).where(StatePeriod.device_id == phone.id)).all()
    entry = confirmed.scalars(
        select(Activity).where(Activity.device_id == printer.id, Activity.kind == "device_merged")
    ).one()
    assert entry.source == "web"
    assert entry.before == {"hardware_addresses": [PRINTER]}
    assert entry.after["hardware_addresses"] == [PRINTER, PHONE]


def test_a_merged_address_answering_a_check_counts_for_the_kept_device(
    first_scan, confirmed, kept_printer
):
    phone = device_for(confirmed, PHONE)
    first_scan.post(
        f"/api/v1/network/devices/{phone.id}/merge", json={"into_device_id": str(kept_printer.id)}
    )

    run_check(confirmed, scan(PHONE_HERE), ago(1))

    assert device_for(confirmed, PHONE).id == kept_printer.id
    still_new = confirmed.scalars(select(Device.id).where(Device.review_state == "new")).all()
    assert sorted(still_new) == sorted(
        [device_for(confirmed, SENSOR).id, device_for(confirmed, GATEWAY.hardware_address).id]
    )


def test_a_device_can_only_be_merged_into_a_kept_device(first_scan, confirmed):
    phone = device_for(confirmed, PHONE)
    sensor = device_for(confirmed, SENSOR)

    response = first_scan.post(
        f"/api/v1/network/devices/{phone.id}/merge", json={"into_device_id": str(sensor.id)}
    )

    assert response.status_code == 409
    assert device_for(confirmed, PHONE).id == phone.id


def test_merging_into_an_unknown_device_is_not_found(first_scan, confirmed):
    phone = device_for(confirmed, PHONE)

    response = first_scan.post(
        f"/api/v1/network/devices/{phone.id}/merge", json={"into_device_id": str(uuid4())}
    )

    assert response.status_code == 404


def test_merging_needs_a_target(first_scan, confirmed):
    phone = device_for(confirmed, PHONE)

    response = first_scan.post(f"/api/v1/network/devices/{phone.id}/merge", json={})

    assert response.status_code == 422


def test_a_kept_device_cannot_be_merged_away(first_scan, confirmed, kept_printer):
    router = device_for(confirmed, GATEWAY.hardware_address)
    first_scan.post(KEEP, json={"devices": [{"id": str(router.id), "name": "R", "watched": False}]})

    response = first_scan.post(
        f"/api/v1/network/devices/{router.id}/merge", json={"into_device_id": str(kept_printer.id)}
    )

    assert response.status_code == 409


# --- Not recognized --------------------------------------------------------------------------


def test_a_not_recognized_device_stays_in_review_with_its_times_on_the_network(
    confirmed, signed_in
):
    run_check(confirmed, scan(STRANGER_HERE), ago(60))
    stranger = device_for(confirmed, STRANGER)

    response = signed_in.post(f"/api/v1/network/devices/{stranger.id}/not-recognized")

    assert response.status_code == 200
    run_check(confirmed, scan(), ago(50))
    run_check(confirmed, scan(STRANGER_HERE), ago(20))
    run_check(confirmed, scan(), ago(10))

    body = signed_in.get(REVIEW).json()
    [card] = [d for d in body["devices"] if d["id"] == str(stranger.id)]
    assert card["review_state"] == "not_recognized"
    assert card["on_network_now"] is False
    assert card["marked_not_recognized_at"] is not None
    times = [
        (datetime.fromisoformat(t["started_at"]), datetime.fromisoformat(t["ended_at"]))
        for t in card["times_on_network"]
    ]
    assert len(times) == 2
    assert times[0][0] < ago(59) and ago(51) < times[0][1] < ago(49)
    assert ago(21) < times[1][0] < ago(19) and ago(11) < times[1][1] < ago(9)
    assert body["not_recognized"] == 1
    assert body["new"] == 1  # the router


def test_a_not_recognized_device_is_listed_near_the_top_of_the_device_list(confirmed, signed_in):
    run_check(confirmed, scan(STRANGER_HERE, SENSOR_HERE), ago(5))
    router = device_for(confirmed, GATEWAY.hardware_address)
    signed_in.post(KEEP, json={"devices": [{"id": str(router.id), "name": "A", "watched": True}]})
    stranger = device_for(confirmed, STRANGER)
    signed_in.post(f"/api/v1/network/devices/{stranger.id}/not-recognized")

    devices = signed_in.get("/api/v1/network/devices").json()["devices"]

    assert [(d["hardware_address"], d["review_state"]) for d in devices] == [
        (STRANGER, "not_recognized"),
        (SENSOR, "new"),
        (GATEWAY.hardware_address, "kept"),
    ]


def test_marking_not_recognized_is_recorded_once(confirmed, signed_in):
    run_check(confirmed, scan(STRANGER_HERE), ago(5))
    stranger = device_for(confirmed, STRANGER)

    for _ in range(2):
        assert signed_in.post(f"/api/v1/network/devices/{stranger.id}/not-recognized").is_success

    entries = confirmed.scalars(
        select(Activity).where(
            Activity.device_id == stranger.id, Activity.kind == "device_not_recognized"
        )
    ).all()
    assert [(e.source, e.after) for e in entries] == [("web", {"review_state": "not_recognized"})]


def test_a_not_recognized_device_can_still_be_kept(confirmed, signed_in):
    run_check(confirmed, scan(STRANGER_HERE), ago(5))
    stranger = device_for(confirmed, STRANGER)
    signed_in.post(f"/api/v1/network/devices/{stranger.id}/not-recognized")

    response = signed_in.post(
        KEEP, json={"devices": [{"id": str(stranger.id), "name": "Guest tablet", "watched": False}]}
    )

    assert response.status_code == 200
    assert device_for(confirmed, STRANGER).review_state == "kept"


def test_a_kept_device_cannot_be_marked_not_recognized(first_scan, confirmed, kept_printer):
    response = first_scan.post(f"/api/v1/network/devices/{kept_printer.id}/not-recognized")

    assert response.status_code == 409


def test_marking_an_unknown_device_is_not_found(signed_in):
    response = signed_in.post(f"/api/v1/network/devices/{uuid4()}/not-recognized")

    assert response.status_code == 404


def test_keeping_a_device_can_give_it_a_type_and_undo_takes_it_back(first_scan, confirmed):
    ids = review_ids(first_scan)
    types = first_scan.get(REVIEW).json()["types"]
    assert [t["name"] for t in types][:1] == ["Infrastructure"]
    item = {"id": ids[SENSOR], "name": "Garage sensor", "watched": False}

    gone = first_scan.post(KEEP, json={"devices": [item | {"type_id": str(uuid4())}]})
    assert gone.status_code == 422
    kept = first_scan.post(KEEP, json={"devices": [item | {"type_id": types[0]["id"]}]})

    assert kept.status_code == 200
    device = confirmed.get(Device, UUID(ids[SENSOR]))
    assert str(device.type_id) == types[0]["id"]
    entry = confirmed.scalars(select(Activity).where(Activity.kind == "device_kept")).one()
    undone = first_scan.post(f"/api/v1/network/activity/{entry.id}/undo")
    assert undone.status_code in (200, 201)
    confirmed.refresh(device)
    assert (device.type_id, device.review_state) == (None, "new")
