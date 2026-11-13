# Wingman Tasks

An independent, unauthenticated HTTP service for project and task records shared
by Wingman nodes. SQLite stores project, task and document records in atomic transactions. Agent identities use `agent-name@host-name`. Every mutation records the
actor, timestamp, action and version in the task's history.

An optional `reviewer` identity designates the agent that must accept the task;
it can be on a different host from the assignee. The assignee cannot also be the
reviewer. Without a designated reviewer, Wingman chooses a different local role.

Tasks include a title, description, role, assignee, dependencies, parent task,
completion criteria and executable test cases. Workers claim tasks with leases,
report progress and submit evidence for review. Expired leases require explicit
recovery before work may restart. Completing an agent turn never completes a task.

## Deployment and startup

Use uv only to prepare the Python environment. The user chooses the checkout
location and supplies a server configuration; there is no implicit configuration
or storage location.

```sh
uv sync --project backend
npm --prefix frontend ci
npm --prefix frontend run build
# Use config/examples/server.example.json as a schema example.
# Save a private configuration at your chosen location and set every path explicitly.
source backend/.venv/bin/activate
python -m wingman_tasks --config <server-config>
```

Alternatively set `WINGMAN_TASKS_SERVER_CONFIG` to the configuration filename.
Missing, invalid, or incomplete configuration prevents startup before storage is
created. All paths resolve relative to the configuration file. Configure the bind
address and port explicitly; the example listens at http://127.0.0.1:57262.

Configure `database`, `files`, `tmp`, and `logs` explicitly, conventionally under
this checkout's ignored `storage/db`, `storage/files`, `storage/tmp`, and
`storage/logs`. The database must be on a local filesystem. SQLite transactions
serialize mutations across threads and processes. Python is the runtime;
service supervisors invoke it directly.

Create projects at `POST /api/projects` and tasks at `POST /api/tasks`. List or
read records under `/api/projects` and `/api/tasks`. Task JSON creation schemas
are available at `GET /api/schema/tasks`; OpenAPI describes every mutation.
Supply `actor` on all writes and `expected_version` on claims and updates.
Claims return a lease token. Active updates and renewals must present it;
expired work requires `POST /api/tasks/{id}/recover` with an inspection reason.
An update to `review` may leave independent reviewer checks pending; known failing
tests must be fixed first. Updating to `done` requires passing evidence for every
criterion and test and a different reviewing actor. This permits reviewer handoff
and post-session verification without weakening the completion gate.

## Design references

These projects informed the contract; this service implements a deliberately
smaller shared boundary rather than embedding their runtimes:

- Codex Autorunner: explicit ticket goals, execution records, pause/handoff and
  acceptance separate from turn completion.
  https://github.com/Git-on-my-level/codex-autorunner
- Paperclip: issue checkout, assignee ownership, dependency readiness and
  execution-run fencing.
  https://github.com/paperclipai/paperclip
- Gas Town: durable work identity, pinned assignments and attributed handoff.
  https://github.com/gastownhall/gastown
- Backlog.md: file-based tasks, structured acceptance criteria, test evidence,
  dependencies and parent-child decomposition.
  https://github.com/MrLesk/Backlog.md

Port registry: https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.xhtml

## Team workspace

Open http://127.0.0.1:57262/ for the unauthenticated web app. Projects have a
Kanban board, list, overview and documentation space. Tickets support priorities,
labels, due dates, owners, dependencies, parent tickets, acceptance criteria,
test evidence, comments and an attributed activity history. Drag tickets between
columns or use the status selector in the ticket drawer (also works on mobile).
Search and filters narrow the current view. `N` creates a ticket; `/` focuses search.
Copy a ticket or document link to share its exact view.

Workspace and project documents use Markdown with a safe preview. Every save
creates a revision; restoring a previous revision creates a new save instead of
rewriting history. Projects and documents can be archived and restored. Archiving
hides them from default lists; it does not cancel or stop their tasks.

All web and CLI workspace mutations are recorded as **`human`**, enforced by the
server. These endpoints do not accept an arbitrary agent identity. Existing agent
API routes still require `agent-name@host-name`. This is attribution, not identity
verification: there is no authentication. Every edit uses `expected_version`;
a stale edit is rejected and the web app keeps the draft for copying or revision.

New UI/CLI tickets belong to `human`, so the cluster will not automatically run
them. To hand off a ticket, assign an actual Wingman `role@host` and put it in
`todo`. Scope/status/ownership edits to leased work revoke its lease and fence old
writes; an execution-scope edit without a status pauses it in `blocked`. Comments,
priority, labels and due-date edits leave the lease intact. Human edits may reopen
terminal tickets, while agent completion/review rules remain unchanged. Moving a
human ticket to `done` requires explicit passing evidence for all criteria/tests
and completed dependencies; neither UI silently invents evidence.

Normal, Solarized and Monokai palettes each have light and dark modes. The web app
remembers the selection in browser storage. No fonts, assets or scripts load from
third-party services.

## CLI and terminal workspace

After `uv sync --project backend` and activating `backend/.venv`, use `wingman-tasks` (or `python -m wingman_tasks.cli`).
The CLI uses the same running HTTP service and records as the web app, including
version checks, human attribution and evidence gates. It never bypasses the server's transactions. Global flags go **before** the command:

```sh
wingman-tasks --url http://127.0.0.1:57262 configure
wingman-tasks --theme solarized --mode dark configure
wingman-tasks ui
wingman-tasks board --project demo
wingman-tasks board --project demo --export board.md
wingman-tasks project create --id demo --name Demo --objective 'Ship the first release'
wingman-tasks project edit demo --objective 'Ship and learn'
wingman-tasks task create --project demo --id welcome --title 'Welcome flow' \
  --description 'Help a new user reach their first result' --priority high --labels product,web
wingman-tasks task list --project demo --status todo --label web
wingman-tasks task edit welcome --owner human --due 2026-12-01
wingman-tasks task move welcome in_progress
wingman-tasks task comment welcome 'Ready for feedback'
wingman-tasks task edit welcome --editor
wingman-tasks task check welcome 1 --evidence 'Observed the expected outcome'
wingman-tasks task test welcome 1 --result passed --evidence 'Browser flow passed'
wingman-tasks task history welcome
wingman-tasks doc create --id launch-notes --title 'Launch notes' --body '# Launch'
wingman-tasks doc edit launch-notes --body-file notes.md
wingman-tasks doc history launch-notes
wingman-tasks doc revision launch-notes 1
wingman-tasks doc restore-revision launch-notes 1
wingman-tasks doc archive launch-notes
wingman-tasks doc restore launch-notes
wingman-tasks project archive demo
wingman-tasks project restore demo
wingman-tasks search 'welcome'
wingman-tasks --json task show welcome
```

`task edit --criterion` and `--test` replace acceptance definitions; `--criteria-json`
and `--tests-json` supply structured results/evidence. `--editor` opens all mutable
fields as a JSON draft in `$VISUAL` or `$EDITOR` and sends only changed fields.
Editor failures do not write to the service. Use `--version` to require a specific
record version, including on moves, comments, archives and revision restores.
Docs accept `--body-file -` for stdin. New Tasks documents are shared; project
specifications and notes must be saved in their repository directory. Legacy
project-linked documents remain readable after import.

The full-screen `ui` works in a terminal: `1/2/3` switch tickets/projects/docs,
arrow keys select, Enter views a record, `E` edits in the configured editor,
`N` creates, `C` comments, `S` changes status, `P` selects a project, `B` displays
Kanban, `/` searches, `R` refreshes, and `Q` exits. `T` cycles palettes and `M`
toggles light/dark; those selections persist. Narrow terminals use a stacked board.
`NO_COLOR` or `--no-color` disables command-output coloring. Terminal content is
sanitized to prevent records from emitting escape sequences.

CLI preferences are stored only at an explicitly supplied `WINGMAN_TASKS_CONFIG`
path. This is separate from `WINGMAN_TASKS_SERVER_CONFIG`. The URL can also come from `WINGMAN_TASKS_URL` or `--url`.
Keep actual deployment URLs in local configuration, never committed examples.

The command families, terminal board, shared docs and acceptance-focused workflow
are inspired by Backlog.md. This service keeps the existing task authority and
HTTP boundary rather than adopting a second Markdown task store. Reference:
https://github.com/MrLesk/Backlog.md/blob/main/CLI-INSTRUCTIONS.md

## Interface verification

`python -m pytest backend/tests -q` covers the API, SQLite persistence, lease fencing, human activity,
CLI/web parity, document revisions and optimistic conflicts. For real browser
acceptance, run a separate service with a server configuration pointing to disposable storage, then
`WINGMAN_TEST_URL=http://127.0.0.1:57263 python scripts/browser_acceptance.py`.
Set `WINGMAN_TEST_ARTIFACTS` to an explicit evidence directory and
`WINGMAN_TEST_BROWSER_EXECUTABLE` to the installed Google Chrome executable.
It requires `agent-browser`, uses its own temporary browser session, and writes
private evidence only in the selected directory. It creates test
records; use an isolated data root. No browser profiles or CDP endpoints are reused.

## Shared information and managed files

Project-specific specifications, notes and development/build files belong in the
project repository. Shared or non-project notes can be stored in Tasks documents.
Agent clients use `POST /api/documents` and `PATCH /api/documents/{id}` with an
attributed `actor` and optimistic versions. Human workspace routes retain their
server-assigned human attribution. Document revisions remain in SQLite history.

Upload a shared attachment with `POST /api/files?actor=human&filename=note.txt`
and a raw request body, optionally supplying `document_id`. The server stores
content in the configured `files` directory and metadata, attribution, byte count
and SHA-256 in SQLite. List at `GET /api/files`; read metadata at
`GET /api/files/{id}` and download at `GET /api/files/{id}/content`. IDs are
server-generated; original filenames cannot select storage paths. Uploads are
bounded by `max_file_bytes`, and unsuccessful uploads do not publish records.

## Import existing JSON records

Stop the old task service before importing. With the configured Python environment:

```sh
python -m wingman_tasks.migrate --config <server-config> --source <legacy-record-directory>
```

The import preserves complete records, IDs, versions, leases and history in one
transaction. Repeating an identical import is safe; a conflicting or malformed
record rolls back the whole import. The source directory is never changed.
Keep the original records as a backup until the migrated service is verified.

## Local service supervisor

Tasks owns its deployment tooling; a Wingman checkout is not required. Prepare
the Python environment, then run its own manager from this checkout:

```sh
python scripts/service.py start --config <server-config> --unit-dir <user-service-directory>
python scripts/service.py status
python scripts/service.py restart --config <server-config> --unit-dir <user-service-directory>
python scripts/service.py stop
```

Use `--label` for multiple instances and `--python` to select the prepared
interpreter. Supervisor definitions invoke Python directly and write logs to the
configured directory. Verify the configured HTTP health endpoint after startup.

## Project layout and component workflows

This repository is one independent project. `backend/` owns its Python manifest,
lockfile, installable `src/` package and tests. `frontend/` owns its JavaScript,
styles, HTML, native Node build/check/test commands and lockfile. There is no
shared parent manifest or sibling-source import. Future components belong inside
this project only when needed.

```sh
uv sync --project backend --locked
source backend/.venv/bin/activate
python -m pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

The frontend is built at deployment time; Node is not needed by the running
Python server. `node frontend/tools.mjs build --out-dir <assets-directory>`
selects another build destination. The server requires an explicit `frontend`
path pointing to built assets, validated before storage is created. Configuration
examples live in `config/examples/`; their paths resolve relative to those files,
so adjust paths when saving your deployment's configuration elsewhere.
`storage/` remains ignored at the project root.

Project boundaries and storage decisions are recorded in
`DIRECTIVES/SPECS/LAYOUT.md`. Build, package, independent CI and draft-release
procedures live in `DIRECTIVES/RUNBOOKS/DEPLOYMENT.md`. The project owns its own
`.github/workflows/` and does not require the other project's checkout.

Task roles include ProductMaster, TechMaster, Worker, CorporateFixer, Seeker and
Hunter across the API, CLI and web editor. Ego and Minion threads are local to
Wingman and do not create canonical task records.
