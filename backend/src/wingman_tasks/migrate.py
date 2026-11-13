"""Explicit, transactional import of legacy JSON records; source is never modified."""
import argparse
import json
from pathlib import Path

from wingman_tasks.config import TasksConfig
from wingman_tasks.application.tasks import Conflict, Store


def import_json(source: Path, store: Store):
    source = source.expanduser().resolve(strict=True)
    imported = 0
    with store.locked():
        for kind in ['projects', 'tasks', 'documents']:
            directory = source / kind
            if directory.is_symlink():
                raise ValueError('Legacy record directories must not be symlinks')
            for path in sorted(directory.glob('*.json')):
                if path.is_symlink():
                    raise ValueError('Legacy records must not be symlinks')
                value = json.loads(path.read_text())
                store.validate(kind, value['id'])
                if value['id'] != path.stem or not isinstance(value.get('history'), list) or value.get('version', 0) < 1:
                    raise ValueError(f'Invalid legacy record: {path.name}')
                if store.exists(kind, value['id']):
                    if store.read(kind, value['id']) != value:
                        raise Conflict(f'Existing record differs: {kind}/{value["id"]}')
                    continue
                store.write(kind, value)
                imported += 1
    return imported


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    try:
        config = TasksConfig.load(args.config)
        print(f'Imported {import_json(args.source, Store(config.database))} records')
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
