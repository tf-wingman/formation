import pytest
from pydantic import ValidationError

from wingman_tasks.domain.models import TaskCreate


def task(**changes):
    return TaskCreate(**{
        'id': 'task-1', 'project_id': 'demo', 'actor': 'TechnicalManager@node-a',
        'title': 'Build a page', 'description': 'Show a greeting',
        'done_criteria': [{'text': 'The greeting is visible'}],
        'test_cases': [{'name': 'Greeting', 'steps': 'Open the page', 'expected': 'Greeting visible'}],
        **changes,
    })


@pytest.mark.parametrize('changes', [
    {'id': '../escape'}, {'actor': 'anonymous'}, {'done_criteria': []},
    {'depends_on': ['task-1']}, {'depends_on': ['task-2', 'task-2']},
    {'unknown': True}, {'test_cases': []},
    {'done_criteria': [{'text': 'Already done', 'met': True}]},
    {'assignee': 'Worker@node-a', 'reviewer': 'Worker@node-a'},
    {'reviewer': 'Unknown@node-a'},
])
def test_reject_invalid_task_contract(changes):
    with pytest.raises(ValidationError):
        task(**changes)


def test_default_task_requires_execution_and_acceptance():
    result = task()
    assert not result.done_criteria[0].met
    assert result.test_cases[0].result == 'pending'
    assert result.assignee is None


@pytest.mark.parametrize('role', ['ProjectManager', 'ProductManager', 'TechnicalManager', 'Worker', 'Operator'])
def test_current_task_roles_can_be_assigned_and_review(role):
    value = task(role=role, reviewer=role + '@node-b')
    assert value.role == role
    assert value.reviewer == role + '@node-b'


@pytest.mark.parametrize('role', ['Seeker', 'Hunter', 'Minion', 'Ego', 'Butler', 'ProductMaster', 'TechMaster', 'CorporateFixer'])
def test_retired_role_cannot_be_created_or_assigned_review(role):
    with pytest.raises(ValidationError):
        task(role=role)
    with pytest.raises(ValidationError):
        task(reviewer=role + '@node-b')
