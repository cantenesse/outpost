"""Devices as Chris sees them: the overview counts, the device list, a device page, and the
changes he makes from the web (R14–R18, R34–R37, R40).

Every change writes one `network_activity` entry with the source (`web`, `chat` or
`discord`) and the values before and after. Functions take the session, typed arguments and
`now`, so the routes stay thin and chat and Discord can call the same functions.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import Session

from app.network.checks import display_name, monitor_state
from app.network.models import (
    Activity,
    Address,
    Device,
    DeviceType,
    IpHistory,
    StatePeriod,
)
from app.network.settings import read_settings
from app.network.uptime import (
    WINDOWS,
    Period,
    load_no_data,
    load_periods,
    outages,
    timeline,
    uptime,
)

# Where a change was made: the web interface, chat in Outpost, or a button in the Discord
# channel (PRD-0002 R52).
type Source = Literal["web", "chat", "discord"]
type DeviceFilter = Literal["all", "watched", "down", "away", "new", "not_recognized"]

NAME_MAX = 120
NOTES_MAX = 2000
MUTE_MAX_MINUTES = 7 * 24 * 60


class DeviceNotFound(Exception):
    pass


class DeviceConflict(Exception):
    """A change that does not fit the device's current review state."""


class DeviceInvalid(Exception):
    """A change whose values are well-formed but break a rule about this device."""


# --- Responses -------------------------------------------------------------------------------


class AddressBrief(BaseModel):
    hardware_address: str
    is_private: bool
    maker: str | None
    reported_name: str | None
    ip_address: str
    # The WiFi network it was on when it last answered; null when not known to be on WiFi.
    ssid: str | None


class TypeBrief(BaseModel):
    id: UUID
    name: str


class DeviceRow(BaseModel):
    """One row of the device list (R34)."""

    id: UUID
    name: str | None
    state: str
    review_state: str
    watched: bool
    down_after_minutes: int | None
    # Null shows as Other (PRD-0004).
    type_id: UUID | None
    ip_address: str | None
    hardware_address: str | None
    maker: str | None
    reported_name: str | None
    ssid: str | None
    is_private: bool
    last_seen_at: datetime
    # False from the first missed check, which for a watched device is before it counts as down.
    answered_last_check: bool
    # 7-day uptime in percent; null for a device that is not watched (R18) or has no data.
    uptime_7d: float | None


class DeviceList(BaseModel):
    devices: list[DeviceRow]
    # How many devices each filter would show, before the search is applied.
    counts: dict[str, int]
    # When the UniFi controller was last read; null when it never was.
    wifi_read_at: datetime | None
    # The types to choose from, in the order set in Settings (PRD-0004 R5).
    types: list[TypeBrief]
    # Whether any device has a type, which is when the list is split into sections.
    typed: bool


class DownDevice(BaseModel):
    id: UUID
    name: str | None
    ip_address: str | None
    down_since: datetime | None
    outages_7d: int
    uptime_7d: float | None


class Overview(BaseModel):
    """The four counts (R15) and the watched devices that are Down now (R14)."""

    watched: int
    watched_up: int
    watched_down: int
    new: int
    not_recognized: int
    not_recognized_today: int
    down_now: list[DownDevice]


class IpHistoryRow(BaseModel):
    ip_address: str
    first_seen_at: datetime
    last_seen_at: datetime


class AddressDetail(AddressBrief):
    first_seen_at: datetime
    last_seen_at: datetime
    ip_history: list[IpHistoryRow]


class UptimeWindow(BaseModel):
    window: str
    percent: float | None
    minutes_down: int
    outages: int
    minutes_no_data: int


class TimelineSegment(BaseModel):
    state: str
    start: datetime
    end: datetime


class OutageRow(BaseModel):
    started_at: datetime
    ended_at: datetime | None
    minutes: int


class DeviceDetail(BaseModel):
    id: UUID
    name: str | None
    notes: str | None
    review_state: str
    watched: bool
    state: str
    state_since: datetime | None
    # The device's own value; null means the setting applies.
    down_after_minutes: int | None
    down_after_default: int
    type_id: UUID | None
    types: list[TypeBrief]
    # Only while the mute lasts.
    muted_until: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    addresses: list[AddressDetail]
    # Null for a device that is not watched (R18).
    uptime: list[UptimeWindow] | None
    timeline_start: datetime
    timeline_end: datetime
    timeline: list[TimelineSegment]
    outages: list[OutageRow]


# --- Requests --------------------------------------------------------------------------------


def clean_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if len(value) > NAME_MAX:
        raise ValueError(f"Use at most {NAME_MAX} characters")
    return value or None


class DeviceUpdate(BaseModel):
    """A PATCH body: any subset. Only the keys sent are changed (R36)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    notes: str | None = Field(None, max_length=NOTES_MAX)
    watched: StrictBool = False
    # Null returns the device to the `down_after_minutes` setting.
    down_after_minutes: StrictInt | None = Field(None, ge=1, le=1440)
    # Null is Other.
    type_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return clean_name(value)

    @field_validator("notes")
    @classmethod
    def _notes(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value is not None else None


class MuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 0 ends a mute.
    minutes: StrictInt = Field(ge=0, le=MUTE_MAX_MINUTES)


# --- Shared helpers --------------------------------------------------------------------------


def type_briefs(session: Session) -> list[TypeBrief]:
    rows = session.scalars(select(DeviceType).order_by(DeviceType.position, DeviceType.name))
    return [TypeBrief(id=row.id, name=row.name) for row in rows]


def get_device(session: Session, device_id: UUID) -> Device:
    device = session.get(Device, device_id)
    if device is None:
        raise DeviceNotFound
    return device


def addresses_of(session: Session, device_ids: Sequence[UUID]) -> dict[UUID, list[Address]]:
    """Each device's addresses, most recently seen first."""
    found: dict[UUID, list[Address]] = {device_id: [] for device_id in device_ids}
    if not device_ids:
        return found
    rows = session.scalars(
        select(Address)
        .where(Address.device_id.in_(device_ids))
        .order_by(Address.last_seen_at.desc(), Address.hardware_address)
    )
    for row in rows:
        found[row.device_id].append(row)
    return found


def brief(address: Address) -> AddressBrief:
    return AddressBrief(
        hardware_address=address.hardware_address,
        is_private=address.is_private,
        maker=address.maker,
        reported_name=address.reported_name,
        ip_address=str(address.ip_address),
        ssid=address.ssid,
    )


def record_change(
    session: Session,
    device: Device | None,
    kind: str,
    detail: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    now: datetime,
    source: Source,
    alert_id: UUID | None = None,
) -> Activity:
    """One Activity entry for a change. `alert_id` is the alert it was made from."""
    entry = Activity(
        at=now,
        kind=kind,
        device_id=device.id if device is not None else None,
        detail=detail,
        source=source,
        before=before,
        after=after,
        alert_id=alert_id,
    )
    session.add(entry)
    session.flush()
    return entry


def _switch_period(session: Session, device: Device, state: str, at: datetime) -> None:
    if device.state == state:
        return
    open_period = session.scalar(
        select(StatePeriod).where(
            StatePeriod.device_id == device.id, StatePeriod.ended_at.is_(None)
        )
    )
    if open_period is not None:
        at = max(at, open_period.started_at)
        open_period.ended_at = at
        session.flush()
    session.add(StatePeriod(device_id=device.id, state=state, started_at=at))
    device.state = state


def set_watched(session: Session, device: Device, watched: bool, now: datetime) -> None:
    """Watch or stop watching, keeping the state honest.

    An answering device moves between Online and Up at once. A Down device that is no longer
    watched is Away, which ends the outage. An Away device that becomes watched stays Away
    until the monitor's next check turns it Down (R10); that outage starts now, so the time
    before it was watched never counts as an outage.
    """
    if device.watched == watched:
        return
    device.watched = watched
    if watched:
        if device.state == "online":
            _switch_period(session, device, "up", now)
        elif device.state == "away":
            device.first_missed_at = now
    elif device.state == "up":
        _switch_period(session, device, "online", now)
    elif device.state == "down":
        _switch_period(session, device, "away", now)
    device.updated_at = now


def _text(value: UUID | None) -> str | None:
    return str(value) if value is not None else None


def _changed_words(values: dict[str, Any]) -> str:
    return ", ".join("type" if k == "type_id" else k.replace("_", " ") for k in values)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


# --- Overview --------------------------------------------------------------------------------


def _open_period_starts(session: Session, device_ids: Sequence[UUID]) -> dict[UUID, datetime]:
    if not device_ids:
        return {}
    rows = session.execute(
        select(StatePeriod.device_id, StatePeriod.started_at).where(
            StatePeriod.device_id.in_(device_ids), StatePeriod.ended_at.is_(None)
        )
    )
    return {device_id: started for device_id, started in rows}


def start_of_today(now: datetime, tz: ZoneInfo) -> datetime:
    local = now.astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def read_overview(session: Session, now: datetime, tz: ZoneInfo) -> Overview:
    devices = list(session.scalars(select(Device)))
    watched = [d for d in devices if d.watched]
    down = sorted((d for d in watched if d.state == "down"), key=lambda d: d.last_seen_at)
    today = start_of_today(now, tz)
    down_ids = [d.id for d in down]
    since = _open_period_starts(session, down_ids)
    periods = load_periods(session, down_ids, now, WINDOWS["7d"])
    no_data = load_no_data(session, now, WINDOWS["7d"])
    ips = addresses_of(session, down_ids)
    down_now = []
    for device in down:
        week = uptime(periods[device.id], no_data, now, "7d")
        primary = ips[device.id][0] if ips[device.id] else None
        down_now.append(
            DownDevice(
                id=device.id,
                name=device.name,
                ip_address=str(primary.ip_address) if primary else None,
                down_since=since.get(device.id),
                outages_7d=week.outages,
                uptime_7d=week.percent,
            )
        )
    return Overview(
        watched=len(watched),
        watched_up=sum(1 for d in watched if d.state == "up"),
        watched_down=len(down),
        new=sum(1 for d in devices if d.review_state == "new"),
        not_recognized=sum(1 for d in devices if d.review_state == "not_recognized"),
        not_recognized_today=sum(
            1 for d in devices if d.review_state == "not_recognized" and d.last_seen_at >= today
        ),
        down_now=down_now,
    )


# --- Device list -----------------------------------------------------------------------------

_FILTERS = {
    "watched": Device.watched.is_(True),
    "down": Device.state == "down",
    "away": Device.state == "away",
    "new": Device.review_state == "new",
    "not_recognized": Device.review_state == "not_recognized",
}


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_devices(
    session: Session, now: datetime, device_filter: DeviceFilter = "all", query: str = ""
) -> DeviceList:
    """Devices needing attention first: Down, then Not recognized, then New (R30, R34, R35)."""
    statement = select(Device)
    if device_filter != "all":
        statement = statement.where(_FILTERS[device_filter])
    query = query.strip()
    if query:
        pattern = _like(query)
        mac_pattern = _like(query.lower().replace("-", ":"))
        statement = statement.where(
            or_(
                Device.name.ilike(pattern, escape="\\"),
                exists(
                    select(Address.id).where(
                        Address.device_id == Device.id,
                        or_(
                            Address.hardware_address.like(mac_pattern, escape="\\"),
                            func.host(Address.ip_address).like(pattern, escape="\\"),
                            Address.reported_name.ilike(pattern, escape="\\"),
                            Address.ssid.ilike(pattern, escape="\\"),
                        ),
                    )
                ),
            )
        )
    attention = case(
        (Device.state == "down", 0),
        (Device.review_state == "not_recognized", 1),
        (Device.review_state == "new", 2),
        else_=3,
    )
    statement = statement.order_by(
        attention, Device.name.is_(None), func.lower(Device.name), Device.first_seen_at
    )
    devices = list(session.scalars(statement))
    ids = [d.id for d in devices]
    addresses = addresses_of(session, ids)
    watched_ids = [d.id for d in devices if d.watched]
    periods = load_periods(session, watched_ids, now, WINDOWS["7d"])
    no_data = load_no_data(session, now, WINDOWS["7d"]) if watched_ids else []
    rows = []
    for device in devices:
        primary = addresses[device.id][0] if addresses[device.id] else None
        rows.append(
            DeviceRow(
                id=device.id,
                name=device.name,
                state=device.state,
                review_state=device.review_state,
                watched=device.watched,
                down_after_minutes=device.down_after_minutes,
                type_id=device.type_id,
                ip_address=str(primary.ip_address) if primary else None,
                hardware_address=primary.hardware_address if primary else None,
                maker=primary.maker if primary else None,
                reported_name=primary.reported_name if primary else None,
                ssid=primary.ssid if primary else None,
                is_private=primary.is_private if primary else False,
                last_seen_at=device.last_seen_at,
                answered_last_check=device.first_missed_at is None,
                uptime_7d=(
                    uptime(periods[device.id], no_data, now, "7d").percent
                    if device.watched
                    else None
                ),
            )
        )
    return DeviceList(
        devices=rows,
        counts=_filter_counts(session),
        wifi_read_at=monitor_state(session).wifi_read_at,
        types=type_briefs(session),
        typed=bool(session.scalar(select(exists().where(Device.type_id.is_not(None))))),
    )


def _filter_counts(session: Session) -> dict[str, int]:
    columns = [func.count().label("all")] + [
        func.count().filter(condition).label(name) for name, condition in _FILTERS.items()
    ]
    row = session.execute(select(*columns).select_from(Device)).one()
    return dict(row._mapping)


# --- Device page -----------------------------------------------------------------------------


def read_device(session: Session, device_id: UUID, now: datetime) -> DeviceDetail:
    device = get_device(session, device_id)
    settings = read_settings(session).values
    addresses = addresses_of(session, [device.id])[device.id]
    history: dict[UUID, list[IpHistoryRow]] = {a.id: [] for a in addresses}
    if addresses:
        for row in session.scalars(
            select(IpHistory)
            .where(IpHistory.address_id.in_(history))
            .order_by(IpHistory.first_seen_at.desc())
        ):
            history[row.address_id].append(
                IpHistoryRow(
                    ip_address=str(row.ip_address),
                    first_seen_at=row.first_seen_at,
                    last_seen_at=row.last_seen_at,
                )
            )
    periods: list[Period] = load_periods(session, [device.id], now)[device.id]
    no_data = load_no_data(session, now)
    since = _open_period_starts(session, [device.id]).get(device.id)
    return DeviceDetail(
        id=device.id,
        name=device.name,
        notes=device.notes,
        review_state=device.review_state,
        watched=device.watched,
        state=device.state,
        state_since=since,
        down_after_minutes=device.down_after_minutes,
        down_after_default=settings.down_after_minutes,
        type_id=device.type_id,
        types=type_briefs(session),
        muted_until=(
            device.muted_until
            if device.muted_until is not None and device.muted_until > now
            else None
        ),
        first_seen_at=device.first_seen_at,
        last_seen_at=device.last_seen_at,
        addresses=[
            AddressDetail(
                **brief(a).model_dump(),
                first_seen_at=a.first_seen_at,
                last_seen_at=a.last_seen_at,
                ip_history=history[a.id],
            )
            for a in addresses
        ],
        uptime=(
            [UptimeWindow(**uptime(periods, no_data, now, window).__dict__) for window in WINDOWS]
            if device.watched
            else None
        ),
        timeline_start=now - WINDOWS["7d"],
        timeline_end=now,
        timeline=[TimelineSegment(**s.__dict__) for s in timeline(periods, no_data, now)],
        outages=[OutageRow(**o.__dict__) for o in outages(periods, now)],
    )


# --- Changes ---------------------------------------------------------------------------------


def update_device(
    session: Session, device_id: UUID, update: DeviceUpdate, now: datetime, source: Source
) -> DeviceDetail:
    """Set name, notes, watched and down-after (R36). The monitor never writes name or notes."""
    device = get_device(session, device_id)
    sent = update.model_dump(include=update.model_fields_set)
    if "name" in sent and sent["name"] is None and device.review_state == "kept":
        raise DeviceInvalid("A kept device needs a name")
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    new_type = sent.get("type_id")
    if new_type is not None and session.get(DeviceType, new_type) is None:
        raise DeviceInvalid("That device type no longer exists")
    for key, value in sent.items():
        current = getattr(device, key)
        if current == value:
            continue
        if key == "type_id":
            # Activity keeps plain JSON values.
            before[key], after[key] = _text(current), _text(value)
        else:
            before[key], after[key] = current, value
        if key == "watched":
            set_watched(session, device, value, now)
        else:
            setattr(device, key, value)
    if after:
        device.updated_at = now
        record_change(
            session,
            device,
            "device_changed",
            f"{display_name(device)}: changed {_changed_words(after)}.",
            before,
            after,
            now,
            source,
        )
    return read_device(session, device.id, now)


def mute_device(
    session: Session,
    device_id: UUID,
    minutes: int,
    now: datetime,
    source: Source,
    alert_id: UUID | None = None,
) -> DeviceDetail:
    """Mute alerts for `minutes` from now, or end the mute with 0 (R39). `alert_id` is the
    alert whose button asked for it."""
    device = get_device(session, device_id)
    until = now + timedelta(minutes=minutes) if minutes else None
    before = device.muted_until if device.muted_until and device.muted_until > now else None
    device.muted_until = until
    device.updated_at = now
    detail = (
        f"{display_name(device)}: alerts muted until {until.isoformat()}."
        if until
        else f"{display_name(device)}: alerts no longer muted."
    )
    record_change(
        session,
        device,
        "device_muted",
        detail,
        {"muted_until": _iso(before)},
        {"muted_until": _iso(until)},
        now,
        source,
        alert_id,
    )
    return read_device(session, device.id, now)


def remove_device(session: Session, device_id: UUID, now: datetime, source: Source) -> None:
    """Delete a device and its history (R40). Its hardware addresses go with it, so one that
    answers again is a New device. The Activity entry outlives the device."""
    device = get_device(session, device_id)
    hardware = [a.hardware_address for a in addresses_of(session, [device.id])[device.id]]
    record_change(
        session,
        None,
        "device_removed",
        f"{display_name(device)} was removed with its history "
        f"({', '.join(hardware) or 'no hardware address'}).",
        {"device_id": str(device.id), "name": device.name, "hardware_addresses": hardware},
        None,
        now,
        source,
    )
    session.delete(device)
    session.flush()
