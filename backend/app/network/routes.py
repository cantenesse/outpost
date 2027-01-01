"""Network routes: monitor status for the header (R9), the first-run range confirmation (R1),
and the overview, device and Review routes that call `devices.py` and `review.py`."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import current_account
from app.db import get_session
from app.discord.client import DiscordClient
from app.discord.routes import get_discord_client
from app.discord.unreachable import unreachable_since
from app.network.activity import (
    PAGE_MAX,
    ActivityFilter,
    ActivityPage,
    AlertNotFound,
    AlertNotSent,
    AlertRead,
    alert_read,
    list_activity,
    mark_false_alarm,
)
from app.network.alerts import SendTestResults, default_notifier, send_test_alert
from app.network.checks import monitor_state
from app.network.devices import (
    DeviceConflict,
    DeviceDetail,
    DeviceFilter,
    DeviceInvalid,
    DeviceList,
    DeviceNotFound,
    DeviceUpdate,
    MuteRequest,
    Overview,
    list_devices,
    mute_device,
    read_device,
    read_overview,
    remove_device,
    update_device,
)
from app.network.dns_check import DnsCard, DnsOff, mute_dns, read_dns_card
from app.network.health import HealthPage, Span, read_health_page
from app.network.integrations import (
    DnsBody,
    DnsSave,
    InfluxBody,
    InfluxSave,
    IntegrationInvalid,
    IntegrationNotFound,
    IntegrationsRead,
    Key,
    PiholeBody,
    PiholeSave,
    RouterBody,
    RouterSave,
    TestRead,
    UnifiBody,
    UnifiSave,
    WanBody,
    WanSave,
    read_integrations,
    read_test,
    remove_integration,
    request_test,
    save_dns,
    save_influx,
    save_pihole,
    save_router,
    save_unifi,
    save_wan,
    wan_config,
)
from app.network.measures import Measures, read_measures
from app.network.models import Device
from app.network.monitor import heartbeat_gap
from app.network.notifier import Notifier
from app.network.pihole_page import PiholePage, read_pihole_page
from app.network.review import (
    KeepRequest,
    MergeRequest,
    ReviewList,
    keep_devices,
    mark_not_recognized,
    merge_device,
    read_review,
)
from app.network.settings import (
    NetworkSettingsUpdate,
    read_settings,
    update_settings,
    validate_range,
)
from app.network.types import (
    ImportFile,
    ImportResult,
    TypeInvalid,
    TypeList,
    TypeMove,
    TypeName,
    TypeNotFound,
    add_type,
    delete_type,
    import_types,
    move_type,
    read_types,
    rename_type,
)
from app.network.undo import (
    UndoNotFound,
    UndoResult,
    UndoUnavailable,
    record_undo_in_chat,
    undo_change,
)
from app.network.wan import WanPage, read_wan_page, request_speed_test


class MonitorStatus(BaseModel):
    # waiting_for_range until the range is confirmed; not_checking when the heartbeat is stale.
    status: Literal["waiting_for_range", "checking", "not_checking"]
    range_found: str | None
    network_range: str | None
    check_interval_seconds: int
    last_check_finished_at: datetime | None
    seconds_since_last_check: int | None
    # Since when Discord has not been reachable, for the notice under the header
    # (PRD-0002 R50); null while it is, or while Discord is not connected.
    discord_unreachable_since: datetime | None
    # New devices waiting for review, for the mark on Devices (PRD-0007 R20).
    new_devices: int = 0
    # Whether to offer the WAN module in the header (PRD-0007 R2).
    wan: bool = False


class RangeConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network_range: str

    @field_validator("network_range")
    @classmethod
    def _valid(cls, value: str) -> str:
        return validate_range(value.strip())


class RangeAlreadyConfirmed(Exception):
    pass


def read_monitor_status(session: Session, now: datetime) -> MonitorStatus:
    settings = read_settings(session).values
    state = monitor_state(session)
    finished = state.last_check_finished_at
    alive = state.heartbeat_at is not None and now - state.heartbeat_at <= heartbeat_gap(
        settings.check_interval_seconds
    )
    if settings.network_range is None:
        word: Literal["waiting_for_range", "checking", "not_checking"] = "waiting_for_range"
    else:
        word = "checking" if alive else "not_checking"
    return MonitorStatus(
        status=word,
        range_found=state.range_found,
        network_range=settings.network_range,
        check_interval_seconds=settings.check_interval_seconds,
        last_check_finished_at=finished,
        seconds_since_last_check=(
            max(0, int((now - finished).total_seconds())) if finished is not None else None
        ),
        discord_unreachable_since=unreachable_since(session),
        new_devices=session.scalar(
            select(func.count()).select_from(Device).where(Device.review_state == "new")
        )
        or 0,
        wan=wan_config(session) is not None,
    )


def confirm_range(session: Session, network_range: str, now: datetime) -> MonitorStatus:
    """Set the range the monitor scans. Only once: later changes are made in Settings."""
    if read_settings(session).values.network_range is not None:
        raise RangeAlreadyConfirmed
    update_settings(session, NetworkSettingsUpdate(network_range=network_range), now)
    state = monitor_state(session)
    state.range_confirmed_at = now
    state.updated_at = now
    session.flush()
    return read_monitor_status(session, now)


router = APIRouter(
    prefix="/api/v1/network", tags=["network"], dependencies=[Depends(current_account)]
)


@router.get("/monitor")
def get_monitor(session: Session = Depends(get_session)) -> MonitorStatus:
    return read_monitor_status(session, datetime.now(UTC))


@router.post("/range/confirm")
def post_range_confirm(
    body: RangeConfirm, session: Session = Depends(get_session)
) -> MonitorStatus:
    try:
        return confirm_range(session, body.network_range, datetime.now(UTC))
    except RangeAlreadyConfirmed as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The range is already confirmed; change it in Settings"
        ) from error


# --- Overview, devices and Review (work order C) ---------------------------------------------


@contextmanager
def device_errors() -> Iterator[None]:
    """Map the device services' domain exceptions to status codes."""
    try:
        yield
    except DeviceNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such device") from error
    except DeviceConflict as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except DeviceInvalid as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error


def time_zone(tz: str = Query("UTC", max_length=64)) -> ZoneInfo:
    """The browser's time zone, which decides where "today" starts (R15)."""
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown time zone: {tz}"
        ) from error


class OverviewRead(Overview):
    # DNS (PRD-0003 R18); null while the DNS check is off.
    dns: DnsCard | None


@router.get("/overview")
def get_overview(
    tz: ZoneInfo = Depends(time_zone), session: Session = Depends(get_session)
) -> OverviewRead:
    now = datetime.now(UTC)
    return OverviewRead(
        **read_overview(session, now, tz).model_dump(), dns=read_dns_card(session, now)
    )


@router.get("/devices")
def get_devices(
    device_filter: DeviceFilter = Query("all", alias="filter"),
    q: str = Query("", max_length=100),
    session: Session = Depends(get_session),
) -> DeviceList:
    return list_devices(session, datetime.now(UTC), device_filter, q)


@router.get("/devices/{device_id}")
def get_device_page(device_id: UUID, session: Session = Depends(get_session)) -> DeviceDetail:
    with device_errors():
        return read_device(session, device_id, datetime.now(UTC))


@router.patch("/devices/{device_id}")
def patch_device(
    device_id: UUID, body: DeviceUpdate, session: Session = Depends(get_session)
) -> DeviceDetail:
    with device_errors():
        return update_device(session, device_id, body, datetime.now(UTC), "web")


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_device(device_id: UUID, session: Session = Depends(get_session)) -> None:
    with device_errors():
        remove_device(session, device_id, datetime.now(UTC), "web")


@router.post("/devices/{device_id}/mute")
def post_mute(
    device_id: UUID, body: MuteRequest, session: Session = Depends(get_session)
) -> DeviceDetail:
    with device_errors():
        return mute_device(session, device_id, body.minutes, datetime.now(UTC), "web")


# --- Device types (PRD-0004) -----------------------------------------------------------------


@contextmanager
def type_errors() -> Iterator[None]:
    try:
        yield
    except TypeNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such device type") from error
    except TypeInvalid as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error


@router.get("/device-types")
def get_device_types(session: Session = Depends(get_session)) -> TypeList:
    return read_types(session)


@router.post("/device-types", status_code=status.HTTP_201_CREATED)
def post_device_type(body: TypeName, session: Session = Depends(get_session)) -> TypeList:
    with type_errors():
        return add_type(session, body.name)


@router.post("/device-types/import/preview")
def post_import_preview(body: ImportFile, session: Session = Depends(get_session)) -> ImportResult:
    return import_types(session, body.text, datetime.now(UTC), "web", apply=False)


@router.post("/device-types/import")
def post_import(body: ImportFile, session: Session = Depends(get_session)) -> ImportResult:
    return import_types(session, body.text, datetime.now(UTC), "web", apply=True)


@router.patch("/device-types/{type_id}")
def patch_device_type(
    type_id: UUID, body: TypeName, session: Session = Depends(get_session)
) -> TypeList:
    with type_errors():
        return rename_type(session, type_id, body.name)


@router.post("/device-types/{type_id}/move")
def post_move_type(
    type_id: UUID, body: TypeMove, session: Session = Depends(get_session)
) -> TypeList:
    with type_errors():
        return move_type(session, type_id, body.direction)


@router.delete("/device-types/{type_id}")
def delete_device_type(type_id: UUID, session: Session = Depends(get_session)) -> TypeList:
    with type_errors():
        return delete_type(session, type_id)


@router.get("/review")
def get_review(session: Session = Depends(get_session)) -> ReviewList:
    return read_review(session)


@router.post("/review/keep")
def post_keep(body: KeepRequest, session: Session = Depends(get_session)) -> ReviewList:
    with device_errors():
        return keep_devices(session, body, datetime.now(UTC), "web")


@router.post("/devices/{device_id}/merge")
def post_merge(
    device_id: UUID, body: MergeRequest, session: Session = Depends(get_session)
) -> ReviewList:
    with device_errors():
        return merge_device(session, device_id, body.into_device_id, datetime.now(UTC), "web")


@router.post("/devices/{device_id}/not-recognized")
def post_not_recognized(device_id: UUID, session: Session = Depends(get_session)) -> ReviewList:
    with device_errors():
        return mark_not_recognized(session, device_id, datetime.now(UTC), "web")


# --- Activity and alerts (work order D) ------------------------------------------------------


@router.get("/activity")
def get_activity(
    activity_filter: ActivityFilter = Query("all", alias="kind"),
    device_id: UUID | None = Query(None, alias="device"),
    limit: int = Query(50, ge=1, le=PAGE_MAX),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> ActivityPage:
    with device_errors():
        return list_activity(session, activity_filter, device_id, limit, offset)


class UndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Where Chris pressed Undo: its Activity entry (web) or the change's message in chat.
    # Discord's Undo arrives over the Gateway, never through this route.
    source: Literal["web", "chat"] = "web"


@router.post("/activity/{activity_id}/undo")
def post_undo(
    activity_id: UUID,
    body: UndoRequest | None = None,
    session: Session = Depends(get_session),
) -> UndoResult:
    source = body.source if body is not None else "web"
    try:
        result = undo_change(session, activity_id, datetime.now(UTC), source)
    except UndoNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such change") from error
    except UndoUnavailable as error:
        raise HTTPException(status.HTTP_409_CONFLICT, error.reason) from error
    if source == "chat":
        record_undo_in_chat(session, result, datetime.now(UTC))
    return result


def get_notifier() -> Notifier:
    """The notification channel; tests override this with a stub at the HTTP boundary."""
    return default_notifier()


class TestAlertRead(AlertRead):
    """The test alert, with what happened in chat, in Discord and at ntfy (R18)."""

    results: SendTestResults


@router.post("/alerts/test", status_code=status.HTTP_201_CREATED)
def post_test_alert(
    session: Session = Depends(get_session),
    notifier: Notifier = Depends(get_notifier),
    discord: DiscordClient = Depends(get_discord_client),
) -> TestAlertRead:
    settings = read_settings(session).values
    alert, results = send_test_alert(session, settings, notifier, datetime.now(UTC), discord)
    return TestAlertRead(**alert_read(alert).model_dump(), results=results)


@router.get("/measures")
def get_measures(session: Session = Depends(get_session)) -> Measures:
    return read_measures(session, datetime.now(UTC))


@router.post("/alerts/{alert_id}/false-alarm")
def post_false_alarm(alert_id: UUID, session: Session = Depends(get_session)) -> AlertRead:
    try:
        return mark_false_alarm(session, alert_id, datetime.now(UTC), "web")
    except AlertNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such alert") from error
    except AlertNotSent as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This alert was not sent, so it cannot be a false alarm"
        ) from error


# --- Integrations and the DNS check (PRD-0003) -----------------------------------------------


@contextmanager
def integration_errors() -> Iterator[None]:
    try:
        yield
    except IntegrationInvalid as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except IntegrationNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such test") from error


def _with_secret[B: BaseModel](model: type[B], sent: object) -> B:
    """Check a body that holds a password here, not in FastAPI, whose 422 repeats what was
    sent (R4)."""
    try:
        return model.model_validate(sent)
    except ValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            error.errors(include_input=False, include_url=False, include_context=False),
        ) from None


@router.get("/integrations")
def get_integrations(session: Session = Depends(get_session)) -> IntegrationsRead:
    return read_integrations(session)


@router.put("/integrations/dns")
def put_dns(body: DnsSave, session: Session = Depends(get_session)) -> IntegrationsRead:
    return save_dns(session, body, datetime.now(UTC))


@router.put("/integrations/unifi")
def put_unifi(sent: Any = Body(), session: Session = Depends(get_session)) -> IntegrationsRead:
    body = _with_secret(UnifiSave, sent)
    with integration_errors():
        return save_unifi(session, body, datetime.now(UTC))


@router.put("/integrations/pihole")
def put_pihole(sent: Any = Body(), session: Session = Depends(get_session)) -> IntegrationsRead:
    body = _with_secret(PiholeSave, sent)
    with integration_errors():
        return save_pihole(session, body, datetime.now(UTC))


@router.post("/integrations/pihole/test", status_code=status.HTTP_202_ACCEPTED)
def post_pihole_test(sent: Any = Body(), session: Session = Depends(get_session)) -> TestRead:
    body = _with_secret(PiholeBody, sent)
    with integration_errors():
        return request_test(session, "pihole", body, datetime.now(UTC))


@router.put("/integrations/influxdb")
def put_influxdb(sent: Any = Body(), session: Session = Depends(get_session)) -> IntegrationsRead:
    body = _with_secret(InfluxSave, sent)
    with integration_errors():
        return save_influx(session, body, datetime.now(UTC))


@router.post("/integrations/influxdb/test", status_code=status.HTTP_202_ACCEPTED)
def post_influxdb_test(sent: Any = Body(), session: Session = Depends(get_session)) -> TestRead:
    body = _with_secret(InfluxBody, sent)
    with integration_errors():
        return request_test(session, "influxdb", body, datetime.now(UTC))


@router.put("/integrations/wan")
def put_wan(body: WanSave, session: Session = Depends(get_session)) -> IntegrationsRead:
    return save_wan(session, body, datetime.now(UTC))


@router.post("/integrations/wan/test", status_code=status.HTTP_202_ACCEPTED)
def post_wan_test(body: WanBody, session: Session = Depends(get_session)) -> TestRead:
    return request_test(session, "wan", body, datetime.now(UTC))


@router.put("/integrations/router")
def put_router(sent: Any = Body(), session: Session = Depends(get_session)) -> IntegrationsRead:
    body = _with_secret(RouterSave, sent)
    with integration_errors():
        return save_router(session, body, datetime.now(UTC))


@router.post("/integrations/router/test", status_code=status.HTTP_202_ACCEPTED)
def post_router_test(sent: Any = Body(), session: Session = Depends(get_session)) -> TestRead:
    body = _with_secret(RouterBody, sent)
    with integration_errors():
        return request_test(session, "router", body, datetime.now(UTC))


@router.get("/wan")
def get_wan(span: Span = "24h", session: Session = Depends(get_session)) -> WanPage:
    return read_wan_page(session, span, datetime.now(UTC))


@router.post("/wan/speed-test", status_code=status.HTTP_202_ACCEPTED)
def post_speed_test(session: Session = Depends(get_session)) -> WanPage:
    """Ask the monitor for a speed test now (PRD-0007 R5)."""
    now = datetime.now(UTC)
    if not request_speed_test(session, now):
        raise HTTPException(status.HTTP_409_CONFLICT, "The WAN module is off")
    return read_wan_page(session, "24h", now)


@router.get("/device-health")
def get_device_health(span: Span = "6h", session: Session = Depends(get_session)) -> HealthPage:
    return read_health_page(session, span, datetime.now(UTC))


@router.get("/pihole")
def get_pihole(session: Session = Depends(get_session)) -> PiholePage:
    return read_pihole_page(session)


@router.delete("/integrations/{key}")
def delete_integration(key: Key, session: Session = Depends(get_session)) -> IntegrationsRead:
    return remove_integration(session, key, datetime.now(UTC))


@router.post("/integrations/dns/test", status_code=status.HTTP_202_ACCEPTED)
def post_dns_test(body: DnsBody, session: Session = Depends(get_session)) -> TestRead:
    return request_test(session, "dns", body, datetime.now(UTC))


@router.post("/integrations/unifi/test", status_code=status.HTTP_202_ACCEPTED)
def post_unifi_test(sent: Any = Body(), session: Session = Depends(get_session)) -> TestRead:
    body = _with_secret(UnifiBody, sent)
    with integration_errors():
        return request_test(session, "unifi", body, datetime.now(UTC))


@router.get("/integrations/tests/{test_id}")
def get_integration_test(test_id: UUID, session: Session = Depends(get_session)) -> TestRead:
    with integration_errors():
        return read_test(session, test_id)


@router.post("/dns/mute")
def post_dns_mute(body: MuteRequest, session: Session = Depends(get_session)) -> DnsCard | None:
    now = datetime.now(UTC)
    try:
        mute_dns(session, body.minutes, now, "web")
    except DnsOff as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "The DNS check is off") from error
    return read_dns_card(session, now)
