"""One mirror run: every blt table, then the assets, into Snowflake.

blt's data is read through its API (/v1/mirror, /v1/assets) like every
other reader, never from Postgres directly. For each table:

- the rows written since the table's watermark, less an hour's overlap,
  are merged in on the primary key: a row read twice is merged twice, to
  the same result, so the overlap costs a little and loses nothing (a
  transaction that commits late can carry a row_changed_at from before
  the last run's read);
- the first run for a table, a `full` run, and tables blt deletes rows
  from (the API says which) are read and loaded whole;
- the watermark - the newest row_changed_at loaded - is kept in
  BLT_MIRROR_STATE in the same schema, and moves only after a load went
  in, so a failed run is simply read again next time.

Then the assets as /v1/assets gives them, verdicts included: ASSET holds
them as they stand now, ASSET_DAILY one row per asset per day.

`run` does all that and tells blt how it went (POST /v1/snowflake/runs),
a line per table, failed or not, for Administration -> Snowflake.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from .load import Table, ident, load

OVERLAP = timedelta(hours=1)
ERROR_LENGTH = 2000
STATE = "BLT_MIRROR_STATE"
PAGE = 5000

# /v1/assets' fields and their Postgres types, for the asset tables.
ASSET_COLUMNS = {
    "id": "varchar",
    "source_type": "varchar",
    "source_name": "varchar",
    "kind": "varchar",
    "source_kind": "varchar",
    "name": "varchar",
    "location": "varchar",
    "app_type": "varchar",
    "plan": "varchar",
    "protection": "varchar",
    "verdict": "varchar",
    "deactivated_policies": "_varchar",
    "last_backup_at": "timestamptz",
    "present": "bool",
    "first_seen_at": "timestamptz",
    "last_seen_at": "timestamptz",
}

Log = Callable[[str], None]


class BltApi:
    """The parts of blt's API a mirror reads."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    @classmethod
    def connect(cls, url: str, key: str) -> BltApi:
        return cls(httpx.Client(base_url=url, headers={"X-API-Key": key}, timeout=300))

    def _get(self, path: str, **params: Any) -> httpx.Response:
        response = self._client.get(path, params={k: v for k, v in params.items() if v is not None})
        response.raise_for_status()
        return response

    def tables(self) -> list[dict[str, Any]]:
        return self._get("/v1/mirror/tables").json()

    def rows(self, schema: str, table: str, since: datetime | None) -> Iterator[dict[str, Any]]:
        cursor = None
        path = f"/v1/mirror/tables/{schema}/{table}/rows"
        while True:
            page = self._get(
                path,
                changed_since=since.isoformat() if since else None,
                cursor=cursor,
                limit=PAGE,
            ).json()
            yield from page["rows"]
            cursor = page["next_cursor"]
            if cursor is None:
                return

    def post_run(self, report: dict[str, Any]) -> None:
        response = self._client.post("/v1/snowflake/runs", json=report)
        response.raise_for_status()

    def assets(self) -> Iterator[dict[str, Any]]:
        offset = 0
        while True:
            page = self._get("/v1/assets", limit=PAGE, offset=offset).json()
            yield from page
            if len(page) < PAGE:
                return
            offset += PAGE


@dataclass
class TableResult:
    name: str
    rows: int
    since: datetime | None


def _table(meta: dict[str, Any], prefix: str) -> Table:
    return Table(
        name=f"{prefix}{meta['schema']}_{meta['table']}",
        columns={c["name"]: c["type"] for c in meta["columns"]},
        primary_key=meta["primary_key"],
        full=meta["full"],
    )


def _ensure_state(cursor: Any) -> dict[str, datetime]:
    cursor.execute(
        f"CREATE TABLE IF NOT EXISTS {STATE} (TABLE_NAME VARCHAR PRIMARY KEY, "
        "WATERMARK TIMESTAMP_TZ, ROWS_LAST_RUN NUMBER(38,0), MIRRORED_AT TIMESTAMP_TZ)"
    )
    cursor.execute(f"SELECT TABLE_NAME, WATERMARK FROM {STATE}")
    return {name: mark for name, mark in cursor.fetchall() if mark is not None}


def _save_state(cursor: Any, name: str, watermark: datetime | None, rows: int) -> None:
    cursor.execute(
        f"MERGE INTO {STATE} T USING (SELECT %s AS TABLE_NAME, %s::TIMESTAMP_TZ AS WATERMARK, "
        "%s AS ROWS_LAST_RUN, CURRENT_TIMESTAMP() AS MIRRORED_AT) S "
        "ON T.TABLE_NAME = S.TABLE_NAME WHEN MATCHED THEN UPDATE SET "
        "T.WATERMARK = S.WATERMARK, T.ROWS_LAST_RUN = S.ROWS_LAST_RUN, "
        "T.MIRRORED_AT = S.MIRRORED_AT "
        "WHEN NOT MATCHED THEN INSERT (TABLE_NAME, WATERMARK, ROWS_LAST_RUN, MIRRORED_AT) "
        "VALUES (S.TABLE_NAME, S.WATERMARK, S.ROWS_LAST_RUN, S.MIRRORED_AT)",
        (name, watermark.isoformat() if watermark else None, rows),
    )


def mirror_tables(
    cursor: Any,
    api: BltApi,
    *,
    prefix: str = "",
    full: bool = False,
    log: Log = print,
    results: list[TableResult] | None = None,
) -> list[TableResult]:
    """Every table blt's API lists, each from its watermark. Each table
    done goes on `results` as it is, so a run that fails part way still
    says what it copied."""
    marks = _ensure_state(cursor)
    results = [] if results is None else results
    for meta in api.tables():
        table = _table(meta, prefix)
        mark = None if full or table.full else marks.get(table.target)
        since = mark - OVERLAP if mark else None
        newest: list[datetime | None] = [mark]

        def seen(row: dict[str, Any], newest: list[datetime | None] = newest) -> None:
            at = datetime.fromisoformat(row["row_changed_at"])
            if newest[0] is None or at > newest[0]:
                newest[0] = at

        rows = load(cursor, table, api.rows(meta["schema"], meta["table"], since), seen)
        _save_state(cursor, table.target, newest[0], rows)
        how = "whole" if since is None else f"changed since {since:%Y-%m-%d %H:%M}Z"
        log(f"{table.target}: {rows} rows ({how})")
        results.append(TableResult(table.target, rows, since))
    return results


def mirror_assets(
    cursor: Any, api: BltApi, *, prefix: str = "", today: date | None = None, log: Log = print
) -> int:
    """The assets with their verdicts: ASSET as they stand, ASSET_DAILY
    adds (or, run again the same day, refreshes) today's rows."""
    day = (today or datetime.now(UTC).date()).isoformat()
    assets = list(api.assets())
    now = Table(
        name=f"{prefix}asset",
        columns=ASSET_COLUMNS,
        primary_key=["source_type", "id"],
        full=True,
        order_by=None,
    )
    daily = Table(
        name=f"{prefix}asset_daily",
        columns={"snapshot_date": "date", **ASSET_COLUMNS},
        primary_key=["snapshot_date", "source_type", "id"],
        order_by=None,
    )
    load(cursor, now, iter(assets))
    load(cursor, daily, ({"snapshot_date": day, **a} for a in assets))
    log(f"{ident(now.name)}: {len(assets)} assets; {ident(daily.name)} for {day}")
    return len(assets)


def mirror(
    connection: Any, api: BltApi, *, prefix: str = "", full: bool = False, log: Log = print
) -> tuple[list[TableResult], int]:
    """One whole run."""
    cursor = connection.cursor()
    try:
        tables = mirror_tables(cursor, api, prefix=prefix, full=full, log=log)
        assets = mirror_assets(cursor, api, prefix=prefix, log=log)
    finally:
        cursor.close()
    return tables, assets


def run(
    open_connection: Callable[[], Any],
    api: BltApi,
    *,
    target: str,
    prefix: str = "",
    full: bool = False,
    flow_run_id: uuid.UUID | str | None = None,
    log: Log = print,
) -> tuple[list[TableResult], int]:
    """One whole run, signing in with `open_connection`, then telling
    blt how it went - a failed run too, with the tables it got through,
    before its error goes on up. If blt cannot be told, that is logged:
    the copy itself stands."""
    started = datetime.now(UTC)
    tables: list[TableResult] = []
    assets: int | None = None

    def report(state: str, error: str | None = None) -> None:
        body = {
            "flow_run_id": str(flow_run_id) if flow_run_id else None,
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "state": state,
            "full": full,
            "target": target,
            "tables": [
                {"table": t.name, "rows": t.rows, "since": t.since.isoformat() if t.since else None}
                for t in tables
            ],
            "asset_count": assets,
            "error": error[:ERROR_LENGTH] if error else None,
        }
        try:
            api.post_run(body)
        except httpx.HTTPError as e:
            log(f"Could not record the run in blt: {type(e).__name__}: {e}")

    try:
        connection = open_connection()
        try:
            cursor = connection.cursor()
            try:
                mirror_tables(cursor, api, prefix=prefix, full=full, log=log, results=tables)
                assets = mirror_assets(cursor, api, prefix=prefix, log=log)
            finally:
                cursor.close()
        finally:
            connection.close()
    except Exception as e:
        report("failed", f"{type(e).__name__}: {e}")
        raise
    report("completed")
    return tables, assets
