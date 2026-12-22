"""common.asset: every source's inventory in one shape, kept for reading

The Assets page and its API read this table instead of working out every
product's inventory on each request (blt.api.assets refreshes it when a
product's inventory or NetBackup's jobs have changed). It is blt's common
layer for assets, as common.job is for jobs, and the Snowflake mirror
copies it (row_changed_at). common.asset_refresh remembers what the last
refresh saw.

Also an index of NetBackup's successful backup jobs, holding everything
the refresh asks of them (client, policy, end time): it finds each
client's newest from the index alone, not by reading every job.

Revision ID: f6c2a8e4b1d9
Revises: e5b9c3d7a2f8
Create Date: 2026-12-22 12:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f6c2a8e4b1d9"
down_revision = "e5b9c3d7a2f8"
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
        "asset",
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("source_name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("source_kind", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("app_type", sa.String(), nullable=True),
        sa.Column("plan", sa.String(), nullable=True),
        sa.Column("protection", sa.String(), nullable=True),
        _ts("last_backup_at"),
        sa.Column("present", sa.Boolean(), nullable=False),
        _ts("first_seen_at", nullable=False),
        _ts("last_seen_at", nullable=False),
        sa.Column("location", sa.String(), nullable=True),
        sa.Column("deactivated_policies", postgresql.ARRAY(sa.String()), nullable=True),
        sa.PrimaryKeyConstraint("source_type", "id"),
        schema=SCHEMA,
    )
    op.execute(
        "CREATE INDEX ix_asset_listing ON common.asset "
        "(present, source_type, source_name, kind, lower(name), id)"
    )
    op.create_table(
        "asset_refresh",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("seen", sa.String(), nullable=False),
        _ts("refreshed_at", nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_asset_refresh_one_row"),
        schema=SCHEMA,
    )
    track(SCHEMA, "asset")
    track(SCHEMA, "asset_refresh")
    # blt.api.assets' _GOOD_BACKUP, exactly, so Postgres uses it.
    op.execute(
        "CREATE INDEX ix_netbackup_job_good_backups ON netbackup.job "
        "(primary_id, lower(client_name), policy_name, policy_type, end_time) "
        "INCLUDE (client_name) "
        "WHERE upper(job_type) IN ('BACKUP', 'DBBACKUP', 'SNAPSHOT') AND upper(state) = 'DONE' "
        "AND status IN (0, 1) AND client_name IS NOT NULL AND end_time IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS netbackup.ix_netbackup_job_good_backups")
    op.drop_table("asset_refresh", schema=SCHEMA)
    op.drop_table("asset", schema=SCHEMA)
