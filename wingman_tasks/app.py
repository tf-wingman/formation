"""Unauthenticated task API for a trusted network."""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .models import Actor, Claim, Identifier, ProjectCreate, Recover, Renew, Status, TaskCreate, TaskUpdate
from .store import Conflict, Missing
from .workspace import Workspace
from .config import TasksConfig
from .models import (CommentCreate, DocumentCreate, DocumentUpdate, HumanProjectCreate,
                     HumanTaskCreate, HumanTaskUpdate, ProjectUpdate)


def create_app(config: TasksConfig | None = None):
    config = config or TasksConfig.load()
    for directory in [config.files, config.tmp, config.logs]:
        directory.mkdir(parents=True, exist_ok=True)
    store = Workspace(config.database)
    app = FastAPI(title='Wingman Tasks', version='0.1.0')
    app.state.store = store
    app.state.config = config
    web = Path(__file__).parent / 'web'
    app.mount('/assets', StaticFiles(directory=web), name='assets')

    @app.get('/', include_in_schema=False)
    def index():
        return FileResponse(web / 'index.html', headers={'Cache-Control': 'no-cache'})

    @app.get('/api/workspace')
    def workspace():
        return store.snapshot()

    @app.post('/api/workspace/projects')
    def human_create_project(request: HumanProjectCreate):
        return store.create('projects', request)

    @app.patch('/api/workspace/projects/{project_id}')
    def human_update_project(project_id: Identifier, request: ProjectUpdate):
        return store.update_project(project_id, request)

    @app.post('/api/workspace/tasks')
    def human_create_task(request: HumanTaskCreate):
        return store.create('tasks', request)

    @app.patch('/api/workspace/tasks/{task_id}')
    def human_update_task(task_id: Identifier, request: HumanTaskUpdate):
        return store.update_human_task(task_id, request)

    @app.post('/api/workspace/tasks/{task_id}/comments')
    def human_comment(task_id: Identifier, request: CommentCreate):
        return store.comment(task_id, request)

    @app.get('/api/documents')
    def documents(project_id: Identifier | None = None):
        return store.list('documents', project_id=project_id)

    @app.get('/api/documents/{document_id}')
    def document(document_id: Identifier):
        return store.get('documents', document_id)

    @app.post('/api/workspace/documents')
    def create_document(request: DocumentCreate):
        return store.create_document(request)

    @app.patch('/api/workspace/documents/{document_id}')
    def update_document(document_id: Identifier, request: DocumentUpdate):
        return store.update_document(document_id, request)

    @app.exception_handler(Conflict)
    async def conflict(request: Request, exc: Conflict):
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(Missing)
    async def missing(request: Request, exc: Missing):
        return JSONResponse(status_code=404, content={'detail': f'Record not found: {exc.args[0]}'})

    @app.get('/health')
    def health():
        return {'service': 'wingman-tasks', 'schema_version': 1}

    @app.get('/api/schema/tasks')
    def schema():
        return TaskCreate.model_json_schema()

    @app.get('/api/projects')
    def projects():
        return store.list('projects')

    @app.post('/api/projects')
    def create_project(request: ProjectCreate):
        return store.create('projects', request)

    @app.get('/api/projects/{project_id}')
    def project(project_id: Identifier):
        return store.get('projects', project_id)

    @app.get('/api/tasks')
    def tasks(project_id: Identifier | None = None, status: Status | None = None,
              assignee: Actor | None = None, role: str | None = None):
        return store.list('tasks', project_id=project_id, status=status, assignee=assignee, role=role)

    @app.post('/api/tasks')
    def create_task(request: TaskCreate):
        return store.create('tasks', request)

    @app.get('/api/tasks/{task_id}')
    def task(task_id: Identifier):
        return store.get('tasks', task_id)

    @app.patch('/api/tasks/{task_id}')
    def update(task_id: Identifier, request: TaskUpdate):
        return store.update(task_id, request)

    @app.post('/api/tasks/{task_id}/claim')
    def claim(task_id: Identifier, request: Claim):
        return store.claim(task_id, request)

    @app.post('/api/tasks/{task_id}/renew')
    def renew(task_id: Identifier, request: Renew):
        return store.renew(task_id, request)

    @app.post('/api/tasks/{task_id}/recover')
    def recover(task_id: Identifier, request: Recover):
        return store.recover(task_id, request)

    return app
