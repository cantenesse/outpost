"""What the Pi-hole page shows (PRD-0005 R3 to R8): the latest figures, with addresses
matched to Outpost's devices as they are now."""

from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.network.checks import display_name
from app.network.integrations import read_integrations
from app.network.models import Address, Device, PiholeState


class Totals(BaseModel):
    lookups: int
    blocked: int
    percent_blocked: float
    unique_domains: int
    active_clients: int
    blocklist: int
    failed: int


class Step(BaseModel):
    at: datetime
    lookups: int
    blocked: int
    cached: int
    forwarded: int


class Client(BaseModel):
    ip: str
    lookups: int
    # Null when Outpost knows no device at the address.
    device_id: str | None = None
    name: str | None = None


class Domain(BaseModel):
    domain: str
    count: int


class Figures(BaseModel):
    totals: Totals
    history: list[Step]
    clients: list[Client]
    looked_up: list[Domain]
    blocked: list[Domain]


class PiholePage(BaseModel):
    enabled: bool
    # Pi-hole's own dashboard, from the saved address.
    admin_url: str | None = None
    # Whether the Device Health button shows (PRD-0006 R3).
    device_health: bool = False
    read_at: datetime | None = None
    # Why the latest read failed, and since when; the figures are then old.
    failing_since: datetime | None = None
    note: str | None = None
    figures: Figures | None = None


def _devices_at(session: Session, addresses: list[str]) -> dict[str, Device]:
    """The device last seen at each address."""
    rows = session.execute(
        select(Address.ip_address, Device)
        .join(Device, Device.id == Address.device_id)
        .order_by(Device.last_seen_at.asc().nulls_first())
    )
    wanted = set(addresses)
    return {str(ip): device for ip, device in rows if str(ip) in wanted}


def read_pihole_page(session: Session) -> PiholePage:
    integrations = read_integrations(session)
    integration = integrations.pihole
    if not integration.enabled:
        return PiholePage(enabled=False)
    state = session.get(PiholeState, True)
    figures = None
    if state is not None and state.figures is not None:
        figures = Figures.model_validate(state.figures)
        devices = _devices_at(session, [client.ip for client in figures.clients])
        for client in figures.clients:
            device = devices.get(client.ip)
            if device is not None:
                client.device_id, client.name = str(device.id), display_name(device)
    return PiholePage(
        enabled=True,
        device_health=integrations.influxdb.enabled,
        admin_url=f"{integration.config.url}/admin" if integration.config else None,
        read_at=state.read_at if state is not None else None,
        failing_since=integration.failing_since,
        note=integration.note,
        figures=figures,
    )
