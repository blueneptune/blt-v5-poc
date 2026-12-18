"""Administration -> Versions: what blt runs, part by part.

- the API itself: blt's release, Python, the packages in its image, the
  database's migration and Postgres' version;
- the Prefect server's version;
- blt's own worker and every machine running a remote collector, as each
  reported itself when it last started (blt.versions) - a Windows
  collector left on an older release shows up here.
"""

# No `from __future__ import annotations`: see app.py.

import platform
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlmodel import Session

from blt import versions

from .docs import UNAUTHORIZED, VERSION
from .prefect import PrefectApi, PrefectError


class ApiVersions(BaseModel):
    """blt's API and the database it keeps."""

    blt: str = Field(description="blt's release, as tagged (2026.12.18).")
    python: str = Field(description="The API's Python.")
    packages: dict[str, str] = Field(
        description="The packages in the API's image that matter, with their versions."
    )
    postgres: str | None = Field(description="Postgres' version; null if it could not be read.")
    migration: str | None = Field(
        description="The database's migration (alembic revision); null if it could not be read."
    )


class PrefectVersions(BaseModel):
    """The Prefect server the API talks to."""

    configured: bool = Field(description="False when the API has no Prefect (BLT_PREFECT_API_URL).")
    version: str | None = Field(description="The Prefect server's version; null if unknown.")
    error: str | None = Field(description="Why the server or the reports could not be read.")


class MachineVersions(BaseModel):
    """What one machine runs, as it said when its worker last started."""

    key: str = Field(description="The Prefect variable it reports in.")
    role: Literal["worker", "collector"] = Field(
        description="worker: blt's own; collector: a remote collector."
    )
    name: str = Field(description="blt for blt's own worker, else the collector's name.")
    host: str = Field(description="The machine's short host name.")
    platform: str = Field(description="Operating system and its release.")
    python: str = Field(description="The worker's Python.")
    packages: dict[str, str] = Field(
        description="blt, Prefect and the SDKs it has installed, with their versions."
    )
    reported_at: datetime = Field(description="When its worker last started and said so.")


class VersionsOut(BaseModel):
    """Every part of blt and the versions it runs."""

    api: ApiVersions = Field(description="blt's API and its database.")
    prefect: PrefectVersions = Field(description="The Prefect server.")
    machines: list[MachineVersions] = Field(
        description="blt's own worker first, then each collector's machines by name and host."
    )


def _scalar(session: Session, sql: str) -> str | None:
    try:
        value = session.execute(text(sql)).scalar()
    except Exception:  # noqa: BLE001 - a page of versions, not a reason to fail
        session.rollback()
        return None
    return None if value is None else str(value)


def api_versions(session: Session) -> ApiVersions:
    return ApiVersions(
        blt=versions.release_name(VERSION),
        python=platform.python_version(),
        packages=versions.installed(versions.API_PACKAGES),
        postgres=_scalar(session, "SHOW server_version"),
        migration=_scalar(session, "SELECT version_num FROM alembic_version"),
    )


def machines_from(variables: list[dict[str, Any]]) -> list[MachineVersions]:
    """The reports among these variables; one that does not read (an
    older or hand-made variable) is left out."""
    found: list[MachineVersions] = []
    for variable in variables:
        value = variable.get("value")
        if not isinstance(value, dict):
            continue
        try:
            found.append(MachineVersions.model_validate({**value, "key": variable.get("name", "")}))
        except ValidationError:
            continue
    found.sort(key=lambda m: (m.role != "worker", m.name, m.host))
    return found


def prefect_versions(prefect: PrefectApi | None) -> tuple[PrefectVersions, list[MachineVersions]]:
    if prefect is None:
        return PrefectVersions(configured=False, version=None, error=None), []
    try:
        version = prefect.version()
        machines = machines_from(prefect.variables_tagged(versions.TAG))
    except PrefectError as error:
        return PrefectVersions(configured=True, version=None, error=str(error)), []
    return PrefectVersions(configured=True, version=version, error=None), machines


def versions_router(
    get_session: Callable[..., Any],
    prefect: Callable[[], PrefectApi | None],
    require_api_key: Callable[..., None],
) -> APIRouter:
    """`/v1/admin/versions`."""
    SessionDep = Annotated[Session, Depends(get_session)]
    router = APIRouter(
        prefix="/admin/versions",
        tags=["admin"],
        dependencies=[Depends(require_api_key)],
        responses=UNAUTHORIZED,
    )

    @router.get("", summary="Which versions each part of blt runs")
    def get_versions(session: SessionDep) -> VersionsOut:
        """blt's release and packages in the API, Postgres and the
        database's migration, the Prefect server, and what blt's worker
        and each remote collector's machine run - as each said when its
        worker last started. Answers without Prefect too: `prefect` then
        says why, and `machines` is empty."""
        server, machines = prefect_versions(prefect())
        return VersionsOut(api=api_versions(session), prefect=server, machines=machines)

    return router
