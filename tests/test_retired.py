"""blt.flows.retired: on start, the renamed flows' old deployments go,
and a pause set on one carries to the deployment that took its place."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from prefect.exceptions import ObjectNotFound

from blt.flows.retired import RENAMED, retire


class FakeClient:
    def __init__(self) -> None:
        self.flows: dict[uuid.UUID, str] = {}
        self.deployments: dict[uuid.UUID, Any] = {}

    def add(self, flow: str, name: str, *, paused: bool = False) -> uuid.UUID:
        flow_id = next((i for i, n in self.flows.items() if n == flow), None) or uuid.uuid4()
        self.flows[flow_id] = flow
        deployment_id = uuid.uuid4()
        self.deployments[deployment_id] = SimpleNamespace(
            id=deployment_id, flow_id=flow_id, name=name, paused=paused
        )
        return deployment_id

    def read_flows(self, flow_filter: Any) -> list[Any]:
        wanted = set(flow_filter.name.any_)
        used = {d.flow_id for d in self.deployments.values()}
        return [
            SimpleNamespace(id=i, name=n)
            for i, n in self.flows.items()
            if n in wanted and i in used
        ]

    def read_deployments(self, flow_filter: Any) -> list[Any]:
        wanted = set(flow_filter.name.any_)
        return [d for d in self.deployments.values() if self.flows[d.flow_id] in wanted]

    def read_deployment_by_name(self, name: str) -> Any:
        flow, _, deployment = name.partition("/")
        for d in self.deployments.values():
            if self.flows[d.flow_id] == flow and d.name == deployment:
                return d
        raise ObjectNotFound(None)

    def pause_deployment(self, deployment_id: uuid.UUID) -> None:
        self.deployments[deployment_id].paused = True

    def delete_deployment(self, deployment_id: uuid.UUID) -> None:
        del self.deployments[deployment_id]


def test_the_old_names_go_and_a_pause_carries_over() -> None:
    client = FakeClient()
    client.add("blt-collect-jobs", "hourly", paused=True)
    client.add("blt-collect-commcell", "per-commcell")
    new_hourly = client.add("blt-commvault-collect-jobs", "hourly")
    client.add("blt-commvault-jobs-commcell", "per-commcell")
    kept = client.add("blt-netbackup-collect-jobs", "every-15-minutes", paused=True)

    lines = retire(client)  # type: ignore[arg-type]

    assert sorted(lines) == [
        "Retired blt-collect-commcell/per-commcell: now blt-commvault-jobs-commcell/per-commcell",
        "Retired blt-collect-jobs/hourly: now blt-commvault-collect-jobs/hourly, still paused",
    ]
    names = {f"{client.flows[d.flow_id]}/{d.name}" for d in client.deployments.values()}
    assert names == {
        "blt-commvault-collect-jobs/hourly",
        "blt-commvault-jobs-commcell/per-commcell",
        "blt-netbackup-collect-jobs/every-15-minutes",
    }
    assert client.deployments[new_hourly].paused and client.deployments[kept].paused
    # Again: nothing left to retire.
    assert retire(client) == []  # type: ignore[arg-type]


def test_every_new_name_is_deployed_and_every_old_one_is_not() -> None:
    import yaml

    from blt.flows import flows, idrac, rubrik  # noqa: F401 - the flows' names

    with open("prefect.yaml") as f:
        entrypoints = [d["entrypoint"] for d in yaml.safe_load(f)["deployments"]]
    names = set()
    for entrypoint in entrypoints:
        module, _, function = entrypoint.partition(":")
        names.add(getattr(__import__(module, fromlist=[function]), function).name)
    assert set(RENAMED.values()) <= names
    assert not set(RENAMED) & names
