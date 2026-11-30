import json
import sqlite3

import pytest

from wingman_tasks.persistence.schema import Migration, SchemaError, migrate, migrations
from wingman_tasks.application.tasks import Store


def connection(path):
    return sqlite3.connect(path, isolation_level=None)


def test_existing_unversioned_records_are_preserved_and_adopted_once(tmp_path):
    path = tmp_path / 'tasks.sqlite'
    original = {'id': 'demo', 'version': 9, 'history': [{'actor': 'human', 'version': 9}]}
    with connection(path) as db:
        db.executescript(migrations()[0].sql)
        db.execute('insert into records values (?, ?, ?)', ('projects', 'demo', json.dumps(original)))
    for _ in range(2):
        store = Store(path)
        assert store.schema_version == len(migrations())
        assert store.get('projects', 'demo') == original
    with connection(path) as db:
        assert db.execute('select count(*) from schema_migrations').fetchone()[0] == len(migrations())
        assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'


def test_upgrade_is_atomic_and_cannot_rewrite_applied_migrations(tmp_path):
    with connection(tmp_path / 'db.sqlite') as db:
        baseline = migrations()[:1]
        migrate(db, baseline)
        db.execute("insert into records values ('projects', 'demo', '{}')")
        broken = Migration('0002_example.sql', 'create table example (id integer);\ninsert into absent values (1);\n')
        with pytest.raises(sqlite3.OperationalError):
            migrate(db, (*baseline, broken))
        assert db.execute('pragma user_version').fetchone()[0] == 1
        assert db.execute("select name from sqlite_master where name='example'").fetchone() is None
        assert db.execute('select count(*) from schema_migrations').fetchone()[0] == 1
        upgrade = Migration('0002_example.sql', 'create table example (id integer);\n')
        assert migrate(db, (*baseline, upgrade)) == 2
        assert db.execute('select id from records').fetchone()[0] == 'demo'
        assert migrate(db, (*baseline, upgrade)) == 2
        with pytest.raises(SchemaError, match='Applied migration changed'):
            migrate(db, (*baseline, Migration(upgrade.name, upgrade.sql + '\n')))
        with pytest.raises(SchemaError, match='newer'):
            migrate(db, baseline)


def test_unrecognized_schema_and_inconsistent_ledger_are_rejected(tmp_path):
    with connection(tmp_path / 'foreign.sqlite') as db:
        db.execute('create table records (id text)')
        with pytest.raises(SchemaError, match='Unrecognized'):
            migrate(db)
        assert db.execute("select name from sqlite_master where name='schema_migrations'").fetchone() is None
    with connection(tmp_path / 'db.sqlite') as db:
        migrate(db)
        db.execute('delete from schema_migrations')
        with pytest.raises(SchemaError, match='disagree'):
            migrate(db)


@pytest.mark.parametrize('old,new', [('ProductMaster', 'ProductManager'), ('TechMaster', 'TechnicalManager'),
                                    ('CorporateFixer', 'Operator'), ('Seeker', 'Worker'), ('Hunter', 'Worker')])
def test_role_migration_fences_old_work_and_preserves_evidence(tmp_path, old, new):
    path = tmp_path / 'legacy.sqlite'
    history = [{'actor': old + '@node-a', 'action': 'claimed', 'version': 4}]
    original = dict(id='legacy', role=old, assignee=old + '@node-a', reviewer='TechMaster@node-b',
                    status='in_progress', version=4, history=history, lease_generation=1,
                    lease={'actor': old + '@node-a', 'token': 'old-token'},
                    submitted_by=None, done_criteria=[{'text': 'Verify', 'met': True, 'evidence': 'retained'}])
    with connection(path) as db:
        migrate(db, migrations()[:1])
        db.execute('insert into records values (?, ?, ?)', ('tasks', 'legacy', json.dumps(original)))
    store = Store(path)
    value = store.get('tasks', 'legacy')
    assert value['role'] == new
    assert value['status'] == 'blocked' and value['assignee'] == 'human' and value['reviewer'] is None
    assert value['lease'] is None and value['lease_generation'] == 2
    assert value['version'] == 5
    assert value['history'][:-1] == history
    assert value['history'][-1]['actor'] == 'System@formation'
    assert value['done_criteria'] == original['done_criteria']
    assert Store(path).get('tasks', 'legacy') == value


@pytest.mark.parametrize('status', ['done', 'canceled'])
def test_role_migration_keeps_terminal_status_and_historical_ownership(tmp_path, status):
    path = tmp_path / 'terminal.sqlite'
    original = dict(id='old', role='Seeker', status=status, version=3, history=[],
                    assignee='Seeker@node-a', reviewer='Hunter@node-b', submitted_by='Seeker@node-a',
                    lease=None, lease_generation=1)
    with connection(path) as db:
        migrate(db, migrations()[:1])
        db.execute('insert into records values (?, ?, ?)', ('tasks', 'old', json.dumps(original)))
    value = Store(path).get('tasks', 'old')
    assert value['role'] == 'Worker' and value['status'] == status
    for key in ['assignee', 'reviewer', 'submitted_by']:
        assert value[key] == original[key]
