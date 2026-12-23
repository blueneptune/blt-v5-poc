"""common.source: every CommCell and RSC account gets one row, with a UUID,
made the first time a run starts for it - and the migration gives one to
each source collected before it existed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from alembic import command
from conftest import API_KEY
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from blt.api.migrate import alembic_config
from blt.api.prefect import PrefectApi

RUN = {"mode": "delta", "started_at": "2026-11-02T12:00:00Z", "lookup_seconds": 3900}


def test_a_source_is_made_the_first_time_a_run_starts(http: TestClient) -> None:
    assert http.get("/v1/sources").json() == []
    for path in ("commvault/cv-toaster", "rubrik/work", "commvault/cv-toaster"):
        assert http.post(f"/v1/sources/{path}/runs", json=RUN).status_code == 201

    sources = http.get("/v1/sources").json()
    assert [(s["type"], s["name"]) for s in sources] == [
        ("commvault", "cv-toaster"),
        ("rubrik", "work"),
    ]
    assert all(uuid.UUID(s["id"]) for s in sources)
    rubrik = http.get("/v1/sources", params={"type": "rubrik"}).json()
    assert [s["name"] for s in rubrik] == ["work"]


def test_one_name_under_two_products_is_two_sources(http: TestClient) -> None:
    for path in ("commvault/lab", "rubrik/lab"):
        http.post(f"/v1/sources/{path}/runs", json=RUN)
    ids = {s["type"]: s["id"] for s in http.get("/v1/sources").json()}
    assert set(ids) == {"commvault", "rubrik"} and ids["commvault"] != ids["rubrik"]


def test_the_product_rows_point_at_their_source(http: TestClient, database_url: str) -> None:
    http.post("/v1/sources/commvault/cv-toaster/runs", json=RUN)
    http.post("/v1/sources/rubrik/work/runs", json=RUN)
    ids = {s["name"]: s["id"] for s in http.get("/v1/sources").json()}

    engine = create_engine(database_url)
    with engine.connect() as connection:
        commcell = connection.execute(text("SELECT source_id FROM commvault.commcell")).scalar()
        account = connection.execute(text("SELECT source_id FROM rubrik.account")).scalar()
    engine.dispose()
    assert str(commcell) == ids["cv-toaster"] and str(account) == ids["work"]


def test_sources_need_the_key(http: TestClient) -> None:
    assert http.get("/v1/sources", headers={"X-API-Key": "wrong"}).status_code == 401


def test_the_migration_gives_existing_sources_a_row(database_url: str) -> None:
    config = alembic_config()
    command.downgrade(config, "d4a2b6c8e9f1")
    created = datetime(2026, 10, 5, 9, 0, tzinfo=UTC)
    engine = create_engine(database_url)
    with engine.begin() as connection:
        for table in ("commvault.commcell", "rubrik.account"):
            connection.execute(
                text(f"INSERT INTO {table} (name, created_at) VALUES ('old', :at)"),
                {"at": created},
            )

    command.upgrade(config, "head")

    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT type, name, created_at, id FROM common.source ORDER BY type")
        ).all()
        linked = connection.execute(
            text(
                "SELECT count(*) FROM common.source s "
                "JOIN commvault.commcell c ON c.source_id = s.id AND s.type = 'commvault' "
            )
        ).scalar()
    engine.dispose()
    assert [(r.type, r.name, r.created_at) for r in rows] == [
        ("commvault", "old", created),
        ("rubrik", "old", created),
    ]
    assert linked == 1

    # And back down again cleanly.
    command.downgrade(config, "d4a2b6c8e9f1")
    command.upgrade(config, "head")


def _collect(
    http: TestClient, path: str, status: str, finished_at: datetime, mode: str = "delta"
) -> None:
    run = http.post(f"/v1/sources/{path}/runs", json={**RUN, "mode": mode}).json()
    finish = {"status": status, "finished_at": finished_at.isoformat(), "jobs_collected": 0}
    assert http.post(f"/v1/sources/{path}/runs/{run['id']}/finish", json=finish).status_code == 200


def test_a_source_is_overdue_when_no_run_succeeded_in_the_window(http: TestClient) -> None:
    now = datetime.now(UTC)
    _collect(http, "commvault/fresh", "succeeded", now - timedelta(hours=1))
    _collect(http, "rubrik/old", "succeeded", now - timedelta(hours=20))
    _collect(http, "rubrik/old", "failed", now - timedelta(minutes=5))  # a failure does not count
    _collect(http, "netbackup/nbu", "succeeded", now - timedelta(hours=13))

    sources = {s["name"]: s for s in http.get("/v1/sources").json()}
    assert {n: s["overdue"] for n, s in sources.items()} == {
        "fresh": False,
        "old": True,
        "nbu": True,
    }
    last = datetime.fromisoformat(sources["old"]["last_collected_at"])
    assert abs(last - (now - timedelta(hours=20))) < timedelta(seconds=1)

    # The window is the caller's: a day leaves the 13- and 20-hour-old ones in time.
    wide = {
        s["name"]: s["overdue"]
        for s in http.get("/v1/sources", params={"overdue_hours": 24}).json()
    }
    assert wide == {"fresh": False, "old": False, "nbu": False}


def test_a_new_source_is_not_overdue_before_its_first_run_finishes(http: TestClient) -> None:
    http.post("/v1/sources/commvault/new/runs", json=RUN)
    [source] = http.get("/v1/sources").json()
    assert source["last_collected_at"] is None and source["overdue"] is False


def test_job_collection_failing_while_inventory_succeeds_is_told_apart(http: TestClient) -> None:
    now = datetime.now(UTC)
    _collect(http, "netbackup/bob", "succeeded", now - timedelta(hours=30))
    _collect(http, "netbackup/bob", "failed", now - timedelta(minutes=10))
    _collect(http, "netbackup/bob", "succeeded", now - timedelta(hours=2), mode="inventory")
    _collect(http, "commvault/fine", "succeeded", now - timedelta(hours=1))
    _collect(http, "commvault/fine", "succeeded", now - timedelta(hours=1), mode="inventory")

    sources = {s["name"]: s for s in http.get("/v1/sources").json()}
    bob, fine = sources["bob"], sources["fine"]
    # Inventory got through, so bob is not overdue as a whole - but its jobs are.
    assert bob["overdue"] is False and bob["jobs_overdue"] is True
    assert bob["last_jobs_status"] == "failed" and bob["last_inventory_status"] == "succeeded"
    last_jobs = datetime.fromisoformat(bob["last_jobs_collected_at"])
    assert abs(last_jobs - (now - timedelta(hours=30))) < timedelta(seconds=1)
    assert fine["jobs_overdue"] is False and fine["last_jobs_status"] == "succeeded"


def _prefect_with_blocks(blocks: list[dict[str, object]] | None) -> PrefectApi:
    """A Prefect that holds these blocks; None: one that does not answer."""

    def handle(request: httpx.Request) -> httpx.Response:
        if blocks is None or not request.url.path.endswith("/block_documents/filter"):
            return httpx.Response(503, json={"detail": "down"})
        return httpx.Response(200, json=blocks)

    return PrefectApi(
        httpx.Client(base_url="http://prefect/api/", transport=httpx.MockTransport(handle))
    )


def _block(slug: str, name: str, collector: str | None) -> dict[str, object]:
    return {"name": name, "block_type": {"slug": slug}, "data": {"collector": collector}}


def test_each_source_says_which_collector_reaches_it(database_url: str) -> None:
    from blt.api.app import create_app

    prefect = _prefect_with_blocks(
        [
            _block("blt-commvault-commcell", "cv-toaster", None),
            _block("blt-netbackup-primary", "nbu", "tools01"),
            # Same name, other product: not the commvault one's.
            _block("blt-rubrik-account", "nbu", "elsewhere"),
        ]
    )
    with TestClient(create_app(prefect=prefect), headers={"X-API-Key": API_KEY}) as http:
        for path in ("commvault/cv-toaster", "netbackup/nbu", "commvault/gone"):
            http.post(f"/v1/sources/{path}/runs", json=RUN)
        found = {f"{s['type']}/{s['name']}": s["collector"] for s in http.get("/v1/sources").json()}
    # blt's own worker is `default`; a source whose block is gone has none known.
    assert found == {
        "commvault/cv-toaster": "default",
        "netbackup/nbu": "tools01",
        "commvault/gone": None,
    }


def test_sources_are_listed_when_prefect_does_not_answer(database_url: str) -> None:
    from blt.api.app import create_app

    with TestClient(
        create_app(prefect=_prefect_with_blocks(None)), headers={"X-API-Key": API_KEY}
    ) as http:
        http.post("/v1/sources/commvault/cv-toaster/runs", json=RUN)
        [source] = http.get("/v1/sources").json()
    assert source["name"] == "cv-toaster" and source["collector"] is None
