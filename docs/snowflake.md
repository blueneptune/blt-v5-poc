# The Snowflake mirror

blt copies its whole database to a Snowflake schema of your own, once a
day: every table of every product, plus the assets with their verdicts,
both as they stand now and one row per asset per day. The copy is for
reporting and for joining blt's data with other data in Snowflake. blt
never reads it back.

## What lands in Snowflake

| Snowflake table | What it is |
|---|---|
| `COMMON_SOURCE`, `COMMON_JOB`, `COMMON_STORAGE`, `COMMON_STORAGE_SAMPLE` | every source, every product's jobs in one shape, storage and its samples |
| `COMMVAULT_*`, `RUBRIK_*`, `NETBACKUP_*` | each product's own tables: jobs with their `RAW` records, inventories (`*_SOURCE_OBJECT`), collection runs, SLPs, ... |
| `ASSET` | every asset as `/v1/assets` gives it now, verdict included (protected, stale, unprotected, excluded, unknown) |
| `ASSET_DAILY` | the same, one row per asset per day (`SNAPSHOT_DATE`): how protection changes over time |
| `BLT_MIRROR_STATE` | the mirror's own record: each table's watermark, rows in the last run, and when |

A blt table `schema.table` becomes `SCHEMA_TABLE`, with the same columns
upper-cased (`SNOWFLAKE_TABLE_PREFIX` goes in front, if set). Postgres
`jsonb` becomes `VARIANT`, so the products' raw records can be queried
with Snowflake's JSON paths (`RAW:clientName`). `timestamptz` becomes
`TIMESTAMP_TZ` (in UTC), and arrays become `ARRAY`. Every table has the
primary key it has in blt, and `ROW_CHANGED_AT`, the time blt last wrote
the row.

Columns follow blt: a column a release adds is added to the Snowflake
table on the next run. A column blt drops stays, and is empty from then
on.

## How a run works

1. **What changed.** Every table in blt's database has `row_changed_at`,
   set by Postgres itself on every insert and update (migration
   b5d1e8f3a7c4), so no write path can forget it. The mirror reads, through blt's API
   (`/v1/mirror`), each table's rows written since that table's
   watermark, less one hour. The hour covers a transaction that committed
   after the last read with an earlier time on its rows.
2. **Into Snowflake.** The rows go up as gzipped JSON-lines files to a
   temporary stage, are copied into a temporary table, and are then
   `MERGE`d into the real table on its primary key. A row read twice is
   merged twice, to the same result.
3. **Whole tables.** The first run reads every table whole, and so does a
   `full` run. NetBackup SLPs are read whole every time, because blt
   deletes the ones a primary no longer has, and a copy of "what changed"
   never shows what was deleted. These are replaced (`DELETE` and
   `INSERT`) in one transaction.
4. **The watermark moves last.** It is the newest `row_changed_at`
   loaded, and it is saved only after that table's load went in, so a
   failed run is read again next time.
5. **Assets.** `ASSET` is replaced with what `/v1/assets` says now, and
   today's rows are merged into `ASSET_DAILY`. A second run on the same
   day refreshes that day's rows rather than adding more.

The flow `blt-snowflake-mirror/daily` runs at 06:30 UTC, after the
morning inventories. Until the Snowflake target is set up (below), it
logs that there is nothing to do and finishes.

To run it at another time, set `BLT_SNOWFLAKE_CRON` in `config/blt.env`
(cron, UTC), e.g. `BLT_SNOWFLAKE_CRON=0 */4 * * *` for every four hours,
then `./deploy/up.sh`. Set it there rather than editing `prefect.yaml`:
`config/blt.env` is not part of the repository, so checking out a new
release keeps it.

## Setting it up (podman)

You need a Snowflake user with an RSA public key registered on it
(`ALTER USER ... SET RSA_PUBLIC_KEY = '...'`). It needs a role that may
use a warehouse, and may create tables and stages in the target schema.

1. Put the private key file on the blt host, outside the repository,
   readable only by the account that runs blt:
   ```
   install -m 600 rsa_key.p8 ~/.blt/snowflake_rsa_key.p8
   ```
2. Add the settings to `config/blt.env` (see `config/blt.env.example`,
   "Snowflake mirror"): `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`,
   `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`,
   `SNOWFLAKE_PRIVATE_KEY_PATH`, and `SNOWFLAKE_ROLE` or
   `SNOWFLAKE_PRIVATE_KEY_PASSPHRASE` if you need them.
3. Check the sign-in, and that the role may make tables there:
   ```
   deploy/snowflake.sh check
   ```
4. Save the settings as the Prefect block the flow reads. This is a
   "blt Snowflake target" named `default`, and it holds the key as PEM
   text, so it never passes through a form:
   ```
   deploy/snowflake.sh setup
   ```
5. Run it once now, rather than waiting for 06:30 UTC:
   ```
   deploy/snowflake.sh mirror
   ```
   Or use Administration -> Schedules -> blt-snowflake-mirror -> Run now.

`deploy/snowflake.sh` runs `blt-snowflake` in the worker container. It
hands over the settings and the key through the container's environment,
never on a command line, and nothing prints them. `mirror --full` reads
every table whole again, which is for after a restore, or if something
looks off.

To rotate the key, register the new public key on the Snowflake user,
point `SNOWFLAKE_PRIVATE_KEY_PATH` at the new private key, and run
`deploy/snowflake.sh setup` again.

## Watching it: Administration -> Snowflake

The page shows where the mirror copies to (the block's account,
database, schema, warehouse and user - never the key), its schedule
with the next and last run, and buttons to pause it or run it now
(optionally reading every table whole).

Below that are its runs, newest first. Each run - the schedule's, Run
now, or `deploy/snowflake.sh mirror` - posts what it did to blt as it
ends (`POST /v1/snowflake/runs`): when, how long, completed or failed
and why, and a line per table with the rows it copied and whether it
read the table whole or only what changed since. A failed run lists
the tables it got through before it stopped. blt keeps them in
`common.mirror_run` and `common.mirror_run_table`, which are mirrored
like every other table (`COMMON_MIRROR_RUN`, `COMMON_MIRROR_RUN_TABLE`).
Open a run for its tables; Log opens the flow run's log (runs from
`deploy/snowflake.sh` have none: they say "by hand").

## Querying it

```sql
-- What nothing protects, by source, as of the last run
SELECT SOURCE_TYPE, SOURCE_NAME, KIND, COUNT(*) AS ASSETS
FROM ASSET WHERE VERDICT = 'unprotected' AND PRESENT
GROUP BY 1, 2, 3 ORDER BY 4 DESC;

-- How the unprotected count moved over the last 30 days
SELECT SNAPSHOT_DATE, COUNT_IF(VERDICT = 'unprotected') AS UNPROTECTED, COUNT(*) AS ALL_ASSETS
FROM ASSET_DAILY WHERE SNAPSHOT_DATE >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1 ORDER BY 1;

-- A NetBackup job's raw record
SELECT JOB_ID, RAW:policyName::STRING AS POLICY, RAW:status AS STATUS
FROM NETBACKUP_JOB ORDER BY START_TIME DESC LIMIT 20;
```

## Not yet

- Rows blt deletes from tables other than SLPs: today none are deleted.
  If that changes, such a table is added to `FULL` in
  `src/blt/api/mirror.py`.
- Reading data back out of Snowflake as a blt source (ServiceNow through
  Snowflake). `blt.snowflake.settings` (`connect`) is built to be shared
  by that.
