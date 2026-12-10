from io import BytesIO
from dataclasses import replace
import hashlib
import sys

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app import models
from conftest import publish


UPLOAD = "https://grayscale.wygzc.cn/v1/api/cosTest/uploadImg"
PERMANENT = "https://media.wygzc.cn/com/test/perm/example/article.png"
BASE = "/api/fire/admin/v1"


def upload(client):
    stream = BytesIO()
    Image.new("RGB", (3, 2)).save(stream, "JPEG")
    return client.post(BASE + "/article-media", files={"file": ("photo.jpg", stream.getvalue(), "image/jpeg")})


@pytest.fixture
def gateway(monkeypatch, app):
    app.state.settings = replace(app.state.settings, media_storage="cos", cos_upload_url=UPLOAD, cos_upload_token="test-gateway-only")
    monkeypatch.setenv("FIRE_COS_UPLOAD_URL", UPLOAD)
    monkeypatch.setenv("FIRE_COS_UPLOAD_TOKEN", "test-gateway-only")
    result = {"code": 200, "data": {"permUrl": PERMANENT, "realUrl": "https://example.invalid/temporary"}}

    def respond(url, *, files, headers, **kwargs):
        assert url == UPLOAD and headers == {"token": "test-gateway-only"}
        name, body, mime = files["file"]
        assert mime == "image/png" and name == hashlib.sha256(body).hexdigest() + ".png"
        assert Image.open(BytesIO(body)).size == (3, 2)
        return httpx.Response(200, json=result)

    monkeypatch.setattr(httpx, "post", respond)
    return result


def test_permanent_image_across_upload_edit_publish_and_reopen(gateway, app, client):
    response = upload(client)
    assert response.status_code == 200
    item = response.json()["data"]
    assert item["previewUrl"] == PERMANENT
    assert not list(app.state.settings.media_dir.glob("*"))
    draft = client.post(BASE + "/articles", json={"title": "图片", "content": f'<img src="{PERMANENT}">'}).json()["data"]
    assert PERMANENT in draft["content"]
    article_path = BASE + "/articles/" + draft["id"]
    assert PERMANENT in client.get(article_path).json()["data"]["content"]
    assert publish(client, draft).status_code == 200
    second = client.post(BASE + "/articles", json={"title": "新文章", "content": "<p>第二篇</p>"}).json()["data"]
    assert publish(client, second).status_code == 200
    detail = client.get("/api/fire/v1/news/" + draft["id"]).json()["data"]
    assert PERMANENT in detail["content"] and detail["mediaExpiresAt"] is None
    assert PERMANENT in client.get(article_path).json()["data"]["content"]
    with app.state.database() as db:
        assert db.get(models.Media, item["id"]).perm_url == PERMANENT
        assert db.scalar(select(models.FileGrant).where(models.FileGrant.media_id == item["id"])) is None
    assert client.post(BASE + "/articles", json={"title": "未知图片", "content": f'<img src="{PERMANENT}other.png">'}).status_code == 422


@pytest.mark.parametrize("reply", [
    {"code": 401, "msg": "unauthorized"}, {"code": 200, "data": {"realUrl": PERMANENT}},
    {"code": 200, "data": {"permUrl": "https://elsewhere.test/file.png"}},
    {"code": 200, "data": {"permUrl": PERMANENT + "?signature=short-lived"}},
])
def test_gateway_failure_does_not_create_attachment(gateway, app, client, reply):
    gateway.clear()
    gateway.update(reply)
    response = upload(client)
    assert response.status_code == 502
    assert response.json()["errorKey"].startswith("cos_")
    with app.state.database() as db:
        assert db.scalar(select(models.Media)) is None
    assert not list(app.state.settings.media_dir.glob("*"))


def test_cos_mode_rejects_images_without_gateway_and_never_writes_locally(app, client):
    app.state.settings = replace(app.state.settings, media_storage="cos", cos_upload_url="")
    response = upload(client)
    assert response.status_code == 503
    assert response.json()["errorKey"] == "cos_upload_config"
    with app.state.database() as db:
        assert db.scalar(select(models.Media)) is None
    assert not list(app.state.settings.media_dir.glob("*"))


def test_copy_existing_published_image_without_republishing(gateway, app, client, monkeypatch, capsys):
    from app.cli import main
    settings = app.state.settings
    app.state.settings = replace(settings, media_storage="local", cos_upload_url="")
    item = upload(client).json()["data"]
    draft = client.post(BASE + "/articles", json={"title": "旧文章", "content": f'<img src="{item["previewUrl"]}">'}).json()["data"]
    published = publish(client, draft).json()["data"]
    monkeypatch.setenv("FIRE_DATA_DIR", str(settings.data_dir))
    monkeypatch.setattr(sys, "argv", ["fire", "copy-article-image", "--article-id", draft["id"]])
    main()
    assert "copied" in capsys.readouterr().out
    main()
    assert "already_copied" in capsys.readouterr().out
    detail = client.get("/api/fire/v1/news/" + draft["id"]).json()["data"]
    assert detail["publishedRevision"] == published["publishedRevision"]
    assert detail["publicationVersion"] == published["publicationVersion"]
    assert PERMANENT in detail["content"] and detail["mediaExpiresAt"] is None
