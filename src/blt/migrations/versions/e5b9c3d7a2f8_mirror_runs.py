"""common.mirror_run and common.mirror_run_table: the Snowflake mirror's runs

Each mirror run posts what it did as it ends (docs/snowflake.md), with a
line per table; Administration -> Snowflake shows them. Both tracked for
the mirror itself (row_changed_at).

Revision ID: e5b9c3d7a2f8
Revises: d4a8f2c6e9b1
Create Date: 2026-12-17 12:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b9c3d7a2f8"
down_revision = "d4a8f2c6e9b1"
branch_labels = None
depends_on = None

SCHEMA = "common"


def track(schema: str, table: str) -> None:
    """row_changed_at, its index and its trigger, as b5d1e8f3a7c4's
    track() gives them (written out: revisions are files, not modules)."""
    op.execute(
        f'ALTER TABLE "{schema}"."{table}" ADD COLUMN IF NOT EXISTS row_changed_at '
        "timestamptz NOT NULL DEFAULT now()"
    )
    op.execute(
        f'CREATE INDEX IF NOT EXISTS "ix_{table}_row_changed_at" '
        f'ON "{schema}"."{table}" (row_changed_at)'
    )
    op.execute(
        f'CREATE TRIGGER touch_row_changed_at BEFORE INSERT OR UPDATE ON "{schema}"."{table}" '
        "FOR EACH ROW EXECUTE FUNCTION common.touch_row_changed_at()"
    )


def upgrade() -> None:
    op.create_table(
        "mirror_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("flow_run_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("full", sa.Boolean(), nullable=False),
        sa.Column("target", sa.Text(), nullable=True),
        sa.Column("table_count", sa.Integer(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("asset_count", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_table(
        "mirror_run_table",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("table_name", sa.String(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], [f"{SCHEMA}.mirror_run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id", "table_name"),
        schema=SCHEMA,
    )
    track(SCHEMA, "mirror_run")
    track(SCHEMA, "mirror_run_table")


def downgrade() -> None:
    op.drop_table("mirror_run_table", schema=SCHEMA)
    op.drop_table("mirror_run", schema=SCHEMA)
