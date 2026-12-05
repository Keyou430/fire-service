import json
from pathlib import Path
from fastapi.testclient import TestClient

API = '/api/fire/admin/v1'


def records(app):
    return [json.loads(line) for line in app.state.request_log.path.read_text(encoding='utf-8').splitlines()]


def test_requests_share_response_id_and_never_log_inputs(client, app):
    response = client.post(API+'/articles?ticket=secret-query', headers={'Authorization':'Bearer secret-bearer','Cookie':'fire_session=test-session','X-Request-Id':'untrusted-id'},
                           json={'title':'secret-title', 'content':'<p>secret-body</p>'})
    assert response.status_code == 200
    entry = records(app)[-1]
    assert entry['requestId'] == response.headers['X-Request-Id'] and entry['requestId'] != 'untrusted-id'
    assert entry['route'] == API+'/articles' and entry['method'] == 'POST'
    assert entry['status'] == 200 and entry['level'] == 'info' and entry['durationMs'] >= 0
    text = app.state.request_log.path.read_text(encoding='utf-8')
    assert all(secret not in text for secret in ['secret-query','secret-bearer','secret-title','secret-body','test-session','csrf-test'])


def test_failure_has_safe_id_error_key_and_no_raw_body(client, app):
    response = client.post(API+'/articles', json={'title':' ', 'content':'secret-submitted-body'})
    assert response.status_code == 422
    entry = records(app)[-1]
    assert entry['requestId'] == response.json()['requestId']
    assert entry['errorKey'] == 'validation_failed' and entry['level'] == 'warn'
    assert 'secret-submitted-body' not in app.state.request_log.path.read_text(encoding='utf-8')


def test_client_reference_only_correlates_draft_writes(client, app):
    client_id = '1a' * 16
    headers = {'X-Client-Request-Id': client_id, 'X-Request-Id': client_id}
    result = client.post(API+'/articles', headers=headers, json={'title': '草稿', 'content': '<p>正文</p>'})
    entry = records(app)[-1]
    assert entry['clientRequestId'] == client_id
    assert entry['requestId'] == result.headers['X-Request-Id'] != client_id
    item = result.json()['data']
    for suffix in ['', '/links']:
        client.put(API+'/articles/'+item['id']+suffix, headers=headers, json={})
        assert records(app)[-1]['clientRequestId'] == client_id
    client.get(API+'/articles', headers=headers)
    assert 'clientRequestId' not in records(app)[-1]
    client.post(API+'/articles', headers={'X-Client-Request-Id': 'private-input'}, json={})
    assert 'clientRequestId' not in records(app)[-1]
    assert 'private-input' not in app.state.request_log.path.read_text(encoding='utf-8')


def test_unexpected_failure_is_generic_without_exception_or_route_secret(client, app):
    @app.get('/api/fire/testing/{credential}')
    def fail(credential: str):
        raise RuntimeError('secret-exception-and-sql')
    response = client.get('/api/fire/testing/secret-path?token=secret-query')
    assert response.status_code == 500
    assert 'secret-' not in response.text
    entry = records(app)[-1]
    assert entry['level'] == 'error' and entry['errorKey'] == 'internal_error'
    assert entry['route'] == '/api/fire/testing/{credential}'
    assert all(value not in json.dumps(entry) for value in ['secret-path','secret-query','secret-exception'])


def test_health_and_static_do_not_create_request_log(client, app):
    client.get('/healthz'); client.get('/readyz'); client.get('/admin/')
    assert not app.state.request_log.path.exists()


def test_log_write_failure_does_not_fail_business(client, app, monkeypatch):
    def deny(*args, **kwargs):
        raise PermissionError('not-writable')
    monkeypatch.setattr(Path, 'mkdir', deny)
    assert client.get(API+'/session').status_code == 200


def test_log_rotation_is_bounded(client, app):
    app.state.request_log.handler.maxBytes = 400
    app.state.request_log.handler.backupCount = 2
    for _ in range(20):
        assert client.get(API+'/session').status_code == 200
    files = list(app.state.request_log.path.parent.glob('requests.jsonl*'))
    assert len(files) == 3
    for file in files:
        assert file.stat().st_size < 800
        for line in file.read_text(encoding='utf-8').splitlines():
            assert json.loads(line)['event'] == 'http.request'


def test_yiyi_http_error_retains_safe_code_stage_and_correlation_in_response_and_log(client, app):
    from app.yiyi_diagnostics import diagnostic, YiyiRequestError
    @app.get('/api/fire/testing-yiyi-diagnostic')
    def fail():
        raise YiyiRequestError("yiyi_upstream_error", "上游失败", diagnostic("yiyi_business_error", stage="save_draft",
            http_status=200,business_code=500,upstream_message="视频转存失败 token=private-token",request_id="upstream-trace-1",
            secrets=("private-token",)))
    response=client.get('/api/fire/testing-yiyi-diagnostic')
    assert response.status_code==502
    evidence=response.json()["diagnostic"]
    assert evidence["businessCode"]==500 and evidence["stage"]=="save_draft"
    assert evidence["upstreamRequestId"]=="upstream-trace-1"
    entry=records(app)[-1]
    assert entry["requestId"]==response.json()["requestId"]
    assert entry["upstreamError"]["code"]=="yiyi_business_error"
    assert "private-token" not in response.text and "private-token" not in json.dumps(entry)
    assert "upstreamMessage" not in entry["upstreamError"]
