"""Public task contract. Host-specific values appear only in runtime records."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")]
Actor = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}@[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$")]
Text = Annotated[str, Field(min_length=1, max_length=50000)]
Status = Literal['todo', 'in_progress', 'blocked', 'review', 'done', 'canceled']


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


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
    actor: Actor
    repository_url: str = ''
    default_branch: Identifier = 'main'


class TaskCreate(Model):
    id: Identifier
    project_id: Identifier
    title: Text
    description: Text
    actor: Actor
    role: Literal['ProductMaster', 'TechMaster', 'Worker'] = 'Worker'
    assignee: Actor | None = None
    reviewer: Actor | None = None
    parent_id: Identifier | None = None
    depends_on: list[Identifier] = Field(default_factory=list, max_length=100)
    done_criteria: list[Criterion] = Field(min_length=1, max_length=100)
    test_cases: list[TestCase] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def valid_dependencies(self):
        if self.reviewer and self.reviewer == self.assignee:
            raise ValueError('Assignee and reviewer must be different agents')
        if self.reviewer and self.reviewer.split('@')[0] not in {'ProductMaster', 'TechMaster', 'Worker'}:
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
