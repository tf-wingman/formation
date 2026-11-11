# Wingman Tasks

An independent, unauthenticated HTTP service for project and task records shared
by Wingman nodes. Each task is one JSON file; project records are separate JSON
files. Agent identities use `agent-name@host-name`. Every mutation records the
actor, timestamp, action and version in the task's history.

An optional `reviewer` identity designates the agent that must accept the task;
it can be on a different host from the assignee. The assignee cannot also be the
reviewer. Without a designated reviewer, Wingman chooses a different local role.

Tasks include a title, description, role, assignee, dependencies, parent task,
completion criteria and executable test cases. Workers claim tasks with leases,
report progress and submit evidence for review. Expired leases require explicit
recovery before work may restart. Completing an agent turn never completes a task.

The default port is **57262**, in the IANA Dynamic/Private range. It avoids
registered service defaults; check for existing listeners on each deployment.
Keep machine configuration and live task data outside Git.

## Run

Use Python 3.15.2 or newer through uv:

```sh
uv sync
uv run pytest -q
uv run python -m wingman_tasks
```

Open http://127.0.0.1:57262/docs for the API console. To serve other machines,
set `WINGMAN_TASKS_BIND` to the desired interface (for example `0.0.0.0`).
`WINGMAN_TASKS_PORT` overrides the port; `WINGMAN_TASKS_ROOT` selects the private
data directory (default `~/workspace/wingman-data/tasks`). Use a local filesystem
for that directory; one authority serializes all changes using an OS file lock.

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
