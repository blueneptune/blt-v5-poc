# Infrastructure health

**Status: built 2026-12-08 against the Redfish simulator; not yet run
against a real iDRAC.** The **Infrastructure** page in the side panel:
every server blt checks through its management controller - Dell iDRAC
8, 9 and 10, over Redfish - with its active alerts and its storage,
power and cooling, every 15 minutes.

The Redfish client is its own repository,
[blueneptune-yoki-py-redfish-sdk](https://github.com/blueneptune/blueneptune-yoki-py-redfish-sdk)
(`redfish_sdk`), like the backup products' SDKs. It comes with
`redfish-probe`, for trying one iDRAC by hand, and `redfish-sim`,
simulated iDRACs for when there is none to hand.

## What is checked

From each server's iDRAC, read-only (GET only):

| | iDRAC8 (13G) | iDRAC9 (14G-16G) | iDRAC10 (17G) |
|---|---|---|---|
| Identity: model, service tag, serial, power state, BIOS, iDRAC firmware | yes | yes | yes |
| Health rollups (storage, power supplies, fans, temperatures, memory, ...) | Memory, processors only | Dell's rollups | Dell's rollups |
| Storage: each controller, its drives (health, RAID status, predicted failure, SSD life left) and virtual disks (RAID level, Degraded, ...) | firmware 2.60 and later | yes | yes |
| Power supplies, fans, temperatures | yes | yes | yes (PowerSubsystem, ThermalSubsystem, Sensors) |
| Active alerts (Redfish `Conditions`) | **no** - the event log only | recent firmware | yes |
| System event log: the latest 50 warning and critical entries | yes | yes | yes |

Everything not OK becomes a **problem** in words - "Drive Physical
Disk 0:1:2 (Failed) is Critical", "Virtual disk Data (Degraded) is
Warning", "PS2 Status is Critical", an active alert's message - worst
first. A part an iDRAC cannot report is named on the server's page;
the rest is still read.

## The pages

- **Infrastructure** (everyone): a banner naming servers with critical
  problems, servers the last check could not read, and servers still
  signed in to with Dell's factory credentials; chips that filter by
  status; a card per server, coloured and labelled Critical, Not read,
  Warning, Not checked yet or Healthy, with its first problems. Admins
  get **Check now** on each card, and **trust** for a certificate
  waiting for approval - both in place.
- **Infrastructure → a server**: identity, problems, health by part,
  each storage controller with its virtual disks and drives, power and
  cooling, active alerts, the event log, and a strip of its last day of
  checks.
- **Administration → Infrastructure** (admins): add a server, change
  its user, password or address, pause or resume its checks, forget its
  approved certificate, remove it (a second click confirms; its history
  goes with it).

## Credentials

Each server has **its own** iDRAC user and password, kept in its Prefect
block (type "blt iDRAC server") and never shown again. A read-only iDRAC
user is enough.

A server signed in to with Dell's factory credentials (the documented
`root` default) is flagged on its card, in the banner, and on its page:
*give its iDRAC a password of its own, then change it in blt.* blt
compares a hash of the sign-in; the factory password is not in blt's
code or its database.

## Certificates

blt never turns certificate checking off, and checks before it signs
in, so an iDRAC it does not trust never sees the password. Each server
is trusted one of two ways:

- **Approved (pinned)** - for Dell's own, self-signed certificate. A
  new server's first check fetches the certificate it presents, without
  signing in, and stops. Its card shows the certificate's SHA-256
  fingerprint; compare it with the iDRAC's own (iDRAC Settings →
  Services → Web Server → SSL certificate) and press **The fingerprint
  matches: trust it**. Exactly that certificate is pinned; blt checks
  the server at once. If the iDRAC later presents another (a renewed or
  replaced certificate, or something in between), the check refuses it
  and offers the new one for approval the same way.
- **CA** - for certificates issued by a company CA: paste the CA's
  certificate when adding the server. Chain, expiry and host name are
  checked.

## Where it runs

The checks run in Prefect, on the worker that reaches the iDRACs - a
remote collector for another network
([remote-collector.md](remote-collector.md)):

| Deployment | |
|---|---|
| `blt-idrac-check-all/every-15-minutes` | at :04, :19, :34, :49: one run of the next per collector, with the servers it reaches |
| `blt-idrac-check-servers/by-hand` | checks the servers named, eight at a time, posting each one's result; also what **Check now** starts |

One run checks all of a collector's servers, so a few hundred servers
are a few runs, not a few hundred processes.

## Data

Two tables in the `common` schema, copied to Snowflake with the rest
([snowflake.md](snowflake.md)):

| Table | One row per | |
|---|---|---|
| `common.server` | server | its latest status, health and storage health, problem counts and `problems`, identity, the whole latest `report` (JSONB), `default_credentials`, how its certificate is trusted, a presented certificate waiting for approval, the last error, when last checked and last read |
| `common.server_check` | check | state, health, storage health, problem counts, error |

A check that does not read the server keeps the last report, so its
page still shows what was last known, and when.

## API

| | |
|---|---|
| `GET /v1/infrastructure/servers` | every server, worst first; `?status=` to filter |
| `GET /v1/infrastructure/servers/{name}` | one server, with its latest report and recent checks |
| `POST /v1/infrastructure/servers/{name}/checks` | the check flow's: one check |
| `GET, POST /v1/admin/infrastructure/servers` | the servers' blocks (never their passwords); add one |
| `PATCH, DELETE /v1/admin/infrastructure/servers/{name}` | change or remove one |
| `POST /v1/admin/infrastructure/servers/{name}/check` | check it now |
| `POST /v1/admin/infrastructure/servers/{name}/trust` | pin the certificate it presented, by its fingerprint |

## Trying it without an iDRAC

```
cd ../yoki-py-redfish-sdk
uv run redfish-sim --fleet --port 8441 --password demo
```

serves eight simulated iDRACs on 127.0.0.1:8441-8448: a healthy iDRAC8,
9 and 10, a failed drive with a degraded virtual disk, a predicted drive
failure and a worn SSD, a failed power supply, a slow fan, and a failed
controller battery. Add them in Administration → Infrastructure as
`127.0.0.1:8441` and so on (user `root`, password `demo`), approve each
certificate on the Infrastructure page, and they fill in. The worker
must be able to reach 127.0.0.1 - on the podman desktop, run the
simulator inside the worker container or give its host address.

## Trying a real iDRAC

From a host that reaches it:

```
uv run redfish-probe cert https://idrac-host --save idrac.pem
REDFISH_PASSWORD=... uv run redfish-probe health https://idrac-host --username blt --pin idrac.pem
REDFISH_PASSWORD=... uv run redfish-probe health https://idrac-host --username blt --pin idrac.pem --json > report.json
```

The first real iDRAC of each generation is the check that matters: the
simulator follows Dell's documentation, and real firmware differs in
places. The `--json` report (check it for host names before sharing)
is what to compare.
