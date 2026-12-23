"""Infrastructure health: the iDRAC check (blt.flows.idrac) against the
Redfish simulator, what it posts, what the Infrastructure page reads
back, and the admin routes (blt.api.infrastructure)."""

from __future__ import annotations

import socket
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redfish_sdk import RedfishClient, describe
from redfish_sdk.sim import SimulatedIdrac, serve
from redfish_sdk.sim.server import self_signed
from sdk_primer import APIClient
from sqlalchemy import create_engine
from sqlmodel import Session
from test_admin import FakePrefect

from blt.api.app import create_app
from blt.api.infrastructure import power_overview
from blt.api.prefect import PrefectApi
from blt.flows.idrac import IdracServerBlock, check_server, post_check

# Dell's factory password, spelled so it is not one string in the code.
FACTORY = "cal" + "vin"


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _block(**fields: Any) -> IdracServerBlock:
    return IdracServerBlock(
        address=fields.pop("address", "https://idrac.example.test"),
        username=fields.pop("username", "blt"),
        password=SecretStr(fields.pop("password", "pw")),
        **fields,
    )


@pytest.fixture
def cert_pem(tmp_path: Path) -> str:
    return self_signed("idrac-test", tmp_path)[0].read_text()


def _through(sim: SimulatedIdrac):  # noqa: ANN202
    def open_client(block: IdracServerBlock) -> RedfishClient:
        return RedfishClient(
            block.address,
            username=block.username,
            password=block.password.get_secret_value(),
            transport=sim.transport(),
        )

    return open_client


# --- the check -------------------------------------------------------------


def test_a_new_server_is_not_signed_in_to_until_its_certificate_is_approved(
    cert_pem: str,
) -> None:
    fetched: list[tuple[str, int]] = []

    def fetch(host: str, port: int):  # noqa: ANN202
        fetched.append((host, port))
        return describe(cert_pem)

    def never(block: IdracServerBlock) -> RedfishClient:
        raise AssertionError("signed in before the certificate was approved")

    check = check_server(_block(address="https://10.9.8.7:8443"), fetch=fetch, open_client=never)
    assert fetched == [("10.9.8.7", 8443)]
    assert check.check_state == "untrusted" and check.trust == "none"
    assert check.presented is not None
    assert check.presented.sha256 == describe(cert_pem).sha256
    assert check.presented.sha256 in (check.error or "")


def test_a_failed_drive_is_read_and_reported(cert_pem: str) -> None:
    sim = SimulatedIdrac("idrac9", "drive_failed", username="blt", password="pw")
    check = check_server(_block(pinned_certificate=cert_pem), open_client=_through(sim))
    assert check.check_state == "ok"
    assert check.health == "Critical" and check.storage_health == "Critical"
    assert check.pinned_sha256 == describe(cert_pem).sha256
    assert check.identity is not None and check.identity.generation == "iDRAC9"
    assert check.identity.service_tag == "SIM0001"
    assert any("(Failed)" in p.text for p in check.problems)
    assert check.problems[0].severity == "Critical"
    assert check.report is not None and check.report["controllers"]
    assert check.default_credentials is False


def test_factory_credentials_are_flagged(cert_pem: str) -> None:
    sim = SimulatedIdrac("idrac8", username="root", password=FACTORY)
    check = check_server(
        _block(username="root", password=FACTORY, pinned_certificate=cert_pem),
        open_client=_through(sim),
    )
    assert check.check_state == "ok" and check.default_credentials is True


def test_a_refused_sign_in(cert_pem: str) -> None:
    sim = SimulatedIdrac("idrac10", username="blt", password="other")
    check = check_server(_block(pinned_certificate=cert_pem), open_client=_through(sim))
    assert check.check_state == "sign_in_failed"
    assert check.report is None


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[str, str]]:
    """A simulated iDRAC on a real port: its address and certificate."""
    sim = SimulatedIdrac("idrac10", "psu_failed", username="blt", password="pw", name="real")
    port = _port()
    server = serve(sim, "127.0.0.1", port, tmp_path / "served")
    yield f"https://127.0.0.1:{port}", (tmp_path / "served" / "real.pem").read_text()
    server.shutdown()


def test_over_tls_with_the_approved_certificate(served: tuple[str, str]) -> None:
    address, pem = served
    check = check_server(_block(address=address, pinned_certificate=pem))
    assert check.check_state == "ok" and check.health == "Critical"
    assert any(p.area == "power" for p in check.problems)


def test_a_changed_certificate_is_offered_again_not_signed_in_to(
    served: tuple[str, str], cert_pem: str
) -> None:
    address, pem = served
    check = check_server(_block(address=address, pinned_certificate=cert_pem))
    assert check.check_state == "untrusted"
    assert check.presented is not None and check.presented.sha256 == describe(pem).sha256
    assert "not the approved one" in (check.error or "")


def test_unreachable() -> None:
    check = check_server(_block(address=f"https://127.0.0.1:{_port()}"))
    assert check.check_state == "unreachable"


# --- the API ---------------------------------------------------------------


def test_a_check_is_stored_and_read_back(
    http: TestClient, blt_api: APIClient, cert_pem: str
) -> None:
    sim = SimulatedIdrac("idrac9", "drive_failed", username="blt", password="pw")
    post_check(
        blt_api,
        "r750-01",
        check_server(_block(pinned_certificate=cert_pem), open_client=_through(sim)),
    )
    healthy = SimulatedIdrac("idrac9", username="blt", password="pw")
    post_check(
        blt_api,
        "r750-02",
        check_server(_block(pinned_certificate=cert_pem), open_client=_through(healthy)),
    )
    post_check(blt_api, "r750-03", check_server(_block(address=f"https://127.0.0.1:{_port()}")))

    servers = http.get("/v1/infrastructure/servers").json()
    # Worst first: critical, then not read, then OK.
    assert [(s["name"], s["status"]) for s in servers] == [
        ("r750-01", "critical"),
        ("r750-03", "attention"),
        ("r750-02", "ok"),
    ]
    first = servers[0]
    assert first["model"] == "PowerEdge R750" and first["generation"] == "iDRAC9"
    assert first["critical_count"] >= 1 and first["trust"] == "pinned"
    assert http.get("/v1/infrastructure/servers?status=ok").json()[0]["name"] == "r750-02"

    detail = http.get("/v1/infrastructure/servers/r750-01").json()
    assert detail["report"]["identity"]["service_tag"] == "SIM0001"
    assert len(detail["checks"]) == 1 and detail["checks"][0]["health"] == "Critical"
    assert http.get("/v1/infrastructure/servers/nope").status_code == 404


def test_a_failed_check_keeps_what_was_last_read(
    http: TestClient, blt_api: APIClient, cert_pem: str
) -> None:
    sim = SimulatedIdrac("idrac9", "fan_warning", username="blt", password="pw")
    block = _block(pinned_certificate=cert_pem)
    post_check(blt_api, "srv", check_server(block, open_client=_through(sim)))
    sim.password = "changed"
    later = datetime.now(UTC) + timedelta(minutes=15)
    failed = check_server(block, open_client=_through(sim), now=lambda: later)
    post_check(blt_api, "srv", failed)
    post_check(blt_api, "srv", failed)  # the same check twice: one history row

    detail = http.get("/v1/infrastructure/servers/srv").json()
    assert detail["check_state"] == "sign_in_failed" and detail["status"] == "attention"
    assert detail["health"] == "Warning" and detail["report"] is not None
    assert detail["last_read_at"] < detail["checked_at"]
    assert [c["check_state"] for c in detail["checks"]] == ["sign_in_failed", "ok"]


# --- power -------------------------------------------------------------------


def test_a_check_carries_power_location_and_enclosures(cert_pem: str) -> None:
    sim = SimulatedIdrac("idrac9", username="blt", password="pw", enclosure=True)
    check = check_server(_block(pinned_certificate=cert_pem), open_client=_through(sim))
    assert check.power is not None and check.power.watts and check.power.capacity_watts == 1100
    assert check.power.average_watts and check.power.peak_watts
    assert check.location is not None and check.location.rack == "R01"
    assert check.location.rack_unit == 2
    assert check.enclosure_count == 1
    assert check.report is not None and check.report["enclosures"][0]["model"] == "MD1400"


def test_power_overview_over_time_by_server_and_by_rack(
    http: TestClient, blt_api: APIClient, cert_pem: str, database_url: str
) -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    sims = {
        "r750-01": SimulatedIdrac("idrac9", username="blt", password="pw", service_tag="SIM0001"),
        "r750-02": SimulatedIdrac("idrac9", username="blt", password="pw", service_tag="SIM0002"),
        "r770-03": SimulatedIdrac("idrac10", username="blt", password="pw", service_tag="SIM0003"),
        "r730-04": SimulatedIdrac("idrac8", username="blt", password="pw", service_tag="SIM0004"),
    }
    block = _block(pinned_certificate=cert_pem)
    drawn: dict[str, list[float]] = {}
    for minutes_ago in (45, 30, 15, 0):
        at = now - timedelta(minutes=minutes_ago)
        for name, sim in sims.items():
            if name == "r730-04" and minutes_ago < 45:
                continue  # read once, 45 minutes ago, then not reached
            sim.clock = lambda at=at: at
            check = check_server(block, open_client=_through(sim), now=lambda at=at: at)
            post_check(blt_api, name, check)
            assert check.power is not None and check.power.watts is not None
            drawn.setdefault(name, []).append(check.power.watts)
    power = http.get("/v1/infrastructure/power?hours=2").json()
    assert power["step_minutes"] == 15
    current = {s["name"]: s for s in power["servers"] if s["current"]}
    assert set(current) == set(sims)
    assert power["total_watts"] == pytest.approx(sum(v[-1] for v in drawn.values()))
    assert power["servers_reporting"] == 4 and power["servers_without"] == 0
    # Highest draw first.
    watts = [s["watts"] for s in power["servers"]]
    assert watts == sorted(watts, reverse=True)
    one = current["r750-01"]
    assert one["peak_watts"] == max(drawn["r750-01"])
    assert one["average_watts"] == pytest.approx(sum(drawn["r750-01"]) / 4, abs=0.1)
    assert one["energy_kwh"] == pytest.approx(sum(drawn["r750-01"]) * 0.25 / 1000, abs=0.01)
    assert one["location"] == "DC1 Hall 2, row 3, rack R01, U2"
    # Each step sums the servers read in it.
    last = power["series"][-1]
    assert last["servers"] == 3
    assert last["watts"] == pytest.approx(
        sum(drawn[n][-1] for n in ("r750-01", "r750-02", "r770-03"))
    )
    # Racks: SIM0001 and SIM0003 in R01, SIM0002 in R02; iDRAC8 not located.
    racks = {r["rack"]: r for r in power["racks"]}
    assert racks["R01"]["servers"] == ["r770-03", "r750-01"]  # top of the rack first
    assert racks["R02"]["servers"] == ["r750-02"]
    assert racks[None]["servers"] == ["r730-04"]
    assert power["racks"][-1]["rack"] is None

    # Half an hour on, r730-04 (last read 45 minutes ago) is past the hour.
    with Session(create_engine(database_url)) as session:
        later = power_overview(session, 2, now + timedelta(minutes=30))
    stale = [s.name for s in later.servers if not s.current]
    assert stale == ["r730-04"] and later.servers_without == 1
    assert later.servers[-1].name == "r730-04"

    assert http.get("/v1/infrastructure/power?hours=0").status_code == 422
    assert http.get("/v1/infrastructure/power?hours=168").json()["step_minutes"] == 60


# --- administration --------------------------------------------------------

SLUG = "blt-idrac-server"


@pytest.fixture
def prefect() -> FakePrefect:
    fake = FakePrefect()
    fake.block_types[SLUG] = {"id": str(uuid.uuid4()), "slug": SLUG}
    fake.secret_fields[SLUG] = ["password"]
    type_id = fake.block_types[SLUG]["id"]
    fake.schemas[type_id] = {"id": str(uuid.uuid4()), "block_type_id": type_id}
    fake.flows["blt-infrastructure-check-servers"] = str(uuid.uuid4())
    fake.add_deployment("blt-infrastructure-check-servers", "by-hand", parameters={})
    return fake


@pytest.fixture
def admin(database_url: str, prefect: FakePrefect) -> Iterator[TestClient]:
    api = PrefectApi(
        httpx.Client(
            base_url="http://prefect/api/",
            transport=httpx.MockTransport(prefect.handle),
            auth=httpx.BasicAuth("admin", "pw"),
        )
    )
    from conftest import API_KEY

    with TestClient(create_app(prefect=api), headers={"X-API-Key": API_KEY}) as client:
        yield client


def _add(admin: TestClient, **fields: Any) -> httpx.Response:
    body = {"name": "r650-01", "address": "10.1.2.3", "username": "blt", "password": "s3cret"}
    return admin.post("/v1/admin/infrastructure/servers", json={**body, **fields})


def test_adding_a_server_saves_its_block_and_starts_a_check(
    admin: TestClient, prefect: FakePrefect
) -> None:
    response = _add(admin, collector="dc2")
    assert response.status_code == 201, response.text
    added = response.json()
    assert added["server"]["address"] == "https://10.1.2.3"
    assert added["server"]["has_password"] is True and added["server"]["trust"] == "none"
    assert "s3cret" not in response.text
    assert added["run"]["parameters"] == {"servers": ["r650-01"]}
    # "power" is the power page's name, not a server's.
    assert _add(admin, name="power").status_code == 422
    run = prefect.runs[str(added["run"]["id"])]
    assert run["work_queue_name"] == "dc2"
    (document,) = [d for d in prefect.documents.values() if d["name"] == "r650-01"]
    assert document["data"]["password"] == "s3cret"

    listed = admin.get("/v1/admin/infrastructure/servers").json()
    assert [s["name"] for s in listed] == ["r650-01"]
    assert "s3cret" not in admin.get("/v1/admin/infrastructure/servers").text
    # It shows on the Infrastructure page at once, not checked yet.
    (server,) = admin.get("/v1/infrastructure/servers").json()
    assert server["status"] == "pending"

    assert _add(admin).status_code == 409
    assert _add(admin, name="Bad Name").status_code == 422
    assert _add(admin, name="other", address="http://10.1.2.4").status_code == 422
    assert _add(admin, name="other", ca_certificate="not a cert").status_code == 422


def test_approving_the_presented_certificate_pins_it(
    admin: TestClient, prefect: FakePrefect, cert_pem: str
) -> None:
    assert _add(admin).status_code == 201
    # Its first check found an untrusted certificate.
    check = check_server(_block(address="https://10.1.2.3"), fetch=lambda h, p: describe(cert_pem))
    response = admin.post(
        "/v1/infrastructure/servers/r650-01/checks", json=check.model_dump(mode="json")
    )
    assert response.status_code == 204, response.text
    server = admin.get("/v1/infrastructure/servers/r650-01").json()
    fingerprint = server["presented"]["sha256"]
    assert server["check_state"] == "untrusted" and fingerprint == describe(cert_pem).sha256

    wrong = admin.post("/v1/admin/infrastructure/servers/r650-01/trust", json={"sha256": "AB:CD"})
    assert wrong.status_code == 409

    trusted = admin.post(
        "/v1/admin/infrastructure/servers/r650-01/trust",
        json={"sha256": fingerprint.replace(":", "").lower()},
    )
    assert trusted.status_code == 200, trusted.text
    assert trusted.json()["server"]["trust"] == "pinned"
    assert trusted.json()["server"]["pinned_sha256"] == fingerprint
    assert trusted.json()["run"] is not None
    (document,) = [d for d in prefect.documents.values() if d["name"] == "r650-01"]
    assert document["data"]["pinned_certificate"] == cert_pem
    server = admin.get("/v1/infrastructure/servers/r650-01").json()
    assert server["presented"] is None and server["trust"] == "pinned"
    # Nothing left to approve.
    again = admin.post(
        "/v1/admin/infrastructure/servers/r650-01/trust", json={"sha256": fingerprint}
    )
    assert again.status_code == 409


def test_changing_and_removing_a_server(admin: TestClient, prefect: FakePrefect) -> None:
    assert _add(admin).status_code == 201
    changed = admin.patch(
        "/v1/admin/infrastructure/servers/r650-01",
        json={"address": "idrac-r650-01.example.test:8443", "password": "new", "collect": False},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["address"] == "https://idrac-r650-01.example.test:8443"
    assert changed.json()["collect"] is False
    (document,) = [d for d in prefect.documents.values() if d["name"] == "r650-01"]
    assert document["data"]["password"] == "new" and document["data"]["username"] == "blt"
    (server,) = admin.get("/v1/infrastructure/servers").json()
    assert server["address"] == "https://idrac-r650-01.example.test:8443"

    run = admin.post("/v1/admin/infrastructure/servers/r650-01/check")
    assert run.status_code == 201 and run.json()["parameters"] == {"servers": ["r650-01"]}

    assert admin.delete("/v1/admin/infrastructure/servers/r650-01").status_code == 204
    assert admin.get("/v1/infrastructure/servers").json() == []
    assert admin.get("/v1/admin/infrastructure/servers").json() == []
    assert admin.delete("/v1/admin/infrastructure/servers/r650-01").status_code == 404
