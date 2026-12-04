import json

import httpx
import pytest

from app.errors import DomainError
from app.yiyi_upstream import YiyiUpstreamClient


def test_request_contracts(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    requests = []
    client_options = []
    original_client = httpx.Client

    def capture_client(*args, **kwargs):
        client_options.append(kwargs)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", capture_client)

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"revision": 3}})

    client = YiyiUpstreamClient("https://example.test:8443", "secret", httpx.MockTransport(handler))
    assert client.save_draft("a b?中", draft_revision=1, title="t", summary="s", body_html="<p>x</p>",
                             fixed_promo=True) == {"revision": 3}
    client.publish("a b?中", draft_revision=2)
    client.send("a b?中", article_revision=3, idempotency_key="key")
    assert len(client_options) == 3
    assert all(options["trust_env"] is False for options in client_options)
    expected = [
        ("PUT", "draft", {"draftRevision": 1, "title": "t", "summary": "s", "coverUrl": "",
                          "bodyHtml": "<p>x</p>", "linkUrl": "", "images": [], "fixedPromo": True}),
        ("POST", "publish", {"draftRevision": 2, "confirm": True}),
        ("POST", "send", {"articleRevision": 3, "sendMode": "immediate", "channel": "yiyi", "idempotencyKey": "key"}),
    ]
    for request, (method, action, body) in zip(requests, expected, strict=True):
        assert request.method == method
        assert request.url.raw_path == f"/v1/api/fire/content/a%20b%3F%E4%B8%AD/{action}".encode()
        assert request.headers["token"] == "secret"
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == body
        assert request.extensions["timeout"]["read"] == (120 if method == "PUT" else 20)


def test_deduped_response_is_unchanged():
    data = {"taskId": "task", "deduped": True, "status": "done"}
    client = YiyiUpstreamClient("https://example.test", "token", httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 200, "data": data})))
    assert client.send("id", article_revision=1, idempotency_key="key") == data


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={"code": 500, "msg": "secret body", "data": None}),
    httpx.Response(200, json={"code": 200}),
    httpx.Response(200, json={"code": 200, "data": []}),
    httpx.Response(200, content=b"secret body"),
    httpx.Response(302, headers={"location": "https://other.test"}, content=b"secret body"),
    httpx.Response(500, content=b"secret body"),
])
def test_upstream_failures_are_generic(response):
    calls = []
    def handler(request):
        calls.append(request)
        return response
    client = YiyiUpstreamClient("https://example.test", "secret-token", httpx.MockTransport(handler))
    with pytest.raises(DomainError) as exc:
        client.send("id", article_revision=1, idempotency_key="secret-key")
    assert len(calls) == 1
    assert all(secret not in str(exc.value) for secret in ("secret-token", "secret-key", "secret body"))


def test_timeout_is_not_retried_or_exposed():
    calls = []
    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("secret-token secret-key secret body", request=request)
    client = YiyiUpstreamClient("https://example.test", "secret-token", httpx.MockTransport(handler))
    with pytest.raises(DomainError) as exc:
        client.send("id", article_revision=1, idempotency_key="secret-key")
    assert len(calls) == 1
    assert "secret" not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.mark.parametrize("origin", ["http://example.test", "https://example.test/", "https://example.test/path",
                                    "https://example.test?", "https://example.test#", "https://u:p@example.test",
                                    "https://example.test:99999", "https://", "https://example.test\n"])
def test_invalid_origin(origin):
    with pytest.raises(ValueError):
        YiyiUpstreamClient(origin, "token")


@pytest.mark.parametrize("token", ["", " ", "secret\r", "secret\n", "secret\x00", "secret\x1f", "secret\x7f", None])
def test_invalid_token(token):
    with pytest.raises(ValueError):
        YiyiUpstreamClient("https://example.test", token)


@pytest.mark.parametrize("content_id", ["", " ", "a/b", "a\\b", ".", "..", "a\x00b", "a\x1fb", "a\x7fb", "x" * 129, None])
def test_invalid_content_id(content_id):
    client = YiyiUpstreamClient("https://example.test", "token", httpx.MockTransport(lambda r: pytest.fail("unexpected request")))
    with pytest.raises(ValueError):
        client.publish(content_id, draft_revision=1)


@pytest.mark.parametrize("revision", [True, False, 0, -1, "1", 1.0, None])
def test_invalid_revisions(revision):
    client = YiyiUpstreamClient("https://example.test", "token")
    with pytest.raises(ValueError):
        client.save_draft("id", draft_revision=revision, title="t", summary="s", body_html="b")
    with pytest.raises(ValueError):
        client.publish("id", draft_revision=revision)
    with pytest.raises(ValueError):
        client.send("id", article_revision=revision, idempotency_key="key")


@pytest.mark.parametrize("key", ["", " ", "x" * 129, None])
def test_invalid_key(key):
    client = YiyiUpstreamClient("https://example.test", "token")
    with pytest.raises(ValueError):
        client.send("id", article_revision=1, idempotency_key=key)



@pytest.mark.parametrize('change', [
    {'link_url': 'https://example.test/article'}, {'cover_url': 'https://example.test/cover.png'},
    {'images': ['https://example.test/one.png']},
    {'body_html': '<img src="https://example.test/one.png"><img src="https://example.test/one.png">'},
    {'body_html': '<img src="https://example.test/one.png"><video src="https://example.test/one.mp4"></video>'},
    {'body_html': '<video><source src="https://example.test/a.mp4"><source src="https://example.test/b.mp4"></video>'},
])
def test_save_blocks_extra_message_parts_before_network(change):
    client = YiyiUpstreamClient('https://example.test', 'token', httpx.MockTransport(lambda r: pytest.fail('unexpected request')))
    with pytest.raises(DomainError):
        client.save_draft('id', draft_revision=1, title='标题', summary='摘要', **{'body_html': '<p>正文</p>', **change})


def test_create_and_read_use_verified_content_endpoints_without_send():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"id": "cnt_created", "draftRevision": 3}})
    client = YiyiUpstreamClient("https://example.test", "private-token", httpx.MockTransport(handler))
    assert client.create_draft(title="新内容", fixed_promo=True)["id"] == "cnt_created"
    client.read_content("cnt_created")
    assert len(calls) == 2
    assert calls[0].method == "POST" and calls[0].url.path == "/v1/api/fire/content/draft"
    assert json.loads(calls[0].content) == {"title": "新内容", "fixedPromo": True}
    assert calls[1].method == "GET" and calls[1].url.path == "/v1/api/fire/content/cnt_created"
    assert not calls[1].content


def test_explicit_authentication_rejection_is_distinct_from_unknown_timeout():
    from app.yiyi_upstream import YiyiRejected
    client = YiyiUpstreamClient("https://example.test", "private-token", httpx.MockTransport(
        lambda request: httpx.Response(401, json={"code": 401, "msg": "private details"})))
    with pytest.raises(YiyiRejected) as error:
        client.create_draft(title="新内容")
    assert "private" not in str(error.value)


def test_draft_upload_has_longer_write_and_read_deadlines_without_changing_send():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"id": "content", "draftRevision": 2}})
    client = YiyiUpstreamClient("https://example.test", "private-token", httpx.MockTransport(handler))
    client.create_draft(title="标题")
    client.read_content("content")
    client.save_draft("content", draft_revision=1, title="标题", summary="摘要",
                      body_html='<p>正文</p><video controls src="data:video/mp4;base64,QQ=="></video>')
    client.publish("content", draft_revision=2)
    client.send("content", article_revision=1, idempotency_key="one-send-only")
    assert len(calls) == 5
    for index, request in enumerate(calls):
        expected = {"connect": 20, "read": 120, "write": 120, "pool": 20} if index == 2 else {"connect": 20, "read": 20, "write": 20, "pool": 20}
        assert request.extensions["timeout"] == expected


@pytest.mark.parametrize("timeout_type", [httpx.WriteTimeout, httpx.ReadTimeout])
def test_draft_upload_timeout_is_clear_sanitized_and_never_retried(timeout_type):
    calls = []
    def handler(request):
        calls.append(request)
        raise timeout_type("private-token private-body", request=request)
    client = YiyiUpstreamClient("https://example.test", "private-token", httpx.MockTransport(handler))
    with pytest.raises(DomainError) as error:
        client.save_draft("content", draft_revision=1, title="标题", summary="摘要", body_html="<p>正文</p>")
    assert error.value.key == "yiyi_draft_upload_timeout"
    assert "未发送通知" in str(error.value)
    assert "private" not in str(error.value)
    assert error.value.__suppress_context__
    assert len(calls) == 1


@pytest.mark.parametrize("status,code,expected", [(401,401,"yiyi_auth_rejected"),(403,403,"yiyi_permission_rejected"),
    (200,500,"yiyi_business_error"),(500,None,"yiyi_http_error")])
def test_error_preserves_sanitized_protocol_evidence(status, code, expected):
    response = httpx.Response(status, json={"code":code,"msg":"视频链接无效 token=private-token https://media.test/a?sign=private-sign"},
                              headers={"x-request-id":"upstream-request-123"})
    client = YiyiUpstreamClient("https://example.test", "private-token", httpx.MockTransport(lambda request:response))
    with pytest.raises(DomainError) as error:
        client.send("id",article_revision=1,idempotency_key="one-key")
    diagnostic = error.value.diagnostic
    assert diagnostic["code"] == expected and diagnostic["stage"] == "send"
    assert diagnostic["httpStatus"] == status and diagnostic["businessCode"] == code
    assert diagnostic["upstreamRequestId"] == "upstream-request-123"
    assert "视频链接无效" in diagnostic["upstreamMessage"]
    assert "private" not in json.dumps(diagnostic) and "https://" not in json.dumps(diagnostic)


def test_documented_task_lookup_is_paginated_get_and_does_not_send_or_leak_credentials():
    calls=[]
    def handler(request):
        calls.append(request)
        page=int(request.url.params["page"])
        rows=[{"taskId":"other-"+str(n)} for n in range(100)] if page==1 else [{"taskId":"wanted","contentId":"cnt_one","articleRevision":1,"status":"failed"}]
        return httpx.Response(200,json={"code":200,"data":{"total":101,"list":rows}})
    client=YiyiUpstreamClient("https://example.test","private-token",httpx.MockTransport(handler))
    assert client.find_task("cnt_one","wanted")["taskId"] == "wanted"
    assert len(calls)==2
    for request in calls:
        assert request.method=="GET" and request.url.path=="/v1/api/fire/content/send/tasks"
        assert request.url.params["contentId"]=="cnt_one" and request.url.params["status"]=="all"
        assert request.headers["token"]=="private-token" and request.content==b""
        assert "private-token" not in str(request.url)
