import hashlib

from fastapi.testclient import TestClient

from support import config_for
from wingman_tasks.api.app import create_app


def test_shared_agent_documents_and_managed_files_survive_restart(tmp_path):
    config = config_for(tmp_path)
    client = TestClient(create_app(config))
    doc = client.post('/api/documents', json=dict(id='shared-note', title='Shared note', body='Network notes', actor='Wingman@node-a')).json()
    assert doc['project_id'] is None
    edited = client.patch('/api/documents/shared-note', json=dict(expected_version=1, body='Updated', actor='TechnicalManager@node-a')).json()
    assert edited['history'][-1]['actor'] == 'TechnicalManager@node-a'
    assert 'actor' not in edited
    uploaded = client.post('/api/files', params=dict(filename='note.txt', actor='Wingman@node-a', document_id=doc['id']), content=b'shared attachment')
    assert uploaded.status_code == 200, uploaded.text
    value = uploaded.json()
    assert value['sha256'] == hashlib.sha256(b'shared attachment').hexdigest()
    restarted = TestClient(create_app(config))
    assert restarted.get(f'/api/files/{value["id"]}/content').content == b'shared attachment'
    assert restarted.get('/api/files', params={'document_id': doc['id']}).json() == [value]
    assert restarted.get('/api/documents/shared-note').json() == edited


def test_failed_uploads_publish_neither_metadata_nor_files(tmp_path):
    config = config_for(tmp_path).model_copy(update={'max_file_bytes': 3})
    client = TestClient(create_app(config))
    for params, content, status in [
        ({'filename': '../bad', 'actor': 'human'}, b'a', 422),
        ({'filename': 'a', 'actor': 'human'}, b'too large', 413),
        ({'filename': 'a', 'actor': 'human', 'document_id': 'missing'}, b'a', 404),
    ]:
        assert client.post('/api/files', params=params, content=content).status_code == status
    assert client.get('/api/files').json() == []
    assert list(config.files.iterdir()) == []


def test_project_documents_are_rejected_in_human_and_agent_routes(tmp_path):
    client = TestClient(create_app(config_for(tmp_path)))
    data = dict(id='project-note', title='Project note', project_id='demo')
    assert client.post('/api/workspace/documents', json=data).status_code == 422
    response = client.post('/api/documents', json={**data, 'actor': 'Worker@node-a'})
    assert response.status_code == 422
    assert 'project repository' in response.text
    assert client.get('/api/documents').json() == []
