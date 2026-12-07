"""The browser's standard JSON escapes must retain content and all API checks."""
import json
import pytest
from test_media import png


API = "/api/fire/admin/v1/articles"


def encoded_body(payload):
    return (json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c")
            .replace(">", r"\u003e").replace("&", r"\u0026")).encode("utf-8")


def test_escaped_draft_keeps_image_link_unicode_and_revisions_on_reopen(client):
    media = client.post("/api/fire/admin/v1/article-media", files={"file": ("one.png", png(), "image/png")}).json()["data"]
    content = f'<p>巡查 👩‍🚒 &amp; 检查<a href="https://example.test/guide?a=1&amp;b=2">指南</a></p><img src="{media["previewUrl"]}">'
    payload = {"title": "图文巡查 👩‍🚒", "summary": "1 < 2 & 3 > 2", "kind": "news", "content": content}
    headers = {"Content-Type": "application/json", "Idempotency-Key": "cd" * 16}
    wire = encoded_body(payload)
    assert not any(value in wire for value in (b"<", b">", b"&"))
    response = client.post(API, content=wire, headers=headers)
    assert response.status_code == 200, response.text
    created = response.json()["data"]
    assert created["title"] == payload["title"] and created["summary"] == payload["summary"]
    assert created["revision"] == 1 and created["status"] == "draft"
    assert client.post(API, json=payload, headers=headers).json()["data"] == created
    path = API + "/" + created["id"]
    update = {**payload, "title": "修订稿", "revision": 1, "publicationVersion": created["publicationVersion"]}
    response = client.put(path, content=encoded_body(update), headers=headers)
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert client.get(path).json()["data"] == saved
    assert saved["title"] == "修订稿" and saved["revision"] == 2
    assert saved["publicationVersion"] == created["publicationVersion"] + 1
    assert 'href="https://example.test/guide?a=1&amp;b=2"' in saved["content"]
    assert f'src="/api/fire/media/{media["id"]}"' in saved["content"]
    assert "巡查 👩‍🚒 &amp; 检查" in saved["content"]
    image = client.get(media["previewUrl"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert client.put(path, content=encoded_body(update), headers=headers).status_code == 409


def test_escaped_html_still_passes_server_sanitization(client):
    content = '<script>alert(1)</script><p onclick="run()">正文<a href="javascript:run()">链接</a></p>'
    response = client.post(API, content=encoded_body({"title": "安全", "content": content}), headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    html = response.json()["data"]["content"]
    assert "正文" in html and "链接" in html
    assert all(value not in html for value in ("<script", "onclick", "javascript:"))


@pytest.mark.parametrize("rejection", ["session", "csrf", "permission", "unowned_media", "too_long", "empty_title"])
def test_escaped_content_cannot_skip_existing_checks(app, client, rejection):
    payload = {"title": "巡查", "content": "<p>正文</p>"}
    expected = (422, "validation_failed")
    if rejection == "session":
        client.cookies.clear()
        expected = (401, "login_required")
    elif rejection == "csrf":
        client.headers["X-CSRF-Token"] = "invalid"
        expected = (403, "csrf_failed")
    elif rejection == "permission":
        app.state.test_identity.permissions.remove("fire.content.edit")
        expected = (403, "permission_denied")
    elif rejection == "unowned_media":
        payload["content"] = '<img src="/api/fire/media/' + "a" * 32 + '">'
        expected = (422, "invalid_media")
    elif rejection == "too_long":
        payload["content"] = "<" * 100001
    elif rejection == "empty_title":
        payload["title"] = " "
    response = client.post(API, content=encoded_body(payload), headers={"Content-Type": "application/json"})
    assert (response.status_code, response.json()["errorKey"]) == expected
