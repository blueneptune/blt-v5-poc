"""`/v1/assets`: what every backup source says exists, in one shape.

Each product keeps its own inventory table (commvault.source_object,
rubrik.source_object, netbackup.source_object), as each says it: this
reads them side by side and says, of every row, the one thing the Assets page asks - is it backed
up? Nothing is merged across sources here: a server that is a Commvault
client and a Rubrik VM is two rows (docs/asset-refinery.md is about
linking them).

The verdict:

- **protected**: the source protects it, and its last backup is within
  `stale_days`;
- **stale**: the source protects it, but has no backup that recent;
- **unprotected**: the source knows of it and nothing protects it - the
  "discovered, not backed up" list. A NetBackup client only in
  deactivated policies is unprotected, its `deactivated_policies`
  naming them;
- **excluded**: deliberately left out (Commvault's excluded SLA,
  Rubrik's Do Not Protect, SQL Server's tempdb in NetBackup);
- **unknown**: the source does not say (a Commvault instance, or a row
  inventoried before blt recorded protection).

A NetBackup host's or VM's last backup is the asset service's own where
it gives one, else the newest successful backup job blt holds for it
(the same rules as blt.api.netbackup.last_backup_from_jobs, here in
SQL): NetBackup's asset service says nothing of a host's backups.

Working all that out takes a while over a big estate (every product's
inventory, and NetBackup's job history for the last backups), so it is
kept in **common.asset** - blt's common layer for assets, as common.job
is for jobs - and the requests read that. `refresh()` rewrites the rows
that changed. A request that finds the products' tables changed since
the last refresh answers from what is kept and refreshes it after
(`BLT_ASSETS_REFRESH_WAIT=true`: before - for tests); only the very first
waits. Only the verdict is worked out per request: it depends on the
`stale_days` asked for.
"""

# No `from __future__ import annotations`: see app.py - the routes are
# defined inside a factory, and FastAPI resolves their annotations at
# runtime.

import logging
import re
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel
from pydantic import Field as PydanticField
from sqlalchemy import Column, DateTime, Index, String, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, Session, SQLModel

from blt.netbackup.schemas import VM_POLICY_TYPES

from .docs import UNAUTHORIZED

# The standard library's: the API image has no loguru.
logger = logging.getLogger(__name__)

Kind = Literal["host", "vm", "database", "instance", "file_system", "m365", "other"]
Verdict = Literal["protected", "stale", "unprotected", "excluded", "unknown"]
VERDICTS: tuple[Verdict, ...] = ("protected", "stale", "unprotected", "excluded", "unknown")
SourceType = Literal["commvault", "rubrik", "netbackup"]

# Rubrik's object types (VmwareVirtualMachine, Mssql, O365Mailbox,
# LinuxFileset, Ec2Instance, ...) by what they are: the first rule with a
# pattern matching the lower-cased type wins. LIKE patterns, so the same
# rules sort a row in Postgres (_rubrik_kind_sql) and here (rubrik_kind).
_RUBRIK_KINDS: tuple[tuple[Kind, tuple[str, ...]], ...] = (
    ("m365", ("o365%", "exchange%", "microsoft365%")),
    ("file_system", ("%fileset%", "%volumegroup%", "nasshare", "nas")),
    ("vm", ("%virtualmachine%", "%vm", "%instance", "%ec2%")),
    (
        "database",
        (
            "%mssql%",
            "%oracle%",
            "%database%",
            "%db2%",
            "%saphana%",
            "%mongo%",
            "%postgres%",
            "%mysql%",
            "%sql%",
        ),
    ),
    ("host", ("physicalhost", "windowshost", "linuxhost", "host")),
)


def _like(pattern: str) -> re.Pattern[str]:
    return re.compile("^" + ".*".join(re.escape(p) for p in pattern.split("%")) + "$")


def rubrik_kind(object_type: str | None) -> Kind:
    t = (object_type or "").lower()
    for kind, patterns in _RUBRIK_KINDS:
        if any(_like(p).match(t) for p in patterns):
            return kind
    return "other"


def _rubrik_kind_sql(column: str) -> str:
    whens = " ".join(
        f"WHEN {' OR '.join(f'lower({column}) LIKE {chr(39)}{p}{chr(39)}' for p in patterns)} "
        f"THEN '{kind}'"
        for kind, patterns in _RUBRIK_KINDS
    )
    return f"CASE {whens} ELSE 'other' END"


def verdict(
    protection: str | None, last_backup_at: datetime | None, now: datetime, stale_days: float
) -> Verdict:
    if protection == "excluded":
        return "excluded"
    if protection == "unprotected":
        return "unprotected"
    if protection != "protected":
        return "unknown"
    if last_backup_at is None or last_backup_at < now - timedelta(days=stale_days):
        return "stale"
    return "protected"


def _ts(*, nullable: bool = True) -> Any:
    return Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=nullable))


class AssetRow(SQLModel, table=True):
    """common.asset: one thing one source says exists, as refresh() last
    worked it out (migration f6c2a8e4b1d9)."""

    __tablename__ = "asset"
    __table_args__ = (
        Index(
            "ix_asset_listing",
            "present",
            "source_type",
            "source_name",
            "kind",
            text("lower(name)"),
            "id",
        ),
        {"schema": "common"},
    )

    source_type: str = Field(primary_key=True)
    id: str = Field(primary_key=True)
    source_name: str
    kind: str
    source_kind: str | None = None
    name: str
    app_type: str | None = None
    plan: str | None = None
    protection: str | None = None
    last_backup_at: datetime | None = _ts()
    present: bool
    first_seen_at: datetime = _ts(nullable=False)
    last_seen_at: datetime = _ts(nullable=False)
    location: str | None = None
    deactivated_policies: list[str] | None = Field(
        default=None, sa_column=Column(ARRAY(String()), nullable=True)
    )


class AssetRefresh(SQLModel, table=True):
    """common.asset_refresh: its one row says what the last refresh saw."""

    __tablename__ = "asset_refresh"
    __table_args__ = {"schema": "common"}

    id: int = Field(default=1, primary_key=True)
    # When each table it reads last changed, as _SEEN gives it.
    seen: str
    refreshed_at: datetime = _ts(nullable=False)
    seconds: float


class Asset(BaseModel):
    """One thing one source says exists."""

    id: str = PydanticField(description="blt's id for the row, in its product's inventory.")
    source_type: SourceType = PydanticField(
        description="The product: commvault, rubrik or netbackup."
    )
    source_name: str = PydanticField(description="The CommCell, RSC account or primary.")
    kind: Kind = PydanticField(
        description="What it is: host, vm, database, instance, file_system, m365 or other."
    )
    source_kind: str | None = PydanticField(
        description="What the product calls it: client, VmwareVirtualMachine, Mssql, ..."
    )
    name: str = PydanticField(description="Its name, as the source shows it.")
    location: str | None = PydanticField(
        description="Where it is: a database's instance and host, a VM's hypervisor, ..."
    )
    app_type: str | None = PydanticField(
        description='Its engine or platform: "SQL Server", "Oracle", "VMW", ...'
    )
    plan: str | None = PydanticField(description="The plan or SLA domain protecting it.")
    protection: str | None = PydanticField(
        description="protected, unprotected or excluded, as the source sees it."
    )
    verdict: Verdict = PydanticField(description="See the tag's description.")
    deactivated_policies: list[str] | None = PydanticField(
        default=None,
        description=(
            "Unprotected, but named in these deactivated policies (NetBackup): "
            "turning one back on would protect it."
        ),
    )
    last_backup_at: AwareDatetime | None = PydanticField(description="Its latest backup.")
    present: bool = PydanticField(description="Listed by the source's latest inventory.")
    first_seen_at: AwareDatetime = PydanticField(description="When an inventory first listed it.")
    last_seen_at: AwareDatetime = PydanticField(description="When an inventory last listed it.")


class AssetCount(BaseModel):
    """How many of one source's assets of one kind have one verdict."""

    source_type: SourceType = PydanticField(description="The product.")
    source_name: str = PydanticField(description="The CommCell, RSC account or primary.")
    kind: Kind = PydanticField(description="What they are.")
    verdict: Verdict = PydanticField(description="Their verdict.")
    count: int = PydanticField(description="How many.")


class AssetSummary(BaseModel):
    """How many assets each source has of each kind, by verdict."""

    stale_days: float = PydanticField(description="The window the verdicts used.")
    counts: list[AssetCount] = PydanticField(description="One row per source, kind and verdict.")
    last_inventory: dict[str, AwareDatetime | None] = PydanticField(
        description="Each source (type/name) and when its inventory last listed anything."
    )


# A NetBackup host's or VM's newest successful backup job, for those the
# asset service gives no last backup: by the names its jobs would carry
# as their client - a host's name and aliases, in jobs of the host
# policies it is a client of; a VM's display, host or DNS name, in jobs
# of VM policies. The jobs are boiled down first, in one pass, to the
# newest per client and policy (hundreds of thousands of jobs, a few
# thousand clients): matched job by job, a refresh took minutes.
_VM_TYPES = ", ".join(f"'{t}'" for t in sorted(VM_POLICY_TYPES))
# A successful backup job - exactly ix_netbackup_job_good_backups'
# condition (migration f6c2a8e4b1d9), so it is read from that index alone.
_GOOD_BACKUP = (
    "upper(job_type) IN ('BACKUP', 'DBBACKUP', 'SNAPSHOT') AND upper(state) = 'DONE' "
    "AND status IN (0, 1) AND client_name IS NOT NULL AND end_time IS NOT NULL"
)
_NETBACKUP_LAST = f"""
nb_jobs AS MATERIALIZED (
    SELECT primary_id, client, policy_name,
           regexp_replace(upper(coalesce(policy_type, '')), '[-_ ]', '', 'g') AS policy_type,
           ended_at
    FROM (
        SELECT primary_id, lower(client_name) AS client, policy_name, policy_type,
               max(end_time) AS ended_at
        FROM netbackup.job
        WHERE {_GOOD_BACKUP}
        GROUP BY primary_id, lower(client_name), policy_name, policy_type
    ) newest
),
nb_names AS MATERIALIZED (
    SELECT o.id, o.primary_id, o.kind, o.attributes, lower(n) AS client
    FROM netbackup.source_object o,
         LATERAL unnest(CASE o.kind
             WHEN 'host' THEN ARRAY[o.name] || ARRAY(
                 SELECT jsonb_array_elements_text(CASE
                     WHEN jsonb_typeof(o.attributes->'identifiers'->'aliases') = 'array'
                     THEN o.attributes->'identifiers'->'aliases' ELSE '[]'::jsonb END))
             ELSE ARRAY[o.name, o.attributes->'identifiers'->>'host_name',
                        o.attributes->'identifiers'->>'dns_name',
                        o.attributes->'identifiers'->>'display_name'] END) AS n
    WHERE o.last_backup_at IS NULL AND o.kind IN ('host', 'vm') AND n <> ''
),
nb_last AS (
    SELECT n.id, max(j.ended_at) AS ended_at
    FROM nb_names n
    JOIN nb_jobs j ON j.primary_id = n.primary_id AND j.client = n.client
    WHERE CASE n.kind
          WHEN 'host' THEN jsonb_typeof(n.attributes->'policies') = 'array'
                           AND n.attributes->'policies' @> to_jsonb(j.policy_name)
          ELSE j.policy_type IN ({_VM_TYPES}) END
    GROUP BY n.id
),"""

# Every inventory, in one shape, each row with its kind and protection
# worked out in Postgres: what refresh() keeps in common.asset. A
# Commvault row's location is its parent's name, and that one's parent's.
_COLUMNS = (
    "source_type, id, source_name, kind, source_kind, name, app_type, plan, protection, "
    "last_backup_at, present, first_seen_at, last_seen_at, location, deactivated_policies"
)
_KEEP = ", ".join(c.strip() for c in _COLUMNS.split(",")[2:])
# Refreshing: the rows worked out afresh into a temporary table, then
# common.asset changed to match - new and changed rows written, gone ones
# deleted, the rest left alone (the mirror copies only what changed).
_BUILD = text(
    f"""
CREATE TEMPORARY TABLE asset_new ON COMMIT DROP AS
WITH {_NETBACKUP_LAST}
rows AS (
    SELECT o.id::text AS id, 'commvault' AS source_type, c.name AS source_name,
           CASE o.kind WHEN 'client' THEN 'host' WHEN 'instance' THEN 'instance'
                WHEN 'database' THEN 'database' WHEN 'vm' THEN 'vm' ELSE 'other' END AS kind,
           o.kind AS source_kind, o.name, o.app_type, o.plan, o.protection,
           o.last_backup_at, o.present, o.first_seen_at, o.last_seen_at,
           NULLIF(concat_ws(' / ', NULLIF(gp.name, ''), NULLIF(p.name, '')), '') AS location,
           NULL::text[] AS deactivated_policies
    FROM commvault.source_object o
    JOIN commvault.commcell c ON c.id = o.commcell_id
    LEFT JOIN commvault.source_object p ON p.id = o.parent_id
    LEFT JOIN commvault.source_object gp ON gp.id = p.parent_id
    UNION ALL
    SELECT o.id::text, 'rubrik', a.name, {_rubrik_kind_sql("o.kind")}, o.kind, o.name, NULL,
           o.sla_domain_name,
           CASE lower(o.protection_status) WHEN 'protected' THEN 'protected'
                WHEN 'nosla' THEN 'unprotected' WHEN 'donotprotect' THEN 'excluded' END,
           o.last_snapshot, o.present, o.first_seen_at, o.last_seen_at, o.location, NULL
    FROM rubrik.source_object o
    JOIN rubrik.account a ON a.id = o.account_id
    UNION ALL
    SELECT o.id::text, 'netbackup', p.name, o.kind, o.kind, o.name, o.app_type, o.plan,
           o.protection, coalesce(o.last_backup_at, l.ended_at), o.present, o.first_seen_at,
           o.last_seen_at, o.location,
           CASE WHEN o.protection = 'unprotected'
                 AND jsonb_typeof(o.attributes->'inactive_policies') = 'array'
                 AND jsonb_array_length(o.attributes->'inactive_policies') > 0
                THEN ARRAY(SELECT jsonb_array_elements_text(o.attributes->'inactive_policies')
                           ORDER BY 1) END
    FROM netbackup.source_object o
    JOIN netbackup.primary_server p ON p.id = o.primary_id
    LEFT JOIN nb_last l ON l.id = o.id
)
SELECT {_COLUMNS} FROM rows
"""
)
# deactivated_policies is varchar[] in the table, text[] as worked out.
_CHANGED = " OR ".join(
    f"CAST(a.{c} AS text[]) IS DISTINCT FROM CAST(n.{c} AS text[])"
    if c == "deactivated_policies"
    else f"a.{c} IS DISTINCT FROM n.{c}"
    for c in (c.strip() for c in _KEEP.split(","))
)
_WRITE = text(
    f"""
INSERT INTO common.asset ({_COLUMNS})
SELECT {", ".join(f"n.{c.strip()}" for c in _COLUMNS.split(","))}
FROM asset_new n
LEFT JOIN common.asset a ON a.source_type = n.source_type AND a.id = n.id
WHERE a.id IS NULL OR {_CHANGED}
ON CONFLICT (source_type, id) DO UPDATE SET
    ({_KEEP}) = ROW({", ".join(f"EXCLUDED.{c.strip()}" for c in _KEEP.split(","))})
"""
)
_PRUNE = text("""
DELETE FROM common.asset a
WHERE NOT EXISTS (SELECT 1 FROM asset_new n WHERE n.source_type = a.source_type AND n.id = a.id)
""")
# When each table the rows come from last changed (row_changed_at, which
# the database sets, migration b5d1e8f3a7c4): different from what the
# last refresh saw means refresh again. Indexed, so cheap.
_SEEN_TABLES = (
    "commvault.commcell",
    "commvault.source_object",
    "rubrik.account",
    "rubrik.source_object",
    "netbackup.primary_server",
    "netbackup.source_object",
    "netbackup.job",
)
_SEEN = text(
    "SELECT concat_ws('|', "
    + ", ".join(f"(SELECT max(row_changed_at) FROM {t})::text" for t in _SEEN_TABLES)
    + ", (SELECT count(*) FROM commvault.source_object)::text"
    + ", (SELECT count(*) FROM rubrik.source_object)::text"
    + ", (SELECT count(*) FROM netbackup.source_object)::text)"
)
# One refresh at a time, across the API's workers.
_LOCK_KEY = 0x626C7461  # "blta"

# What the requests read: the kept rows, each with its verdict.
_ASSETS = """
WITH assets AS (
    SELECT *,
           CASE WHEN protection = 'excluded' THEN 'excluded'
                WHEN protection = 'unprotected' THEN 'unprotected'
                WHEN protection IS DISTINCT FROM 'protected' THEN 'unknown'
                WHEN last_backup_at IS NULL OR last_backup_at < :since THEN 'stale'
                ELSE 'protected' END AS verdict
    FROM common.asset
)
"""

_WHERE = """
WHERE present = :present
  AND (CAST(:source_type AS text) IS NULL OR source_type = :source_type)
  AND (CAST(:source AS text) IS NULL OR source_name = :source)
  AND (CAST(:kinds AS text[]) IS NULL OR kind = ANY(CAST(:kinds AS text[])))
  AND (CAST(:verdicts AS text[]) IS NULL OR verdict = ANY(CAST(:verdicts AS text[])))
  AND (CAST(:name AS text) IS NULL OR name ILIKE :name ESCAPE '\\')
"""
_LIST = text(
    _ASSETS
    + f"SELECT {_COLUMNS}, verdict, count(*) OVER () AS total FROM assets"
    + _WHERE
    + "ORDER BY source_type, source_name, kind, lower(name), id LIMIT :limit OFFSET :offset"
)
_TOTAL = text(_ASSETS + "SELECT count(*) FROM assets" + _WHERE)

_COUNTS = text(
    _ASSETS
    + """
SELECT source_type, source_name, kind, verdict, count(*) FILTER (WHERE present) AS count,
       max(last_seen_at) AS last_seen
FROM assets GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4
"""
)


def refresh(session: Session, *, wait: bool = True) -> float | None:
    """Rewrite common.asset's changed rows from every product's tables.
    Returns how long it took, or None if another refresh held the lock
    (`wait=False`) - that one brings the rows up to date."""
    if wait:
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    elif not session.execute(
        text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _LOCK_KEY}
    ).scalar_one():
        return None
    started = time.monotonic()
    seen = session.execute(_SEEN).scalar_one()
    session.execute(_BUILD, {})
    session.execute(text("ANALYZE asset_new"))
    session.execute(_WRITE)
    session.execute(_PRUNE)
    seconds = time.monotonic() - started
    stmt = text("""
        INSERT INTO common.asset_refresh (id, seen, refreshed_at, seconds)
        VALUES (1, :seen, now(), :seconds)
        ON CONFLICT (id) DO UPDATE SET seen = EXCLUDED.seen,
            refreshed_at = EXCLUDED.refreshed_at, seconds = EXCLUDED.seconds
    """)
    session.execute(stmt, {"seen": seen, "seconds": seconds})
    session.commit()
    logger.info("common.asset refreshed in %.1fs", seconds)
    return seconds


def _refresh_later(engine: Any) -> None:
    """A refresh after the response, on a session of its own."""
    try:
        with Session(engine) as session:
            refresh(session, wait=False)
    except Exception:  # noqa: BLE001 - the next request tries again
        logger.exception("common.asset refresh failed")


def refresh_if_changed(engine: Any) -> None:
    """Refresh common.asset if the products' tables changed since it last
    was (or it never was): the API does this as it starts."""
    try:
        with Session(engine) as session:
            kept = session.execute(
                text("SELECT seen FROM common.asset_refresh")
            ).scalar_one_or_none()
            if kept != session.execute(_SEEN).scalar_one():
                session.rollback()
                refresh(session, wait=False)
    except Exception as error:  # noqa: BLE001 - a request refreshes it instead
        logger.warning("common.asset refresh at start failed: %s", str(error).splitlines()[0])


def _contains(value: str) -> str:
    """A LIKE pattern for "contains value", its own % and _ taken literally."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


StaleDays = Annotated[
    float,
    Query(gt=0, le=365, description="A protected asset with no backup this recent is stale."),
]


def assets_router(
    get_session: Callable[[], Iterator[Session]],
    require_api_key: Callable[..., None],
    *,
    refresh_wait: bool = False,
) -> APIRouter:
    SessionDep = Annotated[Session, Depends(get_session)]

    def current(session: Session, background: BackgroundTasks) -> None:
        """Keep common.asset up to date: refresh now if it never was (or
        `refresh_wait`), else after the response if the products' tables
        changed since."""
        kept = session.execute(text("SELECT seen FROM common.asset_refresh")).scalar_one_or_none()
        if kept is None or refresh_wait:
            if kept is None or kept != session.execute(_SEEN).scalar_one():
                refresh(session)
            return
        if kept != session.execute(_SEEN).scalar_one():
            background.add_task(_refresh_later, session.get_bind())

    router = APIRouter(
        prefix="/assets",
        tags=["assets"],
        dependencies=[Depends(require_api_key)],
        responses=UNAUTHORIZED,
    )

    @router.get("", summary="Every asset every source knows of, with its verdict")
    def list_assets(
        session: SessionDep,
        response: Response,
        background: BackgroundTasks,
        stale_days: StaleDays = 7,
        source_type: Annotated[SourceType | None, Query(description="One product.")] = None,
        source: Annotated[str | None, Query(description="One CommCell or account.")] = None,
        kind: Annotated[list[Kind] | None, Query(description="Repeat for several.")] = None,
        verdict_: Annotated[
            list[Verdict] | None,
            Query(alias="verdict", description="Repeat for several: `?verdict=unprotected`."),
        ] = None,
        name: Annotated[str | None, Query(description="Part of its name, any case.")] = None,
        present: Annotated[
            bool, Query(description="false: things the latest inventory no longer lists.")
        ] = True,
        limit: Annotated[int, Query(ge=1, le=5000, description="Page size.")] = 1000,
        offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    ) -> list[Asset]:
        """By source, kind, then name. The `X-Total-Count` header holds
        how many match, for paging."""
        current(session, background)
        params = {
            "since": datetime.now(UTC) - timedelta(days=stale_days),
            "present": present,
            "source_type": source_type,
            "source": source,
            "kinds": list(kind) if kind else None,
            "verdicts": list(verdict_) if verdict_ else None,
            "name": _contains(name) if name else None,
        }
        rows = session.execute(_LIST, {**params, "limit": limit, "offset": offset}).mappings().all()
        # Past the end there is no row to carry the count; a pager still wants it.
        total = rows[0]["total"] if rows else session.execute(_TOTAL, params).scalar_one()
        response.headers["X-Total-Count"] = str(total)
        return [Asset.model_validate({k: v for k, v in r.items() if k != "total"}) for r in rows]

    @router.get("/summary", summary="How many assets of each kind, by source and verdict")
    def summary(
        session: SessionDep, background: BackgroundTasks, stale_days: StaleDays = 7
    ) -> AssetSummary:
        """Counts of what the latest inventories list (present rows only)."""
        current(session, background)
        rows = session.execute(
            _COUNTS, {"since": datetime.now(UTC) - timedelta(days=stale_days)}
        ).mappings()
        counts: list[AssetCount] = []
        last: dict[str, datetime | None] = {}
        for r in rows:
            key = f"{r['source_type']}/{r['source_name']}"
            last[key] = max(filter(None, (last.get(key), r["last_seen"])), default=None)
            if r["count"]:
                counts.append(
                    AssetCount(
                        source_type=r["source_type"],
                        source_name=r["source_name"],
                        kind=r["kind"],
                        verdict=r["verdict"],
                        count=r["count"],
                    )
                )
        return AssetSummary(
            stale_days=stale_days,
            counts=counts,
            last_inventory=last,  # type: ignore[arg-type]
        )

    return router
