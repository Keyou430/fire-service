"""No real upstream network: fixed-two bridge contract and retry/permission boundaries."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import sys
import httpx
import pytest
from conftest import publish, transition
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from localFixedYiyiTest import install, PREFIX, ACCOUNTS


def setup_bridge(app, client, tmp_path, fail_send=False, wrong_audience=False, pending_schedule=False):
    app.state.settings = replace(app.state.settings, public_origin='https://127.0.0.1:8766')
    app.state.test_identity.permissions.add('fire.content.send')
    client.headers['Origin'] = 'https://127.0.0.1:8766'
    calls = []
    def upstream(request):
        import json
        data = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, data))
        if request.url.path.endswith('/testToken'):
            value = {'code': 200, 'account': ACCOUNTS[0], 'token': 'isolated-only'}
        elif request.url.path.endswith('/content/draft'):
            value = {'code': 200, 'data': {'id': 'cnt_test_ref', 'draftRevision': 1}}
        elif request.url.path.endswith('/draft'):
            value = {'code': 200, 'data': {'draftRevision': 2}}
        elif request.url.path.endswith('/publish'):
            value = {'code': 200, 'data': {'articleRevision': 1}}
        else:
            receipt = {'taskId': 'snd_isolated', 'contentId': 'cnt_test_ref', 'notifyAccounts': ['unexpected'] if wrong_audience else ACCOUNTS,
                       'notifyOk': ACCOUNTS, 'notifyFail': [], 'status': 'done'}
            if request.url.path.endswith('/send'):
                if fail_send:
                    raise httpx.ReadTimeout('isolated ambiguous response')
                value = {'code': 200, 'data': {**receipt, 'status': 'pending', 'notifyOk': [], 'notifyFail': []} if pending_schedule and data.get('sendMode') == 'schedule' else receipt}
            elif request.url.path.endswith('/tasks'):
                value = {'code': 200, 'data': {'list': [receipt]}}
            else:
                raise AssertionError('Unexpected upstream route ' + request.url.path)
        return httpx.Response(200, json=value)
    install(app, tmp_path / 'fixed-test.sqlite', httpx.MockTransport(upstream))
    return calls


def send(client, article, **extra):
    return client.post(PREFIX + '/articles/' + article['id'] + '/send', json={
        'revision': article['revision'], 'publicationVersion': article['publicationVersion'],
        'requestKey': 'fixed-two-isolated-0001', 'confirm': True, **extra})


def test_fixed_two_is_not_exposed_by_default_production_app(client):
    assert client.get(PREFIX + '/capabilities').status_code == 404


def test_loopback_installation_guard(app, tmp_path):
    with pytest.raises(RuntimeError):
        install(app, tmp_path / 'forbidden.sqlite')


def test_fixed_two_confirms_once_without_copying_source_body(app, client, article, tmp_path):
    calls = setup_bridge(app, client, tmp_path)
    formal = publish(client, article).json()['data']
    response = send(client, formal)
    assert response.status_code == 200, response.text
    assert response.json()['code'] == 200
    value = response.json()['data']
    assert value['status'] == 'reported' and value['notifyOk'] == ACCOUNTS
    assert send(client, formal, requestKey='another-confirmation-0002').json()['data']['reused']
    submitted = [body for method, path, body in calls if path.endswith('/send')]
    assert len(submitted) == 1 and submitted[0]['sendMode'] == 'immediate'
    assert submitted[0]['audienceKey'] == 'fixed:' + ','.join(ACCOUNTS)
    reference = next(body for method, path, body in calls if method == 'PUT')
    assert article['id'] in reference['bodyHtml'] and article['content'] not in reference['bodyHtml']
    assert client.get(PREFIX + '/records').json()['data']['items'][0]['upstreamTaskId'] == 'snd_isolated'


def test_fixed_two_timeout_only_queries_the_original_task(app, client, article, tmp_path):
    calls = setup_bridge(app, client, tmp_path, fail_send=True)
    formal = publish(client, article).json()['data']
    assert send(client, formal).json()['data']['status'] == 'unknown'
    records = client.get(PREFIX + '/records').json()['data']['items']
    assert records[0]['status'] == 'reported'
    assert send(client, formal).json()['data']['reused']
    assert sum(path.endswith('/send') for _, path, _ in calls) == 1


def test_fixed_two_wrong_audience_is_never_reported_as_success(app, client, article, tmp_path):
    setup_bridge(app, client, tmp_path, wrong_audience=True)
    formal = publish(client, article).json()['data']
    result = send(client, formal).json()['data']
    assert result['status'] == 'unknown' and result['notifyOk'] == []


def test_fixed_two_keeps_draft_confirmation_revision_permission_and_csrf_gates(app, client, article, tmp_path):
    calls = setup_bridge(app, client, tmp_path)
    assert send(client, article).status_code == 409
    formal = publish(client, article).json()['data']
    assert send(client, formal, confirm=False).status_code == 422
    assert send(client, formal, revision=99).status_code == 409
    client.headers['X-CSRF-Token'] = 'invalid'
    assert send(client, formal).status_code == 403
    client.headers['X-CSRF-Token'] = 'csrf-test'
    app.state.test_identity.permissions = {'fire.read'}
    assert send(client, formal).status_code == 403
    assert client.get(PREFIX + '/records').status_code == 403
    assert not calls


def test_withdrawn_article_cannot_trigger_fixed_two(app, client, article, tmp_path):
    calls = setup_bridge(app, client, tmp_path)
    formal = publish(client, article).json()['data']
    draft = transition(client, formal, 'withdraw').json()['data']
    assert send(client, draft).status_code == 409
    assert not calls


def test_fixed_two_schedule_is_local_until_due_then_uses_immediate(app, client, article, tmp_path, monkeypatch):
    calls = setup_bridge(app, client, tmp_path)
    formal = publish(client, article).json()['data']
    planned = datetime.fromtimestamp((datetime.now(timezone.utc).timestamp() // 60 + 5) * 60, timezone.utc).isoformat()
    value = send(client, formal, sendMode='schedule', scheduledAt=planned).json()['data']
    assert value['status'] == 'scheduled' and value['notifyOk'] == []
    assert value.get('schedulerOwner') == 'independent'
    assert value['upstreamTaskId'] is None and not calls
    assert send(client, formal, sendMode='schedule', scheduledAt=planned, requestKey='different-confirmation-0002').json()['data']['reused']
    assert client.get(PREFIX + '/records').json()['data']['items'][0]['status'] == 'scheduled'
    assert not calls
    from localFixedYiyiSchedule import run_once
    monkeypatch.setattr('localFixedYiyiSchedule.now', lambda: int(datetime.fromisoformat(planned).timestamp()))
    result = run_once(app)
    assert result['executed'] == 1
    submitted = [body for method, path, body in calls if method == 'POST' and path.endswith('/send')]
    assert len(submitted) == 1 and submitted[0]['sendMode'] == 'immediate'
    assert 'scheduleAt' not in submitted[0] and 'scheduledAt' not in submitted[0]
    assert client.get(PREFIX + '/records').json()['data']['items'][0]['status'] == 'reported'
    assert run_once(app)['executed'] == 0


@pytest.mark.parametrize('extra', [
    {'sendMode': 'schedule'},
    {'sendMode': 'schedule', 'scheduledAt': '2020-01-01T00:00:00+08:00'},
    {'sendMode': 'schedule', 'scheduledAt': '2030-01-01T00:00:01+08:00'},
    {'sendMode': 'schedule', 'scheduledAt': '2030-01-01T00:00:00'},
    {'sendMode': 'immediate', 'scheduledAt': '2030-01-01T00:00:00+08:00'},
])
def test_fixed_two_schedule_rejects_invalid_time_before_any_upstream_call(app, client, article, tmp_path, extra):
    calls = setup_bridge(app, client, tmp_path)
    formal = publish(client, article).json()['data']
    assert send(client, formal, **extra).status_code == 422
    assert calls == []


# The following tests use only MockTransport; no real notification is sent.
def schedule_locally(app, client, article, tmp_path, monkeypatch, **options):
    calls = setup_bridge(app, client, tmp_path, **options)
    formal = publish(client, article).json()['data']
    planned = datetime.fromtimestamp((datetime.now(timezone.utc).timestamp() // 60 + 5) * 60, timezone.utc).isoformat()
    value = send(client, formal, sendMode='schedule', scheduledAt=planned).json()['data']
    monkeypatch.setattr('localFixedYiyiSchedule.now', lambda: int(datetime.fromisoformat(planned).timestamp()))
    return formal, value, calls


def cancel_local(client, formal, upstream_task=None, **extra):
    return client.post(PREFIX + '/articles/' + formal['id'] + '/cancel', json={
        'publicationVersion': formal['publicationVersion'], 'upstreamTaskId': upstream_task, 'confirm': True, **extra})


def test_local_schedule_survives_bridge_restart(app, client, article, tmp_path, monkeypatch):
    from localFixedYiyiTest import FixedTwoTest
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    old = app.state.fixed_two_test
    restarted = FixedTwoTest(old.path)
    restarted.client.close()
    restarted.client = old.client  # keep all upstream I/O isolated
    app.state.fixed_two_test = restarted
    assert run_once(app)['executed'] == 1
    assert run_once(app)['executed'] == 0
    assert sum(path.endswith('/send') for _, path, _ in calls) == 1


def test_local_schedule_claimed_once_across_concurrent_workers(app, client, article, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run_once(app), range(2)))
    assert sum(r['executed'] for r in results) == 1
    assert sum(path.endswith('/send') for _, path, _ in calls) == 1


@pytest.mark.parametrize('change', ['permission', 'organization', 'withdraw', 'version', 'audience', 'media'])
def test_local_schedule_blocks_changed_snapshot(app, client, article, tmp_path, monkeypatch, change):
    from dataclasses import replace
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    bridge = app.state.fixed_two_test
    if change == 'permission':
        app.state.test_identity.permissions.remove('fire.content.send')
    elif change == 'organization':
        original = app.state.test_identity.current_identity
        monkeypatch.setattr(app.state.test_identity, 'current_identity', lambda s, o: replace(original(s, o), organization='other'))
    elif change == 'withdraw':
        assert transition(client, formal, 'withdraw').status_code == 200
    elif change == 'version':
        from sqlalchemy import text
        with app.state.database.begin() as db:
            db.execute(text('UPDATE articles SET publication_version=publication_version+1 WHERE id=:id'), {'id': formal['id']})
    elif change == 'audience':
        import json
        with bridge.connect() as db:
            key, raw = db.execute('SELECT key,result FROM sends').fetchone()
            saved = json.loads(raw); saved['accounts'] = ['unexpected']
            db.execute('UPDATE sends SET result=? WHERE key=?', (json.dumps(saved), key))
    else:
        from app.errors import DomainError
        def unavailable(*_):
            raise DomainError(409, 'publication_media_unavailable', 'missing')
        monkeypatch.setattr('localFixedYiyiSchedule.content.require_media', unavailable)
    assert run_once(app) == {'executed': 0, 'blocked': 1}
    assert not calls
    with bridge.connect() as db:
        import json
        assert json.loads(db.execute('SELECT result FROM sends').fetchone()[0])['status'] == 'blocked'


def test_local_schedule_timeout_and_worker_restart_never_replay(app, client, article, tmp_path, monkeypatch):
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch, fail_send=True)
    assert run_once(app)['executed'] == 1
    assert run_once(app)['executed'] == 0
    assert cancel_local(client, formal).status_code == 409
    assert client.get(PREFIX + '/records').json()['data']['items'][0]['status'] == 'reported'
    assert sum(path.endswith('/send') for _, path, _ in calls) == 1


def test_claim_interrupted_before_network_is_not_replayed(app, client, article, tmp_path, monkeypatch):
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    bridge = app.state.fixed_two_test
    def interrupted(*_):
        raise RuntimeError('isolated process interruption after durable claim')
    monkeypatch.setattr(bridge, 'deliver', interrupted)
    with pytest.raises(RuntimeError):
        run_once(app)
    assert run_once(app)['executed'] == 0
    assert cancel_local(client, formal).status_code == 409
    assert not calls


def test_local_schedule_cancel_requires_confirmation_scope_and_wins_before_claim(app, client, article, tmp_path, monkeypatch):
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    assert cancel_local(client, formal, confirm=False).status_code == 422
    assert cancel_local(client, formal, 'wrong-task').status_code == 409
    client.headers['X-CSRF-Token'] = 'wrong'
    assert cancel_local(client, formal).status_code == 403
    client.headers['X-CSRF-Token'] = 'csrf-test'
    result = cancel_local(client, formal)
    assert result.status_code == 200 and result.json()['data']['status'] == 'cancelled'
    assert cancel_local(client, formal).json()['data']['status'] == 'cancelled'
    assert run_once(app)['executed'] == 0 and not calls
    assert send(client, formal).json()['data']['reused']  # cancelled history is not erased to allow replays


def test_cancel_and_claim_race_has_one_winner(app, client, article, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from localFixedYiyiSchedule import run_once
    from localFixedYiyiTest import TestCancelInput
    from app.errors import DomainError
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    identity = app.state.test_identity.current_identity('tester', 'org-a')
    def cancel():
        try:
            return app.state.fixed_two_test.cancel(identity, formal['id'], TestCancelInput(confirm=True, publicationVersion=formal['publicationVersion']))['status']
        except DomainError as e:
            assert e.status == 409
            return 'already_claimed'
    with ThreadPoolExecutor(max_workers=2) as pool:
        execution = pool.submit(run_once, app)
        cancellation = pool.submit(cancel)
        counts, cancelled = execution.result(), cancellation.result()
    submitted = sum(path.endswith('/send') for _, path, _ in calls)
    assert (cancelled == 'cancelled' and counts['executed'] == submitted == 0) or (cancelled == 'already_claimed' and counts['executed'] == submitted == 1)


def seed_legacy(bridge, value):
    import json
    with bridge.connect() as db:
        key = db.execute('SELECT key FROM sends').fetchone()[0]
        value = {**value, 'upstreamContentId': 'cnt_test_ref', 'upstreamTaskId': 'snd_legacy'}
        value.pop('schedulerOwner', None)
        db.execute('UPDATE sends SET result=? WHERE key=?', (json.dumps(value), key))
    return value


@pytest.mark.parametrize('outcome', ['cancelled', 'race', 'query_unavailable', 'mismatched_ack'])
def test_legacy_schedule_cancel_verified_without_local_takeover(app, client, article, tmp_path, monkeypatch, outcome):
    from localFixedYiyiSchedule import run_once
    formal, value, calls = schedule_locally(app, client, article, tmp_path, monkeypatch)
    bridge = app.state.fixed_two_test
    seed_legacy(bridge, value)
    cancelled = False
    queries = []
    def upstream(request):
        nonlocal cancelled
        if request.url.path.endswith('/testToken'):
            return httpx.Response(200, json={'code': 200, 'account': ACCOUNTS[0], 'token': 'isolated'})
        if request.method == 'GET':
            queries.append(dict(request.url.params))
            if cancelled and outcome == 'query_unavailable':
                raise httpx.ReadTimeout('isolated query failure')
            row = {'taskId': 'snd_legacy', 'contentId': 'cnt_test_ref', 'status': 'done' if outcome == 'race' else 'cancelled' if cancelled else 'pending'}
            return httpx.Response(200, json={'code': 200, 'data': {'list': [row]}})
        assert request.method == 'POST' and request.url.path.endswith('/snd_legacy/cancel')
        cancelled = True
        return httpx.Response(200, json={'code': 200, 'data': {'taskId': 'other' if outcome == 'mismatched_ack' else 'snd_legacy', 'status': 'cancelled'}})
    bridge.client.close()
    bridge.client = httpx.Client(base_url='https://upstream.example.invalid', transport=httpx.MockTransport(upstream))
    assert run_once(app)['executed'] == 0  # old upstream appointments are never claimed locally
    response = cancel_local(client, formal, 'snd_legacy')
    if outcome == 'race':
        assert response.status_code == 409 and not cancelled
    else:
        assert response.status_code == 200
        result = response.json()['data']
        assert result['status'] == ('cancelled' if outcome == 'cancelled' else 'unknown')
        assert bool(result.get('cancellationVerifiedAt')) == (outcome == 'cancelled')
    assert all(q['status'] == 'all' for q in queries)
    assert not calls  # schedule registration and due worker never called C09
    assert run_once(app)['executed'] == 0


def test_local_schedule_loop_retries_errors_and_stops(app, client, tmp_path, monkeypatch, caplog):
    import threading
    from fastapi.testclient import TestClient
    import localFixedYiyiSchedule as scheduler
    install = scheduler.install
    monkeypatch.setattr(scheduler, 'install', lambda application: install(application, interval=0.01))
    setup_bridge(app, client, tmp_path)
    calls = []
    recovered = threading.Event()
    def tick(_):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError('isolated loop failure')
        if len(calls) >= 3:
            recovered.set()
        return {'executed': 0, 'blocked': 0}
    monkeypatch.setattr(scheduler, 'run_once', tick)
    with TestClient(app):
        assert recovered.wait(3)
    assert 'fixed_two_schedule_failed' in caplog.text
    total = len(calls)
    threading.Event().wait(0.05)
    assert len(calls) == total


def test_local_schedule_startup_failure_does_not_report_ready(app, client, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import localFixedYiyiSchedule as scheduler
    setup_bridge(app, client, tmp_path)
    def fail(_):
        raise RuntimeError('isolated schedule startup failure')
    monkeypatch.setattr(scheduler, 'run_once', fail)
    with pytest.raises(RuntimeError, match='schedule startup failure'):
        with TestClient(app):
            pytest.fail('Must not report readiness before the scheduler starts')
