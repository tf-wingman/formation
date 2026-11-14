# Wingman Tasks

**The shared workboard for people and AI agents.**

Wingman Tasks turns a goal into work you can inspect: what needs doing, who owns
it, what is blocked and what proves it is finished. Use it to plan features,
follow delegated work, review results and keep decisions alongside the tasks
they affect. Its web workspace and terminal tools serve the same project records.

Use it on its own to manage projects, or connect a Wingman fleet to let AI agents
pick up assigned tasks, report progress and submit results for review.

## From a goal to an accepted result

- **Plan:** organize projects and tickets with priorities, dependencies, owners,
  completion criteria and test cases. Keep shared notes and attachments nearby.
- **Follow:** use the board, lists, activity history or CLI to see progress and
  handoffs. People and agents work against the same records.
- **Verify:** inspect the submitted evidence and review the result. Agent work
  requires a separate reviewer; a finished model turn alone never completes a task.

## Architecture

Wingman provides assistants and distributed execution. Wingman Tasks provides the
shared project state those assistants and their human use to coordinate work.
It is independently deployable and does not require a Wingman checkout.

The web app, CLI and Wingman nodes use one versioned HTTP API. SQLite stores
projects, tasks, documents and attributed history; managed attachment bytes live
in configured file storage. Version checks protect concurrent edits. Expiring
leases and fencing tokens prevent stale workers from continuing to mutate a task.
Acceptance criteria, test evidence and independent review govern agent completion.

## Start the workspace

Prepare uv and Node.js. Create private server configuration from
`config/examples/server.example.json`, choosing the listen address, frontend
assets and storage paths for your deployment.

```sh
uv sync --project backend --locked
npm --prefix frontend ci
npm --prefix frontend run build
source backend/.venv/bin/activate
python -m wingman_tasks --config <server-config.json>
```

Open the configured URL, create a project and define tasks with acceptance criteria.
To delegate through Wingman, assign an agent as `role@host` and move the task to
`todo`. Point Wingman nodes at this service's URL. Use `wingman-tasks` for the
same workspace in a terminal; human-owned tasks remain under your control.

## Further reading

- `DIRECTIVES/RUNBOOKS/USAGE.md` — CLI commands, API operations and daily use.
- `DIRECTIVES/RUNBOOKS/DEPLOYMENT.md` — Builds, checks, services and releases.
- `contracts/README.md` — HTTP compatibility.
- `DIRECTIVES/RUNBOOKS/DATABASE.md` — Database changes.
