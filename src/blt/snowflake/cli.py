"""blt-snowflake: the Snowflake mirror by hand.

    blt-snowflake check            # sign in, say where, try making a table
    blt-snowflake mirror           # one run, as the flow does it
    blt-snowflake mirror --full    # read every table whole
    blt-snowflake setup            # save the settings as the Prefect block
    blt-snowflake setup --name x   # ... under another name

The settings come from the environment or config/blt.env (SNOWFLAKE_*,
see blt.snowflake.settings; BLT_API_URL and BLT_API_KEY for mirror).
Prints no secret values.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from pydantic import ValidationError

from .settings import SnowflakeEnv, SnowflakeTarget, connect


def _target() -> SnowflakeTarget:
    try:
        return SnowflakeEnv().target()  # type: ignore[call-arg]
    except (ValidationError, ValueError, OSError) as e:
        sys.exit(f"Snowflake settings: {e}")


def check(target: SnowflakeTarget) -> int:
    print(f"Signing in to {target.where()} ...")
    connection = connect(target)
    try:
        cursor: Any = connection.cursor()
        cursor.execute(
            "SELECT CURRENT_USER(), CURRENT_ROLE(), CURRENT_WAREHOUSE(), "
            "CURRENT_DATABASE(), CURRENT_SCHEMA()"
        )
        user, role, warehouse, database, schema = cursor.fetchone()
        print(f"Signed in as {user}, role {role}, warehouse {warehouse}.")
        if not database or not schema:
            print("No database or schema in use: check SNOWFLAKE_DATABASE and SNOWFLAKE_SCHEMA.")
            return 1
        print(f"Tables go in {database}.{schema}.")
        cursor.execute("CREATE OR REPLACE TABLE BLT_MIRROR_CHECK (X NUMBER)")
        cursor.execute("DROP TABLE BLT_MIRROR_CHECK")
        cursor.execute("CREATE TEMPORARY STAGE IF NOT EXISTS BLT_MIRROR_STAGE")
        print("It may make tables and stages there: the mirror can run.")
        return 0
    finally:
        connection.close()


def run(target: SnowflakeTarget, full: bool) -> int:
    """One run, recorded in blt like the flow's."""
    from blt.flows.rubrik import BltApiSettings

    from .mirror import BltApi
    from .mirror import run as mirror_run

    settings = BltApiSettings()  # type: ignore[call-arg]
    api = BltApi.connect(settings.blt_api_url, settings.blt_api_key.get_secret_value())
    print(f"Mirroring {settings.blt_api_url} to {target.where()}")
    tables, assets = mirror_run(
        lambda: connect(target), api, target=target.where(), prefix=target.table_prefix, full=full
    )
    print(f"Done: {len(tables)} tables, {sum(t.rows for t in tables)} rows; {assets} assets.")
    return 0


def setup(target: SnowflakeTarget, name: str) -> int:
    from blt.flows.snowflake import SnowflakeTargetBlock

    SnowflakeTargetBlock.from_target(target).save(name, overwrite=True)
    print(f'Saved block "{name}" (blt Snowflake target) for {target.where()}.')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="blt-snowflake", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="sign in and check the mirror can make tables")
    m = sub.add_parser("mirror", help="one mirror run")
    m.add_argument("--full", action="store_true", help="read every table whole")
    s = sub.add_parser("setup", help="save the settings as the Prefect block")
    s.add_argument("--name", default="default", help="the block's name (default: default)")
    args = parser.parse_args(argv)
    target = _target()
    if args.command == "check":
        return check(target)
    if args.command == "mirror":
        return run(target, args.full)
    return setup(target, args.name)


if __name__ == "__main__":
    sys.exit(main())
