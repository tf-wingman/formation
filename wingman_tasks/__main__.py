import os

import uvicorn


if __name__ == '__main__':
    uvicorn.run('wingman_tasks.app:create_app', factory=True,
                host=os.environ.get('WINGMAN_TASKS_BIND', '127.0.0.1'),
                port=int(os.environ.get('WINGMAN_TASKS_PORT', '57262')),
                log_level='warning')
