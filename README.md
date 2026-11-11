# Wingman Tasks

An independent, unauthenticated HTTP service for project and task records shared
by Wingman nodes. Each task is one JSON file; project records are separate JSON
files. Agent identities use `agent-name@host-name`. Every mutation records the
actor, timestamp, action and version in the task's history.

Tasks include a title, description, role, assignee, dependencies, parent task,
completion criteria and executable test cases. Workers claim tasks with leases,
report progress and submit evidence for review. Expired leases require explicit
recovery before work may restart. Completing an agent turn never completes a task.

The default port is **57262**, in the IANA Dynamic/Private range. It avoids
registered service defaults; check for existing listeners on each deployment.
Keep machine configuration and live task data outside Git.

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
