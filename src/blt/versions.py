"""Which versions of blt and its packages each part of blt runs.

blt's worker and every remote collector (podman or Windows) report what
they have installed when they start: a Prefect variable each, tagged
`blt-versions` - `blt-versions-worker` for blt's own worker (one, however
often its pod is replaced), `blt-versions-collector-<name>-<host>` for
each machine running a collector - so the API
can list them under Administration -> Versions (GET /v1/admin/versions)
beside its own. Prefect is the one server all of them reach - a remote
collector may have no route to blt's API.

Only stdlib here: the API image has no Prefect and no SDKs, and reads
these reports through Prefect's REST API.
"""

from __future__ import annotations

import platform
import re
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Any

# What is worth knowing on a worker, in the order the page shows them.
# A package a machine does not have is left out.
WORKER_PACKAGES = (
    "blt",
    "prefect",
    "sdk-primer",
    "commvault-sdk",
    "netbackup-sdk",
    "rubrik-sdk",
    "redfish-sdk",
    "snowflake-connector-python",
    "prefect-kubernetes",
)
# And in the API's own image.
API_PACKAGES = ("fastapi", "pydantic", "sqlmodel", "alembic", "psycopg", "httpx")

TAG = "blt-versions"
PREFIX = "blt-versions-"
# The name blt's own worker reports under. Its role ("worker") is what
# tells it from a collector, so a collector named blt is no trouble.
WORKER_NAME = "blt"

_DATE_VERSION = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})((?:\.\d+)?)$")
_NOT_NAME = re.compile(r"[^a-z0-9-]+")


def release_name(value: str) -> str:
    """blt's version as its release is tagged: Python normalizes
    2026.12.08 to 2026.12.8, the tag keeps the zero."""
    match = _DATE_VERSION.match(value)
    if not match:
        return value
    year, month, day, rest = match.groups()
    return f"{year}.{int(month):02d}.{int(day):02d}{rest}"


def installed(packages: tuple[str, ...]) -> dict[str, str]:
    """Each of these that is installed, with its version."""
    found: dict[str, str] = {}
    for name in packages:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            continue
    if "blt" in found:
        found["blt"] = release_name(found["blt"])
    return found


def variable_name(role: str, name: str, host: str) -> str:
    """The Prefect variable one machine reports in: lower case letters,
    digits and dashes, as Prefect allows, at most 255 characters."""
    if role == "worker":
        return PREFIX + "worker"
    key = _NOT_NAME.sub("-", f"{name}-{host}".lower()).strip("-") or "unknown"
    return (PREFIX + "collector-" + key)[:255]


def report(role: str, name: str, host: str, now: datetime | None = None) -> dict[str, Any]:
    """What this machine runs. role: "worker" (blt's own) or "collector"."""
    return {
        "role": role,
        "name": name,
        "host": host,
        "platform": f"{platform.system()} {platform.release()}".strip(),
        "python": platform.python_version(),
        "packages": installed(WORKER_PACKAGES),
        "reported_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
    }
