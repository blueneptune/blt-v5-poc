"""common.server and server_check: power drawn, location, enclosures

What each server draws (now, its iDRAC's average and peak, what its
supplies can deliver), where it is (room, row, rack, U), and how many
storage enclosures hang off it; each check keeps its draw for the
power history (docs/infrastructure.md).

Revision ID: d4a8f2c6e9b1
Revises: c7e2a9d4f1b6
Create Date: 2026-12-08 18:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "d4a8f2c6e9b1"
down_revision = "c7e2a9d4f1b6"
branch_labels = None
depends_on = None

SCHEMA = "common"

SERVER = [
    sa.Column("power_watts", sa.Float(), nullable=True),
    sa.Column("power_average_watts", sa.Float(), nullable=True),
    sa.Column("power_peak_watts", sa.Float(), nullable=True),
    sa.Column("power_capacity_watts", sa.Float(), nullable=True),
    sa.Column("room", sa.Text(), nullable=True),
    sa.Column("row", sa.Text(), nullable=True),
    sa.Column("rack", sa.Text(), nullable=True),
    sa.Column("rack_unit", sa.Integer(), nullable=True),
    sa.Column("enclosure_count", sa.Integer(), nullable=False, server_default="0"),
]
CHECK = [
    sa.Column("power_watts", sa.Float(), nullable=True),
    sa.Column("power_average_watts", sa.Float(), nullable=True),
]


def upgrade() -> None:
    for column in SERVER:
        op.add_column("server", column, schema=SCHEMA)
    for column in CHECK:
        op.add_column("server_check", column, schema=SCHEMA)


def downgrade() -> None:
    for column in CHECK:
        op.drop_column("server_check", column.name, schema=SCHEMA)
    for column in SERVER:
        op.drop_column("server", column.name, schema=SCHEMA)
