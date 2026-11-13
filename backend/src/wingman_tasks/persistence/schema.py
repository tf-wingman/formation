"""Ordered, checksummed migrations, committed as one SQLite transaction."""
from dataclasses import dataclass
import hashlib
from importlib.resources import files
import re
import sqlite3


class SchemaError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str

    @property
    def checksum(self):
        return hashlib.sha256(self.sql.encode()).hexdigest()


def migrations():
    directory = files('wingman_tasks.persistence').joinpath('migrations')
    return tuple(Migration(path.name, path.read_text())
                 for path in sorted(directory.iterdir(), key=lambda path: path.name)
                 if path.name.endswith('.sql'))


def statements(sql):
    pending = ''
    for line in sql.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            yield pending
            pending = ''
    if pending.strip():
        raise SchemaError('Incomplete migration SQL')


def migrate(db, steps=None):
    steps = migrations() if steps is None else steps
    for version, step in enumerate(steps, 1):
        if not re.fullmatch(fr'{version:04d}_[a-z0-9_]+\.sql', step.name):
            raise SchemaError('Migration names must form a contiguous numbered sequence')
    db.execute('begin immediate')
    try:
        current = db.execute('pragma user_version').fetchone()[0]
        if current > len(steps):
            raise SchemaError('Database schema is newer than this server; refusing to start')
        ledger = db.execute("select 1 from sqlite_master where type='table' and name='schema_migrations'").fetchone()
        if not ledger:
            if current:
                raise SchemaError('Database schema version has no migration ledger')
            # Adopt only the schema used before versioned migrations. Never stamp
            # an unrelated database as a valid Tasks store.
            tables = db.execute("select name, sql from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall()
            for name, sql in tables:
                normalized = re.sub(r'\s+', '', sql.lower()).replace('ifnotexists', '')
                baseline = re.sub(r'\s+', '', next(statements(steps[0].sql)).lower()).replace('ifnotexists', '').rstrip(';')
                if name != 'records' or normalized != baseline:
                    raise SchemaError('Unrecognized unversioned database; explicit migration required')
            db.execute('''create table schema_migrations (
                version integer primary key, name text not null, checksum text not null,
                applied_at text not null default (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )''')
        applied = db.execute('select version, name, checksum from schema_migrations order by version').fetchall()
        if [row[0] for row in applied] != list(range(1, current + 1)):
            raise SchemaError('Database version and migration ledger disagree')
        for version, name, checksum in applied:
            step = steps[version - 1]
            if (name, checksum) != (step.name, step.checksum):
                raise SchemaError(f'Applied migration changed: {name}')
        for version, step in enumerate(steps[current:], current + 1):
            for statement in statements(step.sql):
                db.execute(statement)
            db.execute('insert into schema_migrations(version, name, checksum) values (?, ?, ?)',
                       (version, step.name, step.checksum))
        db.execute(f'pragma user_version={len(steps)}')
        db.execute('commit')
        return len(steps)
    except BaseException:
        if db.in_transaction:
            db.execute('rollback')
        raise
