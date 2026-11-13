"""SQLite authority with atomic transactions and fenced task leases."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from pydantic import TypeAdapter

from .models import Claim, Identifier, ProjectCreate, Recover, Renew, TaskCreate, TaskUpdate


class Conflict(ValueError):
    pass


class Missing(KeyError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Store:
    def __init__(self, database: Path, clock=time.time):
        self.database = database.expanduser().resolve()
        self.clock = clock
        self.local = threading.local()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        db = self.connect()
        try:
            db.execute('pragma journal_mode=WAL')
            db.executescript("""
                create table if not exists records (
                    kind text not null check (kind in ('projects', 'tasks', 'documents', 'files')),
                    id text not null,
                    value text not null check (json_valid(value)),
                    primary key (kind, id)
                );
                create index if not exists records_project
                    on records(kind, json_extract(value, '$.project_id'));
                create index if not exists records_status
                    on records(kind, json_extract(value, '$.status'));
            """)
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

    def event(self, value, actor, action, details):
        value['version'] += 1
        value['updated_at'] = self.clock()
        value['history'].append({
            'id': uuid.uuid4().hex, 'version': value['version'], 'actor': actor,
            'action': action, 'at': value['updated_at'], 'details': details,
        })

    def create(self, kind, request: ProjectCreate | TaskCreate):
        value = request.model_dump()
        creation = dict(value)
        # Preserve replay compatibility with records created before this optional field.
        if creation.get('reviewer') is None:
            creation.pop('reviewer', None)
        for key, default in [('priority', 'medium'), ('labels', []), ('due_date', None),
                             ('status', 'todo'), ('progress', '')]:
            if creation.get(key) == default:
                creation.pop(key, None)
        checksum = digest(creation)
        with self.locked():
            try:
                previous = self.read(kind, request.id)
            except Missing:
                previous = None
            if previous is not None:
                if previous['create_digest'] == checksum:
                    return previous
                raise Conflict('ID already exists with a different creation request')
            if kind == 'tasks':
                self.read('projects', request.project_id)
                for identifier in [*request.depends_on, *([request.parent_id] if request.parent_id else [])]:
                    related = self.read('tasks', identifier)
                    if related['project_id'] != request.project_id:
                        raise Conflict('Dependencies and parent must belong to the same project')
                value.update(status=value.get('status', 'todo'), progress=value.get('progress', ''), lease=None, lease_generation=0,
                             submitted_by=None)
            value.pop('actor')
            value.update(schema_version=1, version=0, created_by=request.actor,
                         created_at=self.clock(), history=[], create_digest=checksum)
            self.event(value, request.actor, 'created', request.model_dump(exclude={'actor'}))
            self.write(kind, value)
            return value

    def get(self, kind, identifier):
        with self.locked():
            return self.read(kind, identifier)

    def list(self, kind, **filters):
        if kind not in {'tasks', 'projects', 'documents', 'files'}:
            raise ValueError('Unknown record kind')
        with self.locked():
            values = [self.read(kind, identifier) for identifier in self.identifiers(kind)]
            return [value for value in values
                    if all(value.get(key) == val for key, val in filters.items() if val is not None)]

    @staticmethod
    def version(value, expected):
        if value['version'] != expected:
            raise Conflict(f'Stale version; current version is {value["version"]}')

    def lease(self, value, actor, token):
        lease = value['lease']
        if (not lease or lease['actor'] != actor or lease['token'] != token
                or lease['expires_at'] <= self.clock()):
            raise Conflict('Lease is missing, expired or fenced')

    def claim(self, identifier, request: Claim):
        with self.locked():
            value = self.read('tasks', identifier)
            self.version(value, request.expected_version)
            if value['status'] != 'todo' or value['lease']:
                raise Conflict('Only unclaimed todo tasks can be claimed; recover expired work explicitly')
            if value['assignee'] and value['assignee'] != request.actor:
                raise Conflict('Task is assigned to a different agent')
            if value.get('reviewer') == request.actor:
                raise Conflict('A designated reviewer cannot claim the implementation')
            if any(self.read('tasks', dep)['status'] != 'done' for dep in value['depends_on']):
                raise Conflict('Dependencies are not complete')
            value['lease_generation'] += 1
            value['lease'] = {'actor': request.actor, 'token': uuid.uuid4().hex,
                              'generation': value['lease_generation'],
                              'expires_at': self.clock() + request.lease_seconds}
            value.update(status='in_progress', assignee=request.actor)
            self.event(value, request.actor, 'claimed', {'generation': value['lease_generation']})
            self.write('tasks', value)
            return value

    def renew(self, identifier, request: Renew):
        with self.locked():
            value = self.read('tasks', identifier)
            self.lease(value, request.actor, request.token)
            value['lease']['expires_at'] = self.clock() + request.lease_seconds
            self.event(value, request.actor, 'lease_renewed', {'generation': value['lease_generation']})
            self.write('tasks', value)
            return value

    @staticmethod
    def evidence(value, updates, key, fields):
        if key not in updates or updates[key] is None:
            return
        original, changed = value[key], updates[key]
        if len(original) != len(changed) or any(
                any(before[field] != after[field] for field in fields)
                for before, after in zip(original, changed)):
            raise Conflict('Acceptance requirements cannot be removed or rewritten during execution')
        if key == 'done_criteria' and any(c['met'] and not c['evidence'].strip() for c in changed):
            raise Conflict('Met criteria require evidence')
        if key == 'test_cases' and any(t['result'] != 'pending' and not t['evidence'].strip() for t in changed):
            raise Conflict('Executed tests require evidence')

    def update(self, identifier, request: TaskUpdate):
        with self.locked():
            value = self.read('tasks', identifier)
            self.version(value, request.expected_version)
            if value['status'] in {'done', 'canceled'}:
                raise Conflict('Terminal tasks are immutable; create a follow-up task')
            if value['status'] == 'in_progress':
                self.lease(value, request.actor, request.token)
                if 'assignee' in request.model_fields_set and request.assignee != request.actor:
                    raise Conflict('Cannot reassign active work')
            fields = request.model_fields_set - {'actor', 'expected_version', 'token'}
            changes = request.model_dump(include=fields)
            if not changes:
                raise Conflict('No changes supplied')
            if any(changes.get(k) is None for k in changes if k != 'assignee'):
                raise Conflict('Only assignee may be null')
            self.evidence(value, changes, 'done_criteria', ['text'])
            self.evidence(value, changes, 'test_cases', ['name', 'steps', 'expected'])
            status = changes.get('status', value['status'])
            transitions = {
                'todo': {'todo', 'blocked', 'canceled'},
                'in_progress': {'in_progress', 'blocked', 'review'},
                'blocked': {'blocked', 'todo', 'canceled'},
                'review': {'review', 'todo', 'done', 'canceled'},
            }
            if status not in transitions[value['status']]:
                raise Conflict('Invalid status transition; claim work before executing it')
            value.update(changes)
            if value.get('reviewer') and value['assignee'] == value['reviewer']:
                raise Conflict('Assignee and reviewer must be different agents')
            if status == 'review' and any(t['result'] == 'failed' for t in value['test_cases']):
                raise Conflict('Fix known failing tests before submitting for review')
            if status == 'done':
                if (not all(c['met'] and c['evidence'].strip() for c in value['done_criteria'])
                        or not all(t['result'] == 'passed' and t['evidence'].strip() for t in value['test_cases'])):
                    raise Conflict('Completion requires all criteria and tests to have passing evidence')
            if status == 'done' and request.actor == value['submitted_by']:
                raise Conflict('Completion requires a different reviewing actor')
            if status == 'done' and value.get('reviewer') and request.actor != value['reviewer']:
                raise Conflict('Only the designated reviewer can accept this task')
            if status == 'review' and value['submitted_by'] is None:
                value['submitted_by'] = request.actor
            if status == 'todo':
                value['submitted_by'] = None
            if status != 'in_progress':
                value['lease'] = None
            self.event(value, request.actor, 'updated', changes)
            self.write('tasks', value)
            return value

    def recover(self, identifier, request: Recover):
        with self.locked():
            value = self.read('tasks', identifier)
            self.version(value, request.expected_version)
            if (value['status'] != 'in_progress' or not value['lease']
                    or value['lease']['expires_at'] > self.clock()):
                raise Conflict('Only expired active work can be recovered')
            value.update(status='todo', lease=None, assignee=request.assignee, submitted_by=None)
            self.event(value, request.actor, 'recovered', {'reason': request.reason, 'assignee': request.assignee})
            self.write('tasks', value)
            return value
