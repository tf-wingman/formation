from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from wingman_tasks.api.app import create_app
from support import config_for
from test_models import task


def setup(tmp_path):
    client = TestClient(create_app(config_for(tmp_path)))
    assert client.post('/api/projects', json={
        'id': 'demo', 'name': 'Demo', 'objective': 'Build a page', 'actor': 'Wingman@node-a',
    }).status_code == 200
    assert client.post('/api/tasks', json=task().model_dump()).status_code == 200
    return client


def test_api_contract_restart_and_filters(tmp_path):
    client = setup(tmp_path)
    assert client.get('/health').json()['service'] == 'wingman-tasks'
    schema = client.get('/api/schema/tasks').json()
    assert 'done_criteria' in schema['required']
    assert 'test_cases' in schema['required']
    assert len(client.get('/api/tasks', params={'status': 'todo'}).json()) == 1
    assert client.get('/api/tasks', params={'status': 'done'}).json() == []
    assert client.get('/api/projects/demo').json()['objective'] == 'Build a page'
    restarted = TestClient(create_app(config_for(tmp_path)))
    assert restarted.get('/api/tasks/task-1').json()['title'] == 'Build a page'
    assert client.get('/api/tasks/missing').status_code == 404
    assert client.get('/api/tasks', params={'status': 'nonsense'}).status_code == 422
    assert client.post('/api/tasks', json={**task().model_dump(), 'actor': 'anonymous'}).status_code == 422
    assert client.post('/api/tasks', json={**task().model_dump(), 'title': 'Conflicting'}).status_code == 409


def test_api_serializes_claims_and_attributes_progress(tmp_path):
    client = setup(tmp_path)
    def attempt(index):
        return client.post('/api/tasks/task-1/claim', json={
            'actor': f'Worker{index}@node-a', 'expected_version': 1,
        })
    with ThreadPoolExecutor(max_workers=4) as workers:
        responses = list(workers.map(attempt, range(4)))
    assert sorted(response.status_code for response in responses) == [200, 409, 409, 409]
    value = next(response.json() for response in responses if response.status_code == 200)
    actor, token = value['assignee'], value['lease']['token']
    response = client.patch('/api/tasks/task-1', json={
        'actor': actor, 'expected_version': value['version'], 'token': token, 'progress': 'Started implementation',
    })
    assert response.status_code == 200
    value = response.json()
    assert value['history'][-1]['details']['progress'] == 'Started implementation'
    assert value['history'][-1]['actor'] == actor
    response = client.post('/api/tasks/task-1/renew', json={'actor': actor, 'token': token})
    assert response.status_code == 200
    assert response.json()['version'] == value['version'] + 1
    assert client.post('/api/tasks/task-1/renew', json={'actor': actor, 'token': 'old'}).status_code == 409


def test_api_does_not_allow_assigned_work_to_be_stolen(tmp_path):
    client = setup(tmp_path)
    assert client.patch('/api/tasks/task-1', json={
        'actor': 'TechnicalManager@node-a', 'expected_version': 1, 'assignee': 'Worker@node-b',
    }).status_code == 200
    response = client.post('/api/tasks/task-1/claim', json={'actor': 'Worker@node-a', 'expected_version': 2})
    assert response.status_code == 409
