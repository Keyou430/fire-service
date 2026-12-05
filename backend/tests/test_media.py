from io import BytesIO
from PIL import Image
from conftest import publish, transition


def png():
    stream = BytesIO()
    Image.new("RGB", (30, 20), "white").save(stream, "PNG")
    return stream.getvalue()


def test_editor_saves_uploaded_image_and_publisher_can_review_current_attachment(app, client):
    base = "/api/fire/admin/v1"
    app.state.test_identity.permissions = {"fire.content.edit"}
    media = client.post(base + "/article-media", files={"file": ("a.png", png(), "image/png")}).json()["data"]
    preview = media["previewUrl"]
    assert client.get(preview).headers["content-type"] == "image/png"
    draft = client.post(base + "/articles", json={"title": "图文", "content": "<p>初稿</p>"}).json()["data"]
    path = base + "/articles/" + draft["id"]
    payload = {"title": "图文", "content": f'<img src="{preview}">', "revision": draft["revision"],
               "publicationVersion": draft["publicationVersion"]}
    app.state.test_identity.permissions = {"fire.content.publish"}
    assert client.get(preview).status_code == 403  # 未引用的上传文件不可审阅。
    assert client.put(path, json=payload).status_code == 403
    app.state.test_identity.permissions = {"fire.content.edit"}
    saved = client.put(path, json=payload).json()["data"]
    assert "/api/fire/media/" + media["id"] in saved["content"]
    app.state.test_identity.permissions = {"fire.content.publish"}
    assert client.get(preview).headers["content-type"] == "image/png"
    app.state.test_identity.permissions = {"fire.content.send"}
    assert client.get(preview).status_code == 403
    app.state.test_identity.permissions = {"fire.content.edit"}
    assert client.put(path, json={**payload, "content": "<p>已移除图片</p>", "revision": saved["revision"],
                                  "publicationVersion": saved["publicationVersion"]}).status_code == 200
    app.state.test_identity.permissions = {"fire.content.publish"}
    assert client.get(preview).status_code == 403


def test_editor_reopens_saved_draft_with_working_image_and_https_link(app, client):
    app.state.test_identity.permissions = {"fire.content.edit"}
    base = "/api/fire/admin/v1"
    upload = client.post(base + "/article-media", files={"file": ("one.png", png(), "image/png")})
    media = upload.json()["data"]
    href = "https://example.test/guide"
    body = f'<p><a href="{href}">阅读指南</a></p><img src="{media["previewUrl"]}">'
    created = client.post(base + "/articles", json={"title": "初稿", "content": body}).json()["data"]
    path = base + "/articles/" + created["id"]
    updated = client.put(path, json={"title": "修订稿", "content": body, "revision": created["revision"],
                                     "publicationVersion": created["publicationVersion"]}).json()["data"]
    reopened = client.get(path).json()["data"]
    assert reopened == updated
    assert reopened["revision"] == 2 and reopened["title"] == "修订稿"
    assert f'href="{href}"' in reopened["content"]
    assert f'src="/api/fire/media/{media["id"]}"' in reopened["content"]
    image = client.get(media["previewUrl"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    with Image.open(BytesIO(image.content)) as decoded:
        decoded.load()
        assert decoded.size == (30, 20)


def test_floor_versions_history_and_current_access(client):
    path = "/api/fire/admin/v1/floor-maps/28F"
    assert client.get("/api/fire/v1/floors/28F/map").json()["data"] is None
    first = client.post(path, data={"revision": "0", "operationId": "upload-a"}, files={"file": ("map.png", png(), "image/png")})
    assert first.status_code == 200, first.text
    old_url = client.get("/api/fire/v1/floors/28F/map").json()["data"]["imageUrl"]
    assert client.get(old_url).status_code == 200
    second = client.post(path, data={"revision": "1", "operationId": "upload-b"}, files={"file": ("map.png", png(), "image/png")})
    assert second.status_code == 200
    assert len(client.get(path).json()["data"]["items"]) == 2
    assert client.get(old_url).status_code == 403
    assert client.post(path, data={"revision": "1", "operationId": "upload-c"}, files={"file": ("m.png", png(), "image/png")}).status_code == 409


def test_invalid_floor_and_file_rejected(client):
    assert client.get("/api/fire/v1/floors/../../map").status_code == 404
    assert client.post("/api/fire/admin/v1/floor-maps/28F", data={"revision": "0", "operationId": "bad"}, files={"file": ("a.png", b"not an image", "image/png")}).status_code == 422


def test_employee_can_reopen_older_image_after_a_second_news_article_is_published(app, client):
    import re
    from app import media as media_service
    from unittest.mock import patch
    base = "/api/fire/admin/v1"
    uploaded = client.post(base+"/article-media", files={"file": ("one.png", png(), "image/png")}).json()["data"]
    created = client.post(base+"/articles", json={"title": "旧资讯", "content": '<p>正文</p><img src="'+uploaded["previewUrl"]+'">'}).json()["data"]
    assert publish(client, created).status_code == 200
    second = client.post(base+"/articles", json={"title": "新资讯", "content": "<p>测验</p>"}).json()["data"]
    assert publish(client, second).status_code == 200
    app.state.test_identity.permissions = {"fire.read"}
    employee = "/api/fire/v1"
    assert {row["id"] for row in client.get(employee+"/news").json()["data"]["items"]} == {created["id"], second["id"]}
    assert client.get(employee+"/daily-news").json()["data"]["article"]["id"] == second["id"]
    route = employee+"/news/"+created["id"]
    def source():
        return re.search(r'src="([^"]+)"', client.get(route).json()["data"]["content"])[1]
    first = source()
    with patch.object(media_service, "now", return_value=media_service.now()+301):
        assert client.get(first).json()["errorKey"] == "file_grant_expired"
        refreshed = source()
        assert refreshed != first
        image = client.get(refreshed)
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        with Image.open(BytesIO(image.content)) as decoded:
            decoded.load()
            assert decoded.size == (30, 20)


def test_article_media_is_private_then_published_then_revoked(client):
    media = client.post("/api/fire/admin/v1/article-media", files={"file": ("a.png", png(), "image/png")}).json()["data"]
    created = client.post("/api/fire/admin/v1/articles", json={"title": "带图", "content": f'<p>图片</p><img src="/api/fire/media/{media["id"]}">'}).json()["data"]
    published = publish(client, created).json()["data"]
    import re
    html = client.get(f"/api/fire/v1/news/{created['id']}").json()["data"]["content"]
    url = re.search(r'src="([^"]+)"', html).group(1)
    assert client.get(url).status_code == 200
    transition(client, published, "withdraw")
    assert client.get(url).status_code == 403
