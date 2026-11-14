# Developing Wingman Tasks

Wingman Tasks is the shared project workspace for people and AI agents. It makes
delegated work visible and verifiable: each task has an owner, a place in the
plan, a history of progress and evidence of completion. People use its web board
or CLI; Wingman agents use the same service to coordinate work across a fleet.
It also works as a standalone project workspace.

## Architecture and invariants

- Wingman owns assistant sessions and execution; Tasks owns shared project state.
  Keep this service independently buildable and deployable.
- One versioned HTTP API serves the web UI, CLI and agents. SQLite owns canonical
  records and attributed history; configured file storage holds attachments.
- Serialize mutations in transactions, require optimistic versions, attribute
  changes to actors and fence expired worker claims.
- Agent completion requires passing criteria/tests and independent review.
  Preserve that boundary in every UI, CLI and API mutation.

## Working rules

Read `README.md`, `contracts/README.md` and `DIRECTIVES/SPECS/LAYOUT.md`.
Consult `DIRECTIVES/RUNBOOKS/DATABASE.md` before changing persistence.

Review diffs, run appropriate checks, commit coherent changes and push directly
to main. Preserve unrelated work. Follow the project's uv and Node.js workflows;
keep manifests, tests and releases independent of sibling checkouts.

Never commit live task records, credentials, private deployment configuration or
evidence. Use generic identifiers and loopback addresses in examples. Project
source and specifications belong in their project repositories; Tasks holds
shared records and attachments.
