"""The Snowflake mirror without Snowflake: the SQL it writes, the settings
it signs in with, and whole runs against blt's API with a cursor that
records what it is asked to run."""

from __future__ import annotations

import gzip
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from blt.api.snowflake import target_out
from blt.snowflake.load import (
    Table,
    add_columns_sql,
    create_sql,
    ident,
    merge_sql,
    replace_sql,
    snowflake_type,
)
from blt.snowflake.mirror import OVERLAP, BltApi, mirror, run
from blt.snowflake.settings import SnowflakeEnv

PEM = "-----BEGIN PRIVATE KEY-----\nMIIfake\n-----END PRIVATE KEY-----\n"
RUN = {"mode": "delta", "started_at": "2026-12-07T12:00:00Z", "lookup_seconds": 3900}


def test_postgres_types_map_to_snowflake_types() -> None:
    assert snowflake_type("int8") == "NUMBER(38,0)"
    assert snowflake_type("jsonb") == "VARIANT"
    assert snowflake_type("timestamptz") == "TIMESTAMP_TZ"
    assert snowflake_type("_varchar") == "ARRAY"
    assert snowflake_type("uuid") == "VARCHAR(36)"
    assert snowflake_type("something_new") == "VARCHAR"


def test_names_are_upper_cased_and_odd_ones_refused() -> None:
    assert ident("netbackup_job") == "NETBACKUP_JOB"
    for bad in ("job; drop", 'a"b', "1st", "a b"):
        with pytest.raises(ValueError):
            ident(bad)


JOB = Table(
    name="netbackup_job",
    columns={
        "primary_id": "int4",
        "job_id": "int8",
        "raw": "jsonb",
        "row_changed_at": "timestamptz",
    },
    primary_key=["primary_id", "job_id"],
)


def test_a_table_is_created_and_merged_on_its_key() -> None:
    assert create_sql(JOB) == (
        'CREATE TABLE IF NOT EXISTS NETBACKUP_JOB ("PRIMARY_ID" NUMBER(38,0),'
        ' "JOB_ID" NUMBER(38,0), "RAW" VARIANT, "ROW_CHANGED_AT" TIMESTAMP_TZ,'
        ' PRIMARY KEY ("PRIMARY_ID", "JOB_ID"))'
    )
    merge = merge_sql(JOB)
    assert merge.startswith("MERGE INTO NETBACKUP_JOB T USING (SELECT ")
    assert 'V:"raw" AS "RAW"' in merge  # VARIANT stays as it is
    assert 'V:"job_id"::NUMBER(38,0) AS "JOB_ID"' in merge
    # Of duplicates in a load, the newest wins.
    assert (
        'PARTITION BY V:"primary_id"::NUMBER(38,0), V:"job_id"::NUMBER(38,0) '
        'ORDER BY V:"row_changed_at"::TIMESTAMP_TZ DESC'
    ) in merge
    assert 'ON T."PRIMARY_ID" = S."PRIMARY_ID" AND T."JOB_ID" = S."JOB_ID"' in merge
    assert 'UPDATE SET T."RAW" = S."RAW", T."ROW_CHANGED_AT" = S."ROW_CHANGED_AT"' in merge


def test_a_whole_table_is_replaced_in_one_transaction() -> None:
    slp = Table(name="netbackup_slp", columns=JOB.columns, primary_key=JOB.primary_key, full=True)
    sql = replace_sql(slp)
    assert sql[0] == "BEGIN" and sql[-1] == "COMMIT"
    assert sql[1] == "DELETE FROM NETBACKUP_SLP"
    assert sql[2].startswith(
        'INSERT INTO NETBACKUP_SLP ("PRIMARY_ID", "JOB_ID", "RAW", "ROW_CHANGED_AT") SELECT'
    )


def test_a_column_named_for_a_reserved_word_is_quoted_everywhere() -> None:
    """common.mirror_run_table has `rows`: ROWS is reserved in Snowflake,
    and unquoted it failed the mirror's CREATE TABLE (2026-12-21)."""
    lines = Table(
        name="common_mirror_run_table",
        columns={"run_id": "int8", "table_name": "text", "rows": "int8", "since": "timestamptz"},
        primary_key=["run_id", "table_name"],
        order_by=None,
    )
    create = create_sql(lines)
    assert '"ROWS" NUMBER(38,0)' in create and " ROWS " not in create
    merge = merge_sql(lines)
    assert 'AS "ROWS"' in merge and 'T."ROWS" = S."ROWS"' in merge
    assert " ROWS," not in merge and " ROWS)" not in merge
    assert '("RUN_ID", "TABLE_NAME", "ROWS", "SINCE")' in replace_sql(lines)[2]
    # Existing columns are compared by plain name, as Snowflake lists them.
    assert add_columns_sql(lines, {"RUN_ID", "TABLE_NAME", "ROWS"}) == [
        'ALTER TABLE COMMON_MIRROR_RUN_TABLE ADD COLUMN "SINCE" TIMESTAMP_TZ'
    ]


def test_settings_read_the_key_file_and_sign_in_with_the_key_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = tmp_path / "rsa_key.p8"
    key.write_text(PEM)
    for name, value in {
        "ACCOUNT": "myorg-acct",
        "USER": "BLT_LOADER",
        "WAREHOUSE": "WH",
        "DATABASE": "LANDING",
        "SCHEMA": "BLT",
        "PRIVATE_KEY_PATH": str(key),
        "PRIVATE_KEY_PASSPHRASE": "s3cret",
    }.items():
        monkeypatch.setenv(f"SNOWFLAKE_{name}", value)
    target = SnowflakeEnv(_env_file=None).target()  # type: ignore[call-arg]
    args = target.connect_args()
    assert args["authenticator"] == "SNOWFLAKE_JWT"
    assert args["private_key"] == PEM and args["private_key_password"] == "s3cret"
    assert args["database"] == "LANDING" and args["schema"] == "BLT"
    assert "role" not in args
    # What is logged names the place, never the key.
    assert target.where() == "myorg-acct LANDING.BLT (BLT_LOADER)"
    assert "s3cret" not in repr(target) and "MIIfake" not in repr(target)


def test_settings_need_exactly_one_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "ACCOUNT": "a",
        "USER": "u",
        "WAREHOUSE": "w",
        "DATABASE": "d",
        "SCHEMA": "s",
    }.items():
        monkeypatch.setenv(f"SNOWFLAKE_{name}", value)
    with pytest.raises(ValueError, match="PRIVATE_KEY"):
        SnowflakeEnv(_env_file=None)  # type: ignore[call-arg]


class FakeSnowflake:
    """A cursor that keeps what it is asked to run, the rows of each file
    PUT, and the mirror's state table, and answers the two queries the
    mirror reads back."""

    def __init__(self) -> None:
        self.sql: list[str] = []
        self.put: dict[str, list[dict[str, Any]]] = {}
        self.state: dict[str, datetime] = {}
        self._result: list[tuple] = []

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self.sql.append(sql)
        self._result = []
        if sql.startswith("PUT "):
            path = re.match(r"PUT 'file://([^']+)' @BLT_MIRROR_STAGE/(\w+)/", sql)
            assert path, sql
            with gzip.open(path.group(1), "rt") as f:
                self.put.setdefault(path.group(2), []).extend(json.loads(line) for line in f)
        elif sql.startswith("SELECT TABLE_NAME, WATERMARK"):
            self._result = list(self.state.items())
        elif sql.startswith("MERGE INTO BLT_MIRROR_STATE"):
            assert params is not None
            name, mark, _rows = params
            if mark:
                self.state[name] = datetime.fromisoformat(mark)

    def fetchall(self) -> list[tuple]:
        return self._result

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self, cursor: FakeSnowflake) -> None:
        self._cursor = cursor

    def cursor(self) -> FakeSnowflake:
        return self._cursor

    def close(self) -> None:
        self.closed = True


def test_a_run_loads_every_table_then_only_what_changed(http: TestClient) -> None:
    run = http.post("/v1/sources/commvault/cv-a/runs", json=RUN).json()
    snowflake = FakeSnowflake()
    api = BltApi(http)

    tables, assets = mirror(FakeConnection(snowflake), api, log=lambda m: None)
    names = {t.name for t in tables}
    assert {
        "COMMON_JOB",
        "COMMVAULT_COLLECTION_RUN",
        "NETBACKUP_SLP",
        "RUBRIK_SOURCE_OBJECT",
    } <= names
    assert all(t.since is None for t in tables)  # the first run reads whole
    assert 'CREATE TABLE IF NOT EXISTS COMMVAULT_COLLECTION_RUN ("ID" NUMBER(38,0)' in "\n".join(
        snowflake.sql
    )
    assert [r["id"] for r in snowflake.put["COMMVAULT_COLLECTION_RUN"]] == [run["id"]]
    assert any(s.startswith("MERGE INTO COMMVAULT_COLLECTION_RUN T") for s in snowflake.sql)
    # An empty table copied whole is emptied; an empty merged one is left alone.
    assert "DELETE FROM NETBACKUP_SLP" in snowflake.sql
    assert not any(s.startswith("MERGE INTO RUBRIK_JOB") for s in snowflake.sql)
    mark = snowflake.state["COMMVAULT_COLLECTION_RUN"]
    assert mark == datetime.fromisoformat(
        snowflake.put["COMMVAULT_COLLECTION_RUN"][0]["row_changed_at"]
    )
    # The asset tables: as they stand, and today's rows.
    assert assets == 0 and "DELETE FROM ASSET" in snowflake.sql

    # The next run reads from the watermark, less the overlap.
    finish = {
        "status": "succeeded",
        "finished_at": datetime.now(UTC).isoformat(),
        "jobs_collected": 0,
    }
    http.post(f"/v1/sources/commvault/cv-a/runs/{run['id']}/finish", json=finish)
    snowflake.put.clear()
    tables, _ = mirror(FakeConnection(snowflake), api, log=lambda m: None)
    by_name = {t.name: t for t in tables}
    assert by_name["COMMVAULT_COLLECTION_RUN"].since == mark - OVERLAP
    assert by_name["NETBACKUP_SLP"].since is None  # copied whole every time
    assert [r["status"] for r in snowflake.put["COMMVAULT_COLLECTION_RUN"]] == ["succeeded"]
    assert snowflake.state["COMMVAULT_COLLECTION_RUN"] > mark

    # --full reads everything again.
    tables, _ = mirror(FakeConnection(snowflake), api, full=True, log=lambda m: None)
    assert all(t.since is None for t in tables)


def test_assets_go_in_with_their_verdicts_and_the_day(
    http: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset = {
        "id": "a1",
        "source_type": "netbackup",
        "source_name": "nbu",
        "kind": "host",
        "source_kind": "client",
        "name": "app02",
        "location": None,
        "app_type": None,
        "plan": None,
        "protection": "unprotected",
        "verdict": "unprotected",
        "deactivated_policies": ["fs-old"],
        "last_backup_at": None,
        "present": True,
        "first_seen_at": "2026-12-01T00:00:00+00:00",
        "last_seen_at": "2026-12-07T00:00:00+00:00",
    }
    monkeypatch.setattr(BltApi, "assets", lambda self: iter([asset]))
    snowflake = FakeSnowflake()
    from blt.snowflake.mirror import mirror_assets

    assert mirror_assets(snowflake, BltApi(http), today=date(2026, 12, 7), log=lambda m: None) == 1
    assert snowflake.put["ASSET"] == [asset]
    assert snowflake.put["ASSET_DAILY"] == [{"snapshot_date": "2026-12-07", **asset}]
    daily = next(s for s in snowflake.sql if s.startswith("MERGE INTO ASSET_DAILY"))
    assert (
        'ON T."SNAPSHOT_DATE" = S."SNAPSHOT_DATE" AND T."SOURCE_TYPE" = S."SOURCE_TYPE"'
        ' AND T."ID" = S."ID"' in daily
    )
    assert 'V:"deactivated_policies"::ARRAY AS "DEACTIVATED_POLICIES"' in daily


def test_the_api_pages_assets(http: TestClient) -> None:
    # No inventory yet: one empty page, and done.
    assert list(BltApi(http).assets()) == []


def test_the_overlap_is_an_hour() -> None:
    assert OVERLAP == timedelta(hours=1)


def test_a_run_is_recorded_with_a_line_per_table(http: TestClient) -> None:
    snowflake = FakeSnowflake()
    api = BltApi(http)
    connection = FakeConnection(snowflake)
    flow_run = "6c1f8a8e-1f43-4f0e-9a51-1f2f0c0b9d11"
    tables, assets = run(
        lambda: connection,
        api,
        target="acct DB.BLT (BLT)",
        flow_run_id=flow_run,
        log=lambda m: None,
    )
    assert connection.closed
    [recorded] = http.get("/v1/snowflake/runs").json()
    assert recorded["state"] == "completed" and recorded["error"] is None
    assert recorded["flow_run_id"] == flow_run
    assert recorded["target"] == "acct DB.BLT (BLT)"
    assert recorded["table_count"] == len(tables) == len(recorded["tables"])
    assert recorded["row_count"] == sum(t.rows for t in tables)
    assert recorded["asset_count"] == assets
    assert {line["table"] for line in recorded["tables"]} == {t.name for t in tables}
    assert all(line["since"] is None for line in recorded["tables"])  # first run: whole
    # The run tables are themselves mirrored on the next run.
    tables, _ = run(lambda: connection, api, target="acct DB.BLT (BLT)", log=lambda m: None)
    assert {"COMMON_MIRROR_RUN", "COMMON_MIRROR_RUN_TABLE"} <= {t.name for t in tables}
    newest, older = http.get("/v1/snowflake/runs").json()
    assert newest["started_at"] > older["started_at"]
    # A third run reads the run tables from their watermarks: only what changed.
    run(lambda: connection, api, target="acct DB.BLT (BLT)", log=lambda m: None)
    newest = http.get("/v1/snowflake/runs", params={"limit": 1}).json()[0]
    lines = {line["table"]: line for line in newest["tables"]}
    assert lines["COMMON_MIRROR_RUN"]["since"] is not None
    assert lines["COMMON_MIRROR_RUN"]["rows"] == 2
    counts = [line["rows"] for line in newest["tables"]]
    assert counts == sorted(counts, reverse=True)  # most rows first


def test_a_failed_run_is_recorded_with_how_far_it_got(
    http: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: BltApi) -> Any:
        raise RuntimeError("assets went away")

    monkeypatch.setattr(BltApi, "assets", broken)
    with pytest.raises(RuntimeError, match="assets went away"):
        run(lambda: FakeConnection(FakeSnowflake()), BltApi(http), target="t", log=lambda m: None)
    [recorded] = http.get("/v1/snowflake/runs").json()
    assert recorded["state"] == "failed"
    assert recorded["error"] == "RuntimeError: assets went away"
    assert recorded["table_count"] > 0  # every table went in before the assets failed
    assert recorded["asset_count"] is None


def test_a_run_that_cannot_sign_in_is_recorded(http: TestClient) -> None:
    def refused() -> Any:
        raise ConnectionError("JWT token is invalid")

    with pytest.raises(ConnectionError):
        run(refused, BltApi(http), target="t", full=True, log=lambda m: None)
    [recorded] = http.get("/v1/snowflake/runs").json()
    assert recorded["state"] == "failed" and recorded["full"] is True
    assert recorded["tables"] == [] and recorded["row_count"] == 0


def test_a_run_ending_before_it_started_is_refused(http: TestClient) -> None:
    body = {
        "started_at": "2026-12-17T06:30:00Z",
        "finished_at": "2026-12-17T06:00:00Z",
        "state": "completed",
    }
    assert http.post("/v1/snowflake/runs", json=body).status_code == 422


def test_the_target_shows_names_never_the_key() -> None:
    assert target_out(None).configured is False
    document = {
        "data": {
            "account": "myorg-acct",
            "user": "BLT_MIRROR",
            "role": None,
            "warehouse": "WH",
            "database": "ANALYTICS",
            "target_schema": "BLT",
            "private_key": "********",
            "table_prefix": "",
        }
    }
    out = target_out(document).model_dump(by_alias=True)
    assert out["configured"] and out["schema"] == "BLT" and out["database"] == "ANALYTICS"
    assert out["role"] is None and out["table_prefix"] is None
    assert "private_key" not in out and "********" not in str(out)
