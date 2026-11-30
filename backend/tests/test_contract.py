import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from support import config_for
from wingman_tasks.api.app import create_app


def test_owned_openapi_artifact_matches_current_routes():
    root = Path(__file__).parents[2]
    spec = importlib.util.spec_from_file_location('export_contract', root/'scripts/export_contract.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.export() == (root/'contracts/openapi-v2.json').read_text()


def test_version_negotiation_rejects_incompatible_writes_before_mutation(tmp_path):
    with TestClient(create_app(config_for(tmp_path))) as client:
        health = client.get('/health')
        assert health.json()['api_version'] == 2
        assert health.headers['Wingman-Tasks-API'] == '2'
        data = dict(id='demo', name='Demo', objective='Build', actor='Wingman@node-a')
        assert client.post('/api/projects', json=data, headers={'Wingman-Tasks-API':'1'}).status_code == 406
        assert client.get('/api/projects').json() == []
        response = client.post('/api/projects', json=data, headers={'Wingman-Tasks-API':'2'})
        assert response.status_code == 200
        assert response.headers['Wingman-Tasks-API'] == '2'
        schema = client.get('/openapi.json').json()
        assert schema['paths']['/api/tasks']['get']['responses']['200']['content']['application/json']['schema']['type'] == 'array'
        missing = client.get('/api/tasks/missing')
        assert missing.status_code == 404
        assert missing.headers['Wingman-Tasks-API'] == '2'
