# Tasks HTTP API v2

This project owns `openapi-v2.json`, including request and response schemas.
The HTTP API version is independent of the application release and database
schema versions. Existing `/api/` routes are API v2. `/health` reports
`api_version`, and responses carry `Wingman-Tasks-API: 2`. A client can send the
same header; unsupported versions receive 406 before the request mutates state.
Web clients without a version header use the current v2 API.

Within v2, retain existing fields, meanings, optimistic-version checks, lease
fencing and acceptance gates. Additive optional fields are allowed. A breaking
change needs a new supported API version and an explicit consumer upgrade plan.
Do not silently change the meaning of a released API version or tie it to a SQLite migration number.

After reviewing an intentional compatible change, regenerate the contract using
this project's prepared Python environment:

```sh
python scripts/export_contract.py --output contracts/openapi-v2.json
python scripts/export_contract.py --output contracts/openapi-v2.json --check
```

The exporter uses disposable explicit storage and does not contact a running
server. CI checks for drift. Release artifacts include this schema. Consumers
pin the published artifact in their own repository and test independently;
neither source imports nor a shared checkout are required at runtime.

API v2 replaces ProductMaster/TechMaster/CorporateFixer with ProductManager/
TechnicalManager/Operator, adds ProjectManager, and removes Seeker/Hunter. Wingman
and Lead are conversation roles; owned direct threads now execute as Workers.
The archived v1 contract remains unchanged. V1 clients are rejected before writes;
upgrade Formation and its consumers together during a maintenance window.

SQLite migration 0002 changes legacy task role fields but preserves IDs, evidence,
creation digests and historical attribution. Affected unfinished tasks are blocked,
returned to human ownership, and have leases revoked and versions advanced. Inspect
and explicitly reassign them after upgrade; no old work is automatically replayed.
Completed/canceled tasks retain historical ownership and status.

Agent definition IDs are open strings constrained to actor-compatible names, not
an organization enum. Reviewers may use any valid actor identity. Wingman owns
its lineup and validates executability against its configured agent catalog;
Formation enforces attribution, leases, versions and independent acceptance.
