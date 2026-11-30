# Database lifecycle

Tasks owns its SQLite schema. Numbered SQL migrations live in
`backend/src/wingman_tasks/persistence/migrations/` and ship in its Python wheel.
Add the next contiguous numbered file for each schema change; never edit an
applied migration. The backend checks the version and SHA-256 ledger on startup
and applies pending migrations in one `BEGIN IMMEDIATE` transaction. An error
rolls back schema changes and ledger entries together. A newer database or
modified applied migration prevents startup.

The original unversioned records schema is adopted by migration 0001 after
checking its table definition. Existing JSON records, IDs, versions, history and
lease tokens remain unchanged. An unrelated schema requires an explicit importer.
`python -m wingman_tasks.migrate --source <legacy-record-directory> --config
<server-config>` remains a separate, non-destructive legacy JSON import command.

Before deploying a new database version, stop this service, take a consistent
SQLite backup using its backup API or SQLite tooling, and back up the configured
managed-file directory. Deploy and verify health, records and file checksums.
Downgrades are not automatic: restore a consistent database and files backup
with its matching backend version. Never copy only the main database file while
WAL writes are active. Keep backups and migration evidence outside Git.

Migration 0002 introduces the current agent roles. It preserves history and evidence,
advances affected task versions, and revokes leases. Affected unfinished tasks are
blocked under human ownership for explicit reassignment; completed/canceled tasks
remain terminal with their historical actors. Use the normal backup procedure and
deploy API v2 consumers together with this server; do not run old fleet executors
against the migrated service.
