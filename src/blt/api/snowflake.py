"""The Snowflake mirror's runs, as the mirror reports them, and where it
copies to (docs/snowflake.md).

Each run - the daily flow's, or `blt-snowflake mirror` by hand - posts
what it did when it ends: when, whether it went in, and a line per
table with the rows it copied and whether it read the table whole or
only what changed. common.mirror_run and common.mirror_run_table keep
them, so Administration -> Snowflake can show them without reaching
Snowflake. Like every blt table they are tracked (row_changed_at), so
they are mirrored too.

`GET /v1/admin/snowflake` reads the Prefect block the flow signs in
with - names only, never the key.
"""

# No `from __future__ import annotations`: see app.py - the routes are
# defined inside a function and name closure-local dependencies.

import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from pydantic import Field as PydanticField
from sqlalchemy import Column, DateTime, ForeignKey, Text
from sqlmodel import Field, Session, SQLModel, col, select

from .docs import UNAUTHORIZED
from .prefect import PrefectApi, PrefectError
from .sources import SCHEMA

BLOCK_TYPE_SLUG = "blt-snowflake-target"
DEFAULT_BLOCK = "default"
FLOW_NAME = "blt-snowflake-mirror"
ERROR_LENGTH = 2000

RunState = Literal["completed", "failed"]


class MirrorRun(SQLModel, table=True):
    __tablename__ = "mirror_run"
    __table_args__ = {"schema": SCHEMA}

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # The Prefect flow run it was, if a flow ran it.
    flow_run_id: uuid.UUID | None = None
    started_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    finished_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    state: str
    full: bool = False
    # Account, database.schema and user: no secrets.
    target: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    table_count: int = 0
    row_count: int = 0
    asset_count: int | None = None
    error: str | None = Field(default=None, sa_column=Column(Text, nullable=True))


class MirrorRunTable(SQLModel, table=True):
    __tablename__ = "mirror_run_table"
    __table_args__ = {"schema": SCHEMA}

    run_id: uuid.UUID = Field(
        sa_column=Column(
            ForeignKey(f"{SCHEMA}.mirror_run.id", ondelete="CASCADE"), primary_key=True
        )
    )
    # The Snowflake table, e.g. NETBACKUP_JOB.
    table_name: str = Field(primary_key=True)
    rows: int = 0
    # Rows changed since this were read; null: read whole.
    since: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


# --- what the mirror posts, and what the pages read -------------------------


class MirrorTableLine(BaseModel):
    """One table of a run."""

    table: str = PydanticField(description="The Snowflake table.", examples=["NETBACKUP_JOB"])
    rows: int = PydanticField(ge=0, description="Rows copied into it.")
    since: datetime | None = PydanticField(
        default=None,
        description="Rows written since this were read (the last run's watermark less an "
        "hour); null: the table was read whole.",
    )


class MirrorRunIn(BaseModel):
    """One mirror run, as it ended."""

    flow_run_id: uuid.UUID | None = PydanticField(
        default=None, description="The Prefect flow run, if a flow ran it."
    )
    started_at: datetime = PydanticField(description="When it started.")
    finished_at: datetime = PydanticField(description="When it ended.")
    state: RunState = PydanticField(description="completed, or failed.")
    full: bool = PydanticField(default=False, description="Asked to read every table whole.")
    target: str | None = PydanticField(
        default=None,
        description="Where it copied to: account, database.schema and user.",
        examples=["myorg-myaccount ANALYTICS.BLT (BLT_MIRROR)"],
    )
    tables: list[MirrorTableLine] = PydanticField(
        default_factory=list,
        description="The tables it copied: a failed run's, up to where it stopped.",
    )
    asset_count: int | None = PydanticField(
        default=None, ge=0, description="Assets copied into ASSET; null if it did not get there."
    )
    error: str | None = PydanticField(default=None, description="Why it failed.")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "flow_run_id": "6c1f8a8e-1f43-4f0e-9a51-1f2f0c0b9d11",
                    "started_at": "2026-12-17T06:30:02Z",
                    "finished_at": "2026-12-17T06:31:40Z",
                    "state": "completed",
                    "full": False,
                    "target": "myorg-myaccount ANALYTICS.BLT (BLT_MIRROR)",
                    "tables": [
                        {
                            "table": "NETBACKUP_JOB",
                            "rows": 1520,
                            "since": "2026-12-16T05:30:41Z",
                        },
                        {"table": "NETBACKUP_SLP", "rows": 12, "since": None},
                    ],
                    "asset_count": 2210,
                    "error": None,
                }
            ]
        }
    }


class MirrorRunOut(MirrorRunIn):
    """One mirror run, with its totals."""

    id: uuid.UUID = PydanticField(description="blt's id for the run.")
    tables: list[MirrorTableLine] = PydanticField(
        description="The tables it copied, most rows first: a failed run's, up to where it stopped."
    )
    table_count: int = PydanticField(description="Tables copied.")
    row_count: int = PydanticField(description="Rows copied, all tables together.")

    model_config = {"json_schema_extra": None}


class SnowflakeTargetOut(BaseModel):
    """Where the mirror copies to: the Prefect block's names, never its key."""

    configured: bool = PydanticField(
        description="False: no block yet, so scheduled runs do nothing (deploy/snowflake.sh setup)."
    )
    block: str = PydanticField(description="The block's name.", examples=[DEFAULT_BLOCK])
    account: str | None = PydanticField(
        default=None, description="The account identifier.", examples=["myorg-myaccount"]
    )
    user: str | None = PydanticField(
        default=None, description="The user it signs in as.", examples=["BLT_MIRROR"]
    )
    role: str | None = PydanticField(default=None, description="The role it uses, if set.")
    warehouse: str | None = PydanticField(
        default=None, description="The warehouse the loads run on.", examples=["COMPUTE_WH"]
    )
    database: str | None = PydanticField(
        default=None, description="The database the tables go in.", examples=["ANALYTICS"]
    )
    schema_: str | None = PydanticField(
        default=None, alias="schema", description="The schema the tables go in.", examples=["BLT"]
    )
    table_prefix: str | None = PydanticField(default=None, description="Put before every table.")

    model_config = {"populate_by_name": True}


def _text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) and value else None


def target_out(document: dict[str, Any] | None, name: str = DEFAULT_BLOCK) -> SnowflakeTargetOut:
    if document is None:
        return SnowflakeTargetOut(configured=False, block=name)
    data = document.get("data") or {}
    return SnowflakeTargetOut(
        configured=True,
        block=name,
        account=_text(data, "account"),
        user=_text(data, "user"),
        role=_text(data, "role"),
        warehouse=_text(data, "warehouse"),
        database=_text(data, "database"),
        schema_=_text(data, "target_schema"),
        table_prefix=_text(data, "table_prefix"),
    )


def record_run(session: Session, body: MirrorRunIn) -> MirrorRunOut:
    error = body.error[:ERROR_LENGTH] if body.error else None
    run = MirrorRun(
        flow_run_id=body.flow_run_id,
        started_at=body.started_at,
        finished_at=body.finished_at,
        state=body.state,
        full=body.full,
        target=body.target,
        table_count=len(body.tables),
        row_count=sum(t.rows for t in body.tables),
        asset_count=body.asset_count,
        error=error,
    )
    session.add(run)
    session.flush()
    for line in body.tables:
        session.add(
            MirrorRunTable(run_id=run.id, table_name=line.table, rows=line.rows, since=line.since)
        )
    session.commit()
    return run_out(run, body.tables)


def run_out(run: MirrorRun, tables: list[MirrorTableLine]) -> MirrorRunOut:
    return MirrorRunOut(
        id=run.id,
        flow_run_id=run.flow_run_id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        state=run.state,  # type: ignore[arg-type]
        full=run.full,
        target=run.target,
        tables=tables,
        asset_count=run.asset_count,
        error=run.error,
        table_count=run.table_count,
        row_count=run.row_count,
    )


def list_runs(session: Session, limit: int) -> list[MirrorRunOut]:
    runs = list(
        session.exec(select(MirrorRun).order_by(col(MirrorRun.started_at).desc()).limit(limit))
    )
    lines: dict[uuid.UUID, list[MirrorTableLine]] = {r.id: [] for r in runs}
    if runs:
        for t in session.exec(
            select(MirrorRunTable)
            .where(col(MirrorRunTable.run_id).in_(list(lines)))
            .order_by(col(MirrorRunTable.rows).desc(), col(MirrorRunTable.table_name))
        ):
            lines[t.run_id].append(MirrorTableLine(table=t.table_name, rows=t.rows, since=t.since))
    return [run_out(r, lines[r.id]) for r in runs]


def snowflake_router(
    get_session: Callable[[], Iterator[Session]], require_api_key: Callable[..., None]
) -> APIRouter:
    """`/v1/snowflake`: the mirror's runs."""
    SessionDep = Annotated[Session, Depends(get_session)]
    router = APIRouter(
        prefix="/snowflake",
        tags=["snowflake"],
        dependencies=[Depends(require_api_key)],
        responses=UNAUTHORIZED,
    )

    @router.get("/runs", summary="The mirror's latest runs, each table's line")
    def get_runs(
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=100, description="How many runs.")] = 20,
    ) -> list[MirrorRunOut]:
        """Newest first. Each run's tables most rows first: what it
        copied, and whether it read the table whole or only what changed."""
        return list_runs(session, limit)

    @router.post(
        "/runs",
        status_code=status.HTTP_201_CREATED,
        summary="Record a mirror run (the mirror posts here as it ends)",
    )
    def post_run(body: MirrorRunIn, session: SessionDep) -> MirrorRunOut:
        """Stores the run and a line for each table it copied."""
        if body.finished_at < body.started_at:
            raise HTTPException(422, "finished_at is before started_at.")
        return record_run(session, body)

    return router


def snowflake_admin_router(
    get_prefect: Callable[[], Iterator[PrefectApi]], require_api_key: Callable[..., None]
) -> APIRouter:
    """`/v1/admin/snowflake`: where the mirror copies to."""
    PrefectDep = Annotated[PrefectApi, Depends(get_prefect)]
    router = APIRouter(
        prefix="/admin/snowflake",
        tags=["admin"],
        dependencies=[Depends(require_api_key)],
        responses={
            **UNAUTHORIZED,
            503: {"description": "Prefect is not set up for the API, or cannot be reached"},
        },
    )

    @router.get("", summary="Where the Snowflake mirror copies to")
    def get_target(prefect: PrefectDep) -> SnowflakeTargetOut:
        """The "blt Snowflake target" block named default: account,
        user, role, warehouse, database and schema - never the key.
        `configured` is false until `deploy/snowflake.sh setup` saves it."""
        try:
            document = prefect.block_document(BLOCK_TYPE_SLUG, DEFAULT_BLOCK)
        except PrefectError as error:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
        return target_out(document)

    return router
