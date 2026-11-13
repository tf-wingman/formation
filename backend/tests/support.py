from pathlib import Path
import shutil

from wingman_tasks.config import TasksConfig


def config_for(root):
    return TasksConfig(bind='127.0.0.1', port=57262, frontend=Path(__file__).parents[2] / 'frontend/src', database=root / 'db/tasks.sqlite',
                       files=root / 'files', tmp=root / 'tmp', logs=root / 'logs')
