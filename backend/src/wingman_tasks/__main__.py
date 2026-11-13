"""Start the task server with Python and explicit configuration."""
import argparse

import uvicorn

from wingman_tasks.api.app import create_app
from wingman_tasks.config import TasksConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='Server JSON configuration file')
    args = parser.parse_args()
    try:
        config = TasksConfig.load(args.config)
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(create_app(config), host=config.bind, port=config.port, log_level='warning')


if __name__ == '__main__':
    main()
