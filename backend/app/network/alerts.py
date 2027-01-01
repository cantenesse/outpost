"""Alerts: what they say (R52), whether they are sent (R21, R22, R39), and where (R51).

`send_alert` is the one place an alert is decided. It writes a `network_alerts` row for the
Activity entry either way: sent, with a chat message and a post to the notification
channel, or not sent, with the reason Activity shows (R58). The rules, in order:

1. The first scan sends nothing (R1).
2. Up and Down changes found by the first check after the monitor was off send nothing; the
   restart summary in chat lists them instead (R21).
3. A muted device sends nothing: "No alert. Muted until <time>." (R39).
4. A Not recognized device's return sends nothing while that setting is off (R31).
5. Down and Up for a device over the repeated-outage limit are combined (R22, below).

Repeated outages count a device's outages that started in the trailing 60 minutes,
including the one starting now. The Down that takes the count over the limit sends one
combined alert with the count instead of its Down alert. Every Down and Up after it sends
nothing while the count stays over the limit.

Quiet hours (R54) do not stop an alert: it is sent to chat as usual, and only its phone
notification is held. The first check outside quiet hours posts one summary of every held
alert (`send_quiet_hours_summary`). Send test (R55) ignores quiet hours, since Chris asked
for it.

A sent alert is also queued for the Discord channel (`app.discord.outbox`, PRD-0002 R10)
beside the ntfy post; so are the restart summary and the quiet-hours summary. These rules
decide what is sent; the outbox only decides mentions and silence.

Alerts about the DNS check (PRD-0003 R24 to R27) go through the same function. They are the
ones most likely to be raised while the internet is out, so their phone notification is
tried again for a day when ntfy gave no answer (`retry_unsent`).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.models import ChatMessage
from app.discord.client import DiscordClient, DiscordError
from app.discord.models import DiscordMessage
from app.discord.outbox import (
    connected,
    post_row,
    queue_alert,
    queue_outage_end,
    queue_quiet_summary,
    queue_restart_summary,
)
from app.network.models import Activity, Alert, Device, StatePeriod
from app.network.notifier import Notifier, NotifierError, NotifierUnreachable, NtfyNotifier
from app.network.settings import NetworkSettings, read_settings

# The words live in `words.py`; they are imported here for the modules that use them.
from app.network.words import (  # noqa: F401
    clock,
    clock_on,
    in_quiet_hours,
    length,
    local,
    time_of_day,
)

REPEAT_WINDOW = timedelta(minutes=60)
# How long a phone notification about DNS that could not be sent is tried again (R27).
RETRY_FOR = timedelta(hours=24)

NOT_SENT_FIRST_SCAN = "No alert. Found by the first scan."
NOT_SENT_RESTART = (
    "No alert. It changed while the monitor was off; see the restart summary in chat."
)
NOT_SENT_REJOIN_OFF = "No alert. Alerts for Not recognized devices rejoining are off in Settings."
CHANNEL_OFF = "Not posted: phone notifications are off in Settings."
CHANNEL_UNSET = "Not posted: no notification channel is set in Settings."
TEST_TEXT = (
    "Test alert. Outpost reached chat and, when it is set up in Settings, the notification "
    "on your phone."
)


@lru_cache
def default_notifier() -> Notifier:
    return NtfyNotifier()


@dataclass(frozen=True)
class AlertRules:
    """What one check knows that decides its alerts."""

    settings: NetworkSettings
    notifier: Notifier
    # Nothing alerts on the first scan.
    first_scan: bool = False
    # The first check after a heartbeat gap: Up and Down go to the restart summary.
    after_restart: bool = False
    # When the check's scan saw the change; an alert's delay counts from here (R58).
    observed_at: datetime | None = None


def muted_reason(device: Device, now: datetime) -> str | None:
    if device.muted_until is None or device.muted_until <= now:
        return None
    return f"No alert. Muted until {clock_on(device.muted_until, now)}."


# --- Sending ---------------------------------------------------------------------------------


def send_alert(
    session: Session,
    rules: AlertRules,
    entry: Activity,
    kind: str,
    text: str,
    changed_at: datetime,
    now: datetime,
    device: Device | None = None,
    reason_not_sent: str | None = None,
    combined_count: int | None = None,
    retry: bool = False,
) -> Alert:
    """Send an alert about `entry`, or record why it was not sent.

    A reason the caller already found (the repeat or restart rule) is kept; otherwise the
    first-scan and mute rules decide. A sent alert is stored as a chat message and posted to
    the notification channel in settings. A channel failure is recorded on the alert and
    does not stop the chat message; with `retry`, one that ntfy never answered is tried again.
    """
    if reason_not_sent is None and rules.first_scan:
        reason_not_sent = NOT_SENT_FIRST_SCAN
    if device is not None and (muted := muted_reason(device, now)) is not None:
        reason_not_sent = muted
    alert = Alert(
        activity_id=entry.id,
        kind=kind,
        text=text,
        # The scan that saw the change, when the check says when that was.
        changed_at=rules.observed_at or changed_at,
        combined_count=combined_count,
    )
    if reason_not_sent is not None:
        alert.reason_not_sent = reason_not_sent
        session.add(alert)
        session.flush()
        return alert
    alert.sent_at = now
    session.add(alert)
    session.flush()
    session.add(ChatMessage(at=now, author="outpost", kind="alert", text=text, alert_id=alert.id))
    # Discord, beside ntfy (R10): queued here, posted by the `discord` service.
    queue_alert(session, rules.settings, alert, now)
    quiet = rules.settings.quiet_hours
    if _channel_note(rules.settings) is None and quiet is not None and in_quiet_hours(quiet, now):
        alert.held_at = now
        alert.channel_note = f"Held for quiet hours. In the {time_of_day(quiet.end)} summary."
    else:
        _post(rules.settings, rules.notifier, alert, now, retry)
    session.flush()
    return alert


def _channel_note(settings: NetworkSettings) -> str | None:
    """Why nothing can be posted to the channel, or None when it can."""
    if not settings.phone_notifications:
        return CHANNEL_OFF
    if settings.ntfy_topic_url is None:
        return CHANNEL_UNSET
    return None


def _title(text: str) -> str:
    title, _, _ = text.partition(". ")
    return title.rstrip(".")


def _post(
    settings: NetworkSettings,
    notifier: Notifier,
    alert: Alert,
    now: datetime,
    retry: bool = False,
) -> None:
    if (note := _channel_note(settings)) is not None or settings.ntfy_topic_url is None:
        alert.channel_note = note
        return
    try:
        notifier.post(settings.ntfy_topic_url, _title(alert.text), alert.text)
    except NotifierError as error:
        alert.channel_note = f"Not posted: {error}."
        if retry and isinstance(error, NotifierUnreachable):
            alert.retry_until = now + RETRY_FOR
            alert.channel_note += " Outpost will try again."
    else:
        alert.channel_posted_at = now


def retry_unsent(
    session: Session, settings: NetworkSettings, notifier: Notifier, now: datetime
) -> list[Alert]:
    """Try again to post the DNS alerts ntfy could not be reached for, as one notification
    that says when each happened (PRD-0003 R27). Returns those posted. Waits for quiet hours
    to end, and gives up on an alert when its `retry_until` has passed."""
    waiting = list(
        session.scalars(
            select(Alert)
            .where(Alert.retry_until.is_not(None))
            .order_by(Alert.sent_at, Alert.changed_at, Alert.id)
        )
    )
    if not waiting:
        return []
    note = _channel_note(settings)
    for alert in list(waiting):
        if note is not None or (alert.retry_until is not None and alert.retry_until <= now):
            alert.retry_until = None
            alert.channel_note = note or "Not posted: ntfy could not be reached for a day."
            waiting.remove(alert)
    if not waiting or settings.ntfy_topic_url is None:
        session.flush()
        return []
    if in_quiet_hours(settings.quiet_hours, now):
        return []
    lines = [f"{clock_on(a.changed_at, now)}: {a.text}" for a in waiting]
    title = f"Sent late: {_title(waiting[0].text)}"
    if len(waiting) > 1:
        title = f"{len(waiting)} alerts sent late"
    try:
        notifier.post(settings.ntfy_topic_url, title, "\n".join(lines))
    except NotifierUnreachable:
        return []
    except NotifierError as error:
        for alert in waiting:
            alert.retry_until = None
            alert.channel_note = f"Not posted: {error}."
        session.flush()
        return []
    for alert in waiting:
        alert.retry_until = None
        alert.channel_posted_at = now
        alert.channel_note = f"Posted late, at {clock(now)}: ntfy could not be reached before."
    session.flush()
    return waiting


def send_quiet_hours_summary(
    session: Session, settings: NetworkSettings, notifier: Notifier, now: datetime
) -> list[Alert]:
    """Outside quiet hours, post one notification listing every held alert (R54).

    Returns the alerts it covered; none while quiet hours last or nothing is held. Each
    alert is taken once, whether or not the channel accepts the summary.

    Discord's alerts were posted at the time without a notification, not held; its own
    summary is queued here too (R16).
    """
    if in_quiet_hours(settings.quiet_hours, now):
        return []
    queue_quiet_summary(session, settings, now)
    held = list(
        session.scalars(
            select(Alert)
            .where(Alert.held_at.is_not(None), Alert.summary_at.is_(None))
            .order_by(Alert.sent_at, Alert.changed_at, Alert.id)
        )
    )
    if not held:
        return []
    count = f"{len(held)} alert{'s' if len(held) != 1 else ''}"
    title = f"{count} during quiet hours"
    lines = [f"{clock_on(a.sent_at or a.changed_at, now)}: {a.text}" for a in held]
    note = _channel_note(settings)
    unreachable = False
    if note is None and settings.ntfy_topic_url is not None:
        try:
            notifier.post(settings.ntfy_topic_url, title, "\n".join(lines))
        except NotifierError as error:
            note = f"Summary not posted: {error}."
            unreachable = isinstance(error, NotifierUnreachable)
    posted_note = f"Held for quiet hours. In the {clock(now)} summary."
    for alert in held:
        alert.summary_at = now
        if note is None:
            alert.channel_posted_at = now
            alert.channel_note = posted_note
        else:
            alert.channel_note = f"Held for quiet hours. {note}"
            if unreachable and _tried_again(session, alert):
                alert.retry_until = now + RETRY_FOR
                alert.channel_note += " Outpost will try again."
    session.flush()
    return held


def _tried_again(session: Session, alert: Alert) -> bool:
    entry = session.get(Activity, alert.activity_id) if alert.activity_id else None
    return entry is not None and entry.kind in ("dns_changed", "health_changed", "wan_changed")


class Destination(BaseModel):
    """What Send test did at one destination, in the words Settings shows after its name."""

    outcome: Literal["sent", "off", "failed"]
    text: str


class SendTestResults(BaseModel):
    chat: Destination
    discord: Destination
    ntfy: Destination


def _ntfy_result(alert: Alert) -> Destination:
    if alert.channel_posted_at is not None:
        return Destination(outcome="sent", text="sent")
    if alert.channel_note == CHANNEL_OFF:
        return Destination(outcome="off", text="off")
    if alert.channel_note == CHANNEL_UNSET:
        return Destination(outcome="off", text="no topic URL set")
    note = (alert.channel_note or "not posted").removeprefix("Not posted: ").rstrip(".")
    return Destination(outcome="failed", text=f"not posted: {note}")


def _discord_test(
    session: Session, settings: NetworkSettings, discord: DiscordClient, alert: Alert, now: datetime
) -> Destination:
    """Post the test message to the channel at once, not through the outbox (R18)."""
    connection = connected(session)
    if connection is None:
        return Destination(outcome="off", text="not connected")
    if not settings.discord_alerts:
        return Destination(outcome="off", text="off")
    # A mention, so the test shows whether the phone is notified.
    row = DiscordMessage(
        kind="test", alert_id=alert.id, status="pending", mentioned=True, queued_at=now
    )
    session.add(row)
    session.flush()
    try:
        post_row(session, discord, row, connection, settings, now)
    except DiscordError as error:
        row.status, row.note = "failed", f"Not posted: {error}."
        session.flush()
    if row.status == "posted":
        return Destination(outcome="sent", text=f"posted to # {connection.channel_name}")
    note = (row.note or "not posted").removeprefix("Not posted: ").rstrip(".")
    return Destination(outcome="failed", text=f"not posted: {note}")


def send_test_alert(
    session: Session,
    settings: NetworkSettings,
    notifier: Notifier,
    now: datetime,
    discord: DiscordClient,
) -> tuple[Alert, SendTestResults]:
    """Send test (R55, R18): a test alert in chat, posted to ntfy and to the Discord channel
    even in quiet hours, with the result at each destination."""
    alert = Alert(activity_id=None, kind="test", text=TEST_TEXT, changed_at=now, sent_at=now)
    session.add(alert)
    session.flush()
    session.add(
        ChatMessage(at=now, author="outpost", kind="alert", text=TEST_TEXT, alert_id=alert.id)
    )
    _post(settings, notifier, alert, now)
    results = SendTestResults(
        chat=Destination(outcome="sent", text="sent"),
        discord=_discord_test(session, settings, discord, alert, now),
        ntfy=_ntfy_result(alert),
    )
    session.flush()
    return alert, results


# --- The alerts a check raises -----------------------------------------------------------------


def outages_in_window(session: Session, device: Device, now: datetime) -> int:
    session.flush()
    return (
        session.scalar(
            select(func.count())
            .select_from(StatePeriod)
            .where(
                StatePeriod.device_id == device.id,
                StatePeriod.state == "down",
                StatePeriod.started_at > now - REPEAT_WINDOW,
            )
        )
        or 0
    )


def _over_limit_reason(count: int, limit: int) -> str:
    return (
        f"No alert. {count} outages in the last 60 minutes; alerts for it are combined "
        f"until that is back at {limit}."
    )


def alert_down(
    session: Session,
    rules: AlertRules,
    device: Device,
    entry: Activity,
    outage_start: datetime,
    now: datetime,
) -> Alert:
    name = device.name or "Unnamed device"
    limit = rules.settings.repeated_outage_limit
    count = outages_in_window(session, device, now)
    reason = NOT_SENT_RESTART if rules.after_restart else None
    if count > limit and count - 1 > limit:
        reason = reason or _over_limit_reason(count, limit)
    elif count > limit:
        return send_alert(
            session,
            rules,
            entry,
            "repeated",
            f"{name} has gone down {count} times in the last 60 minutes. It stopped answering "
            f"again at {clock(outage_start)}. No separate up or down alerts for it until that "
            f"is back at {limit}.",
            entry.at,
            now,
            device,
            reason,
            combined_count=count,
        )
    return send_alert(
        session,
        rules,
        entry,
        "down",
        f"{name} is down. It stopped answering at {clock(outage_start)}.",
        entry.at,
        now,
        device,
        reason,
    )


def alert_up(
    session: Session,
    rules: AlertRules,
    device: Device,
    entry: Activity,
    outage_start: datetime,
    now: datetime,
) -> Alert:
    name = device.name or "Unnamed device"
    limit = rules.settings.repeated_outage_limit
    count = outages_in_window(session, device, now)
    reason = NOT_SENT_RESTART if rules.after_restart else None
    if count > limit:
        reason = reason or _over_limit_reason(count, limit)
    alert = send_alert(
        session,
        rules,
        entry,
        "up",
        f"{name} is back up. It was down for {length(entry.at - outage_start)}, "
        f"from {clock_on(outage_start, now)}.",
        entry.at,
        now,
        device,
        reason,
    )
    # One Discord message per outage: its Down message is edited whether or not the Up
    # alert was sent, and the Up alert, when sent, replies to it (PRD-0002 R19 to R22).
    queue_outage_end(session, device, outage_start, alert)
    return alert


def alert_new_device(
    session: Session,
    rules: AlertRules,
    device: Device,
    entry: Activity,
    maker: str | None,
    reported_name: str | None,
    ip_address: str,
    now: datetime,
) -> Alert:
    return send_alert(
        session,
        rules,
        entry,
        "new_device",
        f"A new device joined at {clock(entry.at)}. Maker: {maker or 'Unknown'}. "
        f"It reports itself as {reported_name or 'Unknown'}, at {ip_address}.",
        entry.at,
        now,
        device,
    )


def alert_rejoin(
    session: Session,
    rules: AlertRules,
    device: Device,
    entry: Activity,
    ip_address: str,
    away_for: timedelta,
    now: datetime,
) -> Alert:
    name = device.name or "Unnamed device"
    reason = None if rules.settings.alert_on_not_recognized_rejoin else NOT_SENT_REJOIN_OFF
    return send_alert(
        session,
        rules,
        entry,
        "rejoin",
        f"{name}, a device you marked Not recognized, rejoined at {ip_address} at "
        f"{clock(entry.at)}. It had been away for {length(away_for)}.",
        entry.at,
        now,
        device,
        reason,
    )


def first_scan_message(session: Session, found: int, now: datetime) -> ChatMessage:
    """What the first scan found (R2). Not an alert: never posted to the channel."""
    devices = f"{found} device{'s' if found != 1 else ''}"
    message = ChatMessage(
        at=now,
        author="outpost",
        kind="first_scan",
        text=(
            f"The first scan found {devices}. None of them raised an alert. Name the ones you "
            "know in Review and choose which to watch."
        ),
    )
    session.add(message)
    session.flush()
    return message


def restart_summary(
    session: Session, off_entry: Activity, off_for: timedelta, changes: list[str], now: datetime
) -> ChatMessage:
    """One chat message about a restart (R21). Not an alert: never posted to ntfy, and posted
    to the Discord channel without a mention (R15)."""
    if changes:
        devices = f"{len(changes)} device{'s' if len(changes) != 1 else ''}"
        found = f"On restart, {devices} had changed: {'; '.join(sorted(changes))}."
    else:
        found = "On restart, nothing had changed."
    message = ChatMessage(
        at=now,
        author="outpost",
        kind="summary",
        text=(
            f"The monitor was off for {length(off_for)}, until {clock(now)}. No up or down "
            f"alerts were sent for that time. {found}"
        ),
        activity_id=off_entry.id,
    )
    session.add(message)
    session.flush()
    queue_restart_summary(session, read_settings(session).values, message, now)
    return message
