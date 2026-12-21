"""Snowflake tables from blt's, and loading rows into them.

A blt table `netbackup.job` becomes NETBACKUP_JOB (after any table
prefix), with the same columns upper-cased and Postgres types mapped to
Snowflake's: jsonb to VARIANT, so the products' raw records stay
queryable, timestamptz to TIMESTAMP_TZ, arrays to ARRAY. A column blt
adds later is added to the Snowflake table on the next load; a column
blt drops stays, empty from then on.

Loading goes: rows -> gzipped JSON-lines files -> PUT to a temporary
stage -> COPY into a temporary one-VARIANT table -> one statement into
the real table. That statement is a MERGE on the primary key (so a load
can be repeated without making duplicates), or for a table copied whole,
a DELETE and INSERT in one transaction.
"""

from __future__ import annotations

import gzip
import json
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Postgres udt_name -> Snowflake type. Anything else is VARCHAR.
TYPES = {
    "int2": "NUMBER(38,0)",
    "int4": "NUMBER(38,0)",
    "int8": "NUMBER(38,0)",
    "float4": "FLOAT",
    "float8": "FLOAT",
    "numeric": "NUMBER(38,10)",
    "bool": "BOOLEAN",
    "timestamptz": "TIMESTAMP_TZ",
    "timestamp": "TIMESTAMP_NTZ",
    "date": "DATE",
    "jsonb": "VARIANT",
    "json": "VARIANT",
    "uuid": "VARCHAR(36)",
}

STAGE = "BLT_MIRROR_STAGE"
FILE_ROWS = 100_000  # rows per staged file


def snowflake_type(pg_type: str) -> str:
    if pg_type.startswith("_"):
        return "ARRAY"
    return TYPES.get(pg_type, "VARCHAR")


def ident(name: str) -> str:
    """blt's names are lower snake case: upper-cased they are plain
    Snowflake identifiers. Refuse anything else rather than quote it."""
    upper = name.upper()
    if not upper.replace("_", "").isalnum() or upper[0].isdigit():
        raise ValueError(f"Not a name blt would use: {name!r}")
    return upper


def column(name: str) -> str:
    """A column in SQL: quoted, since some of blt's column names are
    Snowflake reserved words (common.mirror_run_table's `rows`). A quoted
    upper-case name is the same column as the plain one, so tables made
    before this need no change."""
    return f'"{ident(name)}"'


@dataclass
class Table:
    """A table to load: its Snowflake name, its columns with their
    Postgres types, its primary key, and how rows go in."""

    name: str
    columns: dict[str, str]  # column -> Postgres udt_name
    primary_key: list[str]
    full: bool = False  # replace every row, rather than merge
    order_by: str | None = "row_changed_at"  # newest wins among duplicates
    target: str = field(init=False)

    def __post_init__(self) -> None:
        self.target = ident(self.name)
        missing = [k for k in self.primary_key if k not in self.columns]
        if not self.primary_key or missing:
            raise ValueError(f"{self.name}: primary key {self.primary_key} is not in its columns")

    @property
    def load_table(self) -> str:
        return f"BLT_LOAD_{self.target}"


def create_sql(table: Table) -> str:
    cols = ", ".join(f"{column(c)} {snowflake_type(t)}" for c, t in table.columns.items())
    keys = ", ".join(column(k) for k in table.primary_key)
    return f"CREATE TABLE IF NOT EXISTS {table.target} ({cols}, PRIMARY KEY ({keys}))"


def add_columns_sql(table: Table, existing: set[str]) -> list[str]:
    """ALTER TABLE for each column the Snowflake table does not have yet."""
    return [
        f"ALTER TABLE {table.target} ADD COLUMN {column(c)} {snowflake_type(t)}"
        for c, t in table.columns.items()
        if ident(c) not in existing
    ]


def _value(name: str, pg_type: str) -> str:
    raw = f'V:"{name}"'
    kind = snowflake_type(pg_type)
    if kind == "VARIANT":
        return raw
    return f"{raw}::{kind}"


def select_sql(table: Table) -> str:
    """The load table's rows as the target's columns, one per key."""
    values = ", ".join(f"{_value(c, t)} AS {column(c)}" for c, t in table.columns.items())
    keys = ", ".join(_value(k, table.columns[k]) for k in table.primary_key)
    newest = (
        f"{_value(table.order_by, table.columns[table.order_by])} DESC"
        if table.order_by in table.columns
        else "1"
    )
    return (
        f"SELECT {values} FROM {table.load_table} "
        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {keys} ORDER BY {newest}) = 1"
    )


def merge_sql(table: Table) -> str:
    cols = [column(c) for c in table.columns]
    keys = [column(k) for k in table.primary_key]
    on = " AND ".join(f"T.{k} = S.{k}" for k in keys)
    update = ", ".join(f"T.{c} = S.{c}" for c in cols if c not in keys)
    insert = ", ".join(cols)
    values = ", ".join(f"S.{c}" for c in cols)
    matched = f" WHEN MATCHED THEN UPDATE SET {update}" if update else ""
    return (
        f"MERGE INTO {table.target} T USING ({select_sql(table)}) S ON {on}"
        f"{matched} WHEN NOT MATCHED THEN INSERT ({insert}) VALUES ({values})"
    )


def replace_sql(table: Table) -> list[str]:
    cols = ", ".join(column(c) for c in table.columns)
    return [
        "BEGIN",
        f"DELETE FROM {table.target}",
        f"INSERT INTO {table.target} ({cols}) {select_sql(table)}",
        "COMMIT",
    ]


def write_files(
    rows: Iterable[dict[str, Any]], folder: Path, on_row: Callable[[dict], None]
) -> list[Path]:
    """Rows into gzipped JSON-lines files of FILE_ROWS each."""
    files: list[Path] = []
    out = None
    count = 0
    try:
        for row in rows:
            if out is None or count == FILE_ROWS:
                if out is not None:
                    out.close()
                path = folder / f"rows-{len(files):05d}.json.gz"
                files.append(path)
                out = gzip.open(path, "wt", encoding="utf-8")
                count = 0
            out.write(json.dumps(row, separators=(",", ":"), default=str))
            out.write("\n")
            count += 1
            on_row(row)
    finally:
        if out is not None:
            out.close()
    return files


def existing_columns(cursor: Any, table: Table) -> set[str]:
    cursor.execute(
        "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = CURRENT_SCHEMA() AND TABLE_NAME = %s",
        (table.target,),
    )
    return {r[0] for r in cursor.fetchall()}


def prepare(cursor: Any, table: Table) -> None:
    """The target table, with every column blt has now."""
    cursor.execute(create_sql(table))
    for sql in add_columns_sql(table, existing_columns(cursor, table)):
        cursor.execute(sql)


def load(
    cursor: Any,
    table: Table,
    rows: Iterable[dict[str, Any]],
    on_row: Callable[[dict], None] = lambda r: None,
) -> int:
    """Put the rows into the table: merged on its key, or replacing every
    row if it is copied whole. Returns how many rows went up. A table
    copied whole is emptied when there are none; otherwise nothing runs."""
    prepare(cursor, table)
    counted = [0]

    def seen(row: dict) -> None:
        counted[0] += 1
        on_row(row)

    with tempfile.TemporaryDirectory(prefix="blt-snowflake-") as tmp:
        files = write_files(rows, Path(tmp), seen)
        count = counted[0]
        if not files and not table.full:
            return 0
        cursor.execute(f"CREATE TEMPORARY STAGE IF NOT EXISTS {STAGE}")
        cursor.execute(f"CREATE OR REPLACE TEMPORARY TABLE {table.load_table} (V VARIANT)")
        if files:
            folder = f"@{STAGE}/{table.target}"
            cursor.execute(f"REMOVE {folder}/")
            for path in files:
                cursor.execute(
                    f"PUT 'file://{path.as_posix()}' {folder}/ AUTO_COMPRESS=FALSE OVERWRITE=TRUE"
                )
            cursor.execute(
                f"COPY INTO {table.load_table} FROM {folder}/ "
                "FILE_FORMAT = (TYPE = JSON COMPRESSION = GZIP) PURGE = TRUE"
            )
    for sql in replace_sql(table) if table.full else [merge_sql(table)]:
        cursor.execute(sql)
    cursor.execute(f"DROP TABLE IF EXISTS {table.load_table}")
    return count
