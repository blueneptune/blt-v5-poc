"""Administration -> Versions: what each part of blt runs (blt.versions,
the reports in blt.flows.collector, GET /v1/admin/versions)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from blt import versions
from blt.api.app import create_app
from blt.api.prefect import PrefectApi
from blt.api.settings import ApiSettings
from blt.flows import collector

KEY = "versions-tests"


@pytest.mark.parametrize(
    ("installed", "tagged"),
    [
        ("2026.12.8", "2026.12.08"),
        ("2026.1.2.1", "2026.01.02.1"),
        ("2026.12.18", "2026.12.18"),
        ("0.0.0", "0.0.0"),
        ("1.2.3rc1", "1.2.3rc1"),
    ],
)
def test_blt_s_version_reads_as_its_tag(installed: str, tagged: str) -> None:
    assert versions.release_name(installed) == tagged


def test_the_worker_has_one_report_and_each_collector_machine_its_own() -> None:
    assert versions.variable_name("worker", "blt", "blt-worker-7f9c") == "blt-versions-worker"
    assert versions.variable_name("worker", "blt", "other") == "blt-versions-worker"
    assert (
        versions.variable_name("collector", "uk", "TOOLS01") == "blt-versions-collector-uk-tools01"
    )
    assert (
        versions.variable_name("collector", "uk", "win_srv 2")
        == "blt-versions-collector-uk-win-srv-2"
    )
    assert len(versions.variable_name("collector", "a" * 300, "h")) == 255


def test_only_installed_packages_are_reported() -> None:
    found = versions.installed(("blt", "pydantic", "no-such-package-here"))
    assert set(found) == {"blt", "pydantic"}
    assert found["blt"] == versions.release_name(found["blt"])


def test_a_report_says_who_where_and_what() -> None:
    now = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)
    report = versions.report("collector", "uk", "tools01", now)
    assert report["role"] == "collector"
    assert (report["name"], report["host"]) == ("uk", "tools01")
    assert report["reported_at"] == "2026-12-18T09:30:00+00:00"
    assert "blt" in report["packages"] and "prefect" in report["packages"]
    assert report["python"] and report["platform"]


class _Variables:
    def __init__(self, existing: set[str]) -> None:
        self.existing = existing
        self.created: list[Any] = []
        self.updated: list[Any] = []

    def read_variable_by_name(self, name: str) -> object | None:
        return object() if name in self.existing else None

    def create_variable(self, variable: Any) -> None:
        self.created.append(variable)

    def update_variable(self, variable: Any) -> None:
        self.updated.append(variable)


def test_the_first_start_makes_the_report_and_later_ones_replace_it() -> None:
    client = _Variables(set())
    name = collector.report_versions("collector", "uk", "tools01", client)
    assert name == "blt-versions-collector-uk-tools01"
    [made] = client.created
    assert made.name == name and made.tags == ["blt-versions"]
    assert made.value["name"] == "uk"

    client = _Variables({name})
    collector.report_versions("collector", "uk", "tools01", client)
    assert not client.created
    [changed] = client.updated
    assert changed.name == name and changed.value["host"] == "tools01"


def test_a_report_that_fails_does_not_stop_the_worker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*args: Any) -> str:
        raise RuntimeError("Prefect said no")

    monkeypatch.setattr(collector, "report_versions", refuse)
    with caplog.at_level(logging.WARNING, logger="blt.collector"):
        collector._report_versions("worker", "blt", "h")
    assert "Could not report this machine's versions (RuntimeError: Prefect said no)" in caplog.text


def test_blt_s_own_worker_reports_as_the_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        collector, "report_versions", lambda role, name, host: calls.append((role, name, host))
    )
    monkeypatch.setattr(collector.socket, "gethostname", lambda: "blt-worker.lab")
    assert collector.main(["--report-versions"]) == 0
    assert calls == [("worker", "blt", "blt-worker")]


# --- the API ---------------------------------------------------------------


def _report(role: str, name: str, host: str, blt: str) -> dict[str, Any]:
    return {
        "role": role,
        "name": name,
        "host": host,
        "platform": "Linux 6.12",
        "python": "3.12.8",
        "packages": {"blt": blt, "prefect": "3.8.8", "netbackup-sdk": "0.2.2"},
        "reported_at": "2026-12-18T09:30:00+00:00",
    }


class FakePrefect:
    def __init__(self) -> None:
        self.variables: list[dict[str, Any]] = [
            {
                "name": "blt-versions-collector-uk-win01",
                "value": _report("collector", "uk", "win01", "2026.12.08"),
            },
            {
                "name": "blt-versions-worker",
                "value": _report("worker", "blt", "blt-worker", "2026.12.18"),
            },
            {
                "name": "blt-versions-collector-us-tools01",
                "value": _report("collector", "us", "tools01", "2026.12.18"),
            },
            {"name": "blt-versions-collector-junk", "value": "not a report"},
            {"name": "blt-versions-collector-half", "value": {"role": "collector"}},
        ]
        self.bodies: list[Any] = []
        self.down = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        path = request.url.path.removeprefix("/api")
        if path == "/admin/version":
            return httpx.Response(200, json="3.8.8")
        if path == "/variables/filter":
            import json

            self.bodies.append(json.loads(request.content))
            return httpx.Response(200, json=self.variables)
        return httpx.Response(500, json={"detail": f"the fake does not know {path}"})


@pytest.fixture
def prefect() -> FakePrefect:
    return FakePrefect()


def _settings() -> ApiSettings:
    return ApiSettings(
        database_url=SecretStr("postgresql+psycopg://nobody@127.0.0.1:1/none"),
        api_key=SecretStr(KEY),
    )


@pytest.fixture
def http(prefect: FakePrefect) -> Iterator[TestClient]:
    api = PrefectApi(
        httpx.Client(base_url="http://prefect/api/", transport=httpx.MockTransport(prefect.handle))
    )
    with TestClient(create_app(_settings(), prefect=api), headers={"X-API-Key": KEY}) as client:
        yield client


def test_every_machine_s_report_worker_first(http: TestClient, prefect: FakePrefect) -> None:
    response = http.get("/v1/admin/versions")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["prefect"] == {"configured": True, "version": "3.8.8", "error": None}
    assert [(m["name"], m["host"]) for m in body["machines"]] == [
        ("blt", "blt-worker"),
        ("uk", "win01"),
        ("us", "tools01"),
    ]
    assert body["machines"][1]["packages"]["blt"] == "2026.12.08"
    assert body["machines"][1]["key"] == "blt-versions-collector-uk-win01"
    assert prefect.bodies == [
        {"variables": {"tags": {"all_": ["blt-versions"]}}, "sort": "NAME_ASC", "limit": 200}
    ]
    # No database behind these tests: it says so with nulls, not a 500.
    assert body["api"]["blt"] == versions.release_name(body["api"]["blt"])
    assert body["api"]["postgres"] is None and body["api"]["migration"] is None
    assert "fastapi" in body["api"]["packages"]


def test_without_prefect_the_api_still_answers_for_itself(
    http: TestClient, prefect: FakePrefect
) -> None:
    prefect.down = True
    body = http.get("/v1/admin/versions").json()
    assert body["prefect"]["configured"] is True
    assert body["prefect"]["version"] is None
    assert "could not be reached" in body["prefect"]["error"]
    assert body["machines"] == []

    with TestClient(create_app(_settings()), headers={"X-API-Key": KEY}) as client:
        body = client.get("/v1/admin/versions").json()
    assert body["prefect"] == {"configured": False, "version": None, "error": None}


def test_the_key_is_needed(http: TestClient) -> None:
    assert http.get("/v1/admin/versions", headers={"X-API-Key": "wrong"}).status_code == 401


def test_the_database_s_migration_and_postgres(database_url: str) -> None:
    from alembic.script import ScriptDirectory

    from blt.api.migrate import alembic_config

    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    with TestClient(create_app(), headers={"X-API-Key": "test-key"}) as client:
        body = client.get("/v1/admin/versions").json()
    assert body["api"]["migration"] == head
    assert body["api"]["postgres"]
