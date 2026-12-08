"""History images can be displayed when native img requests lack the API session."""
from fastapi.testclient import TestClient
import pytest

from app import media, models as m
from conftest import publish, transition
from test_media import png

BASE = "/api/fire/admin/v1"


@pytest.fixture
def saved_image(client):
    upload = client.post(BASE + "/article-media", files={"file": ("history.png", png(), "image/png")}).json()["data"]
    article = client.post(BASE + "/articles", json={"title": "历史图文", "content": '<p>原始正文</p><img src="' + upload["previewUrl"] + '">'}).json()["data"]
    return article, upload


def preview(client, article, source):
    return client.post(BASE + "/articles/" + article["id"] + "/image-preview", json={"source": source})


def test_authenticated_api_provides_scoped_image_without_native_cookie(app, client, saved_image):
    article, upload = saved_image
    published = publish(client, article).json()["data"]
    # 模拟 JSON 请求用 Bearer，但浏览器原生 img GET 不附带该请求头。
    client.cookies.clear()
    client.headers["Authorization"] = "Bearer test-session"
    assert client.get(BASE + "/articles/" + article["id"]).status_code == 200
    with TestClient(app) as native:
        assert native.get(upload["previewUrl"]).status_code == 401
        response = preview(client, article, upload["previewUrl"])
        assert response.status_code == 200, response.text
        url = response.json()["data"]["previewUrl"]
        image = native.get(url)
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        assert image.content == png()
        assert transition(client, published, "withdraw").status_code == 200
        assert native.get(url).status_code == 403
    with app.state.database() as db:
        assert "/api/fire/files/" not in db.get(m.ArticleRevision, (article["id"], 1)).content


def test_cos_image_can_use_its_owned_local_copy(app, client, saved_image):
    article, upload = saved_image
    permanent = "https://media.wygzc.cn/com/test/perm/example/history.png"
    with app.state.database.begin() as db:
        db.get(m.Media, upload["id"]).perm_url = permanent
    response = preview(client, article, permanent)
    assert response.status_code == 200, response.text
    assert client.get(response.json()["data"]["previewUrl"]).content == png()


def test_preview_expires_and_can_be_renewed_without_changing_revision(app, client, saved_image, monkeypatch):
    article, upload = saved_image
    first = preview(client, article, upload["previewUrl"])
    assert first.status_code == 200, first.text
    old = first.json()["data"]["previewUrl"]
    timestamp = media.now()
    monkeypatch.setattr(media, "now", lambda: timestamp + 301)
    assert client.get(old).json()["errorKey"] == "file_grant_expired"
    latest = preview(client, article, upload["previewUrl"]).json()["data"]["previewUrl"]
    assert latest != old and client.get(latest).status_code == 200
    assert client.get(BASE + "/articles/" + article["id"]).json()["data"]["revision"] == 1


def test_preview_rejects_unreferenced_image_and_preserves_access_checks(app, client, saved_image):
    article, upload = saved_image
    other = client.post(BASE + "/article-media", files={"file": ("other.png", png(), "image/png")}).json()["data"]
    assert preview(client, article, other["previewUrl"]).status_code == 404
    assert preview(client, article, "https://outside.test/image.png").status_code == 404
    assert preview(client, article, upload["previewUrl"]).status_code == 200
    assert client.post(BASE + "/articles/" + article["id"] + "/image-preview", json={"source": upload["previewUrl"]}, headers={"X-CSRF-Token": "bad"}).status_code == 403
    app.state.test_identity.permissions = {"fire.content.send"}
    assert preview(client, article, upload["previewUrl"]).status_code == 404
    app.state.test_identity.permissions = {"fire.read"}
    assert preview(client, article, upload["previewUrl"]).status_code == 403


def test_missing_local_file_reports_unavailable(app, client, saved_image):
    article, upload = saved_image
    with app.state.database() as db:
        (app.state.settings.media_dir / db.get(m.Media, upload["id"]).storage_key).unlink()
    response = preview(client, article, upload["previewUrl"])
    assert response.status_code == 503 and response.json()["errorKey"] == "file_unavailable"


def test_sender_can_only_preview_published_image_and_other_units_cannot_get_grants(app, client, saved_image, monkeypatch):
    from dataclasses import replace
    article, upload = saved_image
    publish(client, article)
    app.state.test_identity.permissions = {"fire.content.send"}
    original = preview(client, article, upload["previewUrl"])
    assert original.status_code == 200, original.text
    assert client.get(original.json()["data"]["previewUrl"]).status_code == 200
    identity = app.state.providers.identity.current_identity
    monkeypatch.setattr(app.state.providers.identity, "current_identity", lambda *args: replace(identity(*args), organization="other-unit"))
    assert preview(client, article, upload["previewUrl"]).status_code == 404
