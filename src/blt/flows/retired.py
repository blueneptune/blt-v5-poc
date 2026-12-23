"""Flows blt renamed (2026.12.22.1: every product's flows named
blt-<product>-<what>), and what the worker does about them on start.

`prefect deploy` registers the new names, but leaves the old flows'
deployments - and their schedules - in Prefect, so both would run. After
deploying, the worker (deploy/prefect/worker/start.sh) runs this: each
deployment of a retired flow is deleted, and if it was paused, the
deployment that took its place is paused too, so a pause someone set
carries over. Past runs stay in Prefect's history under the old names;
each source's Collection runs still finds them (by tag and parameters).

Run again it does nothing: once the old deployments are gone, there is
nothing to retire.
"""

from __future__ import annotations

from prefect import get_client
from prefect.client.orchestration import SyncPrefectClient
from prefect.client.schemas.filters import FlowFilter, FlowFilterName
from prefect.exceptions import ObjectNotFound

# Old flow name -> the name it has now.
RENAMED: dict[str, str] = {
    "blt-collect-jobs": "blt-commvault-collect-jobs",
    "blt-collect-inventory": "blt-commvault-collect-inventory",
    "blt-collect-storage": "blt-commvault-collect-storage",
    "blt-collect-commcell": "blt-commvault-jobs-commcell",
    "blt-inventory-commcell": "blt-commvault-inventory-commcell",
    "blt-storage-commcell": "blt-commvault-storage-commcell",
    "blt-backfill": "blt-commvault-backfill",
    "blt-rubrik-collect-account": "blt-rubrik-jobs-account",
    "blt-idrac-check-all": "blt-infrastructure-check",
    "blt-idrac-check-servers": "blt-infrastructure-check-servers",
}


def retire(client: SyncPrefectClient) -> list[str]:
    """Delete the retired flows' deployments, carrying each one's pause
    to its new name. Returns a line per deployment retired."""
    flows = {
        flow.id: flow.name
        for flow in client.read_flows(
            flow_filter=FlowFilter(name=FlowFilterName(any_=list(RENAMED)))
        )
    }
    if not flows:
        return []
    done = []
    for deployment in client.read_deployments(
        flow_filter=FlowFilter(name=FlowFilterName(any_=list(flows.values())))
    ):
        old = f"{flows[deployment.flow_id]}/{deployment.name}"
        new = f"{RENAMED[flows[deployment.flow_id]]}/{deployment.name}"
        note = ""
        if deployment.paused:
            try:
                client.pause_deployment(client.read_deployment_by_name(new).id)
                note = ", still paused"
            except ObjectNotFound:
                note = f", was paused - {new} is not deployed, so nothing to pause"
        client.delete_deployment(deployment.id)
        done.append(f"Retired {old}: now {new}{note}")
    return done


def main() -> None:
    with get_client(sync_client=True) as client:
        for line in retire(client):
            print(line)


if __name__ == "__main__":
    main()
