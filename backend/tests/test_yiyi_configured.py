"""Latest documented protocol only; all delivery is fake/in-process."""
from dataclasses import replace
from io import BytesIO
import json
import pytest
from PIL import Image
from sqlalchemy import select, func
from app import models as m, media
from app.errors import DomainError
from app.integrations import Identity
from app.yiyi_fixed import ConfiguredYiyi, PublishedBinding, configured_yiyi
from app.yiyi_content import validate_notification, notification_text, content_fingerprint, export_draft
from app.yiyi_configured_service import receipt
from conftest import publish

API = "/api/fire/admin/v1"


class Channel:
    origin = "https://example.test"
    credential_fingerprint = "isolated-test-credential-context"

    def __init__(self):
        self.calls = []
        self.response = {"taskId": "remote-task", "status": "done", "audienceCount": 2,
            "notifyAccounts": ["account-a", "account-b"], "notifyOk": ["account-a", "account-b"], "notifyFail": []}

    def send(self, content_id, *, article_revision, idempotency_key):
        self.calls.append((content_id, article_revision, idempotency_key))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


@pytest.fixture
def connected(app, client, notification_article):
    app.state.test_identity.permissions.add("fire.content.send")
    formal = publish(client, notification_article).json()["data"]
    with app.state.database() as db:
        item = db.get(m.Article, formal["id"])
        version = db.get(m.ArticleRevision, (item.id, item.published_revision))
        binding = {"organization": "org-a", "localArticleId": item.id, "publishedRevision": item.published_revision,
            "publicationVersion": item.publication_version, "contentSha256": content_fingerprint(version.title, version.summary, version.content),
            "contentId": "cnt_verified", "articleRevision": 7}
    channel = Channel()
    provider = ConfiguredYiyi(channel, "org-a", [binding])
    app.state.providers.manual_yiyi = provider
    return formal, channel, provider


def preview(client, formal, **changes):
    return client.post(API + f"/articles/{formal['id']}/yiyi/previews", json={"publishedRevision": formal["publishedRevision"],
        "publicationVersion": formal["publicationVersion"], "scope": "configured", **changes})


def confirm(client, preview_id, key="one-confirmation-0001"):
    return client.post(API + f"/manual-yiyi/previews/{preview_id}/confirm", json={"requestKey": key, "confirm": True})


def test_configured_preview_has_no_fake_recipients_or_delivery(client, connected):
    formal, channel, _ = connected
    cap = client.get(API + "/manual-yiyi/capabilities").json()["data"]
    assert cap["recipientPolicy"] == "configured" and cap["immediateOnly"] and cap["available"]
    value = preview(client, formal).json()["data"]
    assert value["scope"] == "configured" and value["totalCount"] is None and value["eligibleCount"] is None
    assert value["textCodePoints"] > 0 and channel.calls == []
    assert client.get(API + "/manual-yiyi/members").status_code == 422


@pytest.mark.parametrize("change", [{"scope": "all"}, {"scope": "selected", "memberIds": ["x"]},
    {"memberIds": ["x"]}, {"scheduledAt": "2099-01-01T10:00:00+08:00"}, {"audienceKey": "all"}])
def test_unsupported_scope_schedule_or_fields_fail_without_delivery(client, connected, change):
    formal, channel, _ = connected
    assert preview(client, formal, **change).status_code == 422
    assert not channel.calls


def test_confirm_is_durable_idempotent_and_uses_upstream_revision_not_local_revision(app, client, connected):
    formal, channel, _ = connected
    first = preview(client, formal).json()["data"]
    a = confirm(client, first["id"]).json()["data"]
    b = confirm(client, first["id"]).json()["data"]
    other = preview(client, formal).json()["data"]
    c = confirm(client, other["id"], "other-confirmation-0002").json()["data"]
    assert a["id"] == b["id"] and c["id"] != a["id"]
    assert a["status"] == "accepted" and a["notifyFail"] == [] and a["notifyOk"] == ["account-a", "account-b"]
    assert channel.calls == [("cnt_verified", 7, a["id"]), ("cnt_verified", 7, c["id"])]
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.DeliveryAttempt)) == 2
    client.post(API + f"/manual-yiyi/tasks/{a['id']}/refresh", json={})
    assert len(channel.calls) == 2


def test_timeout_stays_unknown_and_refresh_is_local_only(client, connected):
    formal, channel, _ = connected
    channel.response = TimeoutError("TOKEN_MUST_NOT_LEAK")
    p = preview(client, formal).json()["data"]
    a = confirm(client, p["id"]).json()["data"]
    assert a["status"] == "unknown" and a["totalCount"] is None and a["deliveryMayBePartial"]
    assert "TOKEN_MUST_NOT_LEAK" not in json.dumps(a)
    for _ in range(2):
        assert client.post(API + f"/manual-yiyi/tasks/{a['id']}/refresh", json={}).json()["data"]["status"] == "unknown"
        confirm(client, p["id"])
    other = preview(client, formal).json()["data"]
    assert confirm(client, other["id"], "different-key-after-timeout").json()["data"]["id"] == a["id"]
    assert len(channel.calls) == 1


def test_binding_or_permission_changes_block_before_send(app, client, connected):
    formal, channel, provider = connected
    p = preview(client, formal).json()["data"]
    provider.bindings[0].articleRevision = 8
    assert confirm(client, p["id"]).status_code == 409 and not channel.calls
    provider.bindings = []
    assert preview(client, formal).status_code == 409
    app.state.test_identity.permissions.discard("fire.content.send")
    assert preview(client, formal).status_code == 403 and not channel.calls


@pytest.mark.parametrize("body,status", [
    ({"status": "done", "notifyOk": ["account-a"], "notifyFail": ["account-b"]}, "partial"),
    ({"status": "failed", "notifyOk": [], "notifyFail": ["account-a", "account-b"]}, "failed"),
    ({"status": "done", "notifyOk": [], "notifyFail": ["account-a", "account-b"]}, "unknown"),
    ({"status": "done", "notifyOk": ["account-a", "account-a"], "notifyFail": []}, "unknown"),
    ({"status": "done", "audienceCount": 3}, "unknown"),
])
def test_receipts_require_complete_consistent_account_arrays(body, status):
    raw = Channel().response | body
    value = receipt(raw)
    assert value["status"] == status and value["deliveryMayBePartial"]


def test_dedup_minimal_receipt_is_not_falsely_complete():
    value = receipt({"taskId": "original", "status": "done", "deduped": True})
    assert value["status"] == "unknown" and value["providerTaskId"] == "original"
    assert value["notifyOk"] is None


def test_unicode_count_includes_labels_and_never_splits():
    prefix = len(notification_text("题", ""))
    assert validate_notification("题", "<p>" + "😀" * (1000 - prefix) + "</p>") == 1000
    with pytest.raises(DomainError):
        validate_notification("题", "<p>" + "😀" * (1001 - prefix) + "</p>")
    assert notification_text("题", "<p>甲&amp;乙</p><img src='x'><video src='v'></video><p>丙</p>") == "《题》\n正文：\n甲&乙\n丙"


def test_publish_rejects_long_notification_but_keeps_draft(app, client):
    created = client.post(API + "/articles", json={"title": "题", "content": "<p>" + "长" * 1000 + "</p>"}).json()["data"]
    response = publish(client, created)
    assert response.status_code == 422 and response.json()["errorKey"] == "yiyi_text_too_long"
    assert client.get(API + "/articles/" + created["id"]).json()["data"]["status"] == "draft"


def test_export_uses_full_owned_media_as_data_urls(app):
    identity = Identity("tester", "org-a", frozenset(), "p1", "csrf")
    output = BytesIO()
    Image.new("RGB", (2, 2), "red").save(output, "PNG")
    with app.state.database() as db:
        image = media.store(db, app.state.settings, identity, output.getvalue(), "article")
        item = m.ArticleRevision(article_id="a", revision=1, title="完整正文", summary="摘要",
            content=f'<p>正文</p><img src="/api/fire/media/{image.id}">', media_ids="[]", author="tester")
        value = export_draft(db, app.state.settings, identity, item)
        assert value["body_html"].count("data:image/png;base64,") == 1
        assert value["link_url"] == "" and value["cover_url"] == ""
        assert "/api/fire/media/" not in value["body_html"] and value["images"] == ()
        assert value["title"] == "完整正文" and "本机联调" not in value["body_html"]
        original = item.content
        item.content += f'<img src="/api/fire/media/{image.id}">'
        with pytest.raises(DomainError) as exc:
            export_draft(db, app.state.settings, identity, item)
        assert exc.value.key == "article_attachment_limit"
        item.content = original
        foreign = Identity("tester", "other-org", frozenset(), "p1", "csrf")
        with pytest.raises(DomainError):
            export_draft(db, app.state.settings, foreign, item)


def test_private_configuration_is_explicit_and_never_guesses_auth(app, tmp_path, monkeypatch):
    assert not configured_yiyi(app.state.settings).connected
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"origin": "https://upstream.example.invalid", "organization": "org-a",
        "bindings": []}), encoding="utf-8")
    provider = configured_yiyi(replace(app.state.settings, yiyi_config_file=str(config), yiyi_business_token="private-test-token"))
    assert provider.connected and provider.configured_recipients
    from app.config import Settings
    monkeypatch.setenv("FIRE_YIYI_CONFIG_FILE", str(config))
    monkeypatch.setenv("FIRE_YIYI_TOKEN", "environment-test-token")
    assert configured_yiyi(Settings()).connected
    assert "environment-test-token" not in repr(Settings())
    monkeypatch.delenv("FIRE_YIYI_TOKEN")
    assert not configured_yiyi(Settings()).connected
    config.write_text('{"token": "must-not-be-exposed"}', encoding="utf-8")
    missing = configured_yiyi(replace(app.state.settings, yiyi_config_file=str(config), yiyi_business_token="private-test-token"))
    assert not missing.connected and "must-not-be-exposed" not in missing.reason


def test_explicit_existing_article_sync_transfers_full_body_and_uses_returned_versions(app, client, article):
    from app.yiyi_fixed import publish_existing
    formal = publish(client, article).json()["data"]
    class Sync:
        def __init__(self): self.calls = []
        def save_draft(self, key, **data):
            self.calls.append(("save", key, data))
            return {"draftRevision": 8}
        def publish(self, key, **data):
            self.calls.append(("publish", key, data))
            return {"articleRevision": 12}
    channel = Sync()
    identity = Identity("tester", "org-a", frozenset({"fire.content.publish", "fire.content.send"}), "p1", "csrf")
    with app.state.database() as db:
        binding = publish_existing(db, app.state.settings, identity, formal["id"], "cnt_existing", 7, channel)
    assert channel.calls[0][2]["body_html"] == formal["content"]
    assert channel.calls[1] == ("publish", "cnt_existing", {"draft_revision": 8})
    assert binding["articleRevision"] == 12 and binding["localArticleId"] == formal["id"]
    assert len(channel.calls) == 2  # Does NOT call send or an undocumented create API.


def test_concurrent_duplicate_confirmations_only_submit_once(app, client, connected):
    from concurrent.futures import ThreadPoolExecutor
    formal, channel, _ = connected
    p = preview(client, formal).json()["data"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: confirm(client, p["id"]), range(2)))
    assert all(value.status_code == 200 for value in replies)
    assert len({value.json()["data"]["id"] for value in replies}) == 1
    assert len(channel.calls) == 1


def test_send_payload_never_includes_selected_audience_or_article_body(client, connected):
    import httpx
    from app.yiyi_upstream import YiyiUpstreamClient
    formal, _, provider = connected
    requests = []
    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": Channel().response})
    provider.client = YiyiUpstreamClient("https://upstream.example.invalid", "FAKE_JWT", httpx.MockTransport(respond))
    p = preview(client, formal).json()["data"]
    task = confirm(client, p["id"]).json()["data"]
    assert task["status"] == "accepted" and len(requests) == 1
    payload = json.loads(requests[0].content)
    assert payload == {"articleRevision": 7, "sendMode": "immediate", "channel": "yiyi", "idempotencyKey": task["id"]}
    assert requests[0].headers["token"] == "FAKE_JWT"
    assert requests[0].url.path == "/v1/api/fire/content/cnt_verified/send"


def test_old_layout_binding_is_rejected_before_delivery(app, client, connected):
    import hashlib
    formal, channel, provider = connected
    with app.state.database() as db:
        version = db.get(m.ArticleRevision, (formal['id'], formal['publishedRevision']))
        old = {"title": version.title, "summary": version.summary, "bodyHtml": version.content}
    provider.bindings[0].contentSha256 = hashlib.sha256(json.dumps(old, ensure_ascii=False,
        sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    response = preview(client, formal)
    assert response.status_code == 409 and response.json()['errorKey'] == 'yiyi_publication_unbound'
    assert not channel.calls


def test_confirm_rechecks_attachment_limit_before_delivery(app, client, connected):
    formal, channel, _ = connected
    snapshot = preview(client, formal).json()['data']
    with app.state.database.begin() as db:
        version = db.get(m.ArticleRevision, (formal['id'], formal['publishedRevision']))
        version.content += '<img src="/api/fire/media/' + 'a' * 32 + '"><video src="/api/fire/media/' + 'b' * 32 + '"></video>'
    response = confirm(client, snapshot['id'])
    assert response.status_code == 422 and response.json()['errorKey'] == 'article_attachment_limit'
    assert not channel.calls


def test_preview_rejects_historical_multiple_attachments(app, client, connected):
    formal, channel, _ = connected
    with app.state.database.begin() as db:
        version = db.get(m.ArticleRevision, (formal['id'], formal['publishedRevision']))
        node = '<img src="/api/fire/media/' + 'a' * 32 + '">'
        version.content += node * 2
    response = preview(client, formal)
    assert response.status_code == 422 and response.json()['errorKey'] == 'article_attachment_limit'
    assert not channel.calls


def test_failed_receipt_has_explicit_missing_detail_code_and_persists_query_evidence(app, client, connected):
    formal, channel, _ = connected
    channel.response |= {"status": "failed", "notifyOk": [], "notifyFail": ["account-a", "account-b"]}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    assert first["diagnostics"][0]["code"] == "yiyi_delivery_failed_detail_missing"
    assert first["upstreamQueryAvailable"] is True
    queries = []
    def find_task(content_id, task_id):
        queries.append((content_id, task_id))
        return {"taskId": task_id, "contentId": content_id, "articleRevision": 7, "status": "failed",
                "audienceCount": 0, "errorMsg": "邑邑通知失败: 13812345678"}
    channel.find_task = find_task
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert queries == [("cnt_verified", "remote-task")] and len(channel.calls) == 1
    assert value["status"] == "failed" and value["failedCount"] == 2 and value["totalCount"] == 2
    assert value["upstreamStatus"] == "failed" and value["lastQueriedAt"]
    diagnostic = next(d for d in value["diagnostics"] if d["source"] == "query")
    assert diagnostic["code"] == "yiyi_delivery_failed_detail_missing"
    assert "13812345678" not in json.dumps(value)
    assert "邑邑通知失败" in diagnostic["upstreamMessage"]
    persisted = client.get(API + f"/manual-yiyi/tasks/{first['id']}").json()["data"]
    assert persisted["diagnostics"] == value["diagnostics"]
    assert persisted["notifyFail"] == ["account-a", "account-b"]
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.DeliveryAttempt)) == 1


@pytest.mark.parametrize("change", [{"taskId": "other"}, {"contentId": "other"}, {"articleRevision": 8}])
def test_task_query_rejects_cross_task_content_and_revision(client, connected, change):
    formal, channel, _ = connected
    channel.response |= {"status": "failed", "notifyOk": [], "notifyFail": ["account-a", "account-b"]}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: {"taskId": "remote-task", "contentId": "cnt_verified", "articleRevision": 7,
                                     "status": "done", **change}
    result = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert result["status"] == "failed" and result["acceptedCount"] == 0 and result["failedCount"] == 2
    assert any(d["code"] == "yiyi_query_mismatch" for d in result["diagnostics"])
    assert len(channel.calls) == 1


def test_task_query_without_complete_receipt_cannot_turn_unknown_into_success(client, connected):
    formal, channel, _ = connected
    channel.response = {"taskId": "remote-task", "status": "done", "deduped": True}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: {"taskId": "remote-task", "contentId": "cnt_verified", "articleRevision": 7,
                                     "status": "done", "audienceCount": 2}
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "unknown" and value["notifyOk"] is None and value["upstreamStatus"] == "done"
    assert any(d["code"] == "yiyi_receipt_incomplete" for d in value["diagnostics"])
    assert len(channel.calls) == 1


def test_query_failure_preserves_original_failure_and_never_resends(client, connected):
    from app.yiyi_diagnostics import diagnostic, YiyiRequestError
    formal, channel, _ = connected
    channel.response |= {"status": "failed", "notifyOk": [], "notifyFail": ["account-a", "account-b"]}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    def fail(*args):
        raise YiyiRequestError("yiyi_upstream_error", "查询失败", diagnostic("yiyi_read_timeout", source="query", stage="query"))
    channel.find_task = fail
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "failed" and value["failedCount"] == 2
    assert any(d["code"] == "yiyi_read_timeout" and d["source"] == "query" for d in value["diagnostics"])
    assert len(channel.calls) == 1


def test_send_exception_preserves_safe_error_category_not_exception_text(client, connected):
    from app.yiyi_diagnostics import diagnostic, YiyiRequestError
    formal, channel, _ = connected
    channel.response = YiyiRequestError("yiyi_upstream_error", "请求失败", diagnostic("yiyi_connect_error", source="send", stage="send"))
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    assert first["status"] == "unknown" and first["diagnostics"][0]["code"] == "yiyi_connect_error"
    assert first["providerTaskId"] is None
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert any(d["code"] == "yiyi_query_task_id_missing" for d in value["diagnostics"])
    assert len(channel.calls) == 1


def test_refresh_cannot_erase_previously_confirmed_successful_accounts(client, connected):
    formal, channel, _ = connected
    channel.response |= {"status":"done", "notifyOk":["account-a"], "notifyFail":["account-b"]}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: {"taskId":"remote-task", "contentId":"cnt_verified", "articleRevision":7,
        "status":"failed", "audienceCount":2, "notifyAccounts":["account-a","account-b"], "notifyOk":[], "notifyFail":["account-a","account-b"]}
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "partial" and value["notifyOk"] == ["account-a"]
    assert any(d["code"]=="yiyi_query_mismatch" for d in value["diagnostics"])
    assert len(channel.calls)==1


def test_refresh_complete_matching_receipt_can_resolve_unknown_without_resend(client, connected):
    formal, channel, _ = connected
    channel.response = {"taskId":"remote-task", "status":"done", "deduped":True}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: Channel().response | {"contentId":"cnt_verified", "articleRevision":7}
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "accepted" and value["acceptedCount"] == 2
    assert value["notifyOk"] == ["account-a","account-b"] and len(channel.calls)==1


def test_query_respects_actor_ownership_before_network(app, client, connected):
    formal, channel, _ = connected
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: pytest.fail("Cross-actor query must not call upstream")
    with app.state.database.begin() as db:
        db.get(m.Dispatch, first["id"]).created_by = "other-actor"
    assert client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).status_code == 404
    assert len(channel.calls)==1


def test_changed_credential_context_blocks_query_before_network(client, connected):
    formal, channel, _ = connected
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.credential_fingerprint = "another-context"
    channel.find_task = lambda *args: pytest.fail("Changed principal must not query the original task")
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"] == "accepted" and value["acceptedCount"] == 2
    assert any(d["code"]=="yiyi_query_credential_changed" for d in value["diagnostics"])
    assert len(channel.calls)==1


def test_conflicting_terminal_partition_cannot_be_rewritten_as_success(client, connected):
    formal, channel, _ = connected
    channel.response |= {"status":"done", "notifyOk":["account-a"], "notifyFail":["account-b"]}
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    channel.find_task = lambda *args: Channel().response | {"contentId":"cnt_verified", "articleRevision":7}
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"]=="partial" and value["notifyOk"]==["account-a"] and value["notifyFail"]==["account-b"]
    assert any(d["code"]=="yiyi_query_mismatch" for d in value["diagnostics"])


def test_query_disabled_provider_keeps_safe_unavailable_reason_without_losing_send_receipt(app, client, connected):
    from app.yiyi_fixed import MissingConfiguredYiyi
    formal, channel, _ = connected
    first = confirm(client, preview(client, formal).json()["data"]["id"]).json()["data"]
    app.state.providers.manual_yiyi = MissingConfiguredYiyi()
    value = client.post(API + f"/manual-yiyi/tasks/{first['id']}/refresh", json={}).json()["data"]
    assert value["status"]=="accepted" and value["acceptedCount"]==2
    assert any(d["code"]=="yiyi_query_unavailable" for d in value["diagnostics"])
    assert len(channel.calls)==1
