"""Chat: history, questions and commands, and picking between matching devices.

`ask` runs the tool loop. The answer's "From:" line is built from the records the read tools
returned in that turn (R44). A turn with no such records, no change and no pointer to the web
interface gets the fixed cannot-answer reply, whatever the model wrote (R45). A write that
matched several devices ends the turn with the matches and changes nothing (R48); `pick`
then applies it to the device Chris chose, without asking the model again.

Turning chat off stops questions and commands, not alerts: alerts keep being stored as chat
messages and appear in the history when chat is back on (R50, R64).
"""

import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.model import ChatModel
from app.chat.models import ChatMessage
from app.chat.tools import TOOL_SCHEMAS, Context, Outcome, Source, run_tool, run_write
from app.config import get_settings
from app.network.alerts import local
from app.network.models import Activity, Alert, Device
from app.network.settings import read_settings
from app.network.undo import UndoState, undo_states

MAX_ROUNDS = 6
ANSWER_AFTER = timedelta(milliseconds=1)
HISTORY = 8
PAGE = 200
TEXT_MAX = 2000

CANNOT_ANSWER = "I cannot answer that. The monitor's records do not hold it, and I do not estimate."

# Added to the question when the model answers it without calling a tool.
LOOK_IT_UP = " Look this up with a tool now; earlier answers are out of date."

SYSTEM_PROMPT = """You are the chat in Outpost, which watches the devices on a home network.
Answer only from what your tools return in this conversation. Never estimate, guess or use
general knowledge about the user's network. State a number only if a tool returned it. If the
tools do not hold the answer, say so in one sentence.
- Questions about which devices are down, away, up or new: call list_devices.
- When and how often a device has been down, or its uptime: call device_outages.
- What joined or happened in a period: call activity with the period in hours.
- Which device has an IP or hardware address: call find_address.
- To change a device, call the write tool with the device as the user named it. Never choose
  between devices yourself; if several match, Outpost asks the user.
- You cannot remove a device or change a setting. When asked to, call web_only.
Reply in plain, short sentences. Name devices by name. Do not mention tools or ids."""


class ChatOff(Exception):
    """Chat is turned off in Settings."""


class MessageNotFound(Exception):
    pass


class PickInvalid(Exception):
    pass


# --- Reading ---------------------------------------------------------------------------------


class SourceRead(BaseModel):
    label: str
    link: str


class ValueRead(BaseModel):
    field: str
    before: Any
    after: Any


class ChangeRead(BaseModel):
    activity_id: UUID
    device_id: UUID
    device_name: str | None
    values: list[ValueRead]
    undo: UndoState


class MatchDevice(BaseModel):
    id: UUID
    name: str | None
    ip_address: str | None


class MatchesRead(BaseModel):
    query: str
    devices: list[MatchDevice]
    # The device Chris picked; null while the request waits.
    picked: UUID | None


class AlertBrief(BaseModel):
    id: UUID
    kind: str
    device_id: UUID | None
    false_alarm_at: datetime | None


class MessageRead(BaseModel):
    id: UUID
    at: datetime
    author: Literal["outpost", "chris"]
    kind: str
    text: str
    sources: list[SourceRead]
    changes: list[ChangeRead]
    matches: MatchesRead | None
    alert: AlertBrief | None


class MessageList(BaseModel):
    messages: list[MessageRead]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=TEXT_MAX)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Ask a question or say what to change")
        return value


class Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: UUID


def ensure_on(session: Session) -> None:
    if not read_settings(session).values.chat_enabled:
        raise ChatOff


def _reads(session: Session, messages: Sequence[ChatMessage]) -> list[MessageRead]:
    alert_ids = [m.alert_id for m in messages if m.alert_id is not None]
    alerts: dict[UUID, tuple[Alert, UUID | None]] = {}
    if alert_ids:
        for alert, device_id in session.execute(
            select(Alert, Activity.device_id)
            # A test alert (R55) has no Activity entry.
            .outerjoin(Activity, Activity.id == Alert.activity_id)
            .where(Alert.id.in_(alert_ids))
        ):
            alerts[alert.id] = (alert, device_id)
    change_ids = {UUID(change["activity_id"]) for m in messages for change in (m.changes or [])}
    entries = (
        list(session.scalars(select(Activity).where(Activity.id.in_(change_ids))))
        if change_ids
        else []
    )
    present = {entry.id for entry in entries}
    states = undo_states(session, entries)
    removed = UndoState(
        available=False, reason="Undo is no longer available: the device was removed."
    )
    reads = []
    for message in messages:
        found = alerts.get(message.alert_id) if message.alert_id is not None else None
        changes = []
        for change in message.changes or []:
            activity_id = UUID(change["activity_id"])
            changes.append(
                ChangeRead(
                    activity_id=activity_id,
                    device_id=UUID(change["device_id"]),
                    device_name=change.get("device_name"),
                    values=[ValueRead(**value) for value in change.get("values", [])],
                    undo=(
                        states.get(activity_id, UndoState(available=False, reason=None))
                        if activity_id in present
                        else removed
                    ),
                )
            )
        matches = message.matches
        reads.append(
            MessageRead(
                id=message.id,
                at=message.at,
                author="chris" if message.author == "chris" else "outpost",
                kind=message.kind,
                text=message.text,
                sources=[
                    SourceRead(label=s["label"], link=s["link"]) for s in message.sources or []
                ],
                changes=changes,
                matches=(
                    MatchesRead(
                        query=matches["query"],
                        devices=[MatchDevice(**d) for d in matches["devices"]],
                        picked=matches.get("picked"),
                    )
                    if matches
                    else None
                ),
                alert=(
                    AlertBrief(
                        id=found[0].id,
                        kind=found[0].kind,
                        device_id=found[1],
                        false_alarm_at=found[0].false_alarm_at,
                    )
                    if found is not None
                    else None
                ),
            )
        )
    return reads


def list_messages(session: Session, limit: int = PAGE) -> MessageList:
    """The latest messages, oldest first. Alerts stored while chat was off are among them,
    at the time they were sent (R64)."""
    ensure_on(session)
    latest = list(
        session.scalars(
            select(ChatMessage)
            .order_by(ChatMessage.at.desc(), ChatMessage.created_at.desc())
            .limit(limit)
        )
    )
    return MessageList(messages=_reads(session, list(reversed(latest))))


# --- Asking ----------------------------------------------------------------------------------


def without_thinking(content: str) -> str:
    """The reply after any reasoning. Qwen3 can send its reasoning even with `think: false`,
    sometimes without the opening `<think>` tag, so everything up to the last `</think>` goes."""
    if "</think>" in content:
        content = content.rsplit("</think>", 1)[1]
    return re.sub(r"<think>.*", "", content, flags=re.DOTALL).strip()


def _history(session: Session, before: datetime) -> list[dict[str, Any]]:
    recent = list(
        session.scalars(
            select(ChatMessage)
            # A refusal holds nothing to build on, and the model copies it.
            .where(ChatMessage.at < before, ChatMessage.text != CANNOT_ANSWER)
            .order_by(ChatMessage.at.desc())
            .limit(HISTORY)
        )
    )
    return [
        {"role": "user" if m.author == "chris" else "assistant", "content": m.text}
        for m in reversed(recent)
    ]


def _unique(sources: list[Source]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    kept = []
    for source in sources:
        if (source.label, source.link) not in seen:
            seen.add((source.label, source.link))
            kept.append(source.as_json())
    return kept


def _done_text(changes: list[dict[str, Any]]) -> str:
    names = list(dict.fromkeys(c["device_name"] or "the device" for c in changes))
    return f"Done. I changed {names[0]}:" if len(names) == 1 else "Done. I made these changes:"


def _matches_text(matches: dict[str, Any]) -> str:
    count = len(matches["devices"])
    words = {2: "Two", 3: "Three", 4: "Four", 5: "Five"}
    return (
        f'{words.get(count, str(count))} devices match "{matches["query"]}". Which one? '
        "I have not changed anything yet."
    )


def _answer(
    session: Session,
    now: datetime,
    text: str,
    sources: list[Source] | None = None,
    changes: list[dict[str, Any]] | None = None,
    matches: dict[str, Any] | None = None,
) -> ChatMessage:
    message = ChatMessage(
        # Just after the question, so the two sort in order (one transaction gives both the
        # same created_at).
        at=now + ANSWER_AFTER,
        author="outpost",
        kind="answer",
        text=text,
        sources=_unique(sources or []) or None,
        changes=changes or None,
        matches=matches,
    )
    session.add(message)
    session.flush()
    return message


def ask(session: Session, model: ChatModel, text: str, now: datetime) -> MessageList:
    """Answer a question or carry out a command (R43–R49)."""
    ensure_on(session)
    history = _history(session, now)
    question = ChatMessage(at=now, author="chris", kind="question", text=text)
    session.add(question)
    session.flush()
    stamp = local(now).strftime("%A %Y-%m-%d %H:%M")
    asked = {"role": "user", "content": f"(Now: {stamp}, {get_settings().tz}.) {text}"}
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *history,
        asked,
    ]
    ctx = Context(session, now, question=text)
    sources: list[Source] = []
    changes: list[dict[str, Any]] = []
    final = ""
    nudged = False
    for _ in range(MAX_ROUNDS):
        reply = model.reply(messages, TOOL_SCHEMAS)
        if not reply.tool_calls and messages[-1] is asked and not nudged:
            # Asked something again, a small model repeats its earlier answer instead of
            # looking. Ask once more, saying so.
            nudged = True
            asked["content"] += LOOK_IT_UP
            continue
        if not reply.tool_calls:
            final = without_thinking(reply.content)
            break
        messages.append(
            {
                "role": "assistant",
                "content": reply.content,
                "tool_calls": [
                    {"function": {"name": c.name, "arguments": c.arguments}}
                    for c in reply.tool_calls
                ],
            }
        )
        for call in reply.tool_calls:
            outcome: Outcome = run_tool(ctx, call.name, call.arguments)
            if outcome.matches is not None:
                answer = _answer(
                    session,
                    now,
                    _matches_text(outcome.matches),
                    sources,
                    changes,
                    outcome.matches,
                )
                return MessageList(messages=_reads(session, [question, answer]))
            if outcome.web_only is not None:
                words, link = outcome.web_only
                pointer = Source("screen", "the web interface", link, [])
                answer = _answer(session, now, words, [pointer], changes)
                return MessageList(messages=_reads(session, [question, answer]))
            sources.extend(outcome.sources)
            changes.extend(outcome.changes)
            messages.append(
                {"role": "tool", "tool_name": call.name, "content": json.dumps(outcome.data)}
            )
    if changes:
        answer = _answer(session, now, _done_text(changes), sources, changes)
    elif sources and final:
        answer = _answer(session, now, final, sources)
    else:
        answer = _answer(session, now, CANNOT_ANSWER)
    return MessageList(messages=_reads(session, [question, answer]))


def pick(session: Session, message_id: UUID, device_id: UUID, now: datetime) -> MessageList:
    """Carry out a request that matched several devices on the one Chris picked (R48)."""
    ensure_on(session)
    message = session.get(ChatMessage, message_id)
    if message is None or message.matches is None:
        raise MessageNotFound
    matches = dict(message.matches)
    if matches.get("picked") is not None:
        raise PickInvalid("You already picked a device for this request")
    devices = {d["id"]: d for d in matches["devices"]}
    chosen = devices.get(str(device_id))
    if chosen is None:
        raise PickInvalid("Pick one of the devices listed")
    matches["picked"] = str(device_id)
    message.matches = matches
    label = ", ".join(
        v for v in (chosen.get("name") or "Unnamed device", chosen.get("ip_address")) if v
    )
    said = ChatMessage(at=now, author="chris", kind="question", text=label)
    session.add(said)
    session.flush()
    if session.get(Device, device_id) is None:
        answer = _answer(session, now, "That device was removed, so I changed nothing.")
        return MessageList(messages=_reads(session, [said, answer]))
    outcome = run_write(
        Context(session, now), matches["tool"], {**matches["arguments"], "device": str(device_id)}
    )
    if outcome.changes:
        answer = _answer(session, now, _done_text(outcome.changes), changes=outcome.changes)
    else:
        reason = outcome.data.get("error") or outcome.data.get("result") or "Nothing changed."
        answer = _answer(session, now, f"I changed nothing. {reason}")
    return MessageList(messages=_reads(session, [said, answer]))
