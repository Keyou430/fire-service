"""Automatic sync uses fake upstream I/O; no real notification is sent."""
import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import pytest
from sqlalchemy import select, func
from app import models as m
from app.errors import DomainError
from app.yiyi_fixed import ConfiguredYiyi
from app.yiyi_publication import draft_snapshot, published_revision
from conftest import publish, transition
from test_yiyi_configured import preview, confirm

API = "/api/fire/admin/v1"


class Upstream:
    origin = "https://upstream.example.invalid"

    def __init__(self):
        self.calls = []
        self.remote = None
        self.after = lambda action: None

    def create_draft(self, *, title, fixed_promo):
        self.calls.append(("create", title))
        self.remote = {"id": "cnt_auto", "fixedPromo": fixed_promo, "status": "draft",
            "draft": {"draftRevision": 2, "title": title, "summary": "", "bodyHtml": "",
                "bodyText": "", "images": [], "coverUrl": "", "linkUrl": ""}, "published": None}
        self.after("create")
        return {"id": "cnt_auto", "draftRevision": 2}

    def read_content(self, content_id):
        assert content_id == "cnt_auto"
        self.calls.append(("read", content_id))
        self.after("read")
        return copy.deepcopy(self.remote)

    def save_draft(self, content_id, **value):
        assert value["draft_revision"] == self.remote["draft"]["draftRevision"]
        self.calls.append(("save", value["draft_revision"]))
        self.remote["draft"].update(draftRevision=value["draft_revision"] + 3,
            title=value["title"], summary=value["summary"], bodyHtml=re.sub(r'src="data:[^"]*"', 'src="https://media.example.invalid/com/fire/one.png"', value["body_html"]),
            coverUrl=value["cover_url"], linkUrl=value["link_url"], images=list(value["images"]))
        self.remote["fixedPromo"] = value["fixed_promo"]
        self.after("save")
        return {"draftRevision": self.remote["draft"]["draftRevision"]}

    def publish(self, content_id, *, draft_revision):
        assert draft_revision == self.remote["draft"]["draftRevision"]
        self.calls.append(("publish", draft_revision))
        revision = self.remote["published"]["articleRevision"] + 1 if self.remote["published"] else 7
        self.remote["published"] = {key: self.remote["draft"][key] for key in ("title", "summary", "bodyHtml", "coverUrl", "linkUrl")}
        self.remote["published"]["articleRevision"] = revision
        self.remote["status"] = "published"
        self.after("publish")
        return {"articleRevision": revision}

    def send(self, *args, **kwargs):
        self.calls.append(("send", args, kwargs))
        return {"taskId": "remote-task", "status": "done", "audienceCount": 1,
            "notifyAccounts": ["account-a"], "notifyOk": ["account-a"], "notifyFail": []}


@pytest.fixture
def auto(app, client, notification_article):
    app.state.test_identity.permissions.add("fire.content.send")
    formal = publish(client, notification_article).json()["data"]
    upstream = Upstream()
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, "org-a", [])
    return formal, upstream


def actions(upstream):
    return [value[0] for value in upstream.calls]


def test_new_article_syncs_once_then_survives_provider_restart_and_requires_confirmation(app, client, auto):
    formal, upstream = auto
    first = preview(client, formal)
    assert first.status_code == 200, first.text
    assert actions(upstream) == ["create", "read", "save", "read", "publish", "read"]
    with app.state.database() as db:
        value = db.scalar(select(m.YiyiPublication))
        assert value.phase == "verified" and value.content_id == "cnt_auto" and value.article_revision == 7
        assert value.draft_revision == 5 and value.owner == "" and value.lease_until == 0
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, "org-a", [])
    assert preview(client, formal).status_code == 200
    assert actions(upstream).count("create") == 1 and actions(upstream).count("publish") == 1
    value = confirm(client, first.json()["data"]["id"])
    assert value.status_code == 200, value.text
    assert value.json()["data"]["status"] == "accepted"
    assert upstream.calls[-1][2]["article_revision"] == 7
    assert confirm(client, first.json()["data"]["id"]).status_code == 200
    assert actions(upstream).count("send") == 1


def test_republish_reuses_upstream_id_and_invalidates_old_preview(app, client, auto):
    formal, upstream = auto
    old = preview(client, formal).json()["data"]
    draft = transition(client, formal, "withdraw").json()["data"]
    edited = client.put(API + "/articles/" + formal["id"], json={"revision": draft["revision"], "publicationVersion": draft["publicationVersion"],
        "title": "新版消防知识", "summary": "摘要", "content": formal["content"].replace("人离断电", "新版正文")})
    assert edited.status_code == 200, edited.text
    new = publish(client, edited.json()["data"]).json()["data"]
    assert preview(client, new).status_code == 200
    assert actions(upstream).count("create") == 1 and actions(upstream).count("save") == 2
    assert upstream.remote["published"]["articleRevision"] == 8
    assert confirm(client, old["id"]).status_code == 409
    assert "send" not in actions(upstream)


@pytest.mark.parametrize("stage", ["save", "publish"])
def test_lost_write_response_recovers_by_readback_without_repeating_write(app, client, auto, stage):
    formal, upstream = auto
    def after(action):
        if action == stage:
            upstream.after = lambda _: None
            raise TimeoutError("PRIVATE_TOKEN_MUST_NOT_LEAK")
    upstream.after = after
    first = preview(client, formal)
    assert first.status_code == 502 and "PRIVATE_TOKEN" not in first.text
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, "org-a", [])
    second = preview(client, formal)
    assert second.status_code == 200, second.text
    assert actions(upstream).count("create") == actions(upstream).count("save") == actions(upstream).count("publish") == 1
    assert "send" not in actions(upstream)


def test_create_timeout_without_id_is_durable_and_never_creates_again(app, client, auto):
    formal, upstream = auto
    def after(action):
        if action == "create":
            raise TimeoutError("private")
    upstream.after = after
    assert preview(client, formal).status_code == 502
    upstream.after = lambda _: None
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, "org-a", [])
    response = preview(client, formal)
    assert response.status_code == 409 and response.json()["errorKey"] == "yiyi_sync_unknown"
    assert actions(upstream) == ["create"]


def test_concurrent_preview_claim_is_durable_and_does_not_hold_database_write_lock(app, client, auto):
    formal, upstream = auto
    entered, release = Event(), Event()
    def after(action):
        if action == "create":
            entered.set()
            assert release.wait(15)
    upstream.after = after
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(preview, client, formal)
        try:
            assert entered.wait(10)
            second = preview(client, formal)
            assert second.status_code == 409 and second.json()["errorKey"] == "yiyi_sync_busy"
            # 网络期间其他文章仍可写入，不被同步请求占用SQLite写锁。
            assert client.post(API + "/articles", json={"title": "并行文章", "content": "<p>正文</p>"}).status_code == 200
        finally:
            release.set()
        result = first.result(15)
    assert result.status_code == 200, result.text
    assert actions(upstream).count("create") == 1


@pytest.mark.parametrize("change", ["permission", "withdraw", "republish"])
def test_local_or_permission_change_during_create_keeps_id_but_prevents_publish(app, client, auto, change):
    formal, upstream = auto
    def after(action):
        if action == "create":
            if change == "permission":
                app.state.test_identity.permissions.discard("fire.content.publish")
            else:
                with app.state.database.begin() as db:
                    value = db.get(m.Article, formal["id"])
                    if change == "withdraw":
                        value.withdrawn = True
                    else:
                        value.publication_version += 1
    upstream.after = after
    response = preview(client, formal)
    assert response.status_code in {403, 409}, response.text
    with app.state.database() as db:
        row = db.scalar(select(m.YiyiPublication))
        assert row.content_id == "cnt_auto" and row.phase == "created"
    assert actions(upstream) == ["create"]


def test_missing_publish_permission_and_foreign_org_do_no_upstream_writes(app, client, auto):
    formal, upstream = auto
    app.state.test_identity.permissions.discard("fire.content.publish")
    assert preview(client, formal).status_code == 403 and not upstream.calls
    app.state.test_identity.permissions.add("fire.content.publish")
    app.state.providers.manual_yiyi = ConfiguredYiyi(upstream, "another-org", [])
    assert preview(client, formal).status_code == 403 and not upstream.calls


def test_readback_allows_generated_summary_formatting_and_converted_media_but_not_extra_content():
    expected = {"title": "标题", "summary": "", "body_html": '<p>正文</p><img src="data:image/png;base64,YQ==">'}
    remote = {"fixedPromo": False, "status": "published", "draft": {"draftRevision": 5, "title": "标题",
        "summary": "正文", "bodyText": "正文", "bodyHtml": '<p>正文</p>\n  <img src="https://media.example.invalid/image.png">',
        "coverUrl": "", "linkUrl": "", "images": []}}
    snapshot = draft_snapshot(remote, expected, False, 5)
    remote["published"] = {key: snapshot[key] for key in ("title", "summary", "bodyHtml", "coverUrl", "linkUrl")}
    remote["published"]["articleRevision"] = 7
    assert published_revision(remote, snapshot, 7) == 7
    for key, value in [("summary", "无关摘要"), ("images", ["extra"]), ("linkUrl", "https://extra.invalid"),
            ("bodyHtml", '<p>正文</p><video src="https://media.example.invalid/video.mp4"></video>'),
            ("bodyHtml", '<p>错误正文</p><img src="https://media.example.invalid/image.png">')]:
        invalid = copy.deepcopy(remote)
        invalid["draft"][key] = value
        with pytest.raises(DomainError):
            draft_snapshot(invalid, expected, False, 5)
    remote["published"]["bodyHtml"] = '<p>正文</p><img src="https://media.example.invalid/another.png">'
    with pytest.raises(DomainError):
        published_revision(remote, snapshot, 7)


def test_unknown_publish_with_different_readback_is_not_published_again(client, auto):
    formal, upstream = auto
    def after(action):
        if action == "publish":
            upstream.after = lambda _: None
            raise TimeoutError()
    upstream.after = after
    assert preview(client, formal).status_code == 502
    upstream.remote["published"]["title"] = "不同正式版"
    response = preview(client, formal)
    assert response.status_code == 502 and response.json()["errorKey"] == "yiyi_sync_mismatch"
    assert actions(upstream).count("publish") == 1 and "send" not in actions(upstream)


def test_known_auth_rejection_can_retry_after_credentials_are_fixed(client, auto):
    from app.yiyi_upstream import YiyiRejected
    formal, upstream = auto
    original = upstream.create_draft
    def rejected(**kwargs):
        raise YiyiRejected()
    upstream.create_draft = rejected
    response = preview(client, formal)
    assert response.status_code == 502 and response.json()["errorKey"] == "yiyi_upstream_rejected"
    upstream.create_draft = original
    assert preview(client, formal).status_code == 200
    assert actions(upstream).count("create") == 1


def test_verified_mapping_is_in_full_database_backup(app, client, auto, tmp_path):
    from app.backup import full_backup, verify_backup
    import sqlite3
    formal, upstream = auto
    assert preview(client, formal).status_code == 200
    destination = tmp_path.parent / (tmp_path.name + "-backup")
    assert full_backup(app.state.settings, destination)["verified"]
    assert verify_backup(destination)["schema"] == "0009_yiyi_publications"
    with sqlite3.connect(destination / "fire.db") as db:
        assert db.execute("SELECT content_id,phase,article_revision FROM yiyi_publications").fetchone() == ("cnt_auto", "verified", 7)


def test_expired_process_claim_resumes_known_id_without_creating_again(app, client, auto):
    formal, upstream = auto
    def after(action):
        if action == "save":
            upstream.after = lambda _: None
            raise TimeoutError()
    upstream.after = after
    assert preview(client, formal).status_code == 502
    with app.state.database.begin() as db:
        row = db.scalar(select(m.YiyiPublication))
        row.owner, row.lease_until = "dead-process-owner", 1
    assert preview(client, formal).status_code == 200
    assert actions(upstream).count("create") == actions(upstream).count("save") == 1


def test_invalid_attachment_count_is_rejected_before_any_upstream_write(app, client, auto):
    formal, upstream = auto
    with app.state.database.begin() as db:
        version = db.get(m.ArticleRevision, (formal["id"], formal["publishedRevision"]))
        version.content = '<p>正文</p><img src="one"><video src="two"></video>'
    response = preview(client, formal)
    assert response.status_code == 422 and response.json()["errorKey"] == "article_attachment_limit"
    assert not upstream.calls


def test_read_auth_rejection_after_publish_does_not_allow_a_second_publish(client, auto):
    from app.yiyi_upstream import YiyiRejected
    formal, upstream = auto
    def after(action):
        if action == "read" and upstream.remote["status"] == "published":
            upstream.after = lambda _: None
            raise YiyiRejected()
    upstream.after = after
    assert preview(client, formal).status_code == 502
    assert preview(client, formal).status_code == 200
    assert actions(upstream).count("publish") == 1


def test_explicit_publish_rejection_retries_publish_using_verified_draft_only(client, auto):
    from app.yiyi_upstream import YiyiRejected
    formal, upstream = auto
    original = upstream.publish
    def rejected(*args, **kwargs):
        raise YiyiRejected()
    upstream.publish = rejected
    assert preview(client, formal).status_code == 502
    upstream.publish = original
    assert preview(client, formal).status_code == 200
    assert actions(upstream).count("save") == actions(upstream).count("publish") == 1


@pytest.mark.parametrize("stage", ["save", "publish"])
def test_new_local_version_cannot_reset_unconfirmed_upstream_stage(app, client, auto, stage):
    formal, upstream = auto
    assert preview(client, formal).status_code == 200
    # 相同正文也须用版本推进证明本次publish已完成，不能误认上一次正式版。
    draft = transition(client, formal, "withdraw").json()["data"]
    second = publish(client, draft).json()["data"]
    method = "save_draft" if stage == "save" else "publish"
    original = getattr(upstream, method)
    def timed_out(*args, **kwargs):
        upstream.calls.append((stage, "unknown-not-yet-applied"))
        raise TimeoutError()
    setattr(upstream, method, timed_out)
    assert preview(client, second).status_code == 502
    draft = transition(client, second, "withdraw").json()["data"]
    third = publish(client, draft).json()["data"]
    setattr(upstream, method, original)
    before = list(upstream.calls)
    response = preview(client, third)
    assert response.status_code == 409 and response.json()["errorKey"] == "yiyi_sync_unknown", response.text
    assert [x for x in upstream.calls[len(before):] if x[0] != "read"] == []
    with app.state.database() as db:
        row = db.scalar(select(m.YiyiPublication))
        assert row.publication_version == second["publicationVersion"]
        assert row.phase == ("saving" if stage == "save" else "publishing")


def test_confirmed_old_publish_is_resolved_before_syncing_new_local_version(client, auto):
    formal, upstream = auto
    def after(action):
        if action == "publish":
            upstream.after = lambda _: None
            raise TimeoutError()
    upstream.after = after
    assert preview(client, formal).status_code == 502
    draft = transition(client, formal, "withdraw").json()["data"]
    new = publish(client, draft).json()["data"]
    assert preview(client, new).status_code == 200
    assert actions(upstream).count("create") == 1 and actions(upstream).count("publish") == 2
    assert "send" not in actions(upstream)


def test_slow_draft_upload_keeps_its_lease_after_the_previous_120_seconds(app, client, auto, monkeypatch):
    from app import yiyi_publication as synchronization
    formal, upstream = auto
    clock = [synchronization.now()]
    monkeypatch.setattr(synchronization, "now", lambda: clock[0])
    entered, release = Event(), Event()
    def after(action):
        if action == "save":
            entered.set()
            assert release.wait(15)
    upstream.after = after
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(preview, client, formal)
        try:
            assert entered.wait(10)
            clock[0] += 121
            second = preview(client, formal)
            assert second.status_code == 409
            assert second.json()["errorKey"] == "yiyi_sync_busy"
        finally:
            release.set()
        assert first.result(15).status_code == 200
    assert actions(upstream).count("create") == 1
    assert actions(upstream).count("save") == 1
    assert actions(upstream).count("publish") == 1
    assert "send" not in actions(upstream)
