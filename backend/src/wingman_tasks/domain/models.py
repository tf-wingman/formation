"""Public task contract. Host-specific values appear only in runtime records."""
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")]
Actor = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}@[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$")]
Identity = Actor | Literal['human']
Text = Annotated[str, Field(min_length=1, max_length=50000)]
Status = Literal['todo', 'in_progress', 'blocked', 'review', 'done', 'canceled']


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    @field_validator('due_date', check_fields=False)
    @classmethod
    def calendar_date(cls, value):
        if value is not None:
            date.fromisoformat(value)
        return value


class Criterion(Model):
    text: Text
    met: bool = False
    evidence: str = ''


class TestCase(Model):
    name: Text
    steps: Text
    expected: Text
    result: Literal['pending', 'passed', 'failed'] = 'pending'
    evidence: str = ''


class ProjectCreate(Model):
    id: Identifier
    name: Text
    objective: Text
    actor: Identity
    repository_url: str = ''
    default_branch: Identifier = 'main'


class TaskCreate(Model):
    id: Identifier
    project_id: Identifier
    title: Text
    description: Text
    actor: Identity
    role: Literal['ProductMaster', 'TechMaster', 'Worker', 'CorporateFixer', 'Seeker', 'Hunter'] = 'Worker'
    assignee: Identity | None = None
    reviewer: Actor | None = None
    parent_id: Identifier | None = None
    depends_on: list[Identifier] = Field(default_factory=list, max_length=100)
    done_criteria: list[Criterion] = Field(min_length=1, max_length=100)
    test_cases: list[TestCase] = Field(min_length=1, max_length=100)
    priority: Literal['urgent', 'high', 'medium', 'low'] = 'medium'
    labels: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default_factory=list, max_length=20)
    due_date: Annotated[str, Field(pattern=r'^\d{4}-\d{2}-\d{2}$')] | None = None

    @model_validator(mode='after')
    def valid_dependencies(self):
        if self.reviewer and self.reviewer == self.assignee:
            raise ValueError('Assignee and reviewer must be different agents')
        if self.reviewer and self.reviewer.split('@')[0] not in {'ProductMaster', 'TechMaster', 'Worker', 'CorporateFixer', 'Seeker', 'Hunter'}:
            raise ValueError('Reviewer must name a supported agent role and host')
        if self.id in self.depends_on or self.parent_id == self.id:
            raise ValueError('A task cannot depend on or parent itself')
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError('Duplicate dependencies')
        if any(c.met for c in self.done_criteria) or any(t.result != 'pending' for t in self.test_cases):
            raise ValueError('New tasks must have unverified criteria and tests')
        return self


class Mutation(Model):
    actor: Actor
    expected_version: int = Field(ge=1)


class Claim(Mutation):
    lease_seconds: int = Field(default=90, ge=15, le=600)


class Renew(Model):
    actor: Actor
    token: Text
    lease_seconds: int = Field(default=90, ge=15, le=600)


class TaskUpdate(Mutation):
    token: str | None = None
    status: Status | None = None
    progress: Annotated[str, Field(max_length=50000)] | None = None
    done_criteria: list[Criterion] | None = None
    test_cases: list[TestCase] | None = None
    assignee: Actor | None = None


class Recover(Mutation):
    reason: Text
    assignee: Actor | None = None


class HumanProjectCreate(ProjectCreate):
    actor: Literal['human'] = 'human'


class HumanTaskCreate(TaskCreate):
    actor: Literal['human'] = 'human'
    assignee: Identity | None = 'human'
    status: Literal['todo', 'in_progress', 'blocked', 'review', 'canceled'] = 'todo'
    progress: Annotated[str, Field(max_length=50000)] = ''


class HumanMutation(Model):
    expected_version: int = Field(ge=1)


class ProjectUpdate(HumanMutation):
    name: Text | None = None
    objective: Text | None = None
    repository_url: str | None = None
    default_branch: Identifier | None = None
    archived: bool | None = None


class HumanTaskUpdate(HumanMutation):
    title: Text | None = None
    description: Text | None = None
    status: Status | None = None
    progress: Annotated[str, Field(max_length=50000)] | None = None
    assignee: Identity | None = None
    reviewer: Actor | None = None
    role: Literal['ProductMaster', 'TechMaster', 'Worker', 'CorporateFixer', 'Seeker', 'Hunter'] | None = None
    priority: Literal['urgent', 'high', 'medium', 'low'] | None = None
    labels: list[Annotated[str, Field(min_length=1, max_length=40)]] | None = Field(default=None, max_length=20)
    due_date: Annotated[str, Field(pattern=r'^\d{4}-\d{2}-\d{2}$')] | None = None
    depends_on: list[Identifier] | None = Field(default=None, max_length=100)
    parent_id: Identifier | None = None
    done_criteria: list[Criterion] | None = Field(default=None, min_length=1, max_length=100)
    test_cases: list[TestCase] | None = Field(default=None, min_length=1, max_length=100)


class CommentCreate(HumanMutation):
    body: Text


class DocumentCreate(Model):
    id: Identifier
    project_id: Identifier | None = None
    title: Text
    body: Annotated[str, Field(max_length=200000)] = ''

    @field_validator('project_id')
    @classmethod
    def shared_only(cls, value):
        if value is not None:
            raise ValueError('Project specifications and notes belong in the project repository; Tasks documents are shared')
        return value


class DocumentUpdate(HumanMutation):
    title: Text | None = None
    body: Annotated[str, Field(max_length=200000)] | None = None
    archived: bool | None = None


class AgentDocumentCreate(DocumentCreate):
    actor: Actor


class AgentDocumentUpdate(DocumentUpdate):
    actor: Actor
