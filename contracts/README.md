# Tasks HTTP API v1

This project owns `openapi-v1.json`, including request and response schemas.
The HTTP API version is independent of the application release and database
schema versions. Existing `/api/` routes are API v1. `/health` reports
`api_version`, and responses carry `Wingman-Tasks-API: 1`. A client can send the
same header; unsupported versions receive 406 before the request mutates state.
Web clients without a version header continue to use v1.

Within v1, retain existing fields, meanings, optimistic-version checks, lease
fencing and acceptance gates. Additive optional fields are allowed. A breaking
change needs a new supported API version and an explicit consumer upgrade plan.
Do not silently change the meaning of v1 or tie it to a SQLite migration number.

After reviewing an intentional compatible change, regenerate the contract using
this project's prepared Python environment:

```sh
python scripts/export_contract.py --output contracts/openapi-v1.json
python scripts/export_contract.py --output contracts/openapi-v1.json --check
```

The exporter uses disposable explicit storage and does not contact a running
server. CI checks for drift. Release artifacts include this schema. Consumers
pin the published artifact in their own repository and test independently;
neither source imports nor a shared checkout are required at runtime.
