"""Retention (R61, Q16): history older than the "Keep history for" setting is deleted.

History is checks, Activity, state periods, No data periods, alerts, chat messages, and
Discord's messages, daily summaries and unreachable periods (PRD-0002), and DNS failures
(PRD-0003), and what the WAN module measured and its events (PRD-0007). A state, No data, DNS
or WAN period still open at the cutoff is kept until it ends, and
so is the Activity entry of a No data period that is kept. Devices, addresses, IP history and
settings are not history and are never deleted here. The monitor runs this once a day.
"""

import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, Delete, delete, or_, select
from sqlalchemy.orm import Session

from app.chat.models import ChatMessage
from app.discord.models import DailySummary, DiscordMessage, DiscordUnreachablePeriod
from app.network.checks import monitor_state
from app.network.models import (
    Activity,
    Alert,
    Check,
    DnsPeriod,
    NoDataPeriod,
    StatePeriod,
    WanEvent,
    WanPing,
    WanRouter,
    WanSpeed,
)
from app.network.settings import read_settings

EVERY = timedelta(days=1)


@dataclass(frozen=True)
class RetentionResult:
    cutoff: datetime
    checks: int
    activity: int
    state_periods: int
    no_data_periods: int
    alerts: int
    chat_messages: int
    discord_messages: int
    daily_summaries: int
    unreachable_periods: int
    dns_periods: int


def months_before(at: datetime, months: int) -> datetime:
    """The same day and time `months` earlier; the 31st becomes the month's last day."""
    index = at.year * 12 + at.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    return at.replace(year=year, month=month, day=min(at.day, calendar.monthrange(year, month)[1]))


def _run(session: Session, statement: Delete) -> int:
    result = session.execute(statement.execution_options(synchronize_session=False))
    return cast(CursorResult[Any], result).rowcount


def delete_old_history(session: Session, now: datetime) -> RetentionResult:
    months = read_settings(session).values.retention_months
    cutoff = months_before(now, months)
    session.flush()

    # Discord's history (PRD-0002). A message row goes with what it was about, through its
    # foreign keys; these delete the rest by age.
    discord_messages = _run(
        session, delete(DiscordMessage).where(DiscordMessage.queued_at < cutoff)
    )
    daily_summaries = _run(session, delete(DailySummary).where(DailySummary.due_at < cutoff))
    unreachable_periods = _run(
        session,
        delete(DiscordUnreachablePeriod).where(
            DiscordUnreachablePeriod.ended_at.is_not(None),
            DiscordUnreachablePeriod.ended_at < cutoff,
        ),
    )
    chat_messages = _run(session, delete(ChatMessage).where(ChatMessage.at < cutoff))
    alerts = _run(session, delete(Alert).where(Alert.changed_at < cutoff))
    # A No data period that is kept keeps its Activity entry.
    kept_no_data = select(NoDataPeriod.id).where(
        or_(NoDataPeriod.ended_at.is_(None), NoDataPeriod.ended_at >= cutoff)
    )
    activity = _run(
        session,
        delete(Activity).where(
            Activity.at < cutoff,
            or_(
                Activity.no_data_period_id.is_(None),
                Activity.no_data_period_id.not_in(kept_no_data),
            ),
        ),
    )
    state_periods = _run(
        session,
        delete(StatePeriod).where(StatePeriod.ended_at.is_not(None), StatePeriod.ended_at < cutoff),
    )
    no_data_periods = _run(
        session,
        delete(NoDataPeriod).where(
            NoDataPeriod.ended_at.is_not(None), NoDataPeriod.ended_at < cutoff
        ),
    )
    dns_periods = _run(
        session,
        delete(DnsPeriod).where(DnsPeriod.ended_at.is_not(None), DnsPeriod.ended_at < cutoff),
    )
    _run(session, delete(WanPing).where(WanPing.minute < cutoff))
    _run(session, delete(WanSpeed).where(WanSpeed.at < cutoff))
    _run(session, delete(WanRouter).where(WanRouter.at < cutoff))
    _run(
        session,
        delete(WanEvent).where(WanEvent.ended_at.is_not(None), WanEvent.ended_at < cutoff),
    )
    checks = _run(session, delete(Check).where(Check.started_at < cutoff))
    session.expire_all()
    return RetentionResult(
        cutoff=cutoff,
        checks=checks,
        activity=activity,
        state_periods=state_periods,
        no_data_periods=no_data_periods,
        alerts=alerts,
        chat_messages=chat_messages,
        discord_messages=discord_messages,
        daily_summaries=daily_summaries,
        unreachable_periods=unreachable_periods,
        dns_periods=dns_periods,
    )


def run_retention_if_due(session: Session, now: datetime) -> RetentionResult | None:
    """Delete old history if it has not been done in the last day."""
    state = monitor_state(session)
    if state.retention_ran_at is not None and now - state.retention_ran_at < EVERY:
        return None
    result = delete_old_history(session, now)
    state = monitor_state(session)
    state.retention_ran_at = now
    state.updated_at = now
    session.flush()
    return result
