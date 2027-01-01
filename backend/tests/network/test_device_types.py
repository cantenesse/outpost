"""Device types (PRD-0004)."""

from sqlalchemy import select

from app.network.models import Activity
from tests.network.conftest import check, device_for, host

BASE = "/api/v1/network"
NAS = "aa:bb:cc:00:00:01"
TV = "aa:bb:cc:00:00:02"


def _types(client) -> dict[str, str]:
    return {t["name"]: t["id"] for t in client.get(f"{BASE}/device-types").json()["types"]}


def _two_devices(db, channel) -> None:
    check(db, channel, 0, host(NAS, "192.168.1.10"), host(TV, "192.168.1.11"))
    db.commit()


def test_starts_with_five_types(signed_in):
    assert list(_types(signed_in)) == ["Infrastructure", "Machines", "Personal", "Media", "IoT"]


def test_add_rename_move_and_delete(signed_in):
    assert signed_in.post(f"{BASE}/device-types", json={"name": " Cameras "}).status_code == 201
    cameras = _types(signed_in)["Cameras"]
    for name in ("cameras", "other", "  "):
        assert signed_in.post(f"{BASE}/device-types", json={"name": name}).status_code == 422
    signed_in.patch(f"{BASE}/device-types/{cameras}", json={"name": "Security"})
    signed_in.post(f"{BASE}/device-types/{cameras}/move", json={"direction": "up"})
    assert list(_types(signed_in))[-2:] == ["Security", "IoT"]
    signed_in.delete(f"{BASE}/device-types/{cameras}")
    assert "Security" not in _types(signed_in)


def test_set_a_device_type_undo_it_and_delete_the_type(signed_in, db, channel):
    _two_devices(db, channel)
    nas = device_for(db, NAS)
    media = _types(signed_in)["Media"]
    url = f"{BASE}/devices/{nas.id}"
    assert signed_in.patch(url, json={"type_id": media}).json()["type_id"] == media
    entry = db.scalars(select(Activity).where(Activity.kind == "device_changed")).one()
    assert signed_in.post(f"{BASE}/activity/{entry.id}/undo", json={}).status_code == 200
    assert signed_in.get(url).json()["type_id"] is None
    signed_in.patch(url, json={"type_id": media})
    signed_in.delete(f"{BASE}/device-types/{media}")
    assert signed_in.get(url).json()["type_id"] is None


def test_import_previews_then_applies(signed_in, db, channel):
    _two_devices(db, channel)
    nas = device_for(db, NAS)
    nas.name = "My NAS"
    db.commit()
    text = "\n".join(
        [
            "# hosts",
            f"{NAS.upper()}|File server|Machines",
            f"{TV}|Living room TV|Screens",
            "aa:bb:cc:00:00:99|Gone|IoT",
            "not a line",
        ]
    )
    preview = signed_in.post(f"{BASE}/device-types/import/preview", json={"text": text}).json()
    assert [(c["name"], c["type_to"]) for c in preview["changes"]] == [
        ("My NAS", "Machines"),
        ("Living room TV", "Screens"),
    ]
    assert preview["new_types"] == ["Screens"]
    assert len(preview["unmatched"]) == 1 and len(preview["unreadable"]) == 1
    assert "Screens" not in _types(signed_in)

    signed_in.post(f"{BASE}/device-types/import", json={"text": text})
    types = _types(signed_in)
    rows = signed_in.get(f"{BASE}/devices").json()["devices"]
    by_name = {r["name"]: r["type_id"] for r in rows}
    assert by_name["My NAS"] == types["Machines"]
    assert by_name["Living room TV"] == types["Screens"]
    again = signed_in.post(f"{BASE}/device-types/import", json={"text": text}).json()
    assert again["changes"] == [] and again["unchanged"] == 2


def test_needs_sign_in(client):
    assert client.get(f"{BASE}/device-types").status_code == 401
