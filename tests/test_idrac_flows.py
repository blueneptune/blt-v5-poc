"""The iDRAC flows on a throwaway Prefect server: blocks grouped by the
collector that reaches them, and blt-infrastructure-check-servers run for real -
simulated iDRACs over HTTPS, posting into the API."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prefect.testing.utilities import prefect_test_harness
from pydantic import SecretStr
from redfish_sdk.sim import SimulatedIdrac, serve
from sdk_primer import APIClient

import blt.flows.idrac as idrac
from blt.flows.idrac import IdracServerBlock, checkable_servers, idrac_check_servers


@pytest.fixture(scope="module")
def prefect_server() -> Iterator[None]:
    with prefect_test_harness(server_startup_timeout=300):
        yield


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_servers_are_grouped_by_the_collector_that_reaches_them(prefect_server: None) -> None:
    def block(**extra: object) -> IdracServerBlock:
        return IdracServerBlock(address="https://x", username="u", password=SecretStr("p"), **extra)

    block().save("grp-a", overwrite=True)
    block(collector="dc2").save("grp-b", overwrite=True)
    block(collector="dc2").save("grp-c", overwrite=True)
    block(collect=False).save("grp-off", overwrite=True)
    groups = checkable_servers()
    assert groups["dc2"] == ["grp-b", "grp-c"]
    assert "grp-a" in groups["default"] and "grp-off" not in groups["default"]


def test_a_check_run_reads_each_server_and_records_it(
    prefect_server: None,
    http: TestClient,
    blt_api: APIClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = []
    for name, scenario in (("flow-ok", "healthy"), ("flow-bad", "drive_failed")):
        sim = SimulatedIdrac("idrac9", scenario, username="blt", password="pw", name=name)
        port = _port()
        served.append(serve(sim, "127.0.0.1", port, tmp_path))
        pem = (tmp_path / f"{name}.pem").read_text()
        IdracServerBlock(
            address=f"https://127.0.0.1:{port}",
            username="blt",
            password=SecretStr("pw"),
            # flow-ok's certificate approved; flow-bad's not yet.
            pinned_certificate=pem if name == "flow-ok" else None,
        ).save(name, overwrite=True)

    class Settings:
        # The run's `with` must not close the test's own client.
        @contextmanager
        def client(self) -> Iterator[APIClient]:
            yield blt_api

    monkeypatch.setattr(idrac, "BltApiSettings", Settings)
    try:
        results = idrac_check_servers(["flow-ok", "flow-bad"])
    finally:
        for server in served:
            server.shutdown()

    assert results["flow-ok"] == "OK, 0 problem(s)"
    assert results["flow-bad"].startswith("untrusted:")
    servers = {s["name"]: s for s in http.get("/v1/infrastructure/servers").json()}
    assert servers["flow-ok"]["status"] == "ok"
    assert servers["flow-ok"]["generation"] == "iDRAC9"
    assert servers["flow-bad"]["check_state"] == "untrusted"
    assert servers["flow-bad"]["presented"]["subject"] == "flow-bad"
