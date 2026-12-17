"""row_changed_at: when each row last changed, for copying out what changed

Every table in the common, commvault, rubrik and netbackup schemas gets
`row_changed_at timestamptz NOT NULL`, set by a trigger on every insert
and update (common.touch_row_changed_at), with an index. Nothing in blt
writes it: the database does, so no write path can forget to. The
Snowflake mirror (docs/snowflake.md) copies the rows changed since its
last run by it. Rows already held get the migration's time.

tests/test_mirror.py fails if a table in those schemas lacks the column
or the trigger: a migration that makes a new table calls track() on it.

Revision ID: b5d1e8f3a7c4
Revises: d4a7c1e9b3f5
Create Date: 2026-12-07 12:00:00
"""

from alembic import op
from sqlalchemy import text

revision = "b5d1e8f3a7c4"
down_revision = "d4a7c1e9b3f5"
branch_labels = None
depends_on = None

SCHEMAS = ("common", "commvault", "rubrik", "netbackup")
COLUMN = "row_changed_at"
FUNCTION = "common.touch_row_changed_at"


def _tables() -> list[tuple[str, str]]:
    rows = op.get_bind().execute(
        text(
            "SELECT table_schema, table_name FROM information_schema.tables"
            " WHERE table_schema = ANY(:schemas) AND table_type = 'BASE TABLE'"
            " AND table_name <> 'alembic_version' ORDER BY 1, 2"
        ),
        {"schemas": list(SCHEMAS)},
    )
    return [(r[0], r[1]) for r in rows]


def track(schema: str, table: str) -> None:
    """Give one table the column, its index and the trigger. A later
    migration that makes a table calls this on it."""
    op.execute(
        f'ALTER TABLE "{schema}"."{table}" ADD COLUMN IF NOT EXISTS {COLUMN} '
        "timestamptz NOT NULL DEFAULT now()"
    )
    op.execute(
        f'CREATE INDEX IF NOT EXISTS "ix_{table}_{COLUMN}" ON "{schema}"."{table}" ({COLUMN})'
    )
    op.execute(f'DROP TRIGGER IF EXISTS touch_{COLUMN} ON "{schema}"."{table}"')
    op.execute(
        f'CREATE TRIGGER touch_{COLUMN} BEFORE INSERT OR UPDATE ON "{schema}"."{table}" '
        f"FOR EACH ROW EXECUTE FUNCTION {FUNCTION}()"
    )


def upgrade() -> None:
    # clock_timestamp, not now(): rows a long transaction writes carry when
    # each was written. The mirror reads back over an overlap besides.
    op.execute(
        f"CREATE OR REPLACE FUNCTION {FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $$ "
        f"BEGIN NEW.{COLUMN} := clock_timestamp(); RETURN NEW; END $$"
    )
    for schema, table in _tables():
        track(schema, table)


def downgrade() -> None:
    for schema, table in _tables():
        op.execute(f'DROP TRIGGER IF EXISTS touch_{COLUMN} ON "{schema}"."{table}"')
        op.execute(f'DROP INDEX IF EXISTS "{schema}"."ix_{table}_{COLUMN}"')
        op.execute(f'ALTER TABLE "{schema}"."{table}" DROP COLUMN IF EXISTS {COLUMN}')
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}()")
