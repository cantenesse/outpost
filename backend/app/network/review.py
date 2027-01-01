"""Review: the New and Not recognized devices, and what Chris decides about each (R3, R24–R30).

Keeping needs a name and says whether to watch. Merging adds the device's hardware addresses
to a kept device, which keeps its own name, settings and history (R28); the monitor never
merges on its own (R29). A Not recognized device stays in Review until kept, merged or
removed (R30).
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.network.checks import display_name
from app.network.devices import (
    AddressBrief,
    DeviceConflict,
    DeviceInvalid,
    DeviceNotFound,
    Source,
    TypeBrief,
    addresses_of,
    brief,
    clean_name,
    get_device,
    record_change,
    set_watched,
    type_briefs,
)
from app.network.models import Activity, Address, Device, DeviceType, StatePeriod

IN_REVIEW = ("new", "not_recognized")


class TimeOnNetwork(BaseModel):
    started_at: datetime
    # Null while it is on the network now.
    ended_at: datetime | None


class ReviewDevice(BaseModel):
    id: UUID
    review_state: str
    name: str | None
    state: str
    on_network_now: bool
    first_seen_at: datetime
    last_seen_at: datetime
    addresses: list[AddressBrief]
    type_id: UUID | None
    marked_not_recognized_at: datetime | None
    # Each stretch it answered checks; listed for Not recognized devices only (R30).
    times_on_network: list[TimeOnNetwork]


class KeptDevice(BaseModel):
    id: UUID
    name: str | None


class ReviewList(BaseModel):
    devices: list[ReviewDevice]
    new: int
    not_recognized: int
    # True until any device has been reviewed: the first-scan bulk table applies (R3).
    first_scan: bool
    # What "Same as a device I already have" can pick from.
    kept_devices: list[KeptDevice]
    # The types a device can be given, in their order in Settings.
    types: list[TypeBrief]


class KeepItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    watched: StrictBool
    # Null is Other. Left out, as from a Discord button, the type stays as it is.
    type_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _named(cls, value: str) -> str:
        name = clean_name(value)
        if name is None:
            raise ValueError("Give the device a name to keep it")
        return name


class KeepRequest(BaseModel):
    """Keep one device or several in one step (R3, R27)."""

    model_config = ConfigDict(extra="forbid")

    devices: list[KeepItem] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _distinct(self) -> KeepRequest:
        if len({item.id for item in self.devices}) != len(self.devices):
            raise ValueError("Each device may be listed once")
        return self


class MergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    into_device_id: UUID


def _answering(state: str) -> bool:
    return state in ("up", "online")


def read_review(session: Session) -> ReviewList:
    devices = list(
        session.scalars(
            select(Device)
            .where(Device.review_state.in_(IN_REVIEW))
            .order_by(Device.review_state, Device.first_seen_at.desc())
        )
    )
    ids = [d.id for d in devices]
    addresses = addresses_of(session, ids)
    marked: dict[UUID, datetime] = {}
    times: dict[UUID, list[TimeOnNetwork]] = {d.id: [] for d in devices}
    flagged = [d.id for d in devices if d.review_state == "not_recognized"]
    if flagged:
        for device_id, at in session.execute(
            select(Activity.device_id, Activity.at)
            .where(Activity.device_id.in_(flagged), Activity.kind == "device_not_recognized")
            .order_by(Activity.at)
        ):
            if device_id is not None:
                marked[device_id] = at
        for period in session.scalars(
            select(StatePeriod)
            .where(StatePeriod.device_id.in_(flagged), StatePeriod.state.in_(("up", "online")))
            .order_by(StatePeriod.started_at)
        ):
            times[period.device_id].append(
                TimeOnNetwork(started_at=period.started_at, ended_at=period.ended_at)
            )
    reviewed = session.scalar(select(Device.id).where(Device.review_state.not_in(("new",))))
    kept = session.execute(
        select(Device.id, Device.name)
        .where(Device.review_state == "kept")
        .order_by(Device.name.is_(None), Device.name)
    )
    return ReviewList(
        devices=[
            ReviewDevice(
                id=d.id,
                review_state=d.review_state,
                name=d.name,
                state=d.state,
                on_network_now=_answering(d.state),
                first_seen_at=d.first_seen_at,
                last_seen_at=d.last_seen_at,
                addresses=[brief(a) for a in addresses[d.id]],
                type_id=d.type_id,
                marked_not_recognized_at=marked.get(d.id),
                times_on_network=times[d.id],
            )
            for d in devices
        ],
        new=sum(1 for d in devices if d.review_state == "new"),
        not_recognized=len(flagged),
        first_scan=reviewed is None and bool(devices),
        kept_devices=[KeptDevice(id=i, name=n) for i, n in kept],
        types=type_briefs(session),
    )


def _in_review(session: Session, device_id: UUID) -> Device:
    device = get_device(session, device_id)
    if device.review_state not in IN_REVIEW:
        raise DeviceConflict(f"{display_name(device)} is already kept")
    return device


def keep_devices(
    session: Session,
    request: KeepRequest,
    now: datetime,
    source: Source,
    alert_id: UUID | None = None,
) -> ReviewList:
    """Name and keep every listed device, or none of them if one is missing or kept.
    `alert_id` is the alert whose button asked for it."""
    devices = [_in_review(session, item.id) for item in request.devices]
    for wanted in {item.type_id for item in request.devices if item.type_id is not None}:
        if session.get(DeviceType, wanted) is None:
            raise DeviceInvalid("That device type no longer exists")
    for device, item in zip(devices, request.devices, strict=True):
        before: dict[str, Any] = {
            "review_state": device.review_state,
            "name": device.name,
            "watched": device.watched,
        }
        after: dict[str, Any] = {
            "review_state": "kept",
            "name": item.name,
            "watched": item.watched,
        }
        if "type_id" in item.model_fields_set and item.type_id != device.type_id:
            before["type_id"] = str(device.type_id) if device.type_id else None
            after["type_id"] = str(item.type_id) if item.type_id else None
            device.type_id = item.type_id
        device.name = item.name
        device.review_state = "kept"
        set_watched(session, device, item.watched, now)
        device.updated_at = now
        record_change(
            session,
            device,
            "device_kept",
            f"Kept as {item.name}, {'watched' if item.watched else 'not watched'}.",
            before,
            after,
            now,
            source,
            alert_id,
        )
    return read_review(session)


def mark_not_recognized(
    session: Session,
    device_id: UUID,
    now: datetime,
    source: Source,
    alert_id: UUID | None = None,
) -> ReviewList:
    device = _in_review(session, device_id)
    if device.review_state != "not_recognized":
        device.review_state = "not_recognized"
        device.updated_at = now
        record_change(
            session,
            device,
            "device_not_recognized",
            f"{display_name(device)} marked Not recognized.",
            {"review_state": "new"},
            {"review_state": "not_recognized"},
            now,
            source,
            alert_id,
        )
    return read_review(session)


def merge_device(
    session: Session, device_id: UUID, into_device_id: UUID, now: datetime, source: Source
) -> ReviewList:
    """Say a device in Review is the same as a kept one (R28).

    Its hardware addresses, with their IP history, move to the kept device, and its
    Activity entries follow them. Its own state periods are dropped with it: the kept
    device's name, settings and history are the ones that stay.
    """
    device = _in_review(session, device_id)
    target = session.get(Device, into_device_id)
    if target is None:
        raise DeviceNotFound
    if target.id == device.id or target.review_state != "kept":
        raise DeviceConflict("Pick a device you already kept")
    moving = [a.hardware_address for a in addresses_of(session, [device.id])[device.id]]
    had = [a.hardware_address for a in addresses_of(session, [target.id])[target.id]]
    session.execute(
        update(Address).where(Address.device_id == device.id).values(device_id=target.id)
    )
    session.execute(
        update(Activity).where(Activity.device_id == device.id).values(device_id=target.id)
    )
    target.last_seen_at = max(target.last_seen_at, device.last_seen_at)
    target.updated_at = now
    session.delete(device)
    session.flush()
    session.expire_all()
    record_change(
        session,
        target,
        "device_merged",
        f"{', '.join(moving)} added to {display_name(target)}.",
        {"hardware_addresses": had},
        {"hardware_addresses": had + moving, "merged_device_id": str(device_id)},
        now,
        source,
    )
    return read_review(session)
