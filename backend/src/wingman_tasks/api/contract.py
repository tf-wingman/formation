"""Versioned HTTP response contract, independent of the SQLite schema version."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from wingman_tasks.domain.models import Criterion, Identifier, Identity, Status, TestCase

API_VERSION = 2
API_HEADER = 'Wingman-Tasks-API'


class Health(BaseModel):
    service: Literal['wingman-tasks'] = 'wingman-tasks'
    api_version: Literal[2] = API_VERSION
    schema_version: int


class Record(BaseModel):
    # Extension fields remain visible to old clients; v2 additions are additive.
    model_config = ConfigDict(extra='allow')
    id: Identifier
    version: int = Field(ge=1)
    created_by: Identity
    created_at: float
    updated_at: float
    history: list[dict[str, Any]]


class Project(Record):
    name: str
    objective: str
    repository_url: str = ''
    default_branch: str = 'main'


class Lease(BaseModel):
    actor: Identity
    token: str
    generation: int
    expires_at: float


class Task(Record):
    project_id: Identifier
    title: str
    description: str
    role: str
    assignee: Identity | None
    reviewer: Identity | None = None
    status: Status
    progress: str
    depends_on: list[Identifier]
    parent_id: Identifier | None
    done_criteria: list[Criterion]
    test_cases: list[TestCase]
    lease: Lease | None
    lease_generation: int
    submitted_by: Identity | None


class Document(Record):
    project_id: Identifier | None
    title: str
    body: str
    archived: bool


class ManagedFile(Record):
    filename: str
    document_id: Identifier | None
    bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
