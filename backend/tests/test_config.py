import json
import os
import subprocess
import sys
from pathlib import Path

from support import config_for

import pytest
from pydantic import ValidationError

from wingman_tasks.api.app import create_app
from wingman_tasks.config import TasksConfig


def test_missing_and_invalid_configuration_creates_no_storage(tmp_path, monkeypatch):
    monkeypatch.delenv('WINGMAN_TASKS_SERVER_CONFIG', raising=False)
    with pytest.raises(ValueError, match='Configuration required'):
        create_app()
    for data in [{}, {'bind': '127.0.0.1', 'port': 57262}, {'database': ''}]:
        file = tmp_path / 'server.json'
        file.write_text(json.dumps(data))
        with pytest.raises(ValidationError):
            TasksConfig.load(file)
    assert list(tmp_path.iterdir()) == [file]
    result = subprocess.run([sys.executable, '-m', 'wingman_tasks'], env=dict(os.environ), capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Configuration required' in result.stderr


def test_paths_resolve_from_config_not_working_directory(tmp_path, monkeypatch):
    file = tmp_path / 'server.json'
    file.write_text(json.dumps(dict(bind='127.0.0.1', port=57262, frontend=str(config_for(tmp_path).frontend), database='storage/db/tasks.sqlite',
                                   files='storage/files', tmp='storage/tmp', logs='storage/logs')))
    monkeypatch.chdir(tmp_path.parent)
    config = TasksConfig.load(file)
    assert config.database == tmp_path / 'storage/db/tasks.sqlite'
    assert not (tmp_path / 'storage').exists()
    app = create_app(config)
    assert app.state.store.database.exists()


def test_invalid_storage_paths_fail_validation(tmp_path):
    values = dict(bind='127.0.0.1', port=57262, frontend=config_for(tmp_path).frontend, database=tmp_path/'tasks.sqlite',
                  files=tmp_path/'files', tmp=tmp_path/'tmp', logs=tmp_path/'logs')
    for changes in [dict(database=tmp_path), dict(files=None), dict(tmp=tmp_path/'files')]:
        with pytest.raises(ValidationError):
            TasksConfig(**{**values, **changes})


def test_missing_frontend_prevents_storage_creation(tmp_path):
    from support import config_for
    config = config_for(tmp_path)
    values = config.model_dump(mode='json')
    values['frontend'] = str(tmp_path / 'unbuilt')
    with pytest.raises(ValidationError, match='build the frontend'):
        TasksConfig(**values)
    assert not config.database.exists()
    assert not config.files.exists()
