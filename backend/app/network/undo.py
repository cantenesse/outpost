"""Undo for a change Chris made, from chat, from its Activity entry or from Discord (R47, R65,
PRD-0002 R27, R52).

A false alarm is a change too (PLAN-0002 Q5): its entry lists the alert's `false_alarm_at`
and names the alert by `alert_id`, and Undo clears it.

A change is undoable while no value it set has been changed again and its device still
exists; there is no time limit. Undo restores every value the change listed and is itself a
change: an Activity entry with the source it came from, linked to the entry it undid by
`undoes_id`. Because Undo sets the same values again, the change it undid is no longer
undoable afterwards.

Removing a device deletes its Activity entries with it (R40). A chat message still names the
change by its entry id, so a missing entry that a chat message lists is a change whose device
was removed.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.models import ChatMessage
from app.network.checks import display_name
from app.network.devices import Source, record_change, set_watched
from app.network.models import Activity, Alert, Device, DeviceType

# Entries that set values on a device or on one of its alerts, and so can be undone.
UNDOABLE_KINDS = (
    "device_changed",
    "device_muted",
    "device_kept",
    "device_not_recognized",
    "alert_false_alarm",
)
CHANGE_SOURCES = ("web", "chat", "discord")

FIELD_WORDS = {
    "name": "name",
    "notes": "notes",
    "review_state": "review state",
    "watched": "watched setting",
    "down_after_minutes": "down-after time",
    "muted_until": "mute",
    "type_id": "type",
    # An alert's value, not the device's: the entry's `alert_id` says which alert.
    "false_alarm_at": "false alarm",
}
ALERT_FIELDS = ("false_alarm_at",)

REMOVED = "Undo is no longer available: the device was removed."
ALERT_GONE = "Undo is no longer available: the alert is no longer kept."
TYPE_GONE = "Undo is no longer available: the device type was deleted."
NOT_UNDOABLE = "This entry is not a change that can be undone."


class UndoNotFound(Exception):
    pass


class UndoUnavailable(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class UndoState(BaseModel):
    available: bool
    # Why Undo is no longer offered; null while it is.
    reason: str | None


class ValueChange(BaseModel):
    field: str
    before: Any
    after: Any


class UndoResult(BaseModel):
    # The Activity entry that records the Undo.
    entry_id: UUID
    undid_id: UUID
    device_id: UUID
    device_name: str | None
    values: list[ValueChange]


def value_changes(entry: Activity) -> list[ValueChange]:
    """Each value a change set, before and after, in the order of `FIELD_WORDS` (JSONB does
    not keep the order keys were written in)."""
    before, after = entry.before or {}, entry.after or {}
    return [
        ValueChange(field=key, before=before.get(key), after=after[key])
        for key in FIELD_WORDS
        if key in after
    ]


def _undoable(entry: Activity) -> bool:
    return (
        entry.kind in UNDOABLE_KINDS
        and entry.source in CHANGE_SOURCES
        and entry.device_id is not None
        and bool(value_changes(entry))
    )


def _words(fields: Sequence[str]) -> str:
    words = [FIELD_WORDS[f] for f in fields]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def undo_states(session: Session, entries: Sequence[Activity]) -> dict[UUID, UndoState]:
    """Whether Undo is offered for each undoable entry. Entries that are not changes are left
    out: they never offer Undo."""
    undoable = [e for e in entries if _undoable(e)]
    if not undoable:
        return {}
    later = list(
        session.scalars(
            select(Activity)
            .where(
                Activity.device_id.in_({e.device_id for e in undoable}),
                Activity.kind.in_(UNDOABLE_KINDS),
                Activity.at > min(e.at for e in undoable),
            )
            .order_by(Activity.at)
        )
    )
    states: dict[UUID, UndoState] = {}
    for entry in undoable:
        fields = {change.field for change in value_changes(entry)}
        state = UndoState(available=True, reason=None)
        for other in later:
            if other.device_id != entry.device_id or other.at <= entry.at:
                continue
            overlap = [
                key
                for key in (other.after or {})
                if key in fields and (key not in ALERT_FIELDS or other.alert_id == entry.alert_id)
            ]
            if not overlap:
                continue
            if other.undoes_id == entry.id:
                state = UndoState(available=False, reason="Undone.")
            else:
                state = UndoState(
                    available=False,
                    reason=f"Undo is no longer available: the {_words(overlap)} changed again.",
                )
            break
        states[entry.id] = state
    return states


def _listed_in_chat(session: Session, activity_id: UUID) -> bool:
    return (
        session.scalar(
            select(ChatMessage.id)
            .where(ChatMessage.changes.contains([{"activity_id": str(activity_id)}]))
            .limit(1)
        )
        is not None
    )


def _current(device: Device, alert: Alert | None, key: str) -> Any:
    value = getattr(alert if key in ALERT_FIELDS else device, key)
    if isinstance(value, UUID):
        return str(value)
    return value.isoformat() if isinstance(value, datetime) else value


def _restore(
    session: Session, device: Device, alert: Alert | None, key: str, value: Any, now: datetime
) -> None:
    if key == "watched":
        set_watched(session, device, bool(value), now)
    elif key in ("muted_until", "false_alarm_at"):
        target = alert if key in ALERT_FIELDS else device
        setattr(target, key, datetime.fromisoformat(value) if value is not None else None)
    elif key == "type_id":
        device.type_id = UUID(value) if value is not None else None
    else:
        setattr(device, key, value)


def undo_change(session: Session, activity_id: UUID, now: datetime, source: Source) -> UndoResult:
    """Restore every value the change set, and record the Undo (R65)."""
    entry = session.get(Activity, activity_id)
    if entry is None:
        if _listed_in_chat(session, activity_id):
            raise UndoUnavailable(REMOVED)
        raise UndoNotFound
    if not _undoable(entry):
        raise UndoUnavailable(NOT_UNDOABLE)
    state = undo_states(session, [entry])[entry.id]
    if not state.available:
        raise UndoUnavailable(state.reason or REMOVED)
    device = session.get(Device, entry.device_id)
    if device is None:
        raise UndoUnavailable(REMOVED)
    restore = {change.field: change.before for change in value_changes(entry)}
    alert = session.get(Alert, entry.alert_id) if entry.alert_id is not None else None
    if alert is None and any(key in ALERT_FIELDS for key in restore):
        raise UndoUnavailable(ALERT_GONE)
    old_type = restore.get("type_id")
    if old_type is not None and session.get(DeviceType, UUID(old_type)) is None:
        raise UndoUnavailable(TYPE_GONE)
    current = {key: _current(device, alert, key) for key in restore}
    for key, value in restore.items():
        _restore(session, device, alert, key, value, now)
    device.updated_at = now
    undo = record_change(
        session,
        device,
        "device_changed",
        f"{display_name(device)}: undid the change to the {_words(list(restore))}.",
        current,
        restore,
        now,
        source,
        # The Undo belongs to the same alert, so the alert's Discord message can show it.
        entry.alert_id,
    )
    undo.undoes_id = entry.id
    session.flush()
    return UndoResult(
        entry_id=undo.id,
        undid_id=entry.id,
        device_id=device.id,
        device_name=device.name,
        values=value_changes(undo),
    )


def change_record(
    entry_id: UUID, device_id: UUID, device_name: str | None, values: Sequence[ValueChange]
) -> dict[str, Any]:
    """How a chat message lists one change: the entry Undo acts on, and each value."""
    return {
        "activity_id": str(entry_id),
        "device_id": str(device_id),
        "device_name": device_name,
        "values": [value.model_dump(mode="json") for value in values],
    }


def record_undo_in_chat(session: Session, result: UndoResult, now: datetime) -> ChatMessage:
    """An Undo pressed in chat answers in chat, listing what it set back."""
    message = ChatMessage(
        at=now,
        author="outpost",
        kind="answer",
        text=f"Undone. I set {result.device_name or 'the device'} back:",
        changes=[
            change_record(result.entry_id, result.device_id, result.device_name, result.values)
        ],
    )
    session.add(message)
    session.flush()
    return message
