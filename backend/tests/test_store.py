from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing

import pytest

from wingman_tasks.domain.models import Claim, ProjectCreate, Recover, Renew, TaskUpdate
from wingman_tasks.application.tasks import Conflict, Missing, Store
from test_models import task


@pytest.fixture
def store(tmp_path):
    result = Store(tmp_path / "tasks.sqlite", clock=lambda: 1000)
    result.create('projects', ProjectCreate(id='demo', name='Demo', objective='Build a page', actor='Wingman@node-a'))
    result.create('tasks', task())
    return result


def claim(store, actor='Worker@node-a', version=1):
    return store.claim('task-1', Claim(actor=actor, expected_version=version, lease_seconds=15))


def test_sqlite_restart_idempotency_and_attribution(store):
    assert store.create('tasks', task())['version'] == 1
    with pytest.raises(Conflict):
        store.create('tasks', task(title='Different'))
    result = claim(store)
    disk = store.get('tasks', 'task-1')
    assert disk == Store(store.database).get('tasks', 'task-1') == result
    assert [h['actor'] for h in disk['history']] == ['TechnicalManager@node-a', 'Worker@node-a']
    assert [h['version'] for h in disk['history']] == [1, 2]


def test_one_concurrent_claim_wins(store):
    def attempt(actor):
        try:
            return claim(store, actor)['assignee']
        except Conflict:
            return None
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(attempt, [f'Worker{i}@node-a' for i in range(8)]))
    assert len([r for r in results if r]) == 1


def process_claim(root, actor, output):
    try:
        output.put(claim(Store(root, clock=lambda: 1000), actor)['assignee'])
    except Conflict:
        output.put(None)


def test_claim_lock_works_across_server_processes(store):
    context = multiprocessing.get_context('spawn')
    output = context.Queue()
    processes = [context.Process(target=process_claim, args=(store.database, f'Worker{i}@node-a', output)) for i in range(3)]
    for process in processes:
        process.start()
    try:
        results = [output.get(timeout=15) for _ in processes]
        assert len([result for result in results if result]) == 1
    finally:
        for process in processes:
            process.join(timeout=15)
            assert process.exitcode == 0


def test_expired_lease_requires_explicit_recovery_and_fences_old_owner(store):
    value = claim(store)
    old_token = value['lease']['token']
    store.clock = lambda: 1020
    with pytest.raises(Conflict, match='recover expired'):
        claim(store, version=2)
    with pytest.raises(Conflict, match='expired or fenced'):
        store.renew('task-1', Renew(actor='Worker@node-a', token=old_token))
    recovered = store.recover('task-1', Recover(actor='TechnicalManager@node-a', expected_version=2, reason='Inspected workspace; safe to retry'))
    value = claim(store, 'Worker@node-b', recovered['version'])
    assert value['lease_generation'] == 2
    with pytest.raises(Conflict, match='expired or fenced'):
        store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=value['version'], token=old_token, progress='stale'))


def test_recovery_cannot_take_live_work(store):
    claim(store)
    with pytest.raises(Conflict):
        store.recover('task-1', Recover(actor='TechnicalManager@node-a', expected_version=2, reason='takeover'))


def test_evidence_and_independent_review_are_required(store):
    value = claim(store)
    base = dict(actor='Worker@node-a', expected_version=2, token=value['lease']['token'])
    with pytest.raises(Conflict, match='Invalid status transition'):
        store.update('task-1', TaskUpdate(**base, status='done'))
    with pytest.raises(Conflict, match='removed or rewritten'):
        store.update('task-1', TaskUpdate(**base, done_criteria=[]))
    with pytest.raises(Conflict, match='require evidence'):
        store.update('task-1', TaskUpdate(**base, done_criteria=[{'text': 'The greeting is visible', 'met': True}]))
    value = store.update('task-1', TaskUpdate(**base, status='review',
        done_criteria=[{'text': 'The greeting is visible', 'met': True, 'evidence': 'Browser showed greeting'}],
        test_cases=[{'name': 'Greeting', 'steps': 'Open the page', 'expected': 'Greeting visible',
                     'result': 'passed', 'evidence': 'HTTP and browser check passed'}]))
    with pytest.raises(Conflict, match='different reviewing actor'):
        store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=value['version'], status='done'))
    value = store.update('task-1', TaskUpdate(actor='TechnicalManager@node-a', expected_version=value['version'], status='done', progress='Reviewed'))
    assert value['status'] == 'done'
    assert value['history'][-1]['actor'] == 'TechnicalManager@node-a'
    assert value['lease'] is None


def test_review_can_receive_pending_checks_but_completion_cannot_skip_them(store):
    value = claim(store)
    token = value['lease']['token']
    with pytest.raises(Conflict, match='known failing tests'):
        store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=2, token=token, status='review',
            test_cases=[{'name': 'Greeting', 'steps': 'Open the page', 'expected': 'Greeting visible',
                         'result': 'failed', 'evidence': 'Greeting was absent'}]))
    submitted = store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=2, token=token,
        status='review', progress='Author work submitted; independent browser verification pending'))
    assert submitted['lease'] is None
    assert submitted['submitted_by'] == 'Worker@node-a'
    with pytest.raises(Conflict, match='passing evidence'):
        store.update('task-1', TaskUpdate(actor='TechnicalManager@node-a', expected_version=submitted['version'], status='done'))
    reviewed = store.update('task-1', TaskUpdate(actor='TechnicalManager@node-a', expected_version=submitted['version'],
        done_criteria=[{'text': 'The greeting is visible', 'met': True, 'evidence': 'Reviewer observed the greeting'}],
        test_cases=[{'name': 'Greeting', 'steps': 'Open the page', 'expected': 'Greeting visible',
                     'result': 'passed', 'evidence': 'Independent browser check passed'}]))
    completed = store.update('task-1', TaskUpdate(actor='TechnicalManager@node-a', expected_version=reviewed['version'], status='done'))
    assert completed['status'] == 'done'


def test_designated_remote_reviewer_controls_acceptance(store):
    store.create('tasks', task(id='reviewed', assignee='Worker@node-a', reviewer='TechnicalManager@node-b'))
    value = store.claim('reviewed', Claim(actor='Worker@node-a', expected_version=1))
    submitted = store.update('reviewed', TaskUpdate(actor='Worker@node-a', expected_version=2,
        token=value['lease']['token'], status='review',
        done_criteria=[{'text': 'The greeting is visible', 'met': True, 'evidence': 'Author observed greeting'}],
        test_cases=[{'name': 'Greeting', 'steps': 'Open the page', 'expected': 'Greeting visible',
                     'result': 'passed', 'evidence': 'Author browser check passed'}]))
    with pytest.raises(Conflict, match='designated reviewer'):
        store.update('reviewed', TaskUpdate(actor='TechnicalManager@node-a', expected_version=submitted['version'], status='done'))
    accepted = store.update('reviewed', TaskUpdate(actor='TechnicalManager@node-b', expected_version=submitted['version'], status='done'))
    assert accepted['history'][-1]['actor'] == 'TechnicalManager@node-b'


def test_designated_reviewer_cannot_be_assigned_or_claim_work(store):
    store.create('tasks', task(id='reviewed', reviewer='TechnicalManager@node-b'))
    with pytest.raises(Conflict, match='designated reviewer'):
        store.claim('reviewed', Claim(actor='TechnicalManager@node-b', expected_version=1))
    with pytest.raises(Conflict, match='different agents'):
        store.update('reviewed', TaskUpdate(actor='Wingman@node-a', expected_version=1, assignee='TechnicalManager@node-b'))


def test_unready_dependency_prevents_claim(store):
    store.create('tasks', task(id='task-2', depends_on=['task-1']))
    with pytest.raises(Conflict, match='Dependencies'):
        store.claim('task-2', Claim(actor='Worker@node-a', expected_version=1))


def test_missing_and_cross_project_dependencies(store):
    with pytest.raises(Missing):
        store.create('tasks', task(id='task-2', depends_on=['missing']))
    store.create('projects', ProjectCreate(id='other', name='Other', objective='Other', actor='Wingman@node-a'))
    with pytest.raises(Conflict):
        store.create('tasks', task(id='task-2', project_id='other', depends_on=['task-1']))


def test_wrong_actor_stale_version_and_bypass_claim_are_rejected(store):
    with pytest.raises(Conflict):
        store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=1, status='in_progress'))
    value = claim(store)
    with pytest.raises(Conflict):
        store.update('task-1', TaskUpdate(actor='Worker@node-b', expected_version=2, token=value['lease']['token'], progress='Wrong actor'))
    with pytest.raises(Conflict, match='Stale version'):
        store.update('task-1', TaskUpdate(actor='Worker@node-a', expected_version=1, token=value['lease']['token'], progress='Wrong version'))


def test_failed_transaction_rolls_back_written_record(store, monkeypatch):
    write = store.write
    def fail(*args):
        write(*args)
        raise OSError('simulated failure after SQL write')
    monkeypatch.setattr(store, 'write', fail)
    with pytest.raises(OSError):
        claim(store)
    assert store.get('tasks', 'task-1')['version'] == 1
    assert store.get('tasks', 'task-1')['lease'] is None
