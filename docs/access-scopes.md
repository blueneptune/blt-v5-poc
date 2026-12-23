# Who sees what: access by customer (workday_id)

**Status: planned, not built (proposed 2026-12-23).** This comes after
single sign-on (SSO). Today every signed-in user sees every source; roles
(`operations`, `engineering`, `admin`, in `ui/src/lib/server/auth.ts`)
decide only which pages a user may open.

## The need

A customer whose data must stay with US staff must not be visible to
global staff: not on any page, in any count, in any API answer, or in the
Snowflake copy. This has to hold all the way down to single objects,
because one source can serve many customers (an MSP CommCell, a shared
NetBackup primary).

## The idea

**Every object carries a `workday_id`, and a user sees an object only if
one of their groups is granted that `workday_id`.** A region is not a
second mechanism. It is a property of a `workday_id`, so "US staff" means
"every `workday_id` whose region is US". A grant can name single ids, a
region, or everything (`global`).

| Piece | What it holds |
|---|---|
| `common.scope` | one row per `workday_id`: its name and region (and later other attributes) |
| `common.object_scope` | `(source_type, kind, object id) -> workday_id`, with how it was set (`rule`, `manual`) |
| `common.scope_rule` | rules that assign `workday_id`s (below), in order |
| `common.grant` | `group -> workday_ids / regions / global`, alongside the role |

### How an object gets its `workday_id`

Objects inherit from their parent, and the most specific setting wins:
source -> client / asset -> job, and source -> storage target.

- **A single-customer source:** set once on the source, and everything
  under it inherits.
- **A shared source:** set by rules that use what the product already
  knows:
  - Commvault: company or client group;
  - Metallic: tenant;
  - Rubrik: organization or SLA domain;
  - NetBackup: policy or client name pattern.
- **Best of all:** ServiceNow's CMDB company, through the Snowflake import
  (step 2 of that plan). That gives one source of truth, matched to
  assets by name or serial.
- **Anything a rule doesn't cover is *unassigned*.** Only `global` sees
  it, and Administration lists it to be resolved. Nothing is visible by
  accident.

### Where it is enforced

- **In the API, on every read.** Each query is limited to the caller's
  `workday_id`s. The UI never filters on its own.
- **In Postgres row-level security, as a backstop.** The API sets
  `blt.scopes` for the session, so a forgotten `WHERE` cannot leak.
- **On API keys.** Each key gets a grant too: a report key for one
  customer sees only that customer.

## The hard parts

- **Shared infrastructure** (storage pools, MediaAgents, iDRAC servers)
  belongs to no single customer. Option: show it only to an
  infrastructure grant, or show its totals without per-customer detail.
- **Counts and charts** (summaries, Sankey, overdue banners) must be
  worked out over visible rows only. A count can reveal that a hidden
  customer exists. `common.asset` stays one cache and is filtered when
  read.
- **The Snowflake mirror** copies everything. Each mirrored table gets a
  `workday_id` column, and Snowflake row access policies (or one view
  per scope) apply the same grants there.
- **Prefect and run logs** name clients. Administration (Runs, logs,
  Prefect itself) stays `global`-only.
- **Audit:** grant changes and manual assignments are logged with who
  made them and when.

## Steps

Each step is a branch of its own:

1. SSO (OIDC), with groups from the identity provider.
2. `common.scope`, loaded from Workday (or ServiceNow), plus manual entry.
3. Assignment: on sources, then rules, then the Unassigned list.
4. Enforcement in the API and row-level security, with tests that every
   endpoint honours it.
5. Grants on API keys, and the Snowflake row access policies.

## Questions

- What exactly is a `workday_id`: the customer's account in Workday, or
  an org unit or cost centre? Where does blt read it from: Workday
  itself, or ServiceNow through Snowflake?
- Can one object belong to more than one `workday_id` (shared
  infrastructure, a client serving two customers)?
- Is the US-only requirement data residency (it must not leave the US)
  or visibility (staff outside the group must not see it)? Residency
  also constrains where blt and the Snowflake copy are hosted.
- Which identity provider (Entra ID, Okta, ...) supplies the groups?
- Does `admin` imply `global`, or are those kept apart?
