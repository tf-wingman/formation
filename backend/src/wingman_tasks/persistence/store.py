"""SQLite record persistence and transaction boundary."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import threading
import time

from pydantic import TypeAdapter
from wingman_tasks.domain.models import Identifier
from wingman_tasks.domain.errors import Missing
from .schema import migrate


class SQLiteStore:
    def __init__(self, database: Path, clock=time.time):
        self.database = database.expanduser().resolve()
        self.clock = clock
        self.local = threading.local()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        db = self.connect()
        try:
            db.execute('pragma journal_mode=WAL')
            self.schema_version = migrate(db)
        finally:
            db.close()

    def connect(self):
        db = sqlite3.connect(self.database, timeout=30, isolation_level=None)
        db.execute('pragma synchronous=FULL')
        return db

    @contextmanager
    def locked(self):
        # A connection belongs to one transaction and one thread. BEGIN IMMEDIATE
        # serializes competing mutations across server threads and processes.
        if getattr(self.local, 'connection', None) is not None:
            yield
            return
        db = self.connect()
        self.local.connection = db
        try:
            db.execute('begin immediate')
            yield
            db.execute('commit')
        except BaseException:
            if db.in_transaction:
                db.execute('rollback')
            raise
        finally:
            self.local.connection = None
            db.close()

    def validate(self, kind, identifier=None):
        if kind not in {'projects', 'tasks', 'documents', 'files'}:
            raise ValueError('Unknown record kind')
        if identifier is not None:
            TypeAdapter(Identifier).validate_python(identifier)

    def exists(self, kind, identifier):
        self.validate(kind, identifier)
        return self.local.connection.execute(
            'select 1 from records where kind=? and id=?', (kind, identifier)).fetchone() is not None

    def identifiers(self, kind):
        self.validate(kind)
        return [row[0] for row in self.local.connection.execute(
            'select id from records where kind=? order by id', (kind,))]

    def read(self, kind, identifier):
        self.validate(kind, identifier)
        row = self.local.connection.execute(
            'select value from records where kind=? and id=?', (kind, identifier)).fetchone()
        if row is None:
            raise Missing(identifier)
        return json.loads(row[0])

    def write(self, kind, value):
        self.validate(kind, value['id'])
        self.local.connection.execute(
            'insert into records values (?,?,?) on conflict(kind,id) do update set value=excluded.value',
            (kind, value['id'], json.dumps(value, ensure_ascii=False)))
