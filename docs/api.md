# blt's REST API

The API is the only thing that reads or writes blt's database. Collectors
post what they collect to it, and anything that reports on blt's data
should read it from the API too. The reference documentation is generated
from the code, so it can't drift from what the API actually does.

## Where to read it

| | Where |
|---|---|
| **Interactive** (Swagger UI): try every endpoint from the browser | `/docs` on a running API |
| **Reading** (ReDoc): one long page, good for reading through | `/redoc` |
| **Machine-readable** (OpenAPI 3.1): for Postman, Insomnia, client generators | `/openapi.json`, and [openapi.json](openapi.json) in this repository |
| **Ready-made imports** for Bruno, Postman and Insomnia, with an environment per install and common tasks | [api-tools/](api-tools/README.md) (`blt-api-collections` makes them) |

A running API is at:

| Where blt runs | API |
|---|---|
| Lab cluster | https://api.blt.lab.ethos.home/docs |
| podman (`deploy/up.sh`) | http://127.0.0.1:8088/docs |

To try an endpoint in `/docs`, click **Authorize** (top right) and paste
the API key: `BLT_API_KEY` in `config/blt.env`, or on the cluster the
`BLT_API_KEY` in the `blt-app` Secret in the `blt` namespace. After that, each endpoint's
**Try it out** button sends the key for you. `/healthz` is the only
endpoint that doesn't need it.

The docs pages need no key to *view*. They describe the API and contain
no data.

## What's in it

| Group | Paths | For |
|---|---|---|
| commvault: collection | `/v1/sources/commvault/{source_name}/...` last-run, runs, jobs, backfill | the Commvault collector; reading jobs |
| commvault: inventory and reports | `/v1/sources/commvault/{source_name}/...` objects, validation, instance-report | inventory runs; "is everything backed up" |
| rubrik | `/v1/sources/rubrik/{source_name}/...` last-run, runs, jobs | the Rubrik collector; reading Rubrik jobs |
| jobs | `/v1/jobs`, `/v1/jobs/summary`, `/v1/jobs/{id}` | every product's jobs in one shape (docs/common-jobs.md); the jobs page |
| sources | `/v1/sources` | every source of any product, with its id, when it was last collected, whether that is overdue (`overdue_hours`, default 12), and the collector that reaches it (`default`: blt's own worker; null when Prefect does not say) |
| infrastructure | `/v1/infrastructure/servers`, `/v1/infrastructure/servers/{name}`, `.../{name}/checks`, `/v1/infrastructure/power` | servers' health from their iDRACs: alerts, storage and enclosures, power and cooling, power drawn by server and rack; the check flow posts each check (docs/infrastructure.md) |
| mirror | `/v1/mirror/tables`, `/v1/mirror/tables/{schema}/{table}/rows` | every table, its columns and key, and its rows changed since a time: the Snowflake mirror (docs/snowflake.md) |
| source runs | `/v1/admin/sources/{source_type}/{source_name}/runs` | one source's collection runs and checks, newest first, paged with `next_offset` (docs/admin.md) |
| versions | `/v1/admin/versions` | which versions the API, Postgres, Prefect, blt's worker and each collector's machine run (docs/admin.md) |
| snowflake | `/v1/snowflake/runs`, `/v1/admin/snowflake` | the Snowflake mirror's runs, a line per table (the mirror posts each as it ends), and where it copies to (docs/snowflake.md) |
| health | `/healthz` | probes |

Paths are `/v1/sources/{source type}/{source name}/...`: the source type
is the product (`commvault`, `rubrik`, later `netbackup`, `veeam`), the
name is blt's own for that source. `/v1/sources` itself lists every
source with its UUID (`?type=rubrik` for one product's). blt's own
resources sit beside `/v1/sources`, not under it: `/v1/jobs` reads every
product's jobs in their common shape, and later users and saved views.

`GET /v1/jobs` pages with `limit`/`offset` like every list, and also
returns the number of matching jobs in an `X-Total-Count` header.

The overview at the top of `/docs` describes the conventions (times,
paging, errors, upserts), how versions work, and the steps of one
collection run.

## Versions

Everything but `/healthz` is under `/v1`. Additions - an endpoint, a
field, an optional parameter - go into `/v1`. A change that would break
a client goes into `/v2` beside it; `/v1` stays until every collector
has moved, then goes. The paths from before `/v1`
(`/commcells/{name}/...`, `/rubrik/{name}/...`) were removed in
2026.10.30.3; they answer 404.

## Keeping it current

The docs are written in the code:

- **an endpoint's** summary and group are in its `@router...` line, and
  its description is its docstring (`src/blt/api/app.py`,
  `src/blt/api/rubrik.py`);
- **a field's** description is its `Field(description=...)` in
  `src/blt/schemas.py` or `src/blt/rubrik/schemas.py`, and a model's is
  its docstring;
- **a request body's example** - what *Try it out* starts from - is its
  model's `json_schema_extra` examples, beside the fields;
- **the path parameters** (`source_name`, `run_id`, `job_id`) are
  described once, in `src/blt/api/docs.py`, with the overview and the
  groups.

After changing any of them, regenerate the copy in the repository:

```
uv run blt-openapi
```

CI fails if `docs/openapi.json` is out of date. It also fails if an
endpoint has no summary, description or group; a parameter, model or
field has no description; a request body has no example, or an example
that its own model would refuse; or an endpoint other than `/healthz`
doesn't ask for the key (`tests/test_api_docs.py`).
