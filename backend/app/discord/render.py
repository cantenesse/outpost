"""What Outpost's messages in the Discord channel say (R11 to R17), one function per kind.

Each function takes the facts it needs and the `Choices` made for this message: whether it
mentions the linked account, whether it is posted without a notification, and whether IP
and hardware addresses may be shown. It returns the body of Discord's create-message call.

A message is one embed with a colored edge for its kind, and an Open in Outpost link button
(R13). A Down alert's running time is Discord's relative timestamp markup, so "16 minutes
ago" keeps counting without Outpost posting again (R11).

With addresses hidden (R17), the functions leave the address fields out, and every text a
message carries is also scrubbed of anything shaped like an IP or hardware address, since
alert and summary text written for chat may name one.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.discord.client import Payload
from app.network.settings import QuietHours
from app.network.words import clock, clock_on, length, local, time_of_day

# Discord's message flag for "post without a notification".
SUPPRESS_NOTIFICATIONS = 1 << 12
PRIMARY_BUTTON = 1
SECONDARY_BUTTON = 2
LINK_BUTTON = 5
ACTION_ROW = 1
BUTTON = 2

RED = 0xB42318
GREEN = 0x2E7D32
ORANGE = 0xC2410C
GREY = 0x6B7280

# Discord's limit on an embed's description is 4096 characters; a summary lists at most this
# many alerts and points to Activity for the rest.
SUMMARY_LINES = 20

PRIVATE_NOTE = (
    "This is a private hardware address. Phones, tablets and laptops make these up, so this "
    "may be a device you already know."
)
HIDDEN = "a hidden address"

_IPV4 = r"\b(?:\d{1,3}\.){3}\d{1,3}\b"
_AT_IP = re.compile(rf"\s+at\s+{_IPV4}")
_IP = re.compile(_IPV4)
_HARDWARE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")


@dataclass(frozen=True)
class Choices:
    # The address Outpost is opened at on the home network: the base of Open in Outpost.
    web_url: str
    # The linked account's id when this message mentions it (R14).
    mention: str | None = None
    # Posted without a notification (R16).
    silent: bool = False
    show_addresses: bool = True


@dataclass(frozen=True)
class Field:
    name: str
    value: str
    inline: bool = True


@dataclass(frozen=True)
class Button:
    """A button that acts (R23, R24): Discord sends its `custom_id` back when it is pressed."""

    label: str
    custom_id: str
    primary: bool = False


@dataclass(frozen=True)
class Actions:
    """What an alert's message offers and says about changes made from it (R23 to R31):
    its buttons, lines added under it, and a title that replaces the alert's own once the
    device was kept."""

    buttons: Sequence[Button] = ()
    lines: Sequence[str] = ()
    title: str | None = None


NO_ACTIONS = Actions()


def hide_addresses(text: str) -> str:
    """Leave IP and hardware addresses out of text written for chat (R17)."""
    text = _AT_IP.sub("", text)
    text = _IP.sub(HIDDEN, text)
    return _HARDWARE.sub(HIDDEN, text)


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def _relative(at: datetime) -> str:
    """Discord shows this as "16 minutes ago" and keeps it current."""
    return f"<t:{int(at.timestamp())}:R>"


def _day_and_clock(at: datetime, now: datetime) -> str:
    """Today, 10:14 AM; or Dec 24, 10:14 AM."""
    if local(at).date() == local(now).date():
        return f"Today, {clock(at)}"
    return clock_on(at, now)


def _message(
    choices: Choices,
    *,
    title: str,
    color: int,
    link: str,
    description: str | None = None,
    fields: Sequence[Field] = (),
    note: str | None = None,
    actions: Actions = NO_ACTIONS,
    links: Sequence[tuple[str, str]] = (),
) -> Payload:
    """`links` are (label, path in Outpost) link buttons placed before Open in Outpost."""
    scrub = (lambda text: text) if choices.show_addresses else hide_addresses
    embed: dict[str, object] = {"title": scrub(actions.title or title), "color": color}
    if description:
        embed["description"] = scrub(description)
    if fields:
        embed["fields"] = [
            {"name": f.name, "value": scrub(f.value), "inline": f.inline} for f in fields
        ]
    footer = "\n".join([note, *actions.lines] if note else actions.lines)
    if footer:
        embed["footer"] = {"text": scrub(footer)}
    buttons: list[dict[str, object]] = [
        {
            "type": BUTTON,
            "style": PRIMARY_BUTTON if b.primary else SECONDARY_BUTTON,
            "label": b.label,
            "custom_id": b.custom_id,
        }
        for b in actions.buttons
    ]
    buttons += [
        {"type": BUTTON, "style": LINK_BUTTON, "label": label, "url": f"{choices.web_url}{path}"}
        for label, path in links
    ]
    payload: Payload = {
        "content": f"<@{choices.mention}>" if choices.mention else "",
        "embeds": [embed],
        "allowed_mentions": (
            {"parse": [], "users": [choices.mention]} if choices.mention else {"parse": []}
        ),
        "components": [
            {
                "type": ACTION_ROW,
                "components": [
                    *buttons,
                    {
                        "type": BUTTON,
                        "style": LINK_BUTTON,
                        "label": "Open in Outpost",
                        "url": f"{choices.web_url}{link}",
                    },
                ],
            }
        ],
    }
    if choices.silent:
        payload["flags"] = SUPPRESS_NOTIFICATIONS
    return payload


def _device_link(device_id: UUID | None) -> str:
    return f"/devices/{device_id}" if device_id is not None else "/activity"


def down_alert(
    choices: Choices,
    *,
    name: str,
    device_id: UUID,
    stopped_at: datetime,
    downs_in_7_days: int,
    now: datetime,
    actions: Actions = NO_ACTIONS,
) -> Payload:
    """R11: the device, when it stopped answering and how long ago, and its week's outages."""
    return _message(
        choices,
        title=f"{name} is down.",
        description=(
            f"It stopped answering at {clock_on(stopped_at, now)}, {_relative(stopped_at)}."
        ),
        note=f"It has been down {_times(downs_in_7_days)} in the last 7 days.",
        color=RED,
        link=_device_link(device_id),
        actions=actions,
    )


def repeated_alert(
    choices: Choices, *, name: str, device_id: UUID, text: str, actions: Actions = NO_ACTIONS
) -> Payload:
    """The combined alert for a device over the repeated-outage limit."""
    return _message(
        choices,
        title=f"{name} keeps going down.",
        description=text,
        color=RED,
        link=_device_link(device_id),
        actions=actions,
    )


def up_alert(
    choices: Choices,
    *,
    name: str,
    device_id: UUID,
    down_from: datetime | None,
    back_at: datetime,
    now: datetime,
    text: str,
    actions: Actions = NO_ACTIONS,
) -> Payload:
    """`text`, the alert as chat shows it, stands in when the outage is no longer recorded.
    `actions` are those of the Down message this edits, which keeps them (R19)."""
    description = text
    if down_from is not None:
        description = (
            f"It was down for {length(back_at - down_from)}, from {clock_on(down_from, now)} "
            f"to {clock_on(back_at, now)}."
        )
    return _message(
        choices,
        title=f"{name} is back up.",
        description=description,
        color=GREEN,
        link=_device_link(device_id),
        actions=actions,
    )


def dns_alert(
    choices: Choices,
    *,
    text: str,
    working: bool,
    over: tuple[datetime, datetime] | None,
    now: datetime,
    actions: Actions = NO_ACTIONS,
) -> Payload:
    """An alert about the DNS check (PRD-0003 R24, R26); `text` is the alert as chat shows
    it. `over` is when the failure it was about started and ended, once it has."""
    title, _, rest = text.partition(". ")
    title = f"{title.rstrip('.')}."
    if over is not None:
        start, end = over
        title = "This DNS problem is over."
        rest = (
            f"{text.partition('. ')[0].rstrip('.')}, from {clock_on(start, now)} to "
            f"{clock_on(end, now)}, for {length(end - start)}."
        )
    return _message(
        choices,
        title=title,
        description=rest,
        color=GREEN if working or over is not None else RED,
        link="/",
        actions=actions,
    )


def health_alert(choices: Choices, *, text: str, returned: bool) -> Payload:
    """Readings stopped or came back (PRD-0006 R9)."""
    title, _, rest = text.partition(". ")
    return _message(
        choices,
        title=f"{title.rstrip('.')}.",
        description=rest or None,
        color=GREEN if returned else RED,
        link="/pihole/health",
    )


def wan_alert(choices: Choices, *, text: str, over: bool) -> Payload:
    """The internet connection went wrong or came right again (PRD-0007 R16)."""
    title, _, rest = text.partition(". ")
    return _message(
        choices,
        title=f"{title.rstrip('.')}.",
        description=rest or None,
        color=GREEN if over else RED,
        link="/wan",
    )


def new_device_alert(
    choices: Choices,
    *,
    device_id: UUID,
    maker: str | None,
    reported_name: str | None,
    ip_address: str,
    hardware_address: str,
    is_private: bool,
    first_seen_at: datetime,
    now: datetime,
    actions: Actions = NO_ACTIONS,
) -> Payload:
    """R12: maker, reported name, IP address and first-seen time, and whether the hardware
    address is a private one. Addresses only when they may be shown (R17)."""
    fields = [
        Field("Maker", maker or "Unknown"),
        Field("Reports itself as", reported_name or "Unknown"),
    ]
    if choices.show_addresses:
        fields += [Field("IP address", ip_address), Field("Hardware address", hardware_address)]
    fields.append(Field("First seen", _day_and_clock(first_seen_at, now)))
    return _message(
        choices,
        title="A new device joined.",
        fields=fields,
        note=PRIVATE_NOTE if is_private else None,
        color=ORANGE,
        link=_device_link(device_id),
        actions=actions,
    )


def rejoin_alert(
    choices: Choices, *, name: str, device_id: UUID, text: str, actions: Actions = NO_ACTIONS
) -> Payload:
    """A Not recognized device back on the network; `text` is the alert as chat shows it."""
    return _message(
        choices,
        title=f"{name} rejoined.",
        description=text,
        color=ORANGE,
        link=_device_link(device_id),
        actions=actions,
    )


def send_test_message(choices: Choices) -> Payload:
    """Send test (R18)."""
    return _message(
        choices,
        title="Test message from Outpost.",
        description="Outpost can post in this channel. Alerts will arrive here.",
        color=GREY,
        link="/settings",
    )


def restart_summary(choices: Choices, *, text: str) -> Payload:
    """The restart summary (PRD-0001 R21), posted without a mention (R15)."""
    return _message(
        choices, title="The monitor was off.", description=text, color=GREY, link="/activity"
    )


def no_data(choices: Choices, *, detail: str) -> Payload:
    """A No data period that has ended, posted without a mention (R15)."""
    return _message(
        choices, title="The monitor had no data.", description=detail, color=GREY, link="/activity"
    )


def _were_held(count: int) -> str:
    if count == 1:
        return "1 alert was held. It appeared in chat in Outpost on time."
    every = "Both" if count == 2 else "All"
    return f"{count} alerts were held. {every} appeared in chat in Outpost on time."


def catch_up(
    choices: Choices,
    *,
    started_at: datetime,
    ended_at: datetime,
    lines: Sequence[tuple[datetime, str]],
    alerts: int,
    now: datetime,
) -> Payload:
    """One message when Discord can be reached again, listing each message held while it
    could not, with the time it happened (R48). `alerts` counts the alerts among them."""
    listed = [f"{clock_on(at, now)}: {text}" for at, text in lines[:SUMMARY_LINES]]
    if len(lines) > SUMMARY_LINES:
        listed.append(f"And {len(lines) - SUMMARY_LINES} more in Activity in Outpost.")
    head = [_were_held(alerts)] if alerts else []
    return _message(
        choices,
        title=(
            f"Outpost could not reach Discord from {clock_on(started_at, now)} "
            f"to {clock_on(ended_at, now)}."
        ),
        description="\n".join(head + listed),
        color=GREY,
        link="/activity",
    )


def review_label(waiting: int) -> str:
    return "Review 1 device" if waiting == 1 else f"Review {waiting} devices"


def daily_summary(
    choices: Choices,
    *,
    title: str,
    body: str | None,
    fields: Sequence[tuple[str, str]],
    waiting: int,
    late_from: datetime | None,
    now: datetime,
) -> Payload:
    """The summary of the day before (R42 to R45): one line after a quiet day, else one field
    per part. A Review button while New devices wait. `late_from` is when it was due, for a
    summary held while Discord could not be reached (R58)."""
    note = None
    if late_from is not None:
        note = (
            f"Due at {clock_on(late_from, now)}. Posted late: Outpost could not reach Discord then."
        )
    return _message(
        choices,
        title=title,
        description=body,
        fields=[Field(name, value, inline=False) for name, value in fields],
        note=note,
        color=GREY,
        link="/",
        links=[(review_label(waiting), "/review")] if waiting else (),
    )


def quiet_summary(
    choices: Choices,
    *,
    quiet: QuietHours | None,
    alerts: Sequence[tuple[datetime, str]],
    now: datetime,
) -> Payload:
    """One message when quiet hours end, listing the alerts posted without a notification
    while they lasted (R16). It mentions the linked account."""
    title = "While quiet hours were on"
    if quiet is not None:
        title += f", {time_of_day(quiet.start)} to {time_of_day(quiet.end)}"
    lines = [f"{clock_on(at, now)}: {text}" for at, text in alerts[:SUMMARY_LINES]]
    if len(alerts) > SUMMARY_LINES:
        lines.append(f"And {len(alerts) - SUMMARY_LINES} more in Activity in Outpost.")
    count = len(alerts)
    were = f"The {count} alerts were" if count != 1 else "The alert was"
    return _message(
        choices,
        title=title,
        description="\n".join(lines),
        note=f"{were} posted here at the time, without a notification.",
        color=GREEN,
        link="/activity",
    )


# --- Chat in the channel (R32 to R41) --------------------------------------------------------

# Discord's limit on a message's text.
CONTENT_MAX = 2000
# Discord allows five rows of five buttons; the last place is Open in Outpost.
BUTTONS_MAX = 24
ROW_MAX = 5

_LABELS = {
    "name": "Name",
    "notes": "Notes",
    "review_state": "Review",
    "watched": "Alerts",
    "down_after_minutes": "Down after",
    "muted_until": "Muted until",
    "false_alarm_at": "False alarm",
}
_REVIEW = {"new": "New", "kept": "Kept", "not_recognized": "Not recognized"}


def _when(value: object, now: datetime) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return clock_on(datetime.fromisoformat(value), now)
    except ValueError:
        return value


def value_words(field: str, value: object, now: datetime) -> str:
    """A changed value as chat in Outpost shows it: Watched, 10 minutes, Dec 24, 6:49 PM."""
    if field == "watched":
        return "Watched" if value is True else "Not watched"
    if field == "review_state":
        return _REVIEW.get(value, value) if isinstance(value, str) else "none"
    if field == "down_after_minutes":
        if isinstance(value, int) and not isinstance(value, bool):
            return f"{value} minute" if value == 1 else f"{value} minutes"
        return "the default"
    if field == "muted_until":
        return _when(value, now) or "not muted"
    if field == "false_alarm_at":
        at = _when(value, now)
        return f"marked {at}" if at else "not marked"
    if value is None or value == "":
        return "none"
    return str(value)


@dataclass(frozen=True)
class ChatChange:
    """One change a chat answer made (R36): the device, and each value it set as
    (field, before, after)."""

    device_name: str | None
    values: Sequence[tuple[str, object, object]]


@dataclass(frozen=True)
class ChatSource:
    """A record an answer came from (R35), linked in Outpost."""

    label: str
    link: str


def chat_reply(
    choices: Choices,
    *,
    text: str,
    now: datetime,
    sources: Sequence[ChatSource] = (),
    changes: Sequence[ChatChange] = (),
    buttons: Sequence[Button] = (),
    lines: Sequence[str] = (),
    link: str | None = None,
) -> Payload:
    """An answer in the channel: the answer's words, then each value a change set, before and
    after (R36), and the records it came from as links (R35); its buttons are Undo, or one per
    matching device and Neither (R37). Open in Outpost goes to `link` when there is one."""
    scrub = (lambda words: words) if choices.show_addresses else hide_addresses
    described: list[str] = []
    several = len({c.device_name for c in changes}) > 1
    for change in changes:
        if several:
            described.append(f"**{change.device_name or 'Unnamed device'}**")
        for field, before, after in change.values:
            label = _LABELS.get(field, field.replace("_", " "))
            described.append(
                f"{label}: ~~{value_words(field, before, now)}~~ to "
                f"**{value_words(field, after, now)}**"
            )
    if sources:
        named = ", ".join(f"[{s.label}]({choices.web_url}{s.link})" for s in sources)
        described.append(f"From: {named}.")
    embeds: list[dict[str, object]] = []
    if described or lines:
        embed: dict[str, object] = {"color": GREY}
        if described:
            embed["description"] = scrub("\n".join(described))
        if lines:
            embed["footer"] = {"text": scrub("\n".join(lines))}
        embeds.append(embed)
    every: list[dict[str, object]] = [
        {
            "type": BUTTON,
            "style": PRIMARY_BUTTON if b.primary else SECONDARY_BUTTON,
            "label": scrub(b.label)[:80],
            "custom_id": b.custom_id,
        }
        for b in buttons[:BUTTONS_MAX]
    ]
    if link is not None:
        every.append(
            {
                "type": BUTTON,
                "style": LINK_BUTTON,
                "label": "Open in Outpost",
                "url": f"{choices.web_url}{link}",
            }
        )
    return {
        "content": scrub(text)[:CONTENT_MAX],
        "embeds": embeds,
        "allowed_mentions": {"parse": []},
        "components": [
            {"type": ACTION_ROW, "components": every[start : start + ROW_MAX]}
            for start in range(0, len(every), ROW_MAX)
        ],
    }


def chat_notice(text: str) -> Payload:
    """A fixed reply that is not part of the chat history: chat is off (R41), or the model
    did not answer (R40)."""
    return {"content": text, "embeds": [], "allowed_mentions": {"parse": []}, "components": []}
