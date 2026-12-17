"""common.server and common.server_check: infrastructure health

Servers checked through their management controllers (iDRAC, over
Redfish - docs/infrastructure.md): the latest of each server's health,
and one row per check for its history. Both tracked for the Snowflake
mirror (row_changed_at).

Revision ID: c7e2a9d4f1b6
Revises: b5d1e8f3a7c4
Create Date: 2026-12-08 12:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c7e2a9d4f1b6"
down_revision = "b5d1e8f3a7c4"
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


def _ts(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "server",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("address", sa.String(), nullable=False),
        sa.Column("check_state", sa.String(), nullable=False),
        sa.Column("health", sa.String(), nullable=True),
        sa.Column("storage_health", sa.String(), nullable=True),
        sa.Column("critical_count", sa.Integer(), nullable=False),
        sa.Column("warning_count", sa.Integer(), nullable=False),
        sa.Column("problems", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("manufacturer", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("service_tag", sa.String(), nullable=True),
        sa.Column("serial_number", sa.String(), nullable=True),
        sa.Column("host_name", sa.String(), nullable=True),
        sa.Column("generation", sa.String(), nullable=True),
        sa.Column("firmware", sa.String(), nullable=True),
        sa.Column("power_state", sa.String(), nullable=True),
        sa.Column("default_credentials", sa.Boolean(), nullable=False),
        sa.Column("trust", sa.String(), nullable=False),
        sa.Column("pinned_sha256", sa.String(), nullable=True),
        sa.Column("presented_certificate", sa.Text(), nullable=True),
        sa.Column("presented_sha256", sa.String(), nullable=True),
        sa.Column("presented_subject", sa.String(), nullable=True),
        _ts("presented_not_after"),
        sa.Column("error", sa.Text(), nullable=True),
        _ts("checked_at"),
        _ts("last_read_at"),
        _ts("created_at", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_common_server_name"),
        schema=SCHEMA,
    )
    op.create_table(
        "server_check",
        sa.Column("server_id", sa.Uuid(), nullable=False),
        _ts("checked_at", nullable=False),
        sa.Column("check_state", sa.String(), nullable=False),
        sa.Column("health", sa.String(), nullable=True),
        sa.Column("storage_health", sa.String(), nullable=True),
        sa.Column("critical_count", sa.Integer(), nullable=False),
        sa.Column("warning_count", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["server_id"], [f"{SCHEMA}.server.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("server_id", "checked_at"),
        schema=SCHEMA,
    )
    track(SCHEMA, "server")
    track(SCHEMA, "server_check")


def downgrade() -> None:
    op.drop_table("server_check", schema=SCHEMA)
    op.drop_table("server", schema=SCHEMA)
