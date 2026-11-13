import json

import pytest

from wingman_tasks.migrate import import_json
from wingman_tasks.application.tasks import Conflict, Store


def test_legacy_import_is_exact_idempotent_and_transactional(tmp_path):
    source = tmp_path / 'legacy'
    (source / 'projects').mkdir(parents=True)
    first = dict(id='demo', version=7, history=[{'actor': 'human', 'version': 7}], name='Demo')
    (source / 'projects/demo.json').write_text(json.dumps(first))
    store = Store(tmp_path / 'db/tasks.sqlite')
    assert import_json(source, store) == 1
    assert store.get('projects', 'demo') == first
    assert import_json(source, store) == 0
    (source / 'projects/aaa.json').write_text(json.dumps({**first, 'id': 'aaa'}))
    (source / 'projects/demo.json').write_text(json.dumps({**first, 'name': 'Conflict'}))
    with pytest.raises(Conflict):
        import_json(source, store)
    assert [v['id'] for v in store.list('projects')] == ['demo']
