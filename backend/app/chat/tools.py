"""What chat's model may call: read tools over the monitor's records, write tools for the R46
changes, and one tool that points to the web interface for what chat may not do (R49).

Read tools return the records they read with their ids. The service builds an answer's
"From:" line from those records only (R44), never from the model's text. Write tools call
the same service functions as the web routes, with source `chat`, so every change is an
Activity entry with its values before and after (R47, R57). A write that names a device
matching several devices changes nothing and returns the matches (R48).

There is deliberately no tool that removes a device or changes a setting (R49, D6).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.network.checks import display_name
from app.network.devices import (
    DeviceConflict,
    DeviceInvalid,
    DeviceNotFound,
    DeviceUpdate,
    addresses_of,
    mute_device,
    update_device,
)
from app.network.models import Activity, Address, Check, Device, IpHistory, StatePeriod
from app.network.review import KeepItem, KeepRequest, keep_devices, mark_not_recognized
from app.network.undo import change_record, value_changes
from app.network.uptime import load_no_data, load_periods, uptime

MAX_LISTED = 50

# --- Outcomes --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """Records one read tool returned, as the answer names and links them."""

    kind: str
    label: str
    link: str
    ids: list[str]

    def as_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "label": self.label, "link": self.link, "ids": self.ids}


@dataclass
class Outcome:
    """What one tool call did. `data` goes back to the model."""

    data: dict[str, Any]
    sources: list[Source] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    # The devices a write matched, with the write waiting for Chris to pick one. Ends the turn.
    matches: dict[str, Any] | None = None
    # A fixed reply that points to the web interface. Ends the turn.
    web_only: tuple[str, str] | None = None


def _error(message: str) -> Outcome:
    return Outcome({"error": message})


@dataclass
class Context:
    session: Session
    now: datetime
    # Chris's words this turn; empty when he picked a device from a list.
    question: str = ""
    # What a read this turn found several devices for, and those devices.
    ambiguous: list[tuple[str, list[Device]]] = field(default_factory=list)


# --- Words -----------------------------------------------------------------------------------


def _zone() -> ZoneInfo:
    return ZoneInfo(get_settings().tz)


def _when(at: datetime | None) -> str | None:
    return at.astimezone(_zone()).strftime("%Y-%m-%d %H:%M") if at is not None else None


def _clock(at: datetime) -> str:
    local = at.astimezone(_zone())
    return f"{local.strftime('%b')} {local.day}, {local.strftime('%I:%M %p').lstrip('0')}"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _device_json(device: Device, addresses: list[Address]) -> dict[str, Any]:
    primary = addresses[0] if addresses else None
    return {
        "id": str(device.id),
        "name": device.name,
        "state": device.state,
        "review": device.review_state,
        "watched": device.watched,
        "ip_address": str(primary.ip_address) if primary else None,
        "hardware_address": primary.hardware_address if primary else None,
        "maker": primary.maker if primary else None,
        "reports_itself_as": primary.reported_name if primary else None,
        "last_answered": _when(device.last_seen_at),
    }


def _devices_source(devices: list[Device]) -> Source:
    if len(devices) == 1:
        device = devices[0]
        return Source(
            "device",
            f"the record for {display_name(device)}",
            f"/devices/{device.id}",
            [str(device.id)],
        )
    return Source(
        "device",
        f"{_plural(len(devices), 'device record')}",
        "/devices",
        [str(d.id) for d in devices],
    )


def _check_source(check: Check) -> Source:
    return Source(
        "check",
        f"the {_clock(check.finished_at)} check of {_plural(check.devices_answering, 'device')}",
        "/activity?kind=monitor",
        [str(check.id)],
    )


def _latest_check(session: Session) -> Check | None:
    return session.scalar(
        select(Check).where(Check.outcome == "ok").order_by(Check.finished_at.desc()).limit(1)
    )


def _count(value: object, default: int, most: int) -> int:
    """A whole number of days or hours the model asked for, kept between 1 and `most`."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        number = int(value)
    except ValueError:
        return default
    return min(max(number, 1), most)


# --- Read tools ------------------------------------------------------------------------------

STATE_FILTERS = ("all", "down", "away", "up", "online", "watched", "new", "not_recognized")


def list_devices_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    which = args.get("which", "all")
    if which not in STATE_FILTERS:
        return _error(f"which must be one of {', '.join(STATE_FILTERS)}")
    statement = select(Device).order_by(Device.name.is_(None), func.lower(Device.name))
    conditions = {
        "down": Device.state == "down",
        "away": Device.state == "away",
        "up": Device.state == "up",
        "online": Device.state == "online",
        "watched": Device.watched.is_(True),
        "new": Device.review_state == "new",
        "not_recognized": Device.review_state == "not_recognized",
    }
    if which in conditions:
        statement = statement.where(conditions[which])
    devices = list(ctx.session.scalars(statement.limit(MAX_LISTED)))
    addresses = addresses_of(ctx.session, [d.id for d in devices])
    check = _latest_check(ctx.session)
    total = ctx.session.scalar(select(func.count()).select_from(Device)) or 0
    watched = ctx.session.scalar(select(func.count()).where(Device.watched.is_(True))) or 0
    # Whatever was asked for, the model gets the real totals, so it has no gap to fill.
    totals = {
        f"devices_{name}": ctx.session.scalar(select(func.count()).where(conditions[name])) or 0
        for name in ("down", "away", "new", "not_recognized")
    }
    data: dict[str, Any] = {
        "which": which,
        "devices": [_device_json(d, addresses[d.id]) for d in devices],
        "devices_known": total,
        "devices_watched": watched,
        **totals,
        "latest_check": (
            {
                "finished": _when(check.finished_at),
                "devices_answering": check.devices_answering,
            }
            if check
            else None
        ),
    }
    sources = []
    if devices:
        source = _devices_source(devices)
        if which in ("down", "away", "watched", "new", "not_recognized") and len(devices) > 1:
            source = Source(source.kind, source.label, f"/devices?filter={which}", source.ids)
        sources.append(source)
    if check is not None:
        sources.append(_check_source(check))
    return Outcome(data, sources)


def _matching(session: Session, text: str) -> list[Device]:
    """Devices a name, IP address or hardware address points to: exact matches if there are
    any, otherwise every device whose name, address or reported name contains the text."""
    text = " ".join(text.split())
    if not text:
        return []
    try:
        device = session.get(Device, UUID(text))
    except ValueError:
        device = None
    if device is not None:
        return [device]
    lowered = text.lower()
    mac = lowered.replace("-", ":")
    exact = list(
        session.scalars(
            select(Device)
            .where(
                or_(
                    func.lower(Device.name) == lowered,
                    Device.id.in_(
                        select(Address.device_id).where(
                            or_(
                                Address.hardware_address == mac,
                                func.host(Address.ip_address) == text,
                            )
                        )
                    ),
                )
            )
            .order_by(Device.first_seen_at)
        )
    )
    if exact:
        return exact
    pattern = "%" + lowered.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return list(
        session.scalars(
            select(Device)
            .where(
                or_(
                    Device.name.ilike(pattern, escape="\\"),
                    Device.id.in_(
                        select(Address.device_id).where(
                            or_(
                                Address.hardware_address.like(
                                    pattern.replace("-", ":"), escape="\\"
                                ),
                                func.host(Address.ip_address).like(pattern, escape="\\"),
                                Address.reported_name.ilike(pattern, escape="\\"),
                            )
                        )
                    ),
                )
            )
            .order_by(Device.name.is_(None), func.lower(Device.name), Device.first_seen_at)
            .limit(MAX_LISTED)
        )
    )


def find_device_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    text = str(args.get("text", ""))
    devices = _matching(ctx.session, text)
    if len(devices) > 1:
        ctx.ambiguous.append((text, devices))
    addresses = addresses_of(ctx.session, [d.id for d in devices])
    data = {"text": text, "devices": [_device_json(d, addresses[d.id]) for d in devices]}
    return Outcome(data, [_devices_source(devices)] if devices else [])


def find_address_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    """Which device has, or had, an IP or hardware address."""
    text = str(args.get("address", "")).strip().lower().replace("-", ":")
    if not text:
        return _error("Give an IP address or a hardware address")
    now_rows = select(Address.device_id).where(
        or_(Address.hardware_address == text, func.host(Address.ip_address) == text)
    )
    past = (
        select(Address.device_id, IpHistory.first_seen_at, IpHistory.last_seen_at)
        .join(IpHistory, IpHistory.address_id == Address.id)
        .where(func.host(IpHistory.ip_address) == text)
    )
    current_ids = set(ctx.session.scalars(now_rows))
    history = list(ctx.session.execute(past))
    ids = current_ids | {row.device_id for row in history}
    devices = list(ctx.session.scalars(select(Device).where(Device.id.in_(ids)))) if ids else []
    addresses = addresses_of(ctx.session, [d.id for d in devices])
    data = {
        "address": text,
        "devices": [
            {
                **_device_json(d, addresses[d.id]),
                "has_it_now": d.id in current_ids,
                "times_with_it": [
                    {"from": _when(row.first_seen_at), "until": _when(row.last_seen_at)}
                    for row in history
                    if row.device_id == d.id
                ],
            }
            for d in devices
        ],
    }
    return Outcome(data, [_devices_source(devices)] if devices else [])


def _one_device(ctx: Context, text: str) -> Device | list[Device] | None:
    devices = _matching(ctx.session, text)
    if not devices:
        return None
    return devices[0] if len(devices) == 1 else devices


def device_outages_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    """When and how often a device has been down, and its uptime."""
    found = _one_device(ctx, str(args.get("device", "")))
    if found is None:
        return _error("No device matches that. Use find_device or list_devices first.")
    if isinstance(found, list):
        names = ", ".join(display_name(d) for d in found)
        return _error(f"Several devices match: {names}. Ask the user which one they mean.")
    device = found
    days = _count(args.get("days"), 30, most=365)
    since = ctx.now - timedelta(days=days)
    periods = list(
        ctx.session.scalars(
            select(StatePeriod)
            .where(
                StatePeriod.device_id == device.id,
                StatePeriod.state == "down",
                or_(StatePeriod.ended_at.is_(None), StatePeriod.ended_at > since),
            )
            .order_by(StatePeriod.started_at)
        )
    )
    window = "24h" if days <= 1 else "7d" if days <= 7 else "30d"
    figures = None
    if device.watched:
        loaded = load_periods(ctx.session, [device.id], ctx.now)[device.id]
        figures = uptime(loaded, load_no_data(ctx.session, ctx.now), ctx.now, window)
    data = {
        "device": display_name(device),
        "watched": device.watched,
        "state_now": device.state,
        "days": days,
        "outages": [
            {
                "started": _when(p.started_at),
                "ended": _when(p.ended_at),
                "still_down": p.ended_at is None,
                "minutes": round(((p.ended_at or ctx.now) - p.started_at).total_seconds() / 60),
            }
            for p in periods
        ],
        "uptime": (
            {
                "window": window,
                "percent": figures.percent,
                "minutes_down": figures.minutes_down,
                "minutes_with_no_data_left_out": figures.minutes_no_data,
            }
            if figures is not None
            else "not recorded: the device is not watched"
        ),
    }
    source = Source(
        "outages",
        f"{_plural(len(periods), 'outage')} recorded for {display_name(device)}",
        f"/devices/{device.id}",
        [str(p.id) for p in periods] or [str(device.id)],
    )
    return Outcome(data, [source])


ACTIVITY_KINDS = {
    "joined": ("device_new", "device_rejoined"),
    "state": ("state_changed",),
    "changes": (
        "device_kept",
        "device_changed",
        "device_merged",
        "device_not_recognized",
        "device_muted",
        "device_removed",
    ),
    "monitor": ("no_data", "ip_changed"),
}
ACTIVITY_LINKS = {"joined": "new", "state": "state", "changes": "changes", "monitor": "monitor"}


def activity_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    """Activity entries in a period: what joined, state changes, changes, No data."""
    kind = args.get("kind", "all")
    if kind != "all" and kind not in ACTIVITY_KINDS:
        return _error(f"kind must be all or one of {', '.join(ACTIVITY_KINDS)}")
    hours = _count(args.get("hours"), 24, most=24 * 90)
    since = ctx.now - timedelta(hours=hours)
    conditions = [Activity.at > since]
    if kind != "all":
        conditions.append(Activity.kind.in_(ACTIVITY_KINDS[kind]))
    device: Device | None = None
    if args.get("device"):
        found = _one_device(ctx, str(args["device"]))
        if found is None or isinstance(found, list):
            return _error("Name one device; use find_device to see which devices match.")
        device = found
        conditions.append(Activity.device_id == device.id)
    rows = list(
        ctx.session.execute(
            select(Activity, Device.name)
            .outerjoin(Device, Device.id == Activity.device_id)
            .where(*conditions)
            .order_by(Activity.at.desc())
            .limit(MAX_LISTED)
        )
    )
    checks = (
        ctx.session.scalar(
            select(func.count()).where(Check.outcome == "ok", Check.finished_at > since)
        )
        or 0
    )
    data = {
        "kind": kind,
        "hours": hours,
        "checks_in_period": checks,
        "entries": [
            {
                "at": _when(entry.at),
                "kind": entry.kind,
                "device": name,
                "detail": entry.detail,
                "source": entry.source,
            }
            for entry, name in rows
        ],
    }
    link = "/activity"
    params = []
    if kind != "all":
        params.append(f"kind={ACTIVITY_LINKS[kind]}")
    if device is not None:
        params.append(f"device={device.id}")
    if params:
        link += "?" + "&".join(params)
    sources = []
    if rows:
        label = f"{len(rows)} Activity {'entry' if len(rows) == 1 else 'entries'}"
        sources.append(Source("activity", label, link, [str(entry.id) for entry, _ in rows]))
    elif checks:
        # Nothing happened, and the checks in the period are what say so.
        sources.append(
            Source(
                "checks",
                f"{_plural(checks, 'check')} in the last {_plural(hours, 'hour')}",
                "/activity?kind=monitor",
                [],
            )
        )
    return Outcome(data, sources)


# --- Write tools (R46) -----------------------------------------------------------------------


def _matches(
    ctx: Context, tool: str, args: dict[str, Any], query: str, devices: list[Device]
) -> Outcome:
    """Several devices fit: change nothing, and keep the write for when Chris picks (R48)."""
    addresses = addresses_of(ctx.session, [d.id for d in devices])
    return Outcome(
        {"result": "several devices match; nothing was changed"},
        matches={
            "query": query,
            "tool": tool,
            "arguments": {k: v for k, v in args.items() if k != "device"},
            "devices": [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "ip_address": str(addresses[d.id][0].ip_address) if addresses[d.id] else None,
                }
                for d in devices
            ],
            "picked": None,
        },
    )


def _named_in(ctx: Context, device: Device) -> bool:
    """Whether Chris's own words name this device: its name, an IP or a hardware address."""
    words = ctx.question.lower()
    if device.name and device.name.lower() in words:
        return True
    return any(
        str(a.ip_address) in words or a.hardware_address in words
        for a in addresses_of(ctx.session, [device.id])[device.id]
    )


def _write(
    ctx: Context,
    tool: str,
    args: dict[str, Any],
    apply: Callable[[Device], None],
) -> Outcome:
    """Resolve the device Chris named, apply one change, and report it with its entry."""
    text = str(args.get("device", ""))
    found = _one_device(ctx, text)
    if found is None:
        return _error(f'No device matches "{text}". Use find_device to look it up.')
    if isinstance(found, list):
        return _matches(ctx, tool, args, text, found)
    device = found
    for query, candidates in ctx.ambiguous:
        # The model found several devices for Chris's words and then picked one he did not
        # name: that is choosing for him (R48), so he picks instead.
        if device.id in {d.id for d in candidates} and not _named_in(ctx, device):
            return _matches(ctx, tool, args, query, candidates)
    before = set(ctx.session.scalars(select(Activity.id).where(Activity.device_id == device.id)))
    try:
        apply(device)
    except ValidationError as error:
        return _error("; ".join(str(e["msg"]) for e in error.errors()))
    except (DeviceConflict, DeviceInvalid) as error:
        return _error(str(error))
    except DeviceNotFound:
        return _error("That device no longer exists.")
    entries = list(
        ctx.session.scalars(
            select(Activity)
            .where(Activity.device_id == device.id, Activity.id.not_in(before))
            .order_by(Activity.at)
        )
    )
    if not entries:
        return Outcome({"result": f"Nothing to change: {display_name(device)} already has that."})
    changes = [
        change_record(entry.id, device.id, device.name, value_changes(entry)) for entry in entries
    ]
    return Outcome(
        {
            "result": "changed",
            "device": display_name(device),
            "changes": [c["values"] for c in changes],
        },
        changes=changes,
    )


def run_write(ctx: Context, tool: str, args: dict[str, Any]) -> Outcome:
    session, now = ctx.session, ctx.now

    def update(values: dict[str, Any]) -> Callable[[Device], None]:
        def apply(device: Device) -> None:
            update_device(session, device.id, DeviceUpdate.model_validate(values), now, "chat")

        return apply

    apply: Callable[[Device], None]
    if tool == "rename_device":
        apply = update({"name": args.get("name")})
    elif tool == "set_watched":
        apply = update({"watched": args.get("watched")})
    elif tool == "set_down_after":
        apply = update({"down_after_minutes": args.get("minutes")})
    elif tool == "mute_device":
        minutes = args.get("minutes")

        def apply(device: Device) -> None:
            if (
                not isinstance(minutes, int)
                or isinstance(minutes, bool)
                or not 0 <= minutes <= 10080
            ):
                raise DeviceInvalid("minutes must be a whole number from 0 to 10080")
            mute_device(session, device.id, minutes, now, "chat")

    elif tool == "keep_device":

        def apply(device: Device) -> None:
            item = KeepItem.model_validate(
                {
                    "id": device.id,
                    "name": args.get("name") or device.name or "",
                    "watched": args.get("watch", False),
                }
            )
            keep_devices(session, KeepRequest(devices=[item]), now, "chat")

    elif tool == "mark_not_recognized":

        def apply(device: Device) -> None:
            mark_not_recognized(session, device.id, now, "chat")

    else:
        return _error(f"Unknown tool {tool}")
    return _write(ctx, tool, args, apply)


WRITE_TOOLS = (
    "rename_device",
    "keep_device",
    "mark_not_recognized",
    "set_watched",
    "set_down_after",
    "mute_device",
)


# --- What chat may not do (R49) --------------------------------------------------------------

WEB_ONLY = {
    "remove_device": (
        "Chat cannot remove a device, because removing it deletes its history and cannot be "
        "undone. Open the device's page and use Remove device."
    ),
    "change_settings": (
        "Chat cannot change settings, because a setting affects every device and alert. "
        "Change it on the Settings screen."
    ),
}


def web_only_tool(ctx: Context, args: dict[str, Any]) -> Outcome:
    action = args.get("action")
    if action not in WEB_ONLY:
        return _error(f"action must be one of {', '.join(WEB_ONLY)}")
    link = "/settings"
    if action == "remove_device":
        found = _one_device(ctx, str(args.get("device", "")))
        link = f"/devices/{found.id}" if isinstance(found, Device) else "/devices"
    return Outcome({"result": "told the user where to do it"}, web_only=(WEB_ONLY[action], link))


# --- The registry ----------------------------------------------------------------------------

READ_TOOLS: dict[str, Callable[[Context, dict[str, Any]], Outcome]] = {
    "list_devices": list_devices_tool,
    "find_device": find_device_tool,
    "find_address": find_address_tool,
    "device_outages": device_outages_tool,
    "activity": activity_tool,
}


def run_tool(ctx: Context, name: str, args: dict[str, Any]) -> Outcome:
    if name in READ_TOOLS:
        return READ_TOOLS[name](ctx, args)
    if name in WRITE_TOOLS:
        return run_write(ctx, name, args)
    if name == "web_only":
        return web_only_tool(ctx, args)
    return _error(f"There is no tool called {name}.")


def _function(
    name: str, description: str, properties: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


DEVICE = {
    "type": "string",
    "description": "The device as the user named it: a name, IP or hardware address",
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    _function(
        "list_devices",
        "List devices by state (down, away, up, online), by review (new, not_recognized), "
        "watched ones, or all, with the latest check.",
        {"which": {"type": "string", "enum": list(STATE_FILTERS)}},
        ["which"],
    ),
    _function(
        "find_device",
        "Find devices whose name, IP address, hardware address or reported name matches text.",
        {"text": {"type": "string"}},
        ["text"],
    ),
    _function(
        "find_address",
        "Which device has, or had, an IP address or hardware address.",
        {"address": {"type": "string"}},
        ["address"],
    ),
    _function(
        "device_outages",
        "When and how often one device has been down in the last N days, and its uptime.",
        {"device": DEVICE, "days": {"type": "integer", "minimum": 1, "maximum": 365}},
        ["device"],
    ),
    _function(
        "activity",
        "Activity entries in the last N hours: joined (new devices), state (down and up), "
        "changes (the user's changes), monitor (No data, IP changes), or all. Optionally for one "
        "device.",
        {
            "kind": {"type": "string", "enum": ["all", *ACTIVITY_KINDS]},
            "hours": {"type": "integer", "minimum": 1, "maximum": 2160},
            "device": DEVICE,
        },
        ["kind", "hours"],
    ),
    _function(
        "rename_device",
        "Name a device.",
        {"device": DEVICE, "name": {"type": "string"}},
        ["device", "name"],
    ),
    _function(
        "keep_device",
        "Keep a New or Not recognized device: give it a name and say whether to watch it.",
        {"device": DEVICE, "name": {"type": "string"}, "watch": {"type": "boolean"}},
        ["device", "name", "watch"],
    ),
    _function(
        "mark_not_recognized", "Mark a New device Not recognized.", {"device": DEVICE}, ["device"]
    ),
    _function(
        "set_watched",
        "Watch or stop watching a device.",
        {"device": DEVICE, "watched": {"type": "boolean"}},
        ["device", "watched"],
    ),
    _function(
        "set_down_after",
        "Set how many minutes without an answer before a watched device counts as down; null "
        "returns it to the default in Settings.",
        {"device": DEVICE, "minutes": {"type": ["integer", "null"], "minimum": 1, "maximum": 1440}},
        ["device", "minutes"],
    ),
    _function(
        "mute_device",
        "Mute a device's alerts for N minutes; 0 ends a mute.",
        {"device": DEVICE, "minutes": {"type": "integer", "minimum": 0, "maximum": 10080}},
        ["device", "minutes"],
    ),
    _function(
        "web_only",
        "Use when the user asks to remove a device or change a setting: chat cannot, and this "
        "tells them where in the web interface to do it.",
        {"action": {"type": "string", "enum": list(WEB_ONLY)}, "device": DEVICE},
        ["action"],
    ),
]
