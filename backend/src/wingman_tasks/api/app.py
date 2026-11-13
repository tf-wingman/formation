"""Unauthenticated task API for a trusted network."""
import hashlib
import os
from pathlib import Path
import tempfile
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from wingman_tasks.domain.models import Actor, Claim, Identifier, ProjectCreate, Recover, Renew, Status, TaskCreate, TaskUpdate
from wingman_tasks.application.tasks import Conflict, Missing
from wingman_tasks.application.workspace import Workspace
from wingman_tasks.config import TasksConfig
from wingman_tasks.api.contract import API_HEADER, API_VERSION, Health, Project, Task, Document, ManagedFile
from wingman_tasks.domain.models import (CommentCreate, DocumentCreate, DocumentUpdate, HumanProjectCreate,
                     HumanTaskCreate, HumanTaskUpdate, ProjectUpdate,
                     AgentDocumentCreate, AgentDocumentUpdate, Identity)


def create_app(config: TasksConfig | None = None):
    config = config or TasksConfig.load()
    for directory in [config.files, config.tmp, config.logs]:
        directory.mkdir(parents=True, exist_ok=True)
    store = Workspace(config.database)
    app = FastAPI(title='Wingman Tasks', version='0.1.0')
    @app.middleware('http')
    async def api_version(request, call_next):
        requested = request.headers.get(API_HEADER)
        if requested is not None and requested != str(API_VERSION):
            return JSONResponse(status_code=406, content={'detail': 'Unsupported Tasks API version'},
                                headers={API_HEADER: str(API_VERSION)})
        response = await call_next(request)
        response.headers[API_HEADER] = str(API_VERSION)
        return response

    app.state.store = store
    app.state.config = config
    web = config.frontend
    app.mount('/assets', StaticFiles(directory=web), name='assets')

    @app.get('/', include_in_schema=False)
    def index():
        return FileResponse(web / 'index.html', headers={'Cache-Control': 'no-cache'})

    @app.get('/api/workspace')
    def workspace():
        return store.snapshot()

    @app.post('/api/workspace/projects', response_model=Project, response_model_exclude_unset=True)
    def human_create_project(request: HumanProjectCreate):
        return store.create('projects', request)

    @app.patch('/api/workspace/projects/{project_id}', response_model=Project, response_model_exclude_unset=True)
    def human_update_project(project_id: Identifier, request: ProjectUpdate):
        return store.update_project(project_id, request)

    @app.post('/api/workspace/tasks', response_model=Task, response_model_exclude_unset=True)
    def human_create_task(request: HumanTaskCreate):
        return store.create('tasks', request)

    @app.patch('/api/workspace/tasks/{task_id}', response_model=Task, response_model_exclude_unset=True)
    def human_update_task(task_id: Identifier, request: HumanTaskUpdate):
        return store.update_human_task(task_id, request)

    @app.post('/api/workspace/tasks/{task_id}/comments', response_model=Task, response_model_exclude_unset=True)
    def human_comment(task_id: Identifier, request: CommentCreate):
        return store.comment(task_id, request)

    @app.get('/api/documents', response_model=list[Document], response_model_exclude_unset=True)
    def documents(project_id: Identifier | None = None):
        return store.list('documents', project_id=project_id)

    @app.get('/api/documents/{document_id}', response_model=Document, response_model_exclude_unset=True)
    def document(document_id: Identifier):
        return store.get('documents', document_id)

    @app.post('/api/workspace/documents', response_model=Document, response_model_exclude_unset=True)
    def create_document(request: DocumentCreate):
        return store.create_document(request)

    @app.patch('/api/workspace/documents/{document_id}', response_model=Document, response_model_exclude_unset=True)
    def update_document(document_id: Identifier, request: DocumentUpdate):
        return store.update_document(document_id, request)

    @app.post('/api/documents', response_model=Document, response_model_exclude_unset=True)
    def agent_create_document(request: AgentDocumentCreate):
        return store.create_document(request, actor=request.actor)

    @app.patch('/api/documents/{document_id}', response_model=Document, response_model_exclude_unset=True)
    def agent_update_document(document_id: Identifier, request: AgentDocumentUpdate):
        return store.update_document(document_id, request, actor=request.actor)

    @app.get('/api/files', response_model=list[ManagedFile], response_model_exclude_unset=True)
    def files(document_id: Identifier | None = None):
        return store.list('files', **({'document_id': document_id} if document_id else {}))

    @app.get('/api/files/{file_id}', response_model=ManagedFile, response_model_exclude_unset=True)
    def file_metadata(file_id: Identifier):
        return store.get('files', file_id)

    @app.get('/api/files/{file_id}/content')
    def download(file_id: Identifier):
        value = store.get('files', file_id)
        return FileResponse(config.files / file_id, filename=value['filename'], media_type='application/octet-stream')

    @app.post('/api/files', response_model=ManagedFile, response_model_exclude_unset=True)
    async def upload(request: Request, actor: Identity, filename: str, document_id: Identifier | None = None):
        if not filename.strip() or '/' in filename or chr(92) in filename or filename in {'.', '..'}:
            raise HTTPException(422, 'Filename must be a single nonempty name')
        identifier = uuid.uuid4().hex
        destination = config.files / identifier
        temporary = None
        try:
            # Stage on the destination filesystem so publication is atomic even
            # when the separately configured tmp directory is on another device.
            digest, size = hashlib.sha256(), 0
            with tempfile.NamedTemporaryFile(dir=config.files, delete=False) as stream:
                temporary = Path(stream.name)
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > config.max_file_bytes:
                        raise HTTPException(413, 'File exceeds configured size limit')
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            with store.locked():
                if document_id:
                    store.read('documents', document_id)
                value = dict(id=identifier, filename=filename, document_id=document_id,
                             bytes=size, sha256=digest.hexdigest(), version=0,
                             created_at=store.clock(), created_by=actor, history=[])
                store.event(value, actor, 'uploaded', {'filename': filename, 'bytes': size, 'sha256': value['sha256']})
                os.replace(temporary, destination)
                directory = os.open(config.files, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                store.write('files', value)
            return value
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    @app.exception_handler(Conflict)
    async def conflict(request: Request, exc: Conflict):
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(Missing)
    async def missing(request: Request, exc: Missing):
        return JSONResponse(status_code=404, content={'detail': f'Record not found: {exc.args[0]}'})

    @app.get('/health', response_model=Health)
    def health():
        return Health(schema_version=store.schema_version)

    @app.get('/api/schema/tasks')
    def schema():
        return TaskCreate.model_json_schema()

    @app.get('/api/projects', response_model=list[Project], response_model_exclude_unset=True)
    def projects():
        return store.list('projects')

    @app.post('/api/projects', response_model=Project, response_model_exclude_unset=True)
    def create_project(request: ProjectCreate):
        return store.create('projects', request)

    @app.get('/api/projects/{project_id}', response_model=Project, response_model_exclude_unset=True)
    def project(project_id: Identifier):
        return store.get('projects', project_id)

    @app.get('/api/tasks', response_model=list[Task], response_model_exclude_unset=True)
    def tasks(project_id: Identifier | None = None, status: Status | None = None,
              assignee: Actor | None = None, role: str | None = None):
        return store.list('tasks', project_id=project_id, status=status, assignee=assignee, role=role)

    @app.post('/api/tasks', response_model=Task, response_model_exclude_unset=True)
    def create_task(request: TaskCreate):
        return store.create('tasks', request)

    @app.get('/api/tasks/{task_id}', response_model=Task, response_model_exclude_unset=True)
    def task(task_id: Identifier):
        return store.get('tasks', task_id)

    @app.patch('/api/tasks/{task_id}', response_model=Task, response_model_exclude_unset=True)
    def update(task_id: Identifier, request: TaskUpdate):
        return store.update(task_id, request)

    @app.post('/api/tasks/{task_id}/claim', response_model=Task, response_model_exclude_unset=True)
    def claim(task_id: Identifier, request: Claim):
        return store.claim(task_id, request)

    @app.post('/api/tasks/{task_id}/renew', response_model=Task, response_model_exclude_unset=True)
    def renew(task_id: Identifier, request: Renew):
        return store.renew(task_id, request)

    @app.post('/api/tasks/{task_id}/recover', response_model=Task, response_model_exclude_unset=True)
    def recover(task_id: Identifier, request: Recover):
        return store.recover(task_id, request)

    return app
