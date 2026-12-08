from datetime import datetime, timezone
import pytest
from sqlalchemy import select, func
from app import models as m
from app import content, worker
from app.integrations import IntegrationUnavailable
from app.errors import DomainError
from conftest import publish, transition


@pytest.fixture
def clock(monkeypatch):
    from app.time import now
    value = {"time": (now() // 60 + 60) * 60}
    monkeypatch.setattr(content, "now", lambda: value["time"])
    monkeypatch.setattr(worker, "now", lambda: value["time"])
    return value


def future(clock, offset=120):
    return datetime.fromtimestamp(clock["time"] + offset, timezone.utc).isoformat()


def schedule(client, article, clock):
    response = transition(client, article, "schedule", scheduledAt=future(clock))
    assert response.status_code == 200, response.text
    return response.json()["data"]


def tick(app):
    return worker.run_once(app.state.database, app.state.settings, app.state.providers)


def test_daily_card_picks_last_published_news_when_both_share_a_second(client, article, monkeypatch):
    from app.time import now
    timestamp = now()
    monkeypatch.setattr(content, "now", lambda: timestamp)
    second = client.post("/api/fire/admin/v1/articles", json={"title": "第二条资讯", "content": "<p>正文</p>"}).json()["data"]
    # 同秒旧逻辑按随机文章 ID 排序，固定为先发布 ID 大的，再发布 ID 小的。
    older, newer = sorted((article, second), key=lambda item: item["id"], reverse=True)
    for item in (older, newer):
        assert publish(client, item).status_code == 200
    assert client.get("/api/fire/v1/daily-news").json()["data"]["article"]["id"] == newer["id"]


def test_schedule_is_hidden_until_due_then_published_once(app, client, article, clock):
    queued = schedule(client, article, clock)
    assert queued["status"] == "scheduled" and queued["publishedRevision"] is None
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404
    assert client.get("/api/fire/v1/daily-news").json()["data"]["article"] is None
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []
    assert tick(app)["published"] == 0
    clock["time"] += 120
    assert tick(app)["published"] == 1
    assert tick(app)["published"] == 0
    visible = client.get(f"/api/fire/v1/news/{article['id']}").json()["data"]
    assert visible["status"] == "published" and visible["title"] == article["title"]
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.PublicationJob)) == 1
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0


@pytest.mark.parametrize("value", ["2000-01-01T09:00:00+08:00", "2030-01-01T09:00:01+08:00", "2030-01-01T09:00:00", "not-a-date"])
def test_invalid_schedule_is_rejected_without_mutation(client, article, value):
    response = transition(client, article, "schedule", scheduledAt=value)
    assert response.status_code == 422
    assert client.get(f"/api/fire/admin/v1/articles/{article['id']}").json()["data"]["status"] == "draft"


def test_cancel_returns_original_draft_and_never_reappears_after_restart(app, client, article, clock):
    queued = schedule(client, article, clock)
    cancelled = transition(client, queued, "cancel-publication").json()["data"]
    assert cancelled["id"] == article["id"] and cancelled["status"] == "draft"
    assert cancelled["content"] == article["content"] and cancelled["scheduledAt"] is None
    clock["time"] += 3600
    assert tick(app)["published"] == 0
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404
    assert transition(client, queued, "cancel-publication").status_code == 409


def test_manual_publication_cancels_same_appointment_atomically(app, client, article, clock):
    queued = schedule(client, article, clock)
    published = transition(client, queued, "publish").json()["data"]
    assert published["status"] == "published"
    clock["time"] += 120
    assert tick(app)["published"] == 0
    with app.state.database() as db:
        jobs = list(db.scalars(select(m.PublicationJob).order_by(m.PublicationJob.publication_version)))
        assert [job.status for job in jobs] == ["cancelled", "published"]
        assert db.get(m.Article, article["id"]).publication_version == published["publicationVersion"]


def test_cannot_edit_scheduled_or_published_content(client, article, clock):
    queued = schedule(client, article, clock)
    payload = {"title": "不应替换", "content": "x", "revision": queued["revision"], "publicationVersion": queued["publicationVersion"]}
    assert client.put(f"/api/fire/admin/v1/articles/{article['id']}", json=payload).status_code == 409
    published = transition(client, queued, "publish").json()["data"]
    payload["publicationVersion"] = published["publicationVersion"]
    assert client.put(f"/api/fire/admin/v1/articles/{article['id']}", json=payload).status_code == 409


def test_withdraw_restores_actual_publication_and_preserves_newer_legacy_draft(app, client, article, clock):
    published = publish(client, article).json()["data"]
    with app.state.database.begin() as db:
        item = db.get(m.Article, article["id"])
        item.revision = 2
        db.add(m.ArticleRevision(article_id=item.id, revision=2, title="旧系统较新草稿", content="<p>不能丢失</p>", author="tester"))
    published["revision"] = 2
    response = transition(client, published, "withdraw")
    assert response.status_code == 200, response.text
    draft = response.json()["data"]
    assert draft["id"] == article["id"] and draft["status"] == "draft" and draft["revision"] == 3
    assert draft["title"] == article["title"] and draft["content"] == article["content"]
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404
    with app.state.database() as db:
        assert db.get(m.ArticleRevision, (article["id"], 2)).title == "旧系统较新草稿"
    updated = client.put(f"/api/fire/admin/v1/articles/{article['id']}", json={"revision": draft["revision"],
        "publicationVersion": draft["publicationVersion"], "title": "重新编辑", "content": "<p>修改后</p>"}).json()["data"]
    assert publish(client, updated).status_code == 200
    assert client.get(f"/api/fire/v1/news/{article['id']}").json()["data"]["title"] == "重新编辑"
    assert tick(app)["published"] == 0


def test_revoked_authorization_blocks_due_publication(app, client, article, clock):
    schedule(client, article, clock)
    app.state.test_identity.permissions.remove("fire.content.publish")
    clock["time"] += 120
    assert tick(app)["blocked"] == 1
    with app.state.database() as db:
        assert db.get(m.Article, article["id"]).published_revision is None
        assert db.scalar(select(m.PublicationJob)).reason == "publication_permission_revoked"
    app.state.test_identity.permissions.add("fire.content.publish")
    assert tick(app)["published"] == 0


@pytest.mark.parametrize("status", [401, 403, 404, 503])
def test_identity_outage_waits_and_recovers_without_early_visibility(app, client, article, clock, monkeypatch, status):
    schedule(client, article, clock)
    clock["time"] += 120
    original = app.state.providers.identity.current_identity
    def unavailable(*args):
        if status == 503:
            raise IntegrationUnavailable("identity")
        # 服务凭证或网关故障也可能返回这些状态，不能据此清除用户的预约。
        raise DomainError(status, "identity_service_error", "身份服务暂不可用")
    monkeypatch.setattr(app.state.providers.identity, "current_identity", unavailable)
    assert tick(app)["published"] == 0
    with app.state.database() as db:
        assert db.scalar(select(m.PublicationJob)).status == "scheduled"
        assert db.get(m.Article, article["id"]).publication_reason == "publication_identity_unavailable"
    monkeypatch.setattr(app.state.providers.identity, "current_identity", original)
    clock["time"] += 600
    assert tick(app)["published"] == 1


def test_cancel_during_permission_resolution_wins_without_publish(app, client, article, clock, monkeypatch):
    queued = schedule(client, article, clock)
    original = app.state.providers.identity.current_identity
    handled = []
    def resolve(subject, organization):
        if not handled:
            handled.append(True)
            assert transition(client, queued, "cancel-publication").status_code == 200
        return original(subject, organization)
    monkeypatch.setattr(app.state.providers.identity, "current_identity", resolve)
    clock["time"] += 120
    assert tick(app)["published"] == 0
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404


def test_old_cancel_cannot_cancel_replacement_schedule(client, article, clock):
    first = schedule(client, article, clock)
    draft = transition(client, first, "cancel-publication").json()["data"]
    replacement = schedule(client, draft, clock)
    assert transition(client, first, "cancel-publication").status_code == 409
    current = client.get(f"/api/fire/admin/v1/articles/{article['id']}").json()["data"]
    assert current["publicationVersion"] == replacement["publicationVersion"] and current["status"] == "scheduled"


def test_missing_media_blocks_publication_without_exposing_draft(app, client, clock):
    from test_media import png
    upload = client.post("/api/fire/admin/v1/article-media", files={"file": ("x.png", png(), "image/png")}).json()["data"]
    article = client.post("/api/fire/admin/v1/articles", json={"title": "图片", "content": f'<img src="/api/fire/media/{upload["id"]}">'}).json()["data"]
    queued = schedule(client, article, clock)
    with app.state.database() as db:
        key = db.get(m.Media, upload["id"]).storage_key
    (app.state.settings.media_dir / key).unlink()
    clock["time"] += 120
    assert tick(app)["blocked"] == 1
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404


def test_publication_permission_and_cross_organization_are_enforced(app, client, article, clock):
    app.state.test_identity.permissions.remove("fire.content.publish")
    assert transition(client, article, "schedule", scheduledAt=future(clock)).status_code == 403
    app.state.test_identity.permissions.add("fire.content.publish")
    with app.state.database.begin() as db:
        db.get(m.Article, article["id"]).organization = "other"
    assert transition(client, article, "publish").status_code == 404


def test_video_is_not_enabled_in_this_delivery(client):
    assert client.post("/api/fire/admin/v1/article-media", files={"file": ("movie.mp4", b"not an image", "video/mp4")}).status_code == 422


@pytest.mark.parametrize("kind", ["news", "notice"])
@pytest.mark.parametrize("action", ["publish", "schedule"])
@pytest.mark.parametrize("body", [
    "<p></p>", "<p><br></p>", "<p>&nbsp;&#x20;</p>", "<p> \n\t </p>",
    "<p>\u200b\ufeff\u2060</p>", "<p>\u200c \u200d</p>", "<ul><li><p></p></li></ul>",
])
def test_blank_body_cannot_be_published_or_scheduled(app, client, clock, kind, action, body):
    response = client.post("/api/fire/admin/v1/articles", json={"title": "空正文回归", "content": body, "kind": kind})
    assert response.status_code == 200, response.text
    article = response.json()["data"]
    response = transition(client, article, action, **({"scheduledAt": future(clock)} if action == "schedule" else {}))
    assert response.status_code == 422, response.text
    assert response.json()["errorKey"] == "invalid_publication"
    current = client.get("/api/fire/admin/v1/articles/" + article["id"]).json()["data"]
    assert current["status"] == "draft" and current["scheduledAt"] is None
    assert current["revision"] == article["revision"] and current["publicationVersion"] == article["publicationVersion"]
    assert client.get("/api/fire/v1/news/" + article["id"]).status_code == 404
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.PublicationJob)) == 0


@pytest.mark.parametrize("kind", ["news", "notice"])
def test_legacy_blank_scheduled_content_is_blocked_at_execution(app, client, article, clock, kind):
    if kind == "notice":
        response = client.put("/api/fire/admin/v1/articles/" + article["id"], json={
            "title": article["title"], "content": article["content"], "kind": kind,
            "revision": article["revision"], "publicationVersion": article["publicationVersion"]})
        assert response.status_code == 200, response.text
        article = response.json()["data"]
    queued = schedule(client, article, clock)
    with app.state.database.begin() as db:
        version = db.get(m.ArticleRevision, (article["id"], article["revision"]))
        version.content = "<p>&nbsp;</p>"
    clock["time"] += 120
    counts = tick(app)
    assert counts["published"] == 0 and counts["blocked"] == 1
    current = client.get("/api/fire/admin/v1/articles/" + article["id"]).json()["data"]
    assert current["status"] == "draft" and current["publicationReason"] == "invalid_publication"
    assert current["scheduledAt"] is None
    assert client.get("/api/fire/v1/news/" + article["id"]).status_code == 404
    with app.state.database() as db:
        job = db.scalar(select(m.PublicationJob).where(m.PublicationJob.article_id == article["id"]))
        assert job.status == "blocked" and job.reason == "invalid_publication"


@pytest.mark.parametrize("action", ["publish", "schedule"])
@pytest.mark.parametrize("body_kind", ["text", "image", "video"])
def test_text_or_single_media_remains_publishable(app, client, clock, action, body_kind):
    if body_kind == "text":
        body = "<p>人离断电 👩‍🚒</p>"
    else:
        if body_kind == "image":
            from test_media import png
            endpoint, name, encoded, media_type, tag = "article-media", "one.png", png(), "image/png", "img"
        else:
            from pathlib import Path
            endpoint, name, encoded, media_type, tag = "article-videos", "one.mp4", (Path(__file__).parent / "fixtures/video-h264.mp4").read_bytes(), "video/mp4", "video"
        uploaded = client.post("/api/fire/admin/v1/" + endpoint, files={"file": (name, encoded, media_type)})
        assert uploaded.status_code == 200, uploaded.text
        body = '<' + tag + ' src="/api/fire/media/' + uploaded.json()["data"]["id"] + '">' + ("</video>" if tag == "video" else "")
    created = client.post("/api/fire/admin/v1/articles", json={"title": "有效正文对照", "content": body})
    assert created.status_code == 200, created.text
    article = created.json()["data"]
    response = transition(client, article, action, **({"scheduledAt": future(clock)} if action == "schedule" else {}))
    assert response.status_code == 200, response.text
    if action == "schedule":
        clock["time"] += 120
        assert tick(app)["published"] == 1
    assert client.get("/api/fire/v1/news/" + article["id"]).status_code == 200
