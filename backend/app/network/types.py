"""Device types: the list in Settings, and filling types in from a file (PRD-0004).

A device without a type shows as Other. Other is not a row, so it cannot be renamed or
deleted, and it always comes last.
"""

import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.network.checks import display_name
from app.network.devices import NAME_MAX, Source, record_change
from app.network.models import Address, Device, DeviceType

OTHER = "Other"
TYPE_NAME_MAX = 40
IMPORT_MAX = 200_000
_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


class TypeNotFound(Exception):
    pass


class TypeInvalid(Exception):
    pass


class TypeRead(BaseModel):
    id: UUID
    name: str
    # How many devices have this type.
    devices: int


class TypeList(BaseModel):
    types: list[TypeRead]


class TypeName(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a name")
        if len(value) > TYPE_NAME_MAX:
            raise ValueError(f"Use at most {TYPE_NAME_MAX} characters")
        return value


class TypeMove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    direction: Literal["up", "down"]


class ImportFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=IMPORT_MAX)


class ImportChange(BaseModel):
    device_id: UUID
    # The device's name after the import; null when it has none.
    name: str | None
    hardware_address: str
    type_from: str
    type_to: str
    # The name to fill in, only for a device that has none.
    new_name: str | None


class ImportProblem(BaseModel):
    line: int
    text: str
    reason: str


class ImportResult(BaseModel):
    changes: list[ImportChange]
    new_types: list[str]
    # Lines whose MAC address belongs to no device.
    unmatched: list[ImportProblem]
    # Lines that cannot be used.
    unreadable: list[ImportProblem]
    unchanged: int
    applied: bool


def _ordered(session: Session) -> list[DeviceType]:
    return list(session.scalars(select(DeviceType).order_by(DeviceType.position, DeviceType.name)))


def read_types(session: Session) -> TypeList:
    counts = dict(
        session.execute(
            select(Device.type_id, func.count())
            .where(Device.type_id.is_not(None))
            .group_by(Device.type_id)
        ).all()
    )
    return TypeList(
        types=[
            TypeRead(id=t.id, name=t.name, devices=counts.get(t.id, 0)) for t in _ordered(session)
        ]
    )


def _free_name(session: Session, name: str, keep: UUID | None = None) -> None:
    if name.casefold() == OTHER.casefold():
        raise TypeInvalid("Other is already there for devices without a type")
    for row in _ordered(session):
        if row.id != keep and row.name.casefold() == name.casefold():
            raise TypeInvalid(f"There is already a type called {row.name}")


def _get(session: Session, type_id: UUID) -> DeviceType:
    row = session.get(DeviceType, type_id)
    if row is None:
        raise TypeNotFound
    return row


def _append(session: Session, name: str) -> DeviceType:
    last = session.scalar(select(func.max(DeviceType.position)))
    row = DeviceType(name=name, position=0 if last is None else last + 1)
    session.add(row)
    session.flush()
    return row


def add_type(session: Session, name: str) -> TypeList:
    _free_name(session, name)
    _append(session, name)
    return read_types(session)


def rename_type(session: Session, type_id: UUID, name: str) -> TypeList:
    row = _get(session, type_id)
    _free_name(session, name, keep=row.id)
    row.name = name
    session.flush()
    return read_types(session)


def move_type(session: Session, type_id: UUID, direction: str) -> TypeList:
    rows = _ordered(session)
    index = next((i for i, row in enumerate(rows) if row.id == type_id), None)
    if index is None:
        raise TypeNotFound
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(rows):
        rows[index], rows[other] = rows[other], rows[index]
        for position, row in enumerate(rows):
            row.position = position
        session.flush()
    return read_types(session)


def delete_type(session: Session, type_id: UUID) -> TypeList:
    """Its devices become Other (R3): the database clears `type_id`."""
    session.delete(_get(session, type_id))
    session.flush()
    session.expire_all()
    return read_types(session)


def import_types(
    session: Session, text: str, now: datetime, source: Source, apply: bool
) -> ImportResult:
    """Work out, and with `apply` make, the changes a `MAC|name|type` file asks for (R9 to R12)."""
    types = {t.name.casefold(): t for t in _ordered(session)}
    type_names = {t.id: t.name for t in types.values()}
    owners = {a.hardware_address: a.device_id for a in session.scalars(select(Address))}
    result = ImportResult(
        changes=[], new_types=[], unmatched=[], unreadable=[], unchanged=0, applied=apply
    )
    new_types: dict[str, str] = {}
    seen: dict[UUID, int] = {}
    for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        def problem(reason: str, number: int = number, line: str = line) -> ImportProblem:
            return ImportProblem(line=number, text=line[:200], reason=reason)

        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3:
            result.unreadable.append(problem("Expected MAC|name|type"))
            continue
        mac = parts[0].lower().replace("-", ":")
        name = " ".join(parts[1].split())
        wanted = " ".join(parts[2].split())
        if not _MAC.match(mac):
            result.unreadable.append(problem("The MAC address is not valid"))
            continue
        if len(name) > NAME_MAX or len(wanted) > TYPE_NAME_MAX:
            result.unreadable.append(problem("The name or type is too long"))
            continue
        device_id = owners.get(mac)
        if device_id is None:
            result.unmatched.append(problem("No device has this MAC address"))
            continue
        if device_id in seen:
            result.unreadable.append(problem(f"Same device as line {seen[device_id]}"))
            continue
        seen[device_id] = number
        device = session.get_one(Device, device_id)
        current = type_names[device.type_id] if device.type_id else OTHER
        target = current
        if wanted:
            key = wanted.casefold()
            if key == OTHER.casefold():
                target = OTHER
            elif key in types:
                target = types[key].name
            else:
                target = new_types.setdefault(key, wanted)
        new_name = name if name and device.name is None else None
        if target.casefold() == current.casefold() and new_name is None:
            result.unchanged += 1
            continue
        result.changes.append(
            ImportChange(
                device_id=device.id,
                name=device.name or new_name,
                hardware_address=mac,
                type_from=current,
                type_to=target,
                new_name=new_name,
            )
        )
    result.new_types = list(new_types.values())
    if apply:
        _apply(session, result, now, source)
    return result


def _apply(session: Session, result: ImportResult, now: datetime, source: Source) -> None:
    for name in result.new_types:
        _append(session, name)
    ids = {t.name.casefold(): t.id for t in _ordered(session)}
    for change in result.changes:
        device = session.get_one(Device, change.device_id)
        before: dict[str, str | None] = {}
        after: dict[str, str | None] = {}
        if change.new_name is not None:
            before["name"], after["name"] = None, change.new_name
            device.name = change.new_name
        if change.type_to != change.type_from:
            type_id = ids.get(change.type_to.casefold())
            before["type_id"] = str(device.type_id) if device.type_id else None
            after["type_id"] = str(type_id) if type_id else None
            device.type_id = type_id
        device.updated_at = now
        what = []
        if change.new_name is not None:
            what.append("name filled in")
        if "type_id" in after:
            what.append(f"type set to {change.type_to}")
        record_change(
            session,
            device,
            "device_changed",
            f"{display_name(device)}: {' and '.join(what)} from a file.",
            before,
            after,
            now,
            source,
        )
    session.flush()
