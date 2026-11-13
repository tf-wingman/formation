# Task service development

Commit each coherent change after reviewing its diff and running appropriate
checks. Push directly to main. Preserve unrelated work.

All task and project records are private runtime data, never repository fixtures.
Use generic identifiers and loopback URLs in examples. Machine addresses, account
names, credentials and deployment evidence belong in ignored local files.

SQLite owns canonical records; managed files live in configured file storage.
Serialize mutations in transactions, require
optimistic versions, fence expired claims, and attribute every change to its
actor. Never infer completion from a finished agent turn.
