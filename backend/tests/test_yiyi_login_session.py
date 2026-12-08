"""The configured channel uses only the current verified administrator session."""
from dataclasses import replace
import json

from fastapi import Depends, Request
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select

from app.errors import DomainError
from app.integrations import Identity, Providers
from app.main import create_app
from app.security import require_permission
from test_publication import clock


@pytest.fixture
def login_yiyi(app, tmp_path, monkeypatch):
    monkeypatch.delenv("FIRE_YIYI_TOKEN", raising=False)
    config = tmp_path / "login-yiyi.json"
    config.write_text(json.dumps({"origin": "https://grayscale.wygzc.cn", "organization": None, "bindings": []}), encoding="utf-8")

    class LoginIdentity:
        tokens = {"private-login-a1": ("actor-a", "unit-a"), "private-login-a2": ("actor-a", "unit-a"),
                  "private-login-b": ("actor-b", "unit-b")}

        def verify_session(self, token):
            pair = self.tokens.get(token)
            if not pair:
                raise DomainError(401, "login_required", "登录已过期")
            return self.current_identity(*pair)

        def current_identity(self, subject, organization):
            return Identity(subject, organization, frozenset({"fire.content.edit", "fire.content.send"}), "p1", "csrf-test")

    identities = LoginIdentity()
    application = create_app(replace(app.state.settings, yiyi_config_file=str(config)), Providers(identity=identities))
    requests = []

    def receive(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"id": "fixture-content"}})

    @application.get("/api/fire/admin/v1/test-yiyi-current-login")
    def probe(request: Request, identity=Depends(require_permission("fire.content.send"))):
        from app.yiyi_fixed import request_yiyi
        provider = request_yiyi(request, identity)
        result = provider.client.read_content("fixture-content")
        return {"organization": provider.organization, "contentId": result["id"],
                "credentialContext": provider.client.credential_fingerprint}

    try:
        yield application, identities, requests, httpx.MockTransport(receive), config
    finally:
        application.state.database.dispose()


def test_yiyi_without_environment_token_uses_verified_cookie_not_untrusted_header(login_yiyi):
    application, _, requests, transport, _ = login_yiyi
    with TestClient(application) as browser:
        browser.cookies.set("fire_session", "private-login-a1")
        capability = browser.get("/api/fire/admin/v1/manual-yiyi/capabilities", headers={"token": "private-unverified-header"})
        assert capability.status_code == 200 and capability.json()["data"]["available"] is True, capability.text
        application.state.providers.manual_yiyi._transport = transport
        response = browser.get("/api/fire/admin/v1/test-yiyi-current-login", headers={"token": "private-unverified-header"})
    assert response.status_code == 200 and response.json()["organization"] == "unit-a"
    assert len(requests) == 1 and requests[0].headers["token"] == "private-login-a1"
    assert str(requests[0].url) == "https://grayscale.wygzc.cn/v1/api/fire/content/fixture-content"
    assert "private" not in capability.text + response.text


def test_yiyi_uses_new_login_token_on_next_request_without_restarting(login_yiyi):
    application, _, requests, transport, _ = login_yiyi
    application.state.providers.manual_yiyi._transport = transport
    with TestClient(application) as browser:
        browser.cookies.set("fire_session", "private-login-a1")
        first = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
        assert first.status_code == 200, first.text
        browser.cookies.set("fire_session", "private-login-a2")
        second = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
        assert second.status_code == 200, second.text
    assert [request.headers["token"] for request in requests] == ["private-login-a1", "private-login-a2"]
    assert first.json()["credentialContext"] == second.json()["credentialContext"]


def test_expired_login_does_not_call_yiyi_or_reuse_previous_credential(login_yiyi):
    application, _, requests, transport, _ = login_yiyi
    application.state.providers.manual_yiyi._transport = transport
    with TestClient(application) as browser:
        browser.cookies.set("fire_session", "private-login-a1")
        first = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
        assert first.status_code == 200, first.text
        browser.cookies.set("fire_session", "private-expired-login")
        denied = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
    assert denied.status_code == 401 and len(requests) == 1
    assert "private" not in denied.text


def test_concurrent_administrators_do_not_share_tokens_or_organizations(login_yiyi):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    application, _, requests, _, _ = login_yiyi
    barrier = Barrier(2)

    def receive(request):
        barrier.wait(timeout=10)
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"id": "fixture-content"}})

    application.state.providers.manual_yiyi._transport = httpx.MockTransport(receive)

    def read(token):
        with TestClient(application) as browser:
            return browser.get("/api/fire/admin/v1/test-yiyi-current-login", headers={"Authorization": "Bearer " + token})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(read, ["private-login-a1", "private-login-b"]))
    assert [response.status_code for response in responses] == [200, 200]
    assert [response.json()["organization"] for response in responses] == ["unit-a", "unit-b"]
    assert responses[0].json()["credentialContext"] != responses[1].json()["credentialContext"]
    assert sorted(request.headers["token"] for request in requests) == ["private-login-a1", "private-login-b"]


def test_configured_unit_and_live_identity_change_block_forwarding(login_yiyi, monkeypatch):
    application, identities, requests, transport, _ = login_yiyi
    application.state.providers.manual_yiyi._transport = transport
    original_verify = identities.verify_session
    monkeypatch.setattr(identities, "verify_session", lambda token: replace(original_verify(token), organization="another-unit"))
    monkeypatch.setattr(identities, "current_identity", lambda subject, organization: Identity(subject, "unit-a", frozenset({"fire.content.send"}), "p1", "csrf-test"))
    with TestClient(application) as browser:
        browser.cookies.set("fire_session", "private-login-a1")
        response = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
    assert response.status_code == 403 and not requests


def test_session_token_is_redacted_from_upstream_errors_and_request_logs(login_yiyi):
    application, _, _, _, _ = login_yiyi
    application.state.providers.manual_yiyi._transport = httpx.MockTransport(lambda request: httpx.Response(401,
        json={"code": 401, "msg": "denied " + request.headers["token"]}))
    with TestClient(application) as browser:
        browser.cookies.set("fire_session", "private-login-a1")
        response = browser.get("/api/fire/admin/v1/test-yiyi-current-login")
    assert response.status_code == 502
    assert "private-login" not in response.text
    assert "private-login" not in application.state.request_log.path.read_text(encoding="utf-8")


@pytest.mark.parametrize("publication_mode", ["immediate", "scheduled"])
def test_actual_preview_confirm_and_query_use_current_login_without_resending(app, client, article, tmp_path, monkeypatch, clock, publication_mode):
    from app import models as m
    from app.yiyi_content import content_fingerprint
    from app.yiyi_fixed import configured_yiyi
    from conftest import publish
    from test_yiyi_configured import preview, confirm

    app.state.test_identity.permissions.add("fire.content.send")
    original_verify = app.state.test_identity.verify_session

    def verify(token):
        if token not in {"test-session", "renewed-session", "latest-session"}:
            raise DomainError(401, "login_required", "登录已过期")
        return original_verify("test-session")

    monkeypatch.setattr(app.state.test_identity, "verify_session", verify)
    if publication_mode == "immediate":
        formal = publish(client, article).json()["data"]
    else:
        from test_publication import schedule
        schedule(client, article, clock)
        clock["time"] += 180
        restarted = create_app(app.state.settings, app.state.providers)
        try:
            with TestClient(restarted):
                from test_publication_lifecycle import wait_for_publication
                wait_for_publication(restarted.state.database, article["id"])
                formal = client.get("/api/fire/admin/v1/articles/" + article["id"]).json()["data"]
                assert formal["status"] == "published"
                with restarted.state.database() as db:
                    assert db.scalar(select(m.Dispatch.id)) is None
        finally:
            restarted.state.database.dispose()
    with app.state.database() as db:
        item = db.get(m.Article, formal["id"])
        version = db.get(m.ArticleRevision, (item.id, item.published_revision))
        binding = {"organization": "org-a", "localArticleId": item.id, "publishedRevision": item.published_revision,
            "publicationVersion": item.publication_version, "contentSha256": content_fingerprint(version.title, version.summary, version.content),
            "contentId": "cnt_verified", "articleRevision": 7}
    config = tmp_path / "current-login-yiyi.json"
    config.write_text(json.dumps({"origin": "https://grayscale.wygzc.cn", "organization": "org-a", "bindings": [binding]}), encoding="utf-8")
    app.state.providers.manual_yiyi = configured_yiyi(replace(app.state.settings, yiyi_config_file=str(config)))
    requests = []
    task = {"taskId": "remote-task", "contentId": "cnt_verified", "articleRevision": 7, "status": "done",
        "audienceCount": 1, "notifyAccounts": ["fixture-recipient"], "notifyOk": ["fixture-recipient"], "notifyFail": []}

    def receive(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"list": [task], "total": 1} if request.method == "GET" else task})

    app.state.providers.manual_yiyi._transport = httpx.MockTransport(receive)
    prepared = preview(client, formal)
    assert prepared.status_code == 200, prepared.text
    assert not requests
    preview_id = prepared.json()["data"]["id"]
    client.cookies.set("fire_session", "renewed-session")
    confirmed = confirm(client, preview_id)
    assert confirmed.status_code == 200 and confirmed.json()["data"]["status"] == "accepted", confirmed.text
    client.cookies.set("fire_session", "latest-session")
    refreshed = client.post("/api/fire/admin/v1/manual-yiyi/tasks/" + confirmed.json()["data"]["id"] + "/refresh", json={})
    assert refreshed.status_code == 200 and refreshed.json()["data"]["status"] == "accepted", refreshed.text
    assert confirm(client, preview_id).status_code == 200
    assert [(request.method, request.headers["token"]) for request in requests] == [("POST", "renewed-session"), ("GET", "latest-session")]
