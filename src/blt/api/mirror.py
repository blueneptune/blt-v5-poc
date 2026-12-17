"""Every table, read out as rows changed since a time: what copies blt's
database elsewhere (the Snowflake mirror, docs/snowflake.md) reads.

The tables are the common, commvault, rubrik and netbackup schemas', as
the database lists them, so a table a later migration adds is here with
no change. Each row is the table's own columns as JSON (`to_jsonb`), and
`row_changed_at` (migration b5d1e8f3a7c4) says when the database last
wrote it. Pages go in (row_changed_at, primary key) order with an
opaque cursor, so a reader resumes exactly where a page ended.

Read-only, behind the API key like the rest.
"""

# No `from __future__ import annotations`: see app.py - the routes are
# defined inside a function and name closure-local dependencies.

import base64
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import Path as PathParam
from pydantic import BaseModel
from pydantic import Field as PydanticField
from sqlalchemy import text
from sqlmodel import Session

from .docs import UNAUTHORIZED

SCHEMAS = ("common", "commvault", "rubrik", "netbackup")
CHANGED = "row_changed_at"

# Tables whose rows blt deletes: copied whole every time, since a copy
# of what changed never shows what went (an SLP batch replaces them all).
FULL = {("netbackup", "slp")}

_COLUMNS = text("""
    SELECT c.table_schema, c.table_name, c.column_name, c.udt_name
    FROM information_schema.columns c
    JOIN information_schema.tables t USING (table_schema, table_name)
    WHERE c.table_schema = ANY(:schemas) AND t.table_type = 'BASE TABLE'
      AND c.table_name <> 'alembic_version'
    ORDER BY c.table_schema, c.table_name, c.ordinal_position
""")

_KEYS = text("""
    SELECT tc.table_schema, tc.table_name, k.column_name
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage k
      USING (constraint_schema, constraint_name, table_schema, table_name)
    WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = ANY(:schemas)
    ORDER BY tc.table_schema, tc.table_name, k.ordinal_position
""")


class MirrorColumn(BaseModel):
    """One column of a table."""

    name: str = PydanticField(description="Its name.", examples=["job_id"])
    type: str = PydanticField(
        description="Postgres's name for its type (udt_name): int8, varchar, timestamptz, "
        "jsonb, uuid, bool, float8; a leading _ is an array of it.",
        examples=["int8"],
    )


class MirrorTable(BaseModel):
    """A table that can be read out."""

    schema_: str = PydanticField(alias="schema", description="Its schema.", examples=["netbackup"])
    table: str = PydanticField(description="Its name.", examples=["job"])
    primary_key: list[str] = PydanticField(
        description="The columns that tell its rows apart.", examples=[["primary_id", "job_id"]]
    )
    columns: list[MirrorColumn] = PydanticField(description="Every column, in table order.")
    full: bool = PydanticField(
        description="Rows are deleted from it, so copy it whole each time: rows changed "
        "since a time never show what went."
    )

    model_config = {"populate_by_name": True}


class MirrorPage(BaseModel):
    """A page of a table's rows, oldest change first."""

    rows: list[dict[str, Any]] = PydanticField(
        description="The rows, each its columns by name, as Postgres turns them into JSON "
        "(timestamps ISO 8601 with offset, jsonb as itself)."
    )
    next_cursor: str | None = PydanticField(
        description="Pass as `cursor` for the next page; null on the last."
    )
    read_at: datetime = PydanticField(description="When this page was read.")


def tables(session: Session) -> dict[tuple[str, str], MirrorTable]:
    """Every table in the schemas, by (schema, table)."""
    columns: dict[tuple[str, str], list[MirrorColumn]] = {}
    for r in session.execute(_COLUMNS, {"schemas": list(SCHEMAS)}):
        columns.setdefault((r[0], r[1]), []).append(MirrorColumn(name=r[2], type=r[3]))
    keys: dict[tuple[str, str], list[str]] = {}
    for r in session.execute(_KEYS, {"schemas": list(SCHEMAS)}):
        keys.setdefault((r[0], r[1]), []).append(r[2])
    return {
        key: MirrorTable(
            schema_=key[0],
            table=key[1],
            primary_key=keys.get(key, []),
            columns=cols,
            full=key in FULL,
        )
        for key, cols in columns.items()
    }


def not_in_models(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    """Alembic's include_object: leave out row_changed_at and its index.
    Postgres keeps them (migration b5d1e8f3a7c4), on every table; the
    models never write them, so they do not declare them."""
    if type_ == "column" and name == CHANGED:
        return False
    if type_ == "index" and name is not None and name.endswith(f"_{CHANGED}"):
        return False
    return True


def _encode(values: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values).encode()).decode()


def _decode(cursor: str, size: int) -> list[Any]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except ValueError as e:
        raise HTTPException(422, "That cursor is not one this API gave out.") from e
    if not isinstance(values, list) or len(values) != size:
        raise HTTPException(422, "That cursor is not one this API gave out.")
    return values


def page(
    session: Session,
    table: MirrorTable,
    changed_since: datetime | None,
    cursor: str | None,
    limit: int,
) -> MirrorPage:
    """One page of the table's rows, in (row_changed_at, primary key)
    order. Identifiers come from the database's own catalog, never from
    the caller, so quoting them is enough."""
    types = {c.name: c.type for c in table.columns}
    order = [CHANGED, *table.primary_key]
    if CHANGED not in types or not table.primary_key:
        raise HTTPException(409, f"{table.schema_}.{table.table} cannot be read out in order.")
    quoted = [f't."{c}"' for c in order]
    where: list[str] = []
    params: dict[str, Any] = {"limit": limit}
    if changed_since is not None and not table.full:
        where.append(f't."{CHANGED}" >= :since')
        params["since"] = changed_since
    if cursor is not None:
        values = _decode(cursor, len(order))
        casts = []
        for i, (name, value) in enumerate(zip(order, values, strict=True)):
            params[f"c{i}"] = None if value is None else str(value)
            casts.append(f'CAST(:c{i} AS "{types[name]}")')
        where.append(f"({', '.join(quoted)}) > ({', '.join(casts)})")
    sql = (
        f'SELECT to_jsonb(t) AS row FROM "{table.schema_}"."{table.table}" t'
        + (f" WHERE {' AND '.join(where)}" if where else "")
        + f" ORDER BY {', '.join(quoted)} LIMIT :limit"
    )
    rows = [r[0] for r in session.execute(text(sql), params)]
    next_cursor = _encode([rows[-1][c] for c in order]) if len(rows) == limit else None
    return MirrorPage(rows=rows, next_cursor=next_cursor, read_at=datetime.now(UTC))


def mirror_router(
    get_session: Callable[[], Iterator[Session]], require_api_key: Callable[..., None]
) -> APIRouter:
    SessionDep = Annotated[Session, Depends(get_session)]
    router = APIRouter(
        prefix="/mirror",
        tags=["mirror"],
        dependencies=[Depends(require_api_key)],
        responses=UNAUTHORIZED,
    )

    @router.get("/tables", summary="Every table that can be read out")
    def list_tables(session: SessionDep) -> list[MirrorTable]:
        """The common, commvault, rubrik and netbackup schemas' tables,
        each with its columns and primary key."""
        return sorted(tables(session).values(), key=lambda t: (t.schema_, t.table))

    @router.get(
        "/tables/{schema}/{table}/rows",
        summary="A table's rows, changed since a time",
        responses={404: {"description": "No such table."}},
    )
    def list_rows(
        session: SessionDep,
        schema: Annotated[
            str,
            PathParam(
                description="The table's schema, as `/tables` lists it.", examples=["netbackup"]
            ),
        ],
        table: Annotated[
            str, PathParam(description="The table, as `/tables` lists it.", examples=["job"])
        ],
        changed_since: Annotated[
            datetime | None,
            Query(description="Only rows written at or after this; ignored for `full` tables."),
        ] = None,
        cursor: Annotated[str | None, Query(description="The last page's `next_cursor`.")] = None,
        limit: Annotated[int, Query(ge=1, le=10000, description="Page size.")] = 2000,
    ) -> MirrorPage:
        """Oldest change first. Read on with `next_cursor` until it is
        null. A row written again while a reader pages moves to the end,
        so it is read again there, never missed."""
        found = tables(session).get((schema, table))
        if found is None:
            raise HTTPException(404, f"There is no table {schema}.{table} to read out.")
        return page(session, found, changed_since, cursor, limit)

    return router
