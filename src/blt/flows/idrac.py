"""Infrastructure health on Prefect: iDRAC blocks and the check flows
(docs/infrastructure.md).

One block per server, of type "blt iDRAC server", named as blt shows
the server. Each holds its own sign-in - servers do not share one - and
how its certificate is trusted: an approved (pinned) certificate, the
CA that issued it, or nothing yet.

- blt-infrastructure-check-servers/by-hand - check the servers named, eight at a
  time, posting each one's health to blt's API. "Check now" on the
  Infrastructure page starts it for one server.
- blt-infrastructure-check/every-15-minutes - one run of the above per
  collector, with the servers it reaches: one process for many servers.

A server whose certificate is not trusted yet (or no longer matches) is
not signed in to: its check fetches the certificate it presents - no
credentials sent - and posts it, for an admin to compare and approve.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import cast
from urllib.parse import urlsplit

from loguru import logger
from prefect import flow
from prefect.blocks.core import Block
from prefect.client.orchestration import get_client
from prefect.client.schemas.objects import FlowRun
from prefect.deployments import run_deployment
from pydantic import Field, SecretStr
from redfish_sdk import (
    FetchedCertificate,
    HealthReport,
    RedfishClient,
    collect_health,
    describe,
    fetch_certificate,
    is_certificate_error,
    uses_default_credentials,
)
from sdk_primer import APIClient, AuthenticationError, NetworkError, SDKError

from blt.queues import queue_for
from blt.schemas import (
    CheckState,
    PresentedCertificate,
    ServerCheckIn,
    ServerIdentity,
    ServerLocation,
    ServerPower,
    ServerProblem,
    ServerTrust,
)

from .flows import logs_to_prefect
from .rubrik import BltApiSettings

BLOCK_TYPE_SLUG = "blt-idrac-server"
CHECK_SERVERS = "blt-infrastructure-check-servers/by-hand"
PARALLEL = 8


class IdracServerBlock(Block):
    """One server's iDRAC: where it is, its sign-in, how it is trusted."""

    _block_type_name = "blt iDRAC server"
    _block_type_slug = BLOCK_TYPE_SLUG
    _description = (
        "One server blt checks the health of through its iDRAC (Redfish): its address, its "
        "own user and password, and how its certificate is trusted. Managed from blt's "
        "Administration -> Infrastructure page."
    )

    address: str = Field(description="https://host[:port] of the iDRAC.")
    username: str = Field(description="An iDRAC user; read-only is enough.")
    password: SecretStr = Field(description="That user's password.")
    ca_certificate: str | None = Field(
        default=None, description="The CA that issued the iDRAC's certificate (PEM)."
    )
    pinned_certificate: str | None = Field(
        default=None,
        description="The iDRAC's own certificate (PEM), approved by an admin on blt's "
        "Infrastructure page. Only it is accepted.",
    )
    collector: str | None = Field(
        default=None,
        description="The remote collector that reaches it (its Prefect work queue). Empty: "
        "blt's own worker.",
    )
    collect: bool = Field(default=True, description="Checked every 15 minutes.")

    @property
    def trust(self) -> ServerTrust:
        if self.pinned_certificate:
            return "pinned"
        if self.ca_certificate:
            return "ca"
        return "none"


def _presented(cert: FetchedCertificate) -> PresentedCertificate:
    return PresentedCertificate(
        pem=cert.pem, sha256=cert.sha256, subject=cert.subject, not_after=cert.not_after
    )


def _identity(report: HealthReport) -> ServerIdentity:
    i = report.identity
    return ServerIdentity(
        manufacturer=i.manufacturer,
        model=i.model,
        service_tag=i.service_tag,
        serial_number=i.serial_number,
        host_name=i.host_name,
        generation=i.generation,
        firmware=i.manager_firmware,
        power_state=i.power_state,
    )


def _power(report: HealthReport) -> ServerPower | None:
    """What it draws; where the iDRAC gives no total, what its supplies
    take in."""
    p = report.power
    if p is None:
        return None
    inputs = [s.input_watts for s in p.supplies if s.input_watts is not None]
    watts = p.consumed_watts if p.consumed_watts is not None else (sum(inputs) if inputs else None)
    return ServerPower(
        watts=watts,
        average_watts=p.average_watts,
        peak_watts=p.max_watts,
        capacity_watts=p.capacity_watts,
    )


def _location(report: HealthReport) -> ServerLocation | None:
    where = report.location
    if not where.label:
        return None
    return ServerLocation(
        room=where.room, row=where.row, rack=where.rack, rack_unit=where.rack_offset
    )


Fetch = Callable[[str, int], FetchedCertificate]
Connect = Callable[[IdracServerBlock], RedfishClient]


def connect(block: IdracServerBlock) -> RedfishClient:
    return RedfishClient(
        block.address,
        username=block.username,
        password=block.password.get_secret_value(),
        ca_certificates=None if block.pinned_certificate else block.ca_certificate,
        pinned_certificate=block.pinned_certificate,
    )


def check_server(
    block: IdracServerBlock,
    *,
    fetch: Fetch = fetch_certificate,
    open_client: Connect = connect,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ServerCheckIn:
    """Check one server: what to post for it. Never raises for the
    server's own trouble - an unreachable server is a check result."""
    url = urlsplit(block.address)
    host, port = url.hostname or block.address, url.port or 443
    pinned = describe(block.pinned_certificate).sha256 if block.pinned_certificate else None
    common = {
        "checked_at": now(),
        "address": block.address,
        "trust": block.trust,
        "pinned_sha256": pinned,
        "default_credentials": uses_default_credentials(
            block.username, block.password.get_secret_value()
        ),
    }

    def failed(state: CheckState, error: str, presented: PresentedCertificate | None = None):
        logger.warning("{}: {}", block.address, error)
        return ServerCheckIn(check_state=state, error=error, presented=presented, **common)

    def untrusted(why: str) -> ServerCheckIn:
        try:
            cert = fetch(host, port)
        except OSError as error:
            return failed("unreachable", f"Not reached on {host}:{port}: {error}")
        return failed(
            "untrusted",
            f"{why} It presents {cert.subject}, SHA-256 {cert.sha256}: compare it with the "
            "iDRAC's own and approve it on the Infrastructure page.",
            _presented(cert),
        )

    if block.trust == "none":
        return untrusted("Its certificate is not trusted yet.")
    try:
        with open_client(block) as bmc:
            report = collect_health(bmc)
    except AuthenticationError:
        return failed("sign_in_failed", "The iDRAC refused the user name and password.")
    except NetworkError as error:
        if is_certificate_error(error):
            what = "the approved one" if block.trust == "pinned" else "issued by the CA given"
            return untrusted(f"Its certificate is not {what}.")
        return failed("unreachable", f"Not reached: {error}")
    except (SDKError, ValueError, StopIteration) as error:
        return failed("error", f"Not read: {type(error).__name__}: {error}")
    problems = [
        ServerProblem(severity=p.severity, area=p.area, text=p.text) for p in report.problems
    ]
    logger.info(
        "{}: {} {} - health {}, {} problem(s){}",
        block.address,
        report.identity.model,
        report.identity.service_tag,
        report.health,
        len(problems),
        f"; not reported: {', '.join(report.missing)}" if report.missing else "",
    )
    return ServerCheckIn(
        check_state="ok",
        health=report.health,
        storage_health=report.storage_health,
        problems=problems,
        identity=_identity(report),
        report=report.model_dump(mode="json"),
        power=_power(report),
        location=_location(report),
        enclosure_count=len(report.enclosures),
        **common,
    )


def post_check(api: APIClient, name: str, check: ServerCheckIn) -> None:
    api.post(f"/v1/infrastructure/servers/{name}/checks", json=check.model_dump(mode="json"))


def check_and_post(name: str, api: APIClient) -> str:
    block = cast(IdracServerBlock, IdracServerBlock.load(name))
    check = check_server(block)
    post_check(api, name, check)
    if check.check_state != "ok":
        return f"{check.check_state}: {check.error}"
    return f"{check.health}, {len(check.problems)} problem(s)"


@flow(name="blt-infrastructure-check-servers", flow_run_name="idrac-{servers}")
def idrac_check_servers(servers: list[str]) -> dict[str, str]:
    """Check each server named, PARALLEL at a time, and post each one's
    health to blt. A server that cannot be checked is recorded as such;
    the run fails only if blt itself cannot be told."""
    with logs_to_prefect():
        settings = BltApiSettings()  # type: ignore[call-arg]
        results: dict[str, str] = {}
        failures: list[str] = []
        with settings.client() as api, ThreadPoolExecutor(PARALLEL) as pool:
            futures = {name: pool.submit(check_and_post, name, api) for name in servers}
            for name, future in futures.items():
                try:
                    results[name] = future.result()
                except Exception as error:  # noqa: BLE001 - one server's must not stop the rest
                    logger.error("{}: {}: {}", name, type(error).__name__, error)
                    results[name] = f"failed: {error}"
                    failures.append(name)
                else:
                    logger.info("{}: {}", name, results[name])
        if failures:
            raise RuntimeError(f"Not recorded: {', '.join(failures)}")
        return results


def checkable_servers() -> dict[str, list[str]]:
    """The servers to check on schedule, by the work queue that reaches them."""
    with get_client(sync_client=True) as client:
        documents = client.read_block_documents_by_type(BLOCK_TYPE_SLUG, include_secrets=False)
    by_queue: dict[str, list[str]] = defaultdict(list)
    for document in documents:
        if document.name and document.data.get("collect", True) is not False:
            by_queue[queue_for(document.data)].append(document.name)
    return {queue: sorted(names) for queue, names in sorted(by_queue.items())}


@flow(name="blt-infrastructure-check")
def idrac_check_all() -> dict[str, str]:
    """Start one blt-infrastructure-check-servers run per collector, with the
    servers it reaches. Returns each queue's run id."""
    with logs_to_prefect():
        started: dict[str, str] = {}
        groups = checkable_servers()
        if not groups:
            logger.info("No iDRAC servers to check - add them in Administration -> Infrastructure")
        for queue, names in groups.items():
            run = cast(
                FlowRun,
                run_deployment(
                    CHECK_SERVERS,
                    parameters={"servers": names},
                    flow_run_name=f"idrac-{queue}-{len(names)}",
                    timeout=0,
                    work_queue_name=queue,
                ),
            )
            started[queue] = str(run.id)
            logger.info("{}: checking {} server(s) in run {}", queue, len(names), run.id)
        return started
