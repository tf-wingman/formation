"""Local JSON authority with serialized, crash-safe mutations and fenced leases."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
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
    def __init__(self, root: Path, clock=time.time):
        self.root = root.expanduser().resolve()
        self.clock = clock
        for name in ['projects', 'tasks', 'documents']:
            directory = self.root / name
            directory.mkdir(parents=True, exist_ok=True)
            if directory.is_symlink():
                raise ValueError('Data directories must be local directories')

    @contextmanager
    def locked(self):
        # Open separately for each operation: separate threads/processes must
        # contend for the same OS lock, including multiple server workers.
        with (self.root / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def path(self, kind, identifier):
        if kind not in {'projects', 'tasks', 'documents'}:
            raise ValueError('Unknown record kind')
        TypeAdapter(Identifier).validate_python(identifier)
        path = self.root / kind / f'{identifier}.json'
        if path.is_symlink():
            raise ValueError('Record files must not be symlinks')
        return path

    def read(self, kind, identifier):
        try:
            return json.loads(self.path(kind, identifier).read_text())
        except FileNotFoundError:
            raise Missing(identifier) from None

    def write(self, kind, value):
        path = self.path(kind, value['id'])
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(value, stream, indent=2, ensure_ascii=False)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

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
        if kind not in {'tasks', 'projects', 'documents'}:
            raise ValueError('Unknown record kind')
        with self.locked():
            values = [self.read(kind, path.stem) for path in sorted((self.root / kind).glob('*.json'))]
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
