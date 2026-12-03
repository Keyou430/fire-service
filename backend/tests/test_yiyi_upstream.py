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
        assert request.extensions["timeout"]["read"] == 20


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
