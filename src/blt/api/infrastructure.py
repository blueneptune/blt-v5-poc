"""Infrastructure health (docs/infrastructure.md): servers checked through
their management controllers - Dell iDRAC 8, 9 and 10, over Redfish.

Each server is a Prefect block of type "blt iDRAC server" (address,
its own sign-in, and how its certificate is trusted), checked every 15
minutes by blt-infrastructure-check-servers on the worker that reaches it, which
posts what it found here. Two tables in `common`:

- `common.server` - one row per server: its latest health, problems,
  identity, the whole latest report, whether it uses the factory
  credentials, and an untrusted certificate waiting for approval.
- `common.server_check` - one row per check, for its history - and,
  with each check's draw, the power history.

Routes:

- `/v1/infrastructure/servers` (and `/{name}`) - for the Infrastructure page.
- `/v1/infrastructure/power` - what the fleet draws: over time, by
  server, by rack.
- `/v1/infrastructure/servers/{name}/checks` - the check flow posts here.
- `/v1/admin/infrastructure/...` - add, change, remove, check now, and
  trust a presented certificate.

A server's password never leaves its block: the admin routes take one,
and give back only whether it is set.
"""

# No `from __future__ import annotations`: see app.py - the routes are
# defined inside a function and name closure-local dependencies.

import hashlib
import re
import ssl
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator
from pydantic import Field as PydanticField
from sqlalchemy import Column, DateTime, ForeignKey, Text, UniqueConstraint, delete, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Session, SQLModel, col, select

from blt.queues import check_collector, queue_for
from blt.schemas import (
    ServerCheckIn,
    ServerHealth,
    ServerProblem,
    ServerTrust,
)

from .admin import BLOCK_NAME, FlowRunOut, run_out
from .docs import UNAUTHORIZED, not_found
from .prefect import PrefectApi, PrefectError
from .sources import SCHEMA

BLOCK_TYPE_SLUG = "blt-idrac-server"
CHECK_ONE = ("blt-infrastructure-check-servers", "by-hand")
HISTORY = 96  # checks shown on a server's page: a day at every 15 minutes
# Names the UI uses for pages beside the servers' (/infrastructure/power).
RESERVED = frozenset({"power"})


def _ts(*, nullable: bool = True) -> Any:
    return Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=nullable))


def _text() -> Any:
    return Field(default=None, sa_column=Column(Text, nullable=True))


class Server(SQLModel, table=True):
    __tablename__ = "server"
    __table_args__ = (
        UniqueConstraint("name", name="uq_common_server_name"),
        {"schema": SCHEMA},
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # The block's name: blt's name for the server.
    name: str
    kind: str = "idrac"
    address: str
    # pending: added, not checked yet; else CheckState.
    check_state: str = "pending"
    health: str | None = None
    storage_health: str | None = None
    critical_count: int = 0
    warning_count: int = 0
    problems: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSONB, nullable=False)
    )
    report: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB, nullable=True))
    manufacturer: str | None = None
    model: str | None = None
    service_tag: str | None = None
    serial_number: str | None = None
    host_name: str | None = None
    generation: str | None = None
    firmware: str | None = None
    power_state: str | None = None
    power_watts: float | None = None
    power_average_watts: float | None = None
    power_peak_watts: float | None = None
    power_capacity_watts: float | None = None
    room: str | None = _text()
    row: str | None = _text()
    rack: str | None = _text()
    rack_unit: int | None = None
    enclosure_count: int = 0
    default_credentials: bool = False
    trust: str = "none"
    pinned_sha256: str | None = None
    presented_certificate: str | None = _text()
    presented_sha256: str | None = None
    presented_subject: str | None = None
    presented_not_after: datetime | None = _ts()
    error: str | None = _text()
    checked_at: datetime | None = _ts()
    last_read_at: datetime | None = _ts()
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class ServerCheck(SQLModel, table=True):
    __tablename__ = "server_check"
    __table_args__ = {"schema": SCHEMA}

    server_id: uuid.UUID = Field(
        sa_column=Column(ForeignKey(f"{SCHEMA}.server.id", ondelete="CASCADE"), primary_key=True)
    )
    checked_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), primary_key=True, nullable=False)
    )
    check_state: str
    health: str | None = None
    storage_health: str | None = None
    critical_count: int = 0
    warning_count: int = 0
    error: str | None = _text()
    power_watts: float | None = None
    power_average_watts: float | None = None


# --- what the pages read --------------------------------------------------

Status = Literal["critical", "warning", "ok", "attention", "pending"]


class PresentedOut(BaseModel):
    """A certificate a server presented that is not trusted yet."""

    sha256: str = PydanticField(description="SHA-256 fingerprint, colon-separated hex.")
    subject: str | None = PydanticField(description="Its subject's common name.")
    not_after: datetime | None = PydanticField(description="When it expires.")


class ServerOut(BaseModel):
    """One server: its latest health, for the Infrastructure page."""

    name: str = PydanticField(description="blt's name for it.")
    kind: str = PydanticField(description="idrac.")
    address: str = PydanticField(description="Its management controller's address.")
    status: Status = PydanticField(
        description=(
            "One word for the page: critical or warning (its health, or any problem), ok, "
            "attention (the last check did not read it), pending (not checked yet)."
        )
    )
    check_state: str = PydanticField(
        description="pending, ok, untrusted, sign_in_failed, unreachable or error."
    )
    health: ServerHealth | None = PydanticField(description="The overall rollup.")
    storage_health: ServerHealth | None = PydanticField(description="Storage's.")
    critical_count: int = PydanticField(description="Critical problems at the last read.")
    warning_count: int = PydanticField(description="Warnings at the last read.")
    problems: list[ServerProblem] = PydanticField(description="Everything not OK, worst first.")
    model: str | None = PydanticField(description="e.g. PowerEdge R750.")
    service_tag: str | None = PydanticField(description="Dell's service tag.")
    serial_number: str | None = PydanticField(description="The serial number.")
    host_name: str | None = PydanticField(description="The OS host name, if the iDRAC knows it.")
    generation: str | None = PydanticField(description="iDRAC8, iDRAC9 or iDRAC10.")
    firmware: str | None = PydanticField(description="The iDRAC's firmware version.")
    power_state: str | None = PydanticField(description="On, Off, ...")
    power_watts: float | None = PydanticField(description="What it drew at the last read.")
    power_average_watts: float | None = PydanticField(
        description="Its iDRAC's average over its own window (iDRAC8, 9)."
    )
    power_peak_watts: float | None = PydanticField(description="The peak over that window.")
    power_capacity_watts: float | None = PydanticField(
        description="What its power supplies can deliver."
    )
    location: str | None = PydanticField(
        description="Where it is, in words: 'DC1 Hall 2, row 3, rack R12, U20'."
    )
    rack: str | None = PydanticField(description="Its rack, if its iDRAC was told.")
    enclosure_count: int = PydanticField(
        description="Storage enclosures (MD1400, ...) cabled to it."
    )
    default_credentials: bool = PydanticField(
        description="Signed in to with the factory credentials: change them."
    )
    trust: ServerTrust = PydanticField(
        description="How its certificate is trusted: pinned (approved), ca, or none yet."
    )
    pinned_sha256: str | None = PydanticField(description="The approved certificate's SHA-256.")
    presented: PresentedOut | None = PydanticField(
        description="A certificate it presented that is not trusted, waiting for approval."
    )
    error: str | None = PydanticField(description="Why the last check did not read it.")
    checked_at: datetime | None = PydanticField(description="The last check.")
    last_read_at: datetime | None = PydanticField(description="The last check that read it.")


class CheckOut(BaseModel):
    """One check of a server."""

    checked_at: datetime = PydanticField(description="When it ran.")
    check_state: str = PydanticField(
        description="ok, untrusted, sign_in_failed, unreachable or error."
    )
    health: ServerHealth | None = PydanticField(description="The overall rollup, when read.")
    storage_health: ServerHealth | None = PydanticField(description="Storage's, when read.")
    critical_count: int = PydanticField(description="Critical problems found.")
    warning_count: int = PydanticField(description="Warnings found.")
    error: str | None = PydanticField(description="Why it did not read the server.")
    power_watts: float | None = PydanticField(description="What it drew, when read.")


class ServerDetail(ServerOut):
    """One server, with its whole latest report and its recent checks."""

    report: dict[str, Any] | None = PydanticField(
        description="The latest health report (redfish_sdk.HealthReport): identity, "
        "location, subsystems, storage controllers with drives and volumes, power and "
        "cooling, power drawn, storage enclosures, active alerts, event log."
    )
    checks: list[CheckOut] = PydanticField(description="Recent checks, newest first.")


class PowerPoint(BaseModel):
    """The fleet's draw in one step of time."""

    at: datetime = PydanticField(description="The step's start.")
    watts: float = PydanticField(description="The sum of each server's average draw in the step.")
    servers: int = PydanticField(description="Servers read in the step.")


class ServerPowerOut(BaseModel):
    """One server's draw."""

    name: str = PydanticField(description="blt's name for it.")
    status: Status = PydanticField(description="As on the server list.")
    model: str | None = PydanticField(description="e.g. PowerEdge R750.")
    location: str | None = PydanticField(description="Where it is, in words.")
    room: str | None = PydanticField(description="Data centre and room.")
    row: str | None = PydanticField(description="Row or aisle.")
    rack: str | None = PydanticField(description="Rack.")
    rack_unit: int | None = PydanticField(description="Its lowest U.")
    watts: float | None = PydanticField(description="What it drew at its last read.")
    current: bool = PydanticField(
        description="Its last read is recent (the last hour): counted in the total now."
    )
    average_watts: float | None = PydanticField(description="Its average over the window.")
    peak_watts: float | None = PydanticField(description="The highest read in the window.")
    capacity_watts: float | None = PydanticField(description="What its power supplies can deliver.")
    energy_kwh: float | None = PydanticField(
        description="Energy over the window, from the checks that read it."
    )
    enclosure_count: int = PydanticField(description="Storage enclosures cabled to it.")


class RackPowerOut(BaseModel):
    """What one rack's servers draw now."""

    room: str | None = PydanticField(description="Data centre and room.")
    row: str | None = PydanticField(description="Row or aisle.")
    rack: str | None = PydanticField(description="The rack; null for servers not located.")
    watts: float = PydanticField(description="Its servers' draw now.")
    servers: list[str] = PydanticField(description="Its servers, top of the rack first.")


class PowerOut(BaseModel):
    """What the fleet draws: now, over a window, by server and by rack."""

    hours: int = PydanticField(description="The window.")
    step_minutes: int = PydanticField(description="The series' step.")
    total_watts: float = PydanticField(description="Every current server's draw now.")
    capacity_watts: float = PydanticField(
        description="What the current servers' power supplies can deliver."
    )
    servers_reporting: int = PydanticField(description="Servers counted in the total now.")
    servers_without: int = PydanticField(
        description="Servers with no recent draw: not read in the last hour, or not reporting."
    )
    energy_kwh: float = PydanticField(description="Energy over the window.")
    series: list[PowerPoint] = PydanticField(description="The fleet's draw over the window.")
    servers: list[ServerPowerOut] = PydanticField(description="Each server, highest draw first.")
    racks: list[RackPowerOut] = PydanticField(
        description="By rack, located ones by room, row and rack; then those not located."
    )


CURRENT = 60  # minutes: a draw older than this is not counted as now


def step_minutes(hours: int) -> int:
    """15 minutes (every check) up to two days, an hour up to two weeks,
    then six hours."""
    return 15 if hours <= 48 else 60 if hours <= 24 * 14 else 360


_SERIES = text(
    f"""
    WITH per AS (
        SELECT date_bin(make_interval(mins => :step), checked_at, TIMESTAMPTZ '2000-01-01')
               AS at, server_id, avg(power_watts) AS watts
        FROM {SCHEMA}.server_check
        WHERE checked_at >= :since AND power_watts IS NOT NULL
        GROUP BY 1, 2
    )
    SELECT at, sum(watts) AS watts, count(*) AS servers FROM per GROUP BY at ORDER BY at
    """
)
_PER_SERVER = text(
    f"""
    WITH per AS (
        SELECT date_bin(make_interval(mins => :step), checked_at, TIMESTAMPTZ '2000-01-01')
               AS at, server_id, avg(power_watts) AS watts, max(power_watts) AS peak
        FROM {SCHEMA}.server_check
        WHERE checked_at >= :since AND power_watts IS NOT NULL
        GROUP BY 1, 2
    )
    SELECT server_id, avg(watts) AS average, max(peak) AS peak, sum(watts) AS watt_steps
    FROM per GROUP BY server_id
    """
)


def power_overview(session: Session, hours: int, now: datetime) -> PowerOut:
    step = step_minutes(hours)
    since = now - timedelta(hours=hours)
    params = {"step": step, "since": since}
    series = [
        PowerPoint(at=r.at, watts=round(float(r.watts), 1), servers=r.servers)
        for r in session.connection().execute(_SERIES, params)
    ]
    window = {r.server_id: r for r in session.connection().execute(_PER_SERVER, params)}
    fresh = now - timedelta(minutes=CURRENT)
    outs = []
    for server in session.exec(select(Server)):
        w = window.get(server.id)
        current = (
            server.power_watts is not None
            and server.last_read_at is not None
            and server.last_read_at >= fresh
        )
        outs.append(
            ServerPowerOut(
                name=server.name,
                status=server_status(server),
                model=server.model,
                location=location_label(server),
                room=server.room,
                row=server.row,
                rack=server.rack,
                rack_unit=server.rack_unit,
                watts=server.power_watts,
                current=current,
                average_watts=round(float(w.average), 1) if w else None,
                peak_watts=float(w.peak) if w else None,
                capacity_watts=server.power_capacity_watts,
                energy_kwh=round(float(w.watt_steps) * step / 60 / 1000, 2) if w else None,
                enclosure_count=server.enclosure_count,
            )
        )
    outs.sort(key=lambda o: (-(o.watts or 0) if o.current else 1, o.name))
    now_ = [o for o in outs if o.current]
    racks: dict[tuple[str | None, str | None, str | None], list[ServerPowerOut]] = {}
    for o in now_:
        racks.setdefault((o.room, o.row, o.rack) if o.rack else (None, None, None), []).append(o)
    rack_outs = [
        RackPowerOut(
            room=room,
            row=row,
            rack=rack,
            watts=round(sum(o.watts or 0 for o in members), 1),
            servers=[o.name for o in sorted(members, key=lambda o: (-(o.rack_unit or 0), o.name))],
        )
        for (room, row, rack), members in racks.items()
    ]
    rack_outs.sort(key=lambda r: (r.rack is None, r.room or "", r.row or "", r.rack or ""))
    return PowerOut(
        hours=hours,
        step_minutes=step,
        total_watts=round(sum(o.watts or 0 for o in now_), 1),
        capacity_watts=round(sum(o.capacity_watts or 0 for o in now_), 1),
        servers_reporting=len(now_),
        servers_without=len(outs) - len(now_),
        energy_kwh=round(sum(o.energy_kwh or 0 for o in outs), 2),
        series=series,
        servers=outs,
        racks=rack_outs,
    )


def server_status(server: Server) -> Status:
    if server.check_state == "pending":
        return "pending"
    if server.health == "Critical" or server.critical_count:
        return "critical"
    if server.check_state != "ok":
        return "attention"
    if server.health == "Warning" or server.warning_count:
        return "warning"
    return "ok"


_RANK: dict[Status, int] = {"critical": 0, "attention": 1, "warning": 2, "pending": 3, "ok": 4}


def location_label(server: Server) -> str | None:
    parts = [
        server.room,
        f"row {server.row}" if server.row else None,
        f"rack {server.rack}" if server.rack else None,
        f"U{server.rack_unit}" if server.rack_unit is not None else None,
    ]
    found = [p for p in parts if p]
    return ", ".join(found) if found else None


def server_out(server: Server) -> ServerOut:
    presented = (
        PresentedOut(
            sha256=server.presented_sha256,
            subject=server.presented_subject,
            not_after=server.presented_not_after,
        )
        if server.presented_sha256
        else None
    )
    return ServerOut(
        name=server.name,
        kind=server.kind,
        address=server.address,
        status=server_status(server),
        check_state=server.check_state,
        health=server.health,  # type: ignore[arg-type]
        storage_health=server.storage_health,  # type: ignore[arg-type]
        critical_count=server.critical_count,
        warning_count=server.warning_count,
        problems=[ServerProblem.model_validate(p) for p in server.problems],
        model=server.model,
        service_tag=server.service_tag,
        serial_number=server.serial_number,
        host_name=server.host_name,
        generation=server.generation,
        firmware=server.firmware,
        power_state=server.power_state,
        power_watts=server.power_watts,
        power_average_watts=server.power_average_watts,
        power_peak_watts=server.power_peak_watts,
        power_capacity_watts=server.power_capacity_watts,
        location=location_label(server),
        rack=server.rack,
        enclosure_count=server.enclosure_count,
        default_credentials=server.default_credentials,
        trust=server.trust,  # type: ignore[arg-type]
        pinned_sha256=server.pinned_sha256,
        presented=presented,
        error=server.error,
        checked_at=server.checked_at,
        last_read_at=server.last_read_at,
    )


def record_check(session: Session, server: Server, body: ServerCheckIn) -> None:
    """Store one check: the server's latest state, and a history row.
    A check that did not read the server keeps the last report and
    identity, so the page still shows what was last known."""
    criticals = sum(p.severity == "Critical" for p in body.problems)
    warnings = sum(p.severity == "Warning" for p in body.problems)
    server.address = body.address
    server.check_state = body.check_state
    server.checked_at = body.checked_at
    server.error = body.error
    server.default_credentials = body.default_credentials
    server.trust = body.trust
    server.pinned_sha256 = body.pinned_sha256
    if body.presented is not None:
        server.presented_certificate = body.presented.pem
        server.presented_sha256 = body.presented.sha256
        server.presented_subject = body.presented.subject
        server.presented_not_after = body.presented.not_after
    elif body.check_state == "ok":
        server.presented_certificate = server.presented_sha256 = None
        server.presented_subject = server.presented_not_after = None
    if body.check_state == "ok":
        server.health = body.health
        server.storage_health = body.storage_health
        server.critical_count, server.warning_count = criticals, warnings
        server.problems = [p.model_dump() for p in body.problems]
        server.report = body.report
        server.last_read_at = body.checked_at
        if body.identity is not None:
            for key, value in body.identity.model_dump().items():
                setattr(server, key, value)
        power = body.power
        server.power_watts = power.watts if power else None
        server.power_average_watts = power.average_watts if power else None
        server.power_peak_watts = power.peak_watts if power else None
        server.power_capacity_watts = power.capacity_watts if power else None
        where = body.location
        server.room = where.room if where else None
        server.row = where.row if where else None
        server.rack = where.rack if where else None
        server.rack_unit = where.rack_unit if where else None
        server.enclosure_count = body.enclosure_count
    session.add(server)
    session.flush()
    if session.get(ServerCheck, (server.id, body.checked_at)) is None:
        session.add(
            ServerCheck(
                server_id=server.id,
                checked_at=body.checked_at,
                check_state=body.check_state,
                health=body.health,
                storage_health=body.storage_health,
                critical_count=criticals,
                warning_count=warnings,
                error=body.error,
                power_watts=body.power.watts if body.power else None,
                power_average_watts=body.power.average_watts if body.power else None,
            )
        )


def ensure_server(session: Session, name: str, address: str) -> Server:
    server = session.exec(select(Server).where(Server.name == name)).first()
    if server is None:
        server = Server(name=name, address=address)
        session.add(server)
        session.flush()
    return server


ServerName = Annotated[str, Path(description="blt's name for the server (its block's name).")]


def infrastructure_router(
    get_session: Callable[[], Iterator[Session]], require_api_key: Callable[..., None]
) -> APIRouter:
    """`/v1/infrastructure`: the servers' health, and the check flow's ingest."""
    SessionDep = Annotated[Session, Depends(get_session)]
    router = APIRouter(
        prefix="/infrastructure",
        tags=["infrastructure"],
        dependencies=[Depends(require_api_key)],
        responses=UNAUTHORIZED,
    )

    @router.get("/servers", summary="Every server, with its latest health")
    def list_servers(
        session: SessionDep,
        status_: Annotated[
            Status | None, Query(alias="status", description="Only servers in this state.")
        ] = None,
    ) -> list[ServerOut]:
        """Each server with its latest health and problems - worst
        first: critical, then those the last check could not read, then
        warning, not checked yet, OK."""
        outs = [server_out(s) for s in session.exec(select(Server))]
        if status_ is not None:
            outs = [o for o in outs if o.status == status_]
        return sorted(outs, key=lambda o: (_RANK[o.status], o.name))

    @router.get(
        "/servers/{server_name}",
        summary="One server: its latest report and recent checks",
        responses=not_found("server"),
    )
    def get_server(server_name: ServerName, session: SessionDep) -> ServerDetail:
        """The server as on the list, with the whole report its last
        successful check read - storage controllers with each drive and
        virtual disk, power supplies, fans, temperatures, active alerts and
        the event log - and its last day of checks."""
        server = session.exec(select(Server).where(Server.name == server_name)).first()
        if server is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No server {server_name!r}")
        checks = session.exec(
            select(ServerCheck)
            .where(ServerCheck.server_id == server.id)
            .order_by(col(ServerCheck.checked_at).desc())
            .limit(HISTORY)
        )
        return ServerDetail(
            **server_out(server).model_dump(),
            report=server.report,
            checks=[CheckOut.model_validate(c, from_attributes=True) for c in checks],
        )

    @router.get("/power", summary="What the fleet draws: over time, by server, by rack")
    def get_power(
        session: SessionDep,
        hours: Annotated[
            int, Query(ge=1, le=24 * 90, description="The window, in hours (up to 90 days).")
        ] = 24,
    ) -> PowerOut:
        """The total every server draws now (those read in the last
        hour), what their supplies can deliver, and over the window: the
        fleet's draw in steps (15 minutes up to two days, hourly up to
        two weeks, then six-hourly), each server's average, peak and
        energy, and what each rack draws now. A server's iDRAC that
        gives no reading is counted in `servers_without`."""
        return power_overview(session, hours, datetime.now(UTC))

    @router.post(
        "/servers/{server_name}/checks",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Record one check of a server (the check flow posts here)",
    )
    def post_check(server_name: ServerName, body: ServerCheckIn, session: SessionDep) -> None:
        """Stores the check: the server's latest state, and a history
        row (one per checked_at; posting the same check again changes
        nothing more). A server not known yet is added."""
        server = ensure_server(session, server_name, body.address)
        record_check(session, server, body)
        session.commit()

    return router


# --- administration -------------------------------------------------------


def _address(value: str) -> str:
    """https://host[:port], from a host name, an address or a URL."""
    value = value.strip().rstrip("/")
    if not value:
        raise ValueError("An address: a host name, an IP address, or https://host[:port].")
    if "://" not in value:
        value = f"https://{value}"
    url = urlsplit(value)
    if url.scheme != "https":
        raise ValueError("iDRACs are reached over https.")
    if not url.hostname or url.path not in ("", "/") or url.query:
        raise ValueError("An address only - no path: https://host[:port].")
    return f"https://{url.netloc}"


def _certificates(value: str | None) -> str | None:
    """None for none; else the PEM, checked to hold certificates."""
    if value is None or not value.strip():
        return None
    try:
        ssl.create_default_context(cadata=value)
    except (ssl.SSLError, ValueError) as error:
        raise ValueError(f"Not a PEM certificate: {error}") from error
    return value.strip() + "\n"


def sha256_of(pem: str | None) -> str | None:
    """The first certificate's SHA-256 fingerprint, colon-separated hex."""
    if not pem:
        return None
    match = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, re.S)
    if match is None:
        return None
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(match.group(0))).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def _same_fingerprint(a: str, b: str) -> bool:
    def norm(v: str) -> str:
        return v.replace(":", "").strip().upper()

    return norm(a) == norm(b)


class IdracIn(BaseModel):
    """A server to check, by its iDRAC. Its certificate: give the CA that
    issued it, or leave that empty and approve the certificate the first
    check finds (Infrastructure page)."""

    name: str = PydanticField(description="blt's name for it: lower case letters, digits, dashes.")
    address: str = PydanticField(description="The iDRAC: host name, IP, or https://host[:port].")
    username: str = PydanticField(description="An iDRAC user; read-only is enough.")
    password: SecretStr = PydanticField(description="That user's password. Stored in the block.")
    ca_certificate: str | None = PydanticField(
        default=None, description="The CA that issued the iDRAC's certificate, PEM. Optional."
    )
    collector: str | None = PydanticField(
        default=None, description="The remote collector that reaches it. Empty: blt's own worker."
    )
    collect: bool = PydanticField(default=True, description="Checked by the schedule.")

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "r750-db01",
                    "address": "idrac-r750-db01.example.com",
                    "username": "blt-monitor",
                    "password": "its-own-password",
                }
            ]
        }
    )

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not BLOCK_NAME.match(value):
            raise ValueError("Lower case letters, digits and dashes, starting with either.")
        if value in RESERVED:
            raise ValueError(f"{value!r} is a page of its own (/infrastructure/{value}).")
        return value

    @field_validator("address")
    @classmethod
    def _addr(cls, value: str) -> str:
        return _address(value)

    @field_validator("ca_certificate")
    @classmethod
    def _ca(cls, value: str | None) -> str | None:
        return _certificates(value)

    @field_validator("collector")
    @classmethod
    def _collector(cls, value: str | None) -> str | None:
        return check_collector(value)


class IdracPatch(BaseModel):
    """What to change; anything left out stays. An empty ca_certificate
    removes it, an empty collector means blt's own worker, and clear_pin
    forgets the approved certificate."""

    address: str | None = PydanticField(default=None, description="A new address.")
    username: str | None = PydanticField(default=None, description="A new iDRAC user.")
    password: SecretStr | None = PydanticField(default=None, description="A new password.")
    ca_certificate: str | None = PydanticField(
        default=None, description="A CA certificate (PEM); empty removes it."
    )
    collector: str | None = PydanticField(
        default=None, description="A remote collector; empty: blt's own worker."
    )
    collect: bool | None = PydanticField(default=None, description="Checked by the schedule.")
    clear_pin: bool = PydanticField(default=False, description="Forget the approved certificate.")

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"password": "the-new-one"}, {"collect": False}]}
    )

    @field_validator("address")
    @classmethod
    def _addr(cls, value: str | None) -> str | None:
        return None if value is None else _address(value)

    @field_validator("collector")
    @classmethod
    def _collector(cls, value: str | None) -> str | None:
        # "" (or "default"): blt's own worker; None: unchanged.
        return None if value is None else (check_collector(value) or "")


class IdracOut(BaseModel):
    """One server's block, without its password."""

    name: str = PydanticField(description="blt's name for the server.")
    address: str = PydanticField(description="https://host[:port] of its iDRAC.")
    username: str | None = PydanticField(description="The iDRAC user blt signs in as.")
    has_password: bool = PydanticField(description="A password is set.")
    trust: ServerTrust = PydanticField(
        description="pinned (an approved certificate), ca (a CA), or none yet."
    )
    pinned_sha256: str | None = PydanticField(description="The approved certificate's.")
    ca_sha256: str | None = PydanticField(description="The CA's.")
    collector: str | None = PydanticField(
        description="The remote collector that reaches it; none: blt's own worker."
    )
    collect: bool = PydanticField(description="Checked every 15 minutes.")
    updated: datetime | None = PydanticField(description="When the block last changed.")


class TrustIn(BaseModel):
    """Which certificate to trust: the one on record, by its fingerprint."""

    sha256: str = PydanticField(
        description="The fingerprint of the certificate the server presented, as shown: "
        "it must still be the one on record."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "sha256": "E9:75:57:6C:44:4D:9E:D0:AD:64:C7:62:AC:8A:1E:D0:"
                    "EF:73:20:9E:49:2F:B2:DE:EF:17:58:A8:AD:04:23:D7"
                }
            ]
        }
    )


class AddedOut(BaseModel):
    """A server's block, and the check started for it."""

    server: IdracOut = PydanticField(description="Its block, without its password.")
    run: FlowRunOut | None = PydanticField(description="Its first check, if it could start.")


def trust_of(data: dict[str, Any]) -> ServerTrust:
    if data.get("pinned_certificate"):
        return "pinned"
    if data.get("ca_certificate"):
        return "ca"
    return "none"


def idrac_out(document: dict[str, Any]) -> IdracOut:
    data = document.get("data") or {}
    return IdracOut(
        name=document["name"],
        address=data.get("address", ""),
        username=data.get("username"),
        has_password=bool(data.get("password")),
        trust=trust_of(data),
        pinned_sha256=sha256_of(data.get("pinned_certificate")),
        ca_sha256=sha256_of(data.get("ca_certificate")),
        collector=data.get("collector") or None,
        collect=data.get("collect", True) is not False,
        updated=document.get("updated"),
    )


def infrastructure_admin_router(
    get_session: Callable[[], Iterator[Session]],
    get_prefect: Callable[[], Iterator[PrefectApi]],
    require_api_key: Callable[..., None],
) -> APIRouter:
    """`/v1/admin/infrastructure`: the servers' blocks."""
    SessionDep = Annotated[Session, Depends(get_session)]
    PrefectDep = Annotated[PrefectApi, Depends(get_prefect)]
    router = APIRouter(
        prefix="/admin/infrastructure",
        tags=["admin"],
        dependencies=[Depends(require_api_key)],
        responses={
            **UNAUTHORIZED,
            503: {"description": "Prefect is not set up for the API, or cannot be reached"},
        },
    )

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except PrefectError as error:
            code = error.status or 503
            if code >= 500 or code in (401, 403):
                code = status.HTTP_503_SERVICE_UNAVAILABLE if error.status is None else 502
            raise HTTPException(code, str(error)) from error

    def find(prefect: PrefectApi, name: str) -> dict[str, Any]:
        document = guarded(lambda: prefect.block_document(BLOCK_TYPE_SLUG, name))
        if document is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No server {name!r}")
        return document  # type: ignore[no-any-return]

    def start_check(prefect: PrefectApi, name: str, data: dict[str, Any]) -> FlowRunOut | None:
        """Start a check now, on the worker that reaches it; None if the
        deployment is not there yet (the worker registers it)."""
        deployment = guarded(lambda: prefect.deployment_by_name(*CHECK_ONE))
        if deployment is None:
            return None
        run = guarded(
            lambda: prefect.create_flow_run(
                deployment["id"], {"servers": [name]}, f"idrac-{name}", queue_for(data)
            )
        )
        return run_out(
            run, {deployment["flow_id"]: CHECK_ONE[0]}, {str(deployment["id"]): CHECK_ONE[1]}
        )

    @router.get("/servers", summary="Every server's block")
    def list_blocks(prefect: PrefectDep) -> list[IdracOut]:
        """Each server's block - address, user, how its certificate is
        trusted - never its password."""
        documents = guarded(lambda: prefect.block_documents([BLOCK_TYPE_SLUG]))
        return sorted((idrac_out(d) for d in documents), key=lambda o: o.name)

    @router.post(
        "/servers",
        status_code=status.HTTP_201_CREATED,
        summary="Add a server",
        responses={409: {"description": "A server by that name exists"}},
    )
    def add_server(body: IdracIn, prefect: PrefectDep, session: SessionDep) -> AddedOut:
        """Saves the server's block and starts its first check. Without a
        CA, that check fetches the certificate the iDRAC presents (no
        sign-in is sent) for an admin to approve on the Infrastructure
        page; nothing is read until then."""
        if guarded(lambda: prefect.block_document(BLOCK_TYPE_SLUG, body.name)) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, f"A server {body.name!r} exists")
        data = {
            "address": body.address,
            "username": body.username,
            "password": body.password.get_secret_value(),
            "ca_certificate": body.ca_certificate,
            "pinned_certificate": None,
            "collector": body.collector,
            "collect": body.collect,
        }
        guarded(lambda: prefect.create_block(BLOCK_TYPE_SLUG, body.name, data))
        server = ensure_server(session, body.name, body.address)
        server.trust = trust_of(data)
        session.add(server)
        session.commit()
        return AddedOut(
            server=idrac_out(find(prefect, body.name)), run=start_check(prefect, body.name, data)
        )

    @router.patch("/servers/{server_name}", summary="Change a server's block")
    def change_server(
        server_name: ServerName, body: IdracPatch, prefect: PrefectDep, session: SessionDep
    ) -> IdracOut:
        """Changes only the fields given: a new password, address, CA,
        collector, or whether the schedule checks it. clear_pin forgets
        the approved certificate, so the next check offers the one the
        server presents for approval again."""
        document = find(prefect, server_name)
        changes: dict[str, Any] = {}
        for key in ("address", "username", "collect"):
            if (value := getattr(body, key)) is not None:
                changes[key] = value
        if body.password is not None:
            changes["password"] = body.password.get_secret_value()
        if body.collector is not None:
            changes["collector"] = body.collector or None
        if body.ca_certificate is not None:
            try:
                changes["ca_certificate"] = _certificates(body.ca_certificate)
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
        if body.clear_pin:
            changes["pinned_certificate"] = None
        if changes:
            guarded(lambda: prefect.update_block(document["id"], changes))
        document = find(prefect, server_name)
        server = ensure_server(
            session, server_name, (document.get("data") or {}).get("address", "")
        )
        server.address = (document.get("data") or {}).get("address", server.address)
        server.trust = trust_of(document.get("data") or {})
        session.add(server)
        session.commit()
        return idrac_out(document)

    @router.delete(
        "/servers/{server_name}",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Remove a server",
    )
    def remove_server(server_name: ServerName, prefect: PrefectDep, session: SessionDep) -> None:
        """Removes its block and its health history: it is no longer
        checked or shown."""
        document = find(prefect, server_name)
        guarded(lambda: prefect.delete_block(document["id"]))
        session.exec(delete(Server).where(col(Server.name) == server_name))  # type: ignore[call-overload]
        session.commit()

    @router.post(
        "/servers/{server_name}/check",
        status_code=status.HTTP_201_CREATED,
        summary="Check a server now",
        responses={409: {"description": "The check's deployment is not registered yet"}},
    )
    def check_server(server_name: ServerName, prefect: PrefectDep) -> FlowRunOut:
        """Starts blt-infrastructure-check-servers for this server, on the worker
        that reaches it. Its result shows on the Infrastructure page when
        the run ends, in a few seconds."""
        document = find(prefect, server_name)
        run = start_check(prefect, server_name, document.get("data") or {})
        if run is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Prefect has no blt-infrastructure-check-servers/by-hand deployment: the worker"
                " registers it when it starts.",
            )
        return run

    @router.post(
        "/servers/{server_name}/trust",
        summary="Trust the certificate a server presented",
        responses={409: {"description": "No such certificate on record, or it changed"}},
    )
    def trust_server(
        server_name: ServerName, body: TrustIn, prefect: PrefectDep, session: SessionDep
    ) -> AddedOut:
        """Pins the certificate the last check found, after you have
        compared its fingerprint with the iDRAC's own (iDRAC Settings ->
        Services -> Web Server -> SSL certificate, or the server's records).
        The fingerprint given must be the one on record, so what was
        compared is what is pinned. Then checks the server again."""
        document = find(prefect, server_name)
        server = session.exec(select(Server).where(Server.name == server_name)).first()
        if server is None or not server.presented_certificate or not server.presented_sha256:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{server_name} has no untrusted certificate on record"
            )
        if not _same_fingerprint(server.presented_sha256, body.sha256):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "That is not the fingerprint on record: the server may have presented another "
                "certificate since. Reload the page and compare again.",
            )
        guarded(
            lambda: prefect.update_block(
                document["id"],
                {"pinned_certificate": server.presented_certificate, "ca_certificate": None},
            )
        )
        server.trust = "pinned"
        server.pinned_sha256 = server.presented_sha256
        server.presented_certificate = server.presented_sha256 = None
        server.presented_subject = server.presented_not_after = None
        server.check_state = "pending" if server.last_read_at is None else server.check_state
        session.add(server)
        session.commit()
        document = find(prefect, server_name)
        return AddedOut(
            server=idrac_out(document),
            run=start_check(prefect, server_name, document.get("data") or {}),
        )

    return router
