# Independent project and component boundaries

This repository is one project with its own component manifests, source,
tests, documentation, deployment tooling, CI and releases. It may grow into a
larger monorepo. Do not place another project's components under its manifest
or make builds depend on a sibling checkout or parent workspace manager.

- `backend/`: installable Python `src/` package, uv environment/lockfile and tests.
- `frontend/`: browser source, native Node build/check/tests and npm lockfile.
- `config/examples/`: generic explicit deployment configurations.
- `scripts/`: this project's own deployment and verification tools.
- `contracts/`: versioned HTTP boundary artifacts.
- `DIRECTIVES/SPECS/` and `DIRECTIVES/RUNBOOKS/`: durable decisions and operations.
- `storage/`: entirely ignored local databases, managed files, temporary files and logs.

Only create additional components such as mobile, WASM or a website when this
project needs them. Each component owns its language toolchain and dependencies.
uv prepares Python environments/build artifacts. Python runs the backend and
runtime subprocesses directly. Node builds browser assets at deployment time.
The backend serves only the explicitly configured frontend build path.

The user chooses the checkout and configuration locations. Every runtime path
is configured, and relative paths resolve from the configuration file. Missing,
unreadable, incomplete or invalid configuration prevents startup before runtime
storage is created. No automatic remote checkout, central fleet launcher or
implicit storage/workspace location is required. Authentication remains deferred.

Tasks owns canonical project/task records, attributed history, optimistic
versions, assignments, dependencies, lease tokens/fencing, acceptance evidence,
shared document revisions and managed-file metadata. SQLite is local to the
single Tasks host. File bytes live in the explicitly configured local file store.
New project-specific documents belong in that project's repository; shared
non-project information belongs in Tasks. Never infer acceptance from an agent
turn completing.

Tasks owns database migrations independently of HTTP API versions and backend
releases. Its backend, web UI and CLI communicate through the documented HTTP
boundary. Wingman nodes are consumers of that service and are deployed separately.
Tasks must build, test, package and deploy without a Wingman checkout.
