"""Recover HTTP receipts when report completion precedes their projection."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from benchmarking.files import write_json
from benchmarking.service.state import ServiceState

pytestmark = pytest.mark.unit


def test_evaluating_status_publishes_unlimited_judging(tmp_path, executable_case):
    from benchmarking.service.application import LocalService
    from benchmarking.service.supervisor import SessionControl
    from benchmarking.tasks.contract import load_task

    class Control(SessionControl):
        def workspace(self, sid):
            return SimpleNamespace(active=False)

    service = LocalService(tmp_path, load_task(executable_case), {}, {}, 'unused', 'operator',
                           seconds=60, session_control=Control())
    run = tmp_path / 'session/run'
    run.mkdir(parents=True)
    write_json(run / 'run.json', {'phase': 'evaluating', 'evaluation_deadline_epoch': None})
    data = {'session_id': 'session', 'deadline_epoch': 0, 'created_at': 'start', 'deadline': 'end',
            'closing': True, 'submissions': {}, 'executions': {}, 'limits': service.controller.limits}
    result = service.controller._status(data)
    assert result['phase'] == 'evaluating'
    assert result['budget']['evaluation_remaining_seconds'] is None
    assert service.controller.limits['phase_budgets']['evaluation_seconds'] is None
    service.shutdown()


def test_slow_checkpoint_keeps_status_and_cancel_available(tmp_path, executable_case):
    import base64
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from benchmarking.service.application import LocalService
    from benchmarking.service.contracts import APIError
    from benchmarking.service.supervisor import SessionControl
    from benchmarking.tasks.contract import load_task

    started, release = threading.Event(), threading.Event()
    class Workspace:
        active = True
        def write(self, *args):
            pass
        def checkpoint(self, destination, limit, *, previous=None):
            started.set()
            assert release.wait(30), 'Checkpoint was never released'
            destination.write_bytes(b'committed workspace')
            sha = hashlib.sha256(b'committed workspace').hexdigest()
            return {'unchanged': False, 'sha256': sha, 'workspace_digest': sha}
    class Control(SessionControl):
        def workspace(self, sid):
            return Workspace()
        def cancel_execution(self, sid, eid):
            pass

    service = LocalService(tmp_path, load_task(executable_case), {}, {}, 'unused', 'operator',
                           seconds=60, session_control=Control())
    (tmp_path / 'session').mkdir()
    data = {'session_id': 'session', 'token': 'scoped', 'deadline_epoch': time.time() + 60,
            'retained_epoch': time.time() + 600, 'created_at': 'start', 'deadline': 'deadline',
            'requests': {}, 'executions': {'command': {'state': 'complete'}},
            'submissions': {}, 'limits': service.controller.limits}
    service.controller.state.register(data)
    body = {'path': 'saved.py', 'content_base64': base64.b64encode(b'content').decode()}
    with ThreadPoolExecutor(max_workers=2) as pool:
        writing = pool.submit(service.handle, 'POST', '/sessions/session/files', {}, 'scoped', body, 'write')
        try:
            assert started.wait(10), 'Checkpoint did not start'
            reading = pool.submit(service.handle, 'GET', '/sessions/session', {}, 'scoped', None, None)
            # The read must finish while the checkpoint remains blocked. The
            # timeout only bounds a deadlock; elapsed time is not the assertion.
            code, status = reading.result(timeout=10)
            assert code == 200 and status['checkpoint']['state'] == 'running'
            service.handle('POST', '/sessions/session/executions/command/cancel', {}, 'scoped', {}, 'cancel')
            with pytest.raises(APIError) as busy:
                service.handle('POST', '/sessions/session/files', {}, 'scoped', body, 'other-write')
            assert busy.value.status == 409
            assert 'files:write' not in data['requests']
        finally:
            release.set()
            writing.result(timeout=2)
            service.shutdown()


@pytest.mark.parametrize('accepted', [False, True])
def test_checkpoint_failure_keeps_accepted_candidate_evaluation_authoritative(accepted):
    from benchmarking.service import views

    receipt = {'sequence': 1, 'candidate_sha256': 'a'*64, 'size_bytes': 7}
    score = {'method': 'layout', 'maximum': 100, 'reference': 100, 'value': 75} if accepted else None
    data = {'session_id': 'session', 'task_id': 'task', 'task_sha256': 'a'*64, 'condition': {},
            'tool_identity': {}, 'deadline_epoch': 100, 'created_at': 'start', 'deadline': 'deadline',
            'submissions': {'1': receipt} if accepted else {}, 'executions': {}, 'limits': {},
            'interrupted': True, 'checkpoint_error': True,
            'checkpoint_failure': {'code': 'checkpoint_timeout', 'scope': 'session'},
            'report': {'outcome': 'passed' if accepted else 'no_submission', 'score': score}}
    status = views.status(data, None, [], 101)
    result = views.result(data, status)
    assert result['state'] == ('complete' if accepted else 'error')
    assert result['outcome'] == ('pass' if accepted else 'error')
    assert result['score'] == score
    assert result['failure_category'] == (None if accepted else 'service_failure')


@pytest.mark.parametrize('damage', [None, 'archive', 'task', 'deadline'])
def test_checkpoint_restores_committed_state_without_replaying_commands(tmp_path, damage):
    task = SimpleNamespace(digest='frozen-task', output=SimpleNamespace(path='output/final.gds'))
    state = ServiceState(tmp_path, task)
    (tmp_path / 'session').mkdir()
    data = {'session_id': 'session', 'task_sha256': task.digest, 'token': 'original-token',
            'deadline_epoch': 12345, 'limits': {'workspace_mb': 1},
            'requests': {'files:committed': {'response': {'path': 'saved.py'}}},
            'submissions': {}, 'executions': {}}
    state.register(data)

    class Workspace:
        def checkpoint(self, destination, limit, *, previous=None):
            destination.write_bytes(b'committed workspace')
            sha = hashlib.sha256(b'committed workspace').hexdigest()
            return {'unchanged': False, 'sha256': sha, 'workspace_digest': sha}

    state.checkpoint(data, Workspace())
    data['requests']['files:uncertain'] = {'response': {'path': 'uncertain.py'}}
    data['requests']['executions:command'] = {'response': {'execution_id': 'command', 'state': 'running'}}
    data['executions']['command'] = {'execution_id': 'command', 'state': 'running', 'truncated': False}
    state.save(data)
    if damage == 'archive':
        archive, = (tmp_path / 'session/.private').glob('*.tar.gz')
        archive.write_bytes(b'corrupted workspace')
    elif damage == 'task':
        task.digest = 'changed-task'
    elif damage == 'deadline':
        data['deadline_epoch'] += 1
        state.save(data)
    if damage:
        with pytest.raises(ValueError, match='integrity|task changed|deadline changed'):
            ServiceState(tmp_path, task)
        return
    recovered = ServiceState(tmp_path, task)
    restored = recovered.runs['session']
    assert restored['token'] == 'original-token' and restored['deadline_epoch'] == 12345
    assert 'files:committed' in restored['requests'] and 'files:uncertain' not in restored['requests']
    assert restored['executions']['command']['state'] == 'error'
    assert restored['executions']['command']['rolled_back']
    assert restored['recovery'] == {'workspace_restored': True, 'interrupted_executions': ['command']}
    assert restored['requests']['executions:command']['response']['execution_id'] == 'command'
    assert not restored.get('interrupted')


def test_failed_checkpoint_blocks_successful_mutation_replay(tmp_path, executable_case):
    import base64
    import time

    from benchmarking.service.application import LocalService
    from benchmarking.service.contracts import APIError
    from benchmarking.service.supervisor import SessionControl
    from benchmarking.tasks.contract import load_task

    class Workspace:
        active = True
        def write(self, *args):
            pass
        def checkpoint(self, *args, **kwargs):
            raise OSError('disk full')
    class Control(SessionControl):
        def workspace(self, sid):
            return Workspace()

    service = LocalService(tmp_path, load_task(executable_case), {}, {}, 'unused', 'operator',
                           seconds=60, session_control=Control())
    (tmp_path / 'session').mkdir()
    data = {'session_id': 'session', 'token': 'scoped', 'deadline_epoch': time.time() + 60,
            'retained_epoch': time.time() + 600, 'created_at': 'start', 'deadline': 'deadline',
            'requests': {}, 'executions': {}, 'submissions': {}, 'limits': service.controller.limits}
    service.controller.state.register(data)
    body = {'path': 'saved.py', 'content_base64': base64.b64encode(b'content').decode()}
    try:
        status, response = service.handle('POST', '/sessions/session/files', {}, 'scoped', body, 'write')
        assert status == 202 and response['pending']
        service.controller.checkpoints.join()
        with pytest.raises(APIError) as caught:
            service.handle('POST', '/sessions/session/files', {}, 'scoped', body, 'write')
        assert caught.value.code == 'checkpoint_failed'
        assert caught.value.scope == 'session'
        assert data['interrupted'] and data['checkpoint_error']
    finally:
        service.shutdown()


def test_finished_report_replays_committed_submission_before_http_projection(tmp_path):
    run = tmp_path / 'session' / 'run'
    run.mkdir(parents=True)
    creation = {'body': {'task_id': 'task'}, 'status': 201, 'response': {'session_id': 'session'}}
    write_json(run.parent / 'http.json', {
        'session_id': 'session', 'requests': {'create:original': creation},
        'submissions': {}, 'executions': {}, 'deadline': 123,
    })
    report = {'phase': 'finished', 'outcome': 'pass'}
    write_json(run / 'run.json', report)
    receipt = {'accepted': True, 'sequence': 1, 'sha256': 'a' * 64,
               'bytes': 7, 'idempotency_key': 'submission-key'}
    events = [
        {'kind': 'session.created', 'data': {'container_id': 'finished-container'}},
        {'kind': 'submission', 'time': '2026-01-01T00:00:00Z', 'data': {'receipt': receipt}},
    ]
    (run / 'events.jsonl').write_text(''.join(json.dumps(dict(event, sequence=i)) + '\n'
                                           for i, event in enumerate(events, 1)))

    task = SimpleNamespace(output=SimpleNamespace(path='output/final.gds'))
    state = ServiceState(tmp_path, task)
    assert not state.abandoned_containers
    recovered = state.runs['session']
    assert recovered['report'] == report
    assert recovered['submissions']['1']['candidate_sha256'] == 'a' * 64
    replay = recovered['requests']['submissions:submission-key']
    assert replay['body'] == {'path': 'output/final.gds'}
    assert replay['response']['sequence'] == 1
    assert recovered['requests']['create:original'] == creation
    assert recovered['deadline'] == 123 and not recovered.get('interrupted')
    assert json.loads((run.parent / 'http.json').read_text()) == recovered
    assert ServiceState(tmp_path, task).runs['session'] == recovered


def test_interrupted_recovery_retains_receipts_and_marks_commands_unknown(tmp_path):
    run = tmp_path / 'session' / 'run'
    run.mkdir(parents=True)
    write_json(run.parent / 'http.json', {
        'session_id': 'session', 'requests': {}, 'submissions': {},
        'executions': {'command': {'state': 'running'}},
    })
    events = [
        {'kind': 'session.created', 'data': {'container_id': 'abandoned-container'}},
        {'kind': 'submission', 'time': '2026-01-01T00:00:00Z', 'data': {'receipt': {
            'accepted': True, 'sequence': 1, 'sha256': 'b' * 64,
            'bytes': 7, 'idempotency_key': 'submission-key',
        }}},
    ]
    (run / 'events.jsonl').write_text(''.join(json.dumps(dict(event, sequence=i)) + '\n'
                                           for i, event in enumerate(events, 1)) + '{')
    task = SimpleNamespace(output=SimpleNamespace(path='output/final.gds'))
    state = ServiceState(tmp_path, task)
    recovered = state.runs['session']
    assert state.abandoned_containers == ['abandoned-container']
    assert recovered['interrupted']
    assert recovered['executions']['command'] == {'state': 'error', 'exit_code': None}
    assert recovered['submissions']['1']['candidate_sha256'] == 'b' * 64
    assert recovered['requests']['submissions:submission-key']['response']['sequence'] == 1


def test_concurrent_mutation_replay_is_atomic_and_survives_restart(tmp_path, executable_case):
    import base64
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from benchmarking.service.application import LocalService
    from benchmarking.service.contracts import APIError
    from benchmarking.service.supervisor import SessionControl
    from benchmarking.tasks.contract import load_task

    task = load_task(executable_case)
    writes = []
    class Workspace:
        active = True
        def write(self, path, raw, limit):
            time.sleep(.02)
            writes.append((path, raw))
    class Control(SessionControl):
        def workspace(self, sid):
            return Workspace()
    service = LocalService(tmp_path, task, {}, {}, 'unused', 'operator', seconds=60,
                           session_control=Control(), recoverable=False)
    sid = 'session'
    (tmp_path / sid).mkdir()
    service.controller.state.register({
        'session_id': sid, 'token': 'scoped', 'deadline_epoch': time.time() + 60,
        'retained_epoch': time.time() + 600, 'created_at': 'start', 'deadline': 'deadline',
        'requests': {}, 'submissions': {}, 'executions': {}, 'limits': service.controller.limits,
    })
    body = {'path': 'output/candidate.gds', 'content_base64': base64.b64encode(b'candidate').decode()}
    barrier = threading.Barrier(2)
    def write():
        barrier.wait()
        return service.handle('POST', f'/sessions/{sid}/files', {}, 'scoped', body, 'write')
    try:
        with ThreadPoolExecutor(2) as pool:
            first, second = [future.result() for future in [pool.submit(write), pool.submit(write)]]
        assert first == second and first[0] == 200
        assert writes == [('output/candidate.gds', b'candidate')]
        with pytest.raises(APIError) as conflict:
            service.handle('POST', f'/sessions/{sid}/files', {}, 'scoped', dict(body, path='different'), 'write')
        assert conflict.value.status == 409
        with pytest.raises(APIError) as denied:
            service.handle('POST', f'/sessions/{sid}/files', {}, 'operator', body, 'new')
        assert denied.value.status == 404
        durable = json.loads((tmp_path / sid / 'http.json').read_text())
        assert durable['requests']['files:write']['response'] == first[1]
        assert len(durable['observations']) == 1
    finally:
        service.shutdown()
    recovered = LocalService(tmp_path, task, {}, {}, 'unused', 'operator', seconds=60, recoverable=False)
    try:
        assert recovered.handle('POST', f'/sessions/{sid}/files', {}, 'scoped', body, 'write') == first
    finally:
        recovered.shutdown()


def test_injected_runtime_serves_a_scoped_session_over_http(tmp_path, executable_case):
    import threading

    from benchmarking.client import Client, ClientError
    from benchmarking.evidence.journal import RunRecorder
    from benchmarking.service.application import LocalService
    from benchmarking.service.server import serve
    from benchmarking.service.supervisor import SessionControl
    from benchmarking.tasks.contract import load_task

    class Workspace:
        active = True

        def __init__(self):
            self.closed = threading.Event()
            self.files = {}

        def remaining(self):
            return 60

        def write(self, path, raw, limit):
            self.files[path] = raw

        def read(self, path, limit):
            return self.files[path]

        def request(self, body):
            assert body == {'action': 'close'}
            self.active = False
            self.closed.set()

    workspace = Workspace()

    def runner(task, config, resources, backends, destination, *, session, execution):
        recorder = RunRecorder(destination)
        session.ready(workspace, recorder)
        assert workspace.closed.wait(5)
        report = {'termination': 'closed', 'outcome': 'no_submission',
                  'task_success': False, 'events': {}}
        recorder.finish(report)
        return report

    control = SessionControl(
        runner=runner,
        session_factory=lambda image, ready, **kwargs: SimpleNamespace(image_id='synthetic-image', ready=ready))
    task = load_task(executable_case)
    service = LocalService(tmp_path, task, {}, {}, 'unused', 'operator', seconds=60,
                           session_control=control, recoverable=False)
    server = serve(service)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
    thread.start()
    try:
        access = Client(f'http://127.0.0.1:{server.server_port}', 'operator')
        condition = {'harness_kind': 'agent', 'harness_id': 'synthetic', 'harness_version': '1',
                     'model': 'none', 'prompt_sha256': None, 'configuration_sha256': None}
        created = access.create(task.id, condition, key='create')
        sid = created['session_id']
        client = Client(access.endpoint, created['session_token'])
        assert created['tool_identity']['image_id'] == 'synthetic-image'
        first = client.write(sid, 'candidate.txt', b'candidate', key='write')
        assert client.write(sid, 'candidate.txt', b'candidate', key='write') == first
        assert client.read(sid, 'candidate.txt') == b'candidate'
        with pytest.raises(ClientError) as wrong_path:
            client.submit(sid, '/workspace/' + task.output.path, key='absolute-path')
        assert wrong_path.value.code == 'invalid_submission_path'
        assert task.output.path in str(wrong_path.value)
        from benchmarking.participants.mcp import Bridge, dispatch

        bridge = Bridge(client, sid, tmp_path / 'tools.jsonl')
        rejected = dispatch(bridge, {'id': 1, 'method': 'tools/call', 'params': {
            'name': 'submit', 'arguments': {'path': '/workspace/' + task.output.path}}})
        assert rejected['result']['isError'] is True
        assert task.output.path in rejected['result']['content'][0]['text']
        assert 'workspace-relative' in rejected['result']['content'][0]['text']
        bridge.call('write', {'path': 'after-rejection.txt', 'content': 'Agent continues'})
        assert client.read(sid, 'after-rejection.txt') == b'Agent continues'
        with pytest.raises(ClientError) as denied:
            access.read(sid, 'candidate.txt')
        assert denied.value.status == 404
        client.close(sid, key='close')
        control.join(sid, timeout=1)
        result = client.result(sid)
        assert result['state'] == 'complete' and result['outcome'] == 'no_submission'
        assert result['evaluation_mode'] == 'self_run'
        assert all(value is None for value in result['usage'].values())
        with pytest.raises(ClientError) as invalid:
            client.request('GET', f'/sessions/{sid}/reports/invalid')
        assert invalid.value.status == 400
        report = tmp_path / sid / 'run/feedback/check-1/participant-report.json'
        with pytest.raises(ClientError) as missing:
            client.request('GET', f'/sessions/{sid}/reports/check-1')
        assert missing.value.status == 404
        report.parent.mkdir(parents=True)
        report.write_bytes(b'\xff')
        with pytest.raises(ClientError) as damaged_report:
            client.request('GET', f'/sessions/{sid}/reports/check-1')
        assert damaged_report.value.status == 500 and damaged_report.value.code == 'infrastructure_error'
        journal = tmp_path / sid / 'run/events.jsonl'
        backup = journal.with_name('saved-events.jsonl')
        journal.replace(backup)
        journal.symlink_to(backup.name)
        with pytest.raises(ClientError) as linked_journal:
            client.session(sid)
        assert linked_journal.value.status == 500 and linked_journal.value.code == 'infrastructure_error'
        journal.unlink()
        backup.replace(journal)
        with journal.open('a') as stream:
            stream.write(json.dumps({'sequence': 3, 'kind': 'test', 'data': {}}) + '\n')
        with pytest.raises(ClientError) as damaged:
            client.session(sid)
        assert damaged.value.status == 500 and damaged.value.code == 'infrastructure_error'
    finally:
        server.shutdown()
        server.server_close()
        service.shutdown()
        thread.join(timeout=1)


@pytest.mark.parametrize('response_status', [200, 503, 500])
def test_http_audit_retains_diagnostics_without_request_or_response_secrets(tmp_path, response_status):
    import threading
    import urllib.error
    import urllib.request

    from benchmarking.service.server import serve

    secret = 'private-audit-regression-secret'

    def handle(*args):
        if response_status == 500:
            raise RuntimeError(secret)
        return response_status, {'error': {'code': 'unavailable', 'message': secret}, 'candidate': secret}

    journal = tmp_path / 'http.jsonl'
    server = serve(SimpleNamespace(handle=handle), audit=journal)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f'http://127.0.0.1:{server.server_port}/sessions/{secret}/files?path={secret}',
            data=json.dumps({'candidate': secret}).encode(),
            headers={'Authorization': 'Bearer ' + secret, 'Idempotency-Key': secret}, method='POST')
        try:
            response = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            assert response.status == response_status
            assert (secret in response.read().decode()) == (response_status != 500)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
    raw = journal.read_text()
    assert secret not in raw
    event, = [json.loads(line) for line in raw.splitlines()]
    assert event['operation'] == 'files' and event['method'] == 'POST'
    assert event['status'] == response_status
    assert event['error_code'] == ('infrastructure_error' if response_status == 500 else 'unavailable')
    if response_status == 500:
        assert event['exception_type'] == 'RuntimeError'
        assert event['exception_frames'][-1]['function'] == 'handle'
    assert event['elapsed_seconds'] >= 0 and event['timestamp']
    assert journal.stat().st_mode & 0o777 == 0o600


def test_service_restart_terminates_lost_execution_and_preserves_receipt(tmp_path, executable_case):
    """Durable HTTP metadata after abrupt loss; no Docker or model is started."""
    import time

    from benchmarking.evidence.journal import RunRecorder
    from benchmarking.files import Asset
    from benchmarking.participants.attempt.evidence import read_participant_evidence
    from benchmarking.results.package import export_run
    from benchmarking.service.server import APIError, LocalService
    from benchmarking.tasks.contract import load_task
    runtime = tmp_path / '.runtime'
    root = runtime / 'service/service-store'
    sid = 'interrupted'
    (root / sid).mkdir(parents=True)
    candidate = Asset(b'accepted-before-reboot', 'gds')
    receipt = {'submission_id': '1', 'sequence': 1, 'candidate_sha256': candidate.sha256}
    data = {'session_id': sid, 'token': 'scoped', 'created_at': 'original-start', 'deadline': 'original-deadline',
            'deadline_epoch': time.time() + 60, 'retained_epoch': time.time() + 600,
            'task_id': 'fixture', 'task_sha256': 'b' * 64, 'condition': {}, 'tool_identity': {}, 'limits': {'wall_seconds': 60},
            'creation_key': 'create', 'creation_body': {'task_id': 'fixture', 'condition': {}},
            'submissions': {'accepted': receipt}, 'executions': {'e': {'execution_id': 'e', 'state': 'running',
            'exit_code': None, 'truncated': False, 'log_size': 0}},
            'requests': {'submissions:same': {'body': {'path': 'answer.gds'}, 'status': 200, 'response': receipt}}}
    (root / sid / 'http.json').write_text(json.dumps(data))
    recorder = RunRecorder(root / sid / 'run')
    frozen_task = recorder.archive(Asset(json.dumps({
        'task_sha256': data['task_sha256'], 'output': {'top_cell': 'fixture'},
    }).encode(), 'json'))
    recorder.save({'phase': 'running', 'task': frozen_task})
    recorder.event('submission', receipt={'accepted': True, 'sequence': 1, **candidate.identity()},
                   candidate=recorder.archive(candidate))
    service = LocalService(root, load_task(executable_case), {}, {}, 'unused', 'access', seconds=60)
    try:
        _, status = service.handle('GET', f'/sessions/{sid}', {}, 'scoped', None, None)
        assert status['state'] == 'error'
        assert status['active_execution_id'] is None
        assert status['deadline'] == data['deadline']
        _, replay = service.handle('POST', f'/sessions/{sid}/submissions', {}, 'scoped', {'path': 'answer.gds'}, 'same')
        assert replay == receipt
        with pytest.raises(APIError):
            service.handle('POST', f'/sessions/{sid}/executions', {}, 'scoped', {'command': 'increment'}, 'new')
        _, result = service.handle('GET', f'/sessions/{sid}/result', {}, 'scoped', None, None)
        assert result['failure_category'] == 'service_failure'
        assert result['score'] is None
        participant = runtime / 'participant'
        (participant / 'analysis').mkdir(parents=True)
        (participant / 'analysis/result.json').write_text(json.dumps(result))
        exported = {'files': []}
        export_root = tmp_path / 'export'
        export_run(export_root, read_participant_evidence(runtime), exported)
        assert (export_root / 'final.gds').read_bytes() == candidate.content
        assert exported['evaluation']['submission'] == result['submission']
        assert exported['evaluation']['outcome'] == 'error'
        assert exported['evaluation']['score'] is None
        # Unacknowledged creation after restart must never create a replacement.
        with pytest.raises(APIError):
            service.handle('POST', '/sessions', {}, 'access', data['creation_body'], 'create')
    finally:
        service.shutdown()


def test_resume_reports_each_changed_identity_field(tmp_path, executable_case):
    from benchmarking.service.application import LocalService
    from benchmarking.tasks.contract import load_task

    service = LocalService(tmp_path, load_task(executable_case), {}, {}, "unused", "operator", seconds=60)
    controller = service.controller
    data = {"session_id": "test", "condition": {}, "limits": {},
            "tool_identity": {"public_revision": "old", "evaluator": {}, "solver_resources": {"x": "old"}}}
    try:
        with pytest.raises(ValueError, match="limits, public_revision, evaluator, solver_resources"):
            controller._start_session(data, resume={})
    finally:
        service.shutdown()
