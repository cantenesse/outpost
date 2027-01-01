"""The Discord outbox (R7, R10, R14 to R16): rows a check queues beside the ntfy post, and
the posting of each one.

Queuing happens in the check's own transaction, so a check never waits on Discord. Nothing
is queued while Discord is not connected or its switch in Settings is off (R7, R9). What a
row decides when it is queued:

- **Mention** (R14): Down and repeated alerts follow `discord_mentions.down`, new-device and
  Not recognized rejoin alerts `new_devices`, Up alerts `up`. The restart summary and No data
  messages never mention (R15).
- **Silent** (R16): during quiet hours every message is posted without a notification and
  without a mention. The first check after quiet hours end queues one summary that lists the
  alerts posted that way, and that summary mentions the linked account.

- **Held** (R47): while an unreachable period is open (`app.discord.unreachable`) a row is
  queued as `held`; the catch-up lists it when Discord answers again.

One message per outage (R19 to R22): when a device comes back, `queue_outage_end` marks the
outage's Down message `edit_pending` and makes the Up alert's row, if the Up alert was sent,
a reply to it. A muted device's Up alert is not sent, so its Down message is only edited.

`deliver_next` posts the oldest pending row and `edit_next` makes the oldest pending edit,
each rendered from the records as they are then. The `discord` service (`app.discord.bot`)
calls them; Send test calls `post_row` directly.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.models import ChatMessage
from app.discord import render
from app.discord.client import (
    DiscordClient,
    DiscordNotFound,
    DiscordRejected,
    Payload,
)
from app.discord.models import (
    CHAT_KINDS,
    DailySummary,
    DiscordConnection,
    DiscordMessage,
    DiscordUnreachablePeriod,
)
from app.network.dns_state import failure_of
from app.network.models import Activity, Address, Alert, Device, NoDataPeriod, StatePeriod
from app.network.settings import NetworkSettings, read_settings
from app.network.words import in_quiet_hours

log = logging.getLogger(__name__)

NOT_CONNECTED = "Not posted: Discord is not connected."
SWITCHED_OFF = "Not posted: Discord alerts are off in Settings."
GONE = "Not posted: what it was about has been deleted."
EDIT_GONE = "Not edited: the message was deleted in Discord."
WEEK = timedelta(days=7)


def connected(session: Session) -> DiscordConnection | None:
    """The connection, once all three steps are done (R1); None until then."""
    row = session.scalar(select(DiscordConnection))
    if row is None or row.account_id is None or row.channel_id is None:
        return None
    return row


def _on(session: Session, settings: NetworkSettings) -> bool:
    return settings.discord_alerts and connected(session) is not None


def open_period(session: Session) -> DiscordUnreachablePeriod | None:
    """The unreachable period still going, if any."""
    return session.scalar(
        select(DiscordUnreachablePeriod).where(DiscordUnreachablePeriod.ended_at.is_(None))
    )


def mentions(settings: NetworkSettings, alert_kind: str) -> bool:
    """Whether an alert of this kind mentions the linked account outside quiet hours (R14)."""
    choice = settings.discord_mentions
    if alert_kind in (
        "down",
        "repeated",
        "dns_failing",
        "health_stopped",
        "wan_down",
        "wan_router",
        "wan_poor",
    ):
        return choice.down
    if alert_kind in ("new_device", "rejoin"):
        return choice.new_devices
    if alert_kind in ("up", "dns_working", "health_returned", "wan_over"):
        return choice.up
    return False


def _queue(
    session: Session,
    settings: NetworkSettings,
    now: datetime,
    kind: str,
    *,
    mention: bool,
    **about: object,
) -> DiscordMessage | None:
    if not _on(session, settings):
        return None
    quiet = in_quiet_hours(settings.quiet_hours, now)
    period = open_period(session)
    row = DiscordMessage(
        kind=kind,
        status="pending" if period is None else "held",
        unreachable_period_id=period.id if period is not None else None,
        silent=quiet,
        mentioned=mention and not quiet,
        queued_at=now,
        **about,
    )
    session.add(row)
    session.flush()
    return row


def queue_alert(
    session: Session, settings: NetworkSettings, alert: Alert, now: datetime
) -> DiscordMessage | None:
    """A sent alert, for the channel (R10)."""
    return _queue(
        session, settings, now, "alert", mention=mentions(settings, alert.kind), alert_id=alert.id
    )


def outage_message(
    session: Session, device: Device, outage_start: datetime
) -> DiscordMessage | None:
    """The Down message of the device's outage that started at `outage_start`: the latest
    row for its Down alert that is posted or waiting to be. A held one has no message."""
    return session.scalar(
        select(DiscordMessage)
        .join(Alert, Alert.id == DiscordMessage.alert_id)
        .join(Activity, Activity.id == Alert.activity_id)
        .where(
            Alert.kind == "down",
            Activity.device_id == device.id,
            Activity.at >= outage_start,
            DiscordMessage.kind == "alert",
            DiscordMessage.status.in_(("pending", "posted")),
        )
        .order_by(DiscordMessage.id.desc())
        .limit(1)
    )


def queue_outage_end(
    session: Session, device: Device, outage_start: datetime, up_alert: Alert
) -> None:
    """The device came back (R19 to R22): mark its Down message for an edit, and post the Up
    alert, when it was sent, as a reply to it. One Down message per outage (R21): nothing
    new is posted for the Down itself."""
    down = outage_message(session, device, outage_start)
    if down is None:
        return
    down.edit_pending = True
    reply = session.scalar(select(DiscordMessage).where(DiscordMessage.alert_id == up_alert.id))
    if reply is not None:
        reply.reply_to_id = down.id
    session.flush()


def queue_dns_end(session: Session, failing_from: datetime, working: Alert) -> None:
    """DNS works again (PRD-0003): its failing messages are marked for an edit, as a Down
    message is, and the alert that it works, when it was sent, replies to the latest."""
    failing = list(
        session.scalars(
            select(DiscordMessage)
            .join(Alert, Alert.id == DiscordMessage.alert_id)
            .join(Activity, Activity.id == Alert.activity_id)
            .where(
                Activity.kind == "dns_changed",
                Alert.kind != "dns_working",
                Activity.at >= failing_from,
                DiscordMessage.kind == "alert",
                DiscordMessage.status.in_(("pending", "posted")),
            )
            .order_by(DiscordMessage.id.desc())
        )
    )
    for message in failing:
        message.edit_pending = True
    reply = session.scalar(select(DiscordMessage).where(DiscordMessage.alert_id == working.id))
    if failing and reply is not None:
        reply.reply_to_id = failing[0].id
    session.flush()


def queue_restart_summary(
    session: Session, settings: NetworkSettings, message: ChatMessage, now: datetime
) -> DiscordMessage | None:
    """The restart summary in chat, for the channel without a mention (R15)."""
    return _queue(
        session, settings, now, "restart_summary", mention=False, chat_message_id=message.id
    )


def queue_no_data(
    session: Session, settings: NetworkSettings, period: NoDataPeriod, now: datetime
) -> DiscordMessage | None:
    """A No data period that has ended, for the channel without a mention (R15)."""
    return _queue(session, settings, now, "no_data", mention=False, no_data_period_id=period.id)


def queue_quiet_summary(
    session: Session, settings: NetworkSettings, now: datetime
) -> DiscordMessage | None:
    """Outside quiet hours, one mentioning summary of the alerts posted without a
    notification while they lasted (R16). None while they last or none are waiting."""
    if in_quiet_hours(settings.quiet_hours, now) or not _on(session, settings):
        return None
    waiting = list(
        session.scalars(
            select(DiscordMessage)
            .where(
                DiscordMessage.kind == "alert",
                DiscordMessage.silent.is_(True),
                DiscordMessage.summary_id.is_(None),
                # A held alert was not posted at the time; the catch-up lists it (R48).
                DiscordMessage.status.not_in(("held", "caught_up")),
            )
            .order_by(DiscordMessage.id)
        )
    )
    if not waiting:
        return None
    summary = DiscordMessage(
        kind="quiet_summary", status="pending", silent=False, mentioned=True, queued_at=now
    )
    session.add(summary)
    session.flush()
    for row in waiting:
        row.summary_id = summary.id
    session.flush()
    return summary


# --- Rendering -------------------------------------------------------------------------------


class Gone(Exception):
    """What the row is about no longer exists."""


def _name(device: Device) -> str:
    return device.name or "Unnamed device"


def _since(entry: Activity, fallback: datetime) -> datetime:
    since = (entry.after or {}).get("since")
    return datetime.fromisoformat(since) if isinstance(since, str) else fallback


def _render_dns(
    session: Session,
    choices: render.Choices,
    alert: Alert,
    entry: Activity,
    now: datetime,
    edit: bool,
    account: str | None,
) -> Payload:
    """An alert about the DNS check. A failing one is edited once that failure is over."""
    from app.discord.actions import dns_actions

    failure = failure_of(session, entry) if alert.kind != "dns_working" else None
    over = edit and failure is not None and failure.ended_at is not None
    return render.dns_alert(
        choices,
        text=alert.text,
        working=alert.kind == "dns_working",
        over=(failure.started_at, failure.ended_at) if over else None,
        now=now,
        actions=dns_actions(session, alert, account, now, over=over),
    )


def _render_alert(
    session: Session,
    choices: render.Choices,
    alert: Alert,
    now: datetime,
    edit: bool,
    account: str | None,
) -> Payload:
    if alert.kind == "test":
        return render.send_test_message(choices)
    entry = session.get(Activity, alert.activity_id) if alert.activity_id else None
    if entry is not None and entry.kind == "dns_changed":
        return _render_dns(session, choices, alert, entry, now, edit, account)
    if entry is not None and entry.kind == "health_changed":
        return render.health_alert(
            choices, text=alert.text, returned=alert.kind == "health_returned"
        )
    if entry is not None and entry.kind == "wan_changed":
        return render.wan_alert(choices, text=alert.text, over=alert.kind == "wan_over")
    device = session.get(Device, entry.device_id) if entry and entry.device_id else None
    if entry is None or device is None:
        raise Gone
    name = _name(device)
    # Imported here: `actions` needs `app.network.undo`, which imports the monitor's checks,
    # which import this module.
    from app.discord.actions import alert_actions

    def actions(outage_over: bool = False) -> render.Actions:
        return alert_actions(session, alert, device, account, now, outage_over=outage_over)

    if alert.kind == "down":
        stopped_at = _since(entry, alert.changed_at)
        outage = session.scalar(
            select(StatePeriod).where(
                StatePeriod.device_id == device.id,
                StatePeriod.state == "down",
                StatePeriod.started_at == stopped_at,
            )
        )
        if edit and outage is not None and outage.ended_at is not None:
            # The outage is over: the Down message is edited to say so, with no buttons to
            # act (R19). A Down posted late is posted as a Down, then edited.
            return render.up_alert(
                choices,
                name=name,
                device_id=device.id,
                down_from=outage.started_at,
                back_at=outage.ended_at,
                now=now,
                text=alert.text,
                actions=actions(outage_over=True),
            )
        downs = session.scalar(
            select(func.count())
            .select_from(StatePeriod)
            .where(
                StatePeriod.device_id == device.id,
                StatePeriod.state == "down",
                StatePeriod.started_at > now - WEEK,
            )
        )
        return render.down_alert(
            choices,
            name=name,
            device_id=device.id,
            stopped_at=stopped_at,
            downs_in_7_days=max(1, downs or 0),
            now=now,
            actions=actions(),
        )
    if alert.kind == "up":
        back_at = _since(entry, entry.at)
        outage = session.scalar(
            select(StatePeriod).where(
                StatePeriod.device_id == device.id,
                StatePeriod.state == "down",
                StatePeriod.ended_at == back_at,
            )
        )
        return render.up_alert(
            choices,
            name=name,
            device_id=device.id,
            down_from=outage.started_at if outage is not None else None,
            back_at=back_at,
            now=now,
            text=alert.text,
        )
    if alert.kind == "new_device":
        hardware = (entry.after or {}).get("hardware_address")
        address = session.scalar(
            select(Address)
            .where(Address.device_id == device.id)
            .order_by((Address.hardware_address == hardware).desc(), Address.first_seen_at)
            .limit(1)
        )
        if address is None:
            raise Gone
        return render.new_device_alert(
            choices,
            device_id=device.id,
            maker=address.maker,
            reported_name=address.reported_name,
            ip_address=str(address.ip_address),
            hardware_address=address.hardware_address,
            is_private=address.is_private,
            first_seen_at=device.first_seen_at,
            now=now,
            actions=actions(),
        )
    if alert.kind == "repeated":
        return render.repeated_alert(
            choices, name=name, device_id=device.id, text=alert.text, actions=actions()
        )
    return render.rejoin_alert(
        choices, name=name, device_id=device.id, text=alert.text, actions=actions()
    )


def caught_up_lines(session: Session, catch_up: DiscordMessage) -> list[tuple[datetime, str, str]]:
    """What a catch-up lists, oldest first: (when it happened, what it said, kind of row)."""
    lines: list[tuple[datetime, str, str]] = []
    for listed in session.scalars(
        select(DiscordMessage)
        .where(DiscordMessage.summary_id == catch_up.id)
        .order_by(DiscordMessage.id)
    ):
        if listed.kind == "alert" and (alert := session.get(Alert, listed.alert_id)) is not None:
            lines.append((alert.sent_at or alert.changed_at, alert.text, "alert"))
        elif listed.kind == "restart_summary" and (
            message := session.get(ChatMessage, listed.chat_message_id)
        ):
            lines.append((message.at, message.text, listed.kind))
        elif listed.kind == "no_data" and (
            entry := session.scalar(
                select(Activity).where(
                    Activity.no_data_period_id == listed.no_data_period_id,
                    Activity.kind == "no_data",
                )
            )
        ):
            lines.append((listed.queued_at, entry.detail, listed.kind))
    lines.sort(key=lambda line: line[0])
    return lines


def _render_catch_up(
    session: Session,
    choices: render.Choices,
    settings: NetworkSettings,
    row: DiscordMessage,
    now: datetime,
) -> Payload:
    period = (
        session.get(DiscordUnreachablePeriod, row.unreachable_period_id)
        if row.unreachable_period_id
        else None
    )
    if period is None or period.ended_at is None:
        raise Gone
    lines = caught_up_lines(session, row)
    return render.catch_up(
        choices,
        started_at=period.started_at,
        ended_at=period.ended_at,
        lines=[(at, text) for at, text, _ in lines],
        alerts=sum(1 for _, _, kind in lines if kind == "alert"),
        now=now,
    )


def render_row(
    session: Session,
    row: DiscordMessage,
    connection: DiscordConnection,
    settings: NetworkSettings,
    now: datetime,
    *,
    edit: bool = False,
) -> Payload:
    """The message body for `row`, from the records as they are now. Raises `Gone`.

    An edit's body mentions no one: an edit does not notify, and the mention line would
    only repeat the one the post made."""
    choices = render.Choices(
        web_url=connection.web_url or "",
        mention=connection.account_id if row.mentioned and not edit else None,
        silent=row.silent and not edit,
        show_addresses=settings.discord_show_addresses,
    )
    if row.kind in ("alert", "test"):
        alert = session.get(Alert, row.alert_id) if row.alert_id else None
        if alert is None:
            raise Gone
        return _render_alert(session, choices, alert, now, edit, connection.account_name)
    if row.kind == "restart_summary":
        message = session.get(ChatMessage, row.chat_message_id) if row.chat_message_id else None
        if message is None:
            raise Gone
        return render.restart_summary(choices, text=message.text)
    if row.kind == "no_data":
        period = session.get(NoDataPeriod, row.no_data_period_id) if row.no_data_period_id else None
        entry = session.scalar(
            select(Activity).where(
                Activity.no_data_period_id == row.no_data_period_id, Activity.kind == "no_data"
            )
        )
        if period is None or entry is None:
            raise Gone
        return render.no_data(choices, detail=entry.detail)
    if row.kind == "catch_up":
        return _render_catch_up(session, choices, settings, row, now)
    if row.kind == "chat_notice":
        return render.chat_notice(row.body or "")
    if row.kind == "daily_summary":
        summary = session.get(DailySummary, row.daily_summary_id) if row.daily_summary_id else None
        if summary is None:
            raise Gone
        return render.daily_summary(
            choices,
            title=summary.title,
            body=summary.body,
            fields=[(str(name), str(value)) for name, value in summary.fields],
            waiting=summary.waiting,
            # Queued again after Discord could be reached again (R58).
            late_from=summary.due_at if row.unreachable_period_id is not None else None,
            now=now,
        )
    if row.kind == "chat_reply":
        # Imported here: the chat service imports the monitor's checks, which import this.
        from app.discord.channel_chat import AnswerGone, render_reply

        try:
            return render_reply(session, row, choices, now)
        except AnswerGone as error:
            raise Gone from error
    covered = session.execute(
        select(Alert.sent_at, Alert.changed_at, Alert.text)
        .join(DiscordMessage, DiscordMessage.alert_id == Alert.id)
        .where(DiscordMessage.summary_id == row.id)
        .order_by(DiscordMessage.id)
    ).all()
    return render.quiet_summary(
        choices,
        quiet=settings.quiet_hours,
        alerts=[(sent_at or changed_at, text) for sent_at, changed_at, text in covered],
        now=now,
    )


# --- Posting ---------------------------------------------------------------------------------


def post_row(
    session: Session,
    client: DiscordClient,
    row: DiscordMessage,
    connection: DiscordConnection,
    settings: NetworkSettings,
    now: datetime,
) -> None:
    """Post one row and record the outcome on it.

    Discord refusing it (401, 403, 404) is recorded as not posted, with the reason. A 429
    (`DiscordRateLimited`) or no answer (`DiscordUnreachable`) is raised with the row left
    as it was, so the caller can wait and try again.
    """
    try:
        payload = render_row(session, row, connection, settings, now)
    except Gone:
        row.status, row.note = "skipped", GONE
        session.flush()
        return
    assert connection.channel_id is not None
    if row.reply_to_id is not None:
        original = session.get(DiscordMessage, row.reply_to_id)
        if original is not None and original.discord_message_id is not None:
            # R20: a reply to the Down message; posted anyway if that was deleted (R51).
            payload["message_reference"] = {
                "message_id": original.discord_message_id,
                "fail_if_not_exists": False,
            }
    elif row.in_reply_to is not None:
        # A chat answer replies to the owner's question (R32).
        payload["message_reference"] = {
            "message_id": row.in_reply_to,
            "fail_if_not_exists": False,
        }
    try:
        message_id = client.post_message(connection.bot_token, connection.channel_id, payload)
    except (DiscordRejected, DiscordNotFound) as error:
        row.status, row.note = "failed", f"Not posted: {error}."
        row.edit_pending = False
        session.flush()
        return
    row.status = "posted"
    row.discord_message_id = message_id
    row.posted_at = now
    row.note = None
    connection.last_delivered_at = now
    session.flush()


def deliver_next(session: Session, client: DiscordClient, now: datetime) -> bool:
    """Post the oldest pending row. Returns False when none is pending.

    A row queued while Discord was on, and found once it is off or disconnected, is skipped
    with the reason. Raises what `post_row` raises.
    """
    row = session.scalar(
        select(DiscordMessage)
        .where(DiscordMessage.status == "pending")
        .order_by(DiscordMessage.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if row is None:
        return False
    settings = read_settings(session).values
    connection = connected(session)
    if connection is None:
        row.status, row.note = "skipped", NOT_CONNECTED
    elif not settings.discord_alerts and row.kind not in (*CHAT_KINDS, "daily_summary"):
        # The switch is for alerts; a chat answer and the daily summary, which has its own
        # switch (R46), are still posted.
        row.status, row.note = "skipped", SWITCHED_OFF
    else:
        post_row(session, client, row, connection, settings, now)
    settle_summary(session, row)
    session.flush()
    return True


def settle_summary(session: Session, row: DiscordMessage) -> None:
    """Record on a daily summary what became of its message (R54, R58): posted, posted late
    after Discord could not be reached, or not posted with the reason."""
    if row.kind != "daily_summary" or row.daily_summary_id is None:
        return
    summary = session.get(DailySummary, row.daily_summary_id)
    if summary is None:
        return
    if row.status == "posted":
        summary.status = "posted_late" if row.unreachable_period_id is not None else "posted"
        summary.posted_at, summary.note = row.posted_at, None
    elif row.status in ("failed", "skipped"):
        summary.status, summary.note = "skipped", row.note
    session.flush()


def edit_next(session: Session, client: DiscordClient, now: datetime) -> bool:
    """Make the oldest pending edit of a posted message (R19). Returns False when none is
    pending or Discord is off.

    A message deleted in Discord (404) or one Discord refuses to change is recorded in its
    row's note and nothing else changes (R51). Raises `DiscordRateLimited` and
    `DiscordUnreachable` with the row left as it was.
    """
    settings = read_settings(session).values
    connection = connected(session)
    if connection is None or connection.channel_id is None or not settings.discord_alerts:
        return False
    row = session.scalar(
        select(DiscordMessage)
        .where(DiscordMessage.edit_pending.is_(True), DiscordMessage.status == "posted")
        .order_by(DiscordMessage.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if row is None:
        return False
    try:
        payload = render_row(session, row, connection, settings, now, edit=True)
    except Gone:
        row.edit_pending = False
        session.flush()
        return True
    payload.pop("flags", None)
    assert row.discord_message_id is not None
    try:
        client.edit_message(
            connection.bot_token, connection.channel_id, row.discord_message_id, payload
        )
    except DiscordNotFound:
        row.note = EDIT_GONE
    except DiscordRejected as error:
        row.note = f"Not edited: {error}."
    else:
        row.edited_at = now
        connection.last_delivered_at = now
    row.edit_pending = False
    session.flush()
    return True
