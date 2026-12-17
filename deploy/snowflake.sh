#!/usr/bin/env bash
# The Snowflake mirror by hand, in the running worker container
# (docs/snowflake.md):
#
#   deploy/snowflake.sh check          # sign in, check it may make tables
#   deploy/snowflake.sh setup          # save the settings as the Prefect block
#   deploy/snowflake.sh mirror         # one run now (the flow runs daily)
#   deploy/snowflake.sh mirror --full  # read every table whole
#
# The SNOWFLAKE_* settings come from config/blt.env; the private key from
# the file SNOWFLAKE_PRIVATE_KEY_PATH names, on this host. They reach the
# container through its environment only - never on a command line - and
# nothing here prints them.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck source=deploy/env.sh
source deploy/env.sh

CONTAINER="${BLT_WORKER_CONTAINER:-blt-prefect-worker}"
: "${SNOWFLAKE_PRIVATE_KEY_PATH:?set SNOWFLAKE_PRIVATE_KEY_PATH in config/blt.env (the PEM file on this host)}"
KEY_FILE="${SNOWFLAKE_PRIVATE_KEY_PATH/#\~/$HOME}"
[[ -r "$KEY_FILE" ]] || { echo "Cannot read the private key file ${KEY_FILE}." >&2; exit 1; }
SNOWFLAKE_PRIVATE_KEY="$(cat "$KEY_FILE")"
export SNOWFLAKE_PRIVATE_KEY

ENV_ARGS=(-e SNOWFLAKE_PRIVATE_KEY)
for name in ACCOUNT USER ROLE WAREHOUSE DATABASE SCHEMA PRIVATE_KEY_PASSPHRASE TABLE_PREFIX; do
    var="SNOWFLAKE_${name}"
    [[ -n "${!var:-}" ]] && ENV_ARGS+=(-e "$var")
done

exec podman exec "${ENV_ARGS[@]}" "$CONTAINER" blt-snowflake "$@"
