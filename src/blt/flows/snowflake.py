"""The Snowflake mirror as a Prefect flow, and the block it reads.

One block of type "blt Snowflake target", named `default` unless a run
says otherwise, holds what config/blt.env's SNOWFLAKE_* settings hold,
the private key as PEM text among them (`blt-snowflake setup` makes it
from config/blt.env and the key file, so the key never passes through a
form). The flow signs in with it, reads blt's API from the worker's
environment like every flow, and runs blt.snowflake.mirror.
"""

from __future__ import annotations

from typing import cast

from prefect import flow
from prefect.blocks.core import Block
from prefect.runtime import flow_run
from pydantic import Field, SecretStr

from blt.flows.flows import logs_to_prefect
from blt.flows.rubrik import BltApiSettings
from blt.snowflake.mirror import BltApi, run
from blt.snowflake.settings import SnowflakeTarget, connect

BLOCK_TYPE_SLUG = "blt-snowflake-target"
DEFAULT_BLOCK = "default"


class SnowflakeTargetBlock(Block):
    """Where the Snowflake mirror copies blt's database to."""

    _block_type_name = "blt Snowflake target"
    _block_type_slug = BLOCK_TYPE_SLUG
    _description = (
        "The Snowflake account, user, warehouse, database and schema the mirror loads into, "
        "and the private key it signs in with. Made by `blt-snowflake setup`."
    )

    account: str = Field(description="Account identifier, e.g. myorg-myaccount.")
    user: str = Field(description="The Snowflake user the public key is registered on.")
    role: str | None = Field(default=None, description="The role to use.")
    warehouse: str = Field(description="The warehouse the loads run on.")
    database: str = Field(description="The database the tables go in.")
    target_schema: str = Field(description="The schema the tables go in.")
    private_key: SecretStr = Field(description="The private key, PEM text.")
    private_key_passphrase: SecretStr | None = Field(
        default=None, description="Its passphrase, if it is encrypted."
    )
    table_prefix: str = Field(default="", description="Put before every table's name.")

    def target(self) -> SnowflakeTarget:
        return SnowflakeTarget(
            account=self.account,
            user=self.user,
            role=self.role,
            warehouse=self.warehouse,
            database=self.database,
            schema_=self.target_schema,
            private_key=self.private_key,
            private_key_passphrase=self.private_key_passphrase,
            table_prefix=self.table_prefix,
        )

    @classmethod
    def from_target(cls, target: SnowflakeTarget) -> SnowflakeTargetBlock:
        return cls(
            account=target.account,
            user=target.user,
            role=target.role,
            warehouse=target.warehouse,
            database=target.database,
            target_schema=target.schema_,
            private_key=target.private_key,
            private_key_passphrase=target.private_key_passphrase,
            table_prefix=target.table_prefix,
        )


@flow(name="blt-snowflake-mirror", log_prints=True)
def snowflake_mirror(full: bool = False, target: str = DEFAULT_BLOCK) -> str:
    """Copy every blt table, and the assets with their verdicts, to
    Snowflake. full=True reads every table whole instead of what changed
    since the last run (a first run does that anyway)."""
    try:
        block = cast(SnowflakeTargetBlock, SnowflakeTargetBlock.load(target))
    except ValueError:
        # No block of that name: the mirror is not set up here. Say so
        # and finish, so the daily schedule is quiet until it is.
        message = (
            f'No "blt Snowflake target" block named {target}: nothing to do (docs/snowflake.md).'
        )
        print(message)
        return message
    settings = block.target()
    api_settings = BltApiSettings()  # type: ignore[call-arg]
    api = BltApi.connect(api_settings.blt_api_url, api_settings.blt_api_key.get_secret_value())
    with logs_to_prefect():
        print(f"Mirroring to {settings.where()}")
        tables, assets = run(
            lambda: connect(settings),
            api,
            target=settings.where(),
            prefix=settings.table_prefix,
            full=full,
            flow_run_id=flow_run.get_id(),
            log=print,
        )
    rows = sum(t.rows for t in tables)
    return f"{len(tables)} tables, {rows} rows; {assets} assets"
