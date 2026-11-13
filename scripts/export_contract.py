"""Export or verify the API contract without opening sockets or using live state."""
import argparse
import json
from pathlib import Path
import tempfile

from wingman_tasks.api.app import create_app
from wingman_tasks.config import TasksConfig
from wingman_tasks.api.contract import API_VERSION


def export():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        frontend = root / 'frontend'
        frontend.mkdir()
        (frontend / 'index.html').write_text('<!doctype html><title>Schema export</title>')
        config = TasksConfig(bind='127.0.0.1', port=57262, database=root/'db/tasks.sqlite',
                             files=root/'files', tmp=root/'tmp', logs=root/'logs', frontend=frontend)
        schema = create_app(config).openapi()
        schema['info']['x-api-version'] = API_VERSION
        return json.dumps(schema, indent=2, sort_keys=True) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    content = export()
    if args.check:
        if args.output.read_text() != content:
            parser.error('API contract changed; review compatibility and regenerate the owned artifact')
    else:
        args.output.write_text(content)


if __name__ == '__main__':
    main()
