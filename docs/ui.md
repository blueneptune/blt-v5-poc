# The web UI

**Status: started 2026-11-02.** The shell, the overview, the jobs page,
a page per job and the sources page are built (`ui/`), against
`/v1/jobs` and `/v1/sources`; not yet deployed. How to run it:
[ui/README.md](../ui/README.md). What it is for: [vision.md](vision.md)
section 4.

**Overdue sources (2026-11-23).** The sources page puts a banner over
the cards naming every source with no succeeded collection run (of any
mode) in the last `BLT_UI_COLLECTION_OVERDUE_HOURS` hours (default 12),
and colors those cards amber. The API decides (`GET
/v1/sources?overdue_hours=`): a source never collected counts from when
it was first seen, so a new one is not flagged before its first run ends.
Job collection (every run mode but inventory) is judged on its own: a
source whose inventory runs get through while no job-collection run has
succeeded in the window is named too ("job collection is failing while
inventory is succeeding ... Please investigate"), with `failing` only
when its latest job run did fail. Inventory is judged by its latest
run's status, not the clock - it runs twice a day, so it is often near
12 h old.

**Run now from a source card (2026-12).** For an admin, each card on the
sources page has a **Run now…** drop-down listing the runs that work on
that one source: Jobs, Inventory, Storage, Check, Backfill history - the
deployments whose flow takes exactly one source of that product. Choosing
one starts it with that source as its parameter and the deployment's
defaults for the rest; the page stays put, and the card says "Inventory
run started: <run>" (linking to Administration -> Runs) or why it did not
start. Which parameter names a source comes from the API
(`source_parameter` on `GET /v1/admin/deployments`, from the flow's
parameter names: `commcell(s)`, `account(s)`, `primary`/`primaries`); the
card's labels and their order are in `ui/src/lib/sources.ts`
(`runsFor`). The action checks the admin role again, as every
Administration action does; anyone else sees no control.

**Sources as cards or a list, grouped (2026.12.22.1).** The sources page
shows its sources as **Cards** or a **List** (one row each: product,
collector, last collected, jobs in the last 7 days), and groups them by
**None**, **Product** or **Collector**; the choice is in the address
(`/sources?view=list&group=collector`), so it can be bookmarked. A filter
box narrows them by name, product or collector. Grouped by collector,
blt's own worker comes first, then each remote collector, then any
source whose collector is not known (Prefect did not answer, or its block
is gone); an admin also sees whether each collector is online. The
collector comes from `GET /v1/sources` (`collector`: the work queue's
name, `default` for blt's own worker).

**Products (2026.12.22.1).** Every page shows a product the same way: its
name with its colour (`ui/src/lib/products.ts`, the one place to change
one; `ProductChip`). Source cards and list rows carry the colour down
their left edge; Administration -> Schedules groups its deployments by
product under a coloured heading (by the sources a flow takes, else by
its name, `blt-<product>-...`; blt's own work is grey); Administration ->
Runs has a **Source** column naming the sources each run was for (from
its parameters, or its source tags), each linked to that source's
collection runs. The colours follow each vendor's own where one is
published (Rubrik's green, Veeam's Viridis #00d15f) and are close to the
logos otherwise. They are never used for how a job or run went - those
keep the state colours - and always stand beside the product's name.

## Decisions (2026-11-02)

| | |
|---|---|
| Where | `ui/` in this repository: the front end of the blt platform, released with the API it reads. Its API types are generated from `docs/openapi.json` and CI fails when they drift. |
| Framework | SvelteKit 2 with Svelte 5, TypeScript, Tailwind 4, its Node server (adapter-node) - continuing what bartman_v2 started. |
| Talking to the API | Only from the UI's server side. The browser never sees the API key or, later, a user's token. |
| Sign-in | **One local admin account since 2026-11-05** ([admin.md](admin.md)): a scrypt hash in the environment, a signed HttpOnly session cookie, throttled. One function says who is asking (`$lib/server/auth`); every page and menu item already asks it, so Zitadel replaces that function and nothing else. |
| Filters | In the URL, so views are links. Default: backups, last 24 h (common-jobs decision 3). On wider screens the filter bar stays pinned and the table scrolls under it, its column headings kept at its top; the pin button lets it all scroll away, remembered per browser. |

## Libraries

In use: `openapi-typescript` + `openapi-fetch` (typed API calls),
`@lucide/svelte` (icons), `mode-watcher` (light/dark), Vitest, Playwright
(page tests, below). The card and button components
are bartman_v2's shadcn-style ones.

**Page tests.** `npm run test:pages` runs the production build (`node
build`, as the container does) against `ui/tests/fake-api.ts`: a small
Node server answering the four `/v1` calls the UI makes from 130 made-up
jobs (`ui/tests/fixtures.ts`). The UI calls the API from its server side,
so the browser cannot mock it; a real fake server can. The fake is typed
from `src/lib/api/schema.d.ts`, so when the API's answers change shape,
`npm run check` fails until it follows. Each test also fails on any
browser error. They cover every page, the filters, paging, search, the
pinned filter bar and headings at desktop, narrow and phone widths, and
light and dark. On a CI failure the report, screenshots and traces are
attached to the run as `playwright-report`.

Planned, each when a page needs it - not before:

| Need | Choice |
|---|---|
| Column chooser, per-product columns, sorting on the jobs page | TanStack Table (table-core), with TanStack Virtual for long lists |
| Forms: adding a data source | sveltekit-superforms + zod |
| Charts beyond the state bars | LayerChart |
| Menus, dialogs, comboboxes | bits-ui (shadcn-svelte) |

## Order of work

1. ~~Shell, overview, jobs, job page, sources~~ - done 2026-11-02.
2. ~~**In the lab**~~ - done in 2026.11.02: https://ui.blt.lab.ethos.home
   (`blt-ui` beside `blt-api`, step-ca certificate). **On the desktop**
   (deploy/up.sh) from 2026.11.02.1, on localhost only - see
   production-setup.md, "The web UI".
3. **Jobs page, richer**: column chooser and product-specific columns
   (vision 4.4), sorting, the inventory row a job ran on, a "last run"
   per source on the overview (collection health).
4. ~~**Page tests** with Playwright against an API with known data, in CI.~~
   Done after 2026.11.03: `ui/tests/pages.spec.ts`, run by CI's `ui` job.
5. **Sign-in**: a local admin account done 2026-11-05, with the
   Administration pages (sources, schedules, runs) that replace Prefect's
   UI - [admin.md](admin.md). Next: Zitadel, roles, saved per-user
   filters, role-scoped kinds.
6. Data sources and work pools (vision 4.2, 4.3).
