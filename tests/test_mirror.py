"""/v1/mirror: every table, read out as rows changed since a time - and
row_changed_at, which the database keeps on every row of every table."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from blt.api.mirror import SCHEMAS

RUN = {"mode": "delta", "started_at": "2026-12-07T12:00:00Z", "lookup_seconds": 3900}


def test_every_table_keeps_row_changed_at(database_url: str) -> None:
    """A migration that makes a table must call track() on it
    (migration b5d1e8f3a7c4), or the mirror never sees its changes."""
    engine = create_engine(database_url)
    with engine.connect() as connection:
        tables = connection.execute(
            text(
                "SELECT table_schema || '.' || table_name FROM information_schema.tables"
                " WHERE table_schema = ANY(:s) AND table_type = 'BASE TABLE'"
            ),
            {"s": list(SCHEMAS)},
        ).scalars()
        tables = set(tables)
        with_column = set(
            connection.execute(
                text(
                    "SELECT table_schema || '.' || table_name FROM information_schema.columns"
                    " WHERE table_schema = ANY(:s) AND column_name = 'row_changed_at'"
                ),
                {"s": list(SCHEMAS)},
            ).scalars()
        )
        with_trigger = set(
            connection.execute(
                text(
                    "SELECT event_object_schema || '.' || event_object_table"
                    " FROM information_schema.triggers WHERE trigger_name = 'touch_row_changed_at'"
                )
            ).scalars()
        )
    engine.dispose()
    assert len(tables) >= 18
    assert tables - with_column == set()
    assert tables - with_trigger == set()


def test_the_tables_are_listed_with_their_keys_and_columns(http: TestClient) -> None:
    tables = {f"{t['schema']}.{t['table']}": t for t in http.get("/v1/mirror/tables").json()}
    job = tables["netbackup.job"]
    assert job["primary_key"] == ["primary_id", "job_id"]
    assert {"name": "raw", "type": "jsonb"} in job["columns"]
    assert {"name": "row_changed_at", "type": "timestamptz"} in job["columns"]
    assert job["full"] is False
    # SLPs are replaced wholesale, so they are copied whole.
    assert tables["netbackup.slp"]["full"] is True
    assert "public.alembic_version" not in tables


def _read_all(http: TestClient, path: str, **params: object) -> list[dict]:
    rows, cursor = [], None
    while True:
        query = {**params, **({"cursor": cursor} if cursor else {})}
        page = http.get(path, params=query).json()
        rows += page["rows"]
        cursor = page["next_cursor"]
        if cursor is None:
            return rows


def test_rows_page_in_change_order_and_a_write_moves_a_row_to_the_end(
    http: TestClient,
) -> None:
    runs = []
    for name in ("a", "b", "c"):
        runs.append(http.post(f"/v1/sources/commvault/{name}/runs", json=RUN).json())
    path = "/v1/mirror/tables/commvault/collection_run/rows"

    rows = _read_all(http, path, limit=1)
    assert [r["id"] for r in rows] == [r["id"] for r in runs]
    assert all(r["status"] == "running" and r["row_changed_at"] for r in rows)

    # Finishing the first run writes it again: it is read after the others.
    since = datetime.now(UTC)
    finish = {"status": "succeeded", "finished_at": since.isoformat(), "jobs_collected": 0}
    http.post(f"/v1/sources/commvault/a/runs/{runs[0]['id']}/finish", json=finish)
    assert [r["id"] for r in _read_all(http, path, limit=2)][-1] == runs[0]["id"]

    changed = _read_all(http, path, changed_since=since.isoformat())
    assert [(r["id"], r["status"]) for r in changed] == [(runs[0]["id"], "succeeded")]


def test_a_uuid_key_pages_too(http: TestClient) -> None:
    http.post("/v1/sources/commvault/a/runs", json=RUN)
    rows = _read_all(http, "/v1/mirror/tables/common/source/rows", limit=1)
    assert [r["name"] for r in rows] == ["a"]


def test_unknown_tables_and_cursors_are_refused(http: TestClient) -> None:
    assert http.get("/v1/mirror/tables/public/alembic_version/rows").status_code == 404
    assert http.get("/v1/mirror/tables/common/job;drop/rows").status_code == 404
    bad = http.get("/v1/mirror/tables/common/job/rows", params={"cursor": "nope"})
    assert bad.status_code == 422


def test_the_mirror_needs_the_key(http: TestClient) -> None:
    assert http.get("/v1/mirror/tables", headers={"X-API-Key": "wrong"}).status_code == 401
