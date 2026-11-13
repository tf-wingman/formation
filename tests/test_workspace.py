import json

from fastapi.testclient import TestClient

from wingman_tasks.app import create_app
from support import config_for
from test_models import task


def setup(tmp_path):
    client = TestClient(create_app(config_for(tmp_path)))
    project = client.post('/api/workspace/projects', json={
        'id': 'demo', 'name': 'Demo', 'objective': 'Ship it',
    }).json()
    value = client.post('/api/workspace/tasks', json={
        **task().model_dump(exclude={'actor', 'assignee'}),
    }).json()
    return client, project, value


def test_human_identity_is_fixed_and_durable(tmp_path):
    client, project, value = setup(tmp_path)
    assert project['created_by'] == value['created_by'] == 'human'
    assert value['assignee'] == 'human'  # no accidental agent dispatch
    assert client.post('/api/workspace/projects', json={
        'id': 'fake', 'name': 'Fake', 'objective': 'Fake', 'actor': 'Worker@node-a',
    }).status_code == 422
    edited = client.patch('/api/workspace/tasks/task-1', json={
        'expected_version': 1, 'title': 'Ship a feature', 'priority': 'high',
        'labels': ['frontend'], 'due_date': '2026-12-01', 'status': 'in_progress',
    }).json()
    assert edited['history'][-1]['actor'] == 'human'
    assert edited['lease'] is None
    assert client.patch('/api/workspace/tasks/task-1', json={
        'expected_version': 1, 'title': 'Stale overwrite',
    }).status_code == 409
    assert client.post('/api/workspace/tasks/task-1/comments', json={
        'expected_version': edited['version'], 'body': 'Ready for feedback',
    }).status_code == 200
    restarted = TestClient(create_app(config_for(tmp_path)))
    value = restarted.get('/api/tasks/task-1').json()
    assert value['history'][-1]['action'] == 'commented'
    assert value['history'][-1]['actor'] == 'human'
    assert client.app.state.store.get('tasks', 'task-1') == value
    assert restarted.get('/api/workspace').json()['tasks'][0]['priority'] == 'high'


def test_human_edit_fences_execution_but_comment_and_triage_do_not(tmp_path):
    client, _, _ = setup(tmp_path)
    client.patch('/api/workspace/tasks/task-1', json={'expected_version': 1, 'assignee': 'Worker@node-a'})
    value = client.post('/api/tasks/task-1/claim', json={'actor': 'Worker@node-a', 'expected_version': 2}).json()
    token = value['lease']['token']
    value = client.patch('/api/workspace/tasks/task-1', json={'expected_version': 3, 'priority': 'urgent'}).json()
    assert value['lease']['token'] == token
    value = client.patch('/api/workspace/tasks/task-1', json={'expected_version': 4, 'description': 'Changed scope'}).json()
    assert value['status'] == 'blocked' and value['lease'] is None
    assert value['history'][-1]['details']['lease_revoked'] is True
    assert client.post('/api/tasks/task-1/renew', json={'actor': 'Worker@node-a', 'token': token}).status_code == 409


def test_human_completion_requires_explicit_evidence_and_can_reopen(tmp_path):
    client, _, _ = setup(tmp_path)
    assert client.patch('/api/workspace/tasks/task-1', json={'expected_version': 1, 'status': 'done'}).status_code == 409
    value = client.patch('/api/workspace/tasks/task-1', json={
        'expected_version': 1, 'status': 'done',
        'done_criteria': [{'text': 'The greeting is visible', 'met': True, 'evidence': 'Checked in browser'}],
        'test_cases': [{'name': 'Greeting', 'steps': 'Open', 'expected': 'Greeting', 'result': 'passed', 'evidence': 'Observed greeting'}],
    }).json()
    assert value['status'] == 'done' and value['history'][-1]['actor'] == 'human'
    assert client.patch('/api/workspace/tasks/task-1', json={'expected_version': value['version'], 'status': 'todo'}).status_code == 200


def test_dependencies_and_dates_are_validated(tmp_path):
    client, _, value = setup(tmp_path)
    other = client.post('/api/workspace/tasks', json=task(id='task-2').model_dump(exclude={'actor'})).json()
    assert client.patch('/api/workspace/tasks/task-1', json={'expected_version': 1, 'depends_on': ['task-2']}).status_code == 200
    assert client.patch('/api/workspace/tasks/task-2', json={'expected_version': 1, 'depends_on': ['task-1']}).status_code == 409
    assert client.patch('/api/workspace/tasks/task-1', json={'expected_version': 2, 'due_date': '2026-02-30'}).status_code == 422
    assert client.patch('/api/workspace/tasks/task-1', json={'expected_version': 2, 'parent_id': 'task-1'}).status_code == 409


def test_projects_and_documents_revisions_archives_conflicts_and_restart(tmp_path):
    client, project, _ = setup(tmp_path)
    response = client.patch('/api/workspace/projects/demo', json={
        'expected_version': 1, 'objective': 'Ship together', 'archived': True,
    })
    assert response.json()['history'][-1]['actor'] == 'human'
    doc = client.post('/api/workspace/documents', json={
        'id': 'start', 'project_id': 'demo', 'title': 'Getting started', 'body': '# Hello\nShared notes',
    }).json()
    assert doc['created_by'] == 'human'
    assert client.patch('/api/workspace/documents/start', json={'expected_version': 1, 'body': 'Updated'}).status_code == 200
    assert client.patch('/api/workspace/documents/start', json={'expected_version': 1, 'body': 'Lost update'}).status_code == 409
    assert client.patch('/api/workspace/documents/start', json={'expected_version': 2, 'archived': True}).status_code == 200
    doc = TestClient(create_app(config_for(tmp_path))).get('/api/documents/start').json()
    assert [v['actor'] for v in doc['history']] == ['human'] * 3
    assert [v['details']['body'] for v in doc['history']] == ['# Hello\nShared notes', 'Updated', 'Updated']
    assert client.post('/api/workspace/documents', json={'id': 'bad', 'project_id': 'missing', 'title': 'Bad'}).status_code == 404
    assert client.post('/api/workspace/documents', json={'id': '../outside', 'title': 'Bad'}).status_code == 422


def test_new_metadata_keeps_old_create_replays_compatible(tmp_path):
    from wingman_tasks.store import digest
    client, _, _ = setup(tmp_path)
    # Simulate a persisted record made by the previous server schema.
    store = client.app.state.store
    value = store.get('tasks', 'task-1')
    old = task(actor='human', assignee='human').model_dump(exclude={'priority', 'labels', 'due_date', 'reviewer'})
    value['create_digest'] = digest(old)
    with store.locked():
        store.write('tasks', value)
    assert client.post('/api/workspace/tasks', json=task().model_dump(exclude={'actor', 'assignee'})).status_code == 200


def test_browser_assets_and_atomic_initial_status(tmp_path):
    client, _, _ = setup(tmp_path)
    assert 'Wingman' in client.get('/').text
    assert client.get('/assets/workspace.js').status_code == 200
    assert client.get('/assets/workspace.css').status_code == 200
    value = task(id='triage').model_dump(exclude={'actor', 'assignee'})
    response = client.post('/api/workspace/tasks',json={**value,'status':'blocked','progress':'Needs design input'})
    assert response.status_code == 200
    assert response.json()['status'] == 'blocked'
    assert response.json()['version'] == 1
    assert response.json()['history'][0]['actor'] == 'human'
    assert client.post('/api/workspace/tasks',json={**value,'id':'invalid-done','status':'done'}).status_code == 422
    assert client.get('/api/tasks/invalid-done').status_code == 404
