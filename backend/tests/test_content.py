from conftest import publish, transition


def test_draft_hidden_publish_read_and_withdraw(client, article):
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404
    published = publish(client, article).json()["data"]
    read = client.get(f"/api/fire/v1/news/{article['id']}")
    assert read.json()["data"]["content"] == "<p>人离断电</p>"
    withdrawn = transition(client, published, "withdraw")
    assert withdrawn.status_code == 200
    assert client.get(f"/api/fire/v1/news/{article['id']}").status_code == 404


def test_html_is_sanitized_server_side(client):
    response = client.post("/api/fire/admin/v1/articles", json={"title": "安全", "content": '<script>alert(1)</script><p onclick="run()">正文<a href="javascript:run()">链接</a></p>'})
    text = response.json()["data"]["content"]
    assert "<script" not in text and "onclick" not in text and "javascript:" not in text


def test_revision_conflict_and_published_content_requires_withdraw(client, article):
    published = publish(client, article).json()["data"]
    payload = {"title": "新版", "content": "<p>新版正文</p>", "revision": published["revision"], "publicationVersion": published["publicationVersion"]}
    assert client.put(f"/api/fire/admin/v1/articles/{article['id']}", json=payload).status_code == 409
    assert client.get(f"/api/fire/v1/news/{article['id']}").json()["data"]["title"] == "消防知识"
    draft = transition(client, published, "withdraw").json()["data"]
    payload.update(revision=draft["revision"], publicationVersion=draft["publicationVersion"])
    updated = client.put(f"/api/fire/admin/v1/articles/{article['id']}", json=payload)
    assert updated.status_code == 200 and updated.json()["data"]["status"] == "draft"
    assert client.put(f"/api/fire/admin/v1/articles/{article['id']}", json=payload).status_code == 409


def test_notices_independent_from_news(client):
    item = client.post("/api/fire/admin/v1/articles", json={"title": "人离断电", "content": "<p>下班断电</p>", "kind": "notice"}).json()["data"]
    publish(client, item)
    assert len(client.get("/api/fire/v1/notices").json()["data"]["items"]) == 1
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []


def test_permissions_and_csrf_are_enforced(app, client, article):
    app.state.test_identity.permissions.remove("fire.content.publish")
    assert publish(client, article).status_code == 403
    client.headers["X-CSRF-Token"] = "wrong"
    assert client.post("/api/fire/admin/v1/articles", json={"title": "a", "content": "b"}).status_code == 403


def test_draft_save_and_inline_image_require_a_browser_session(client, article):
    from test_media import png
    base = "/api/fire/admin/v1"
    image = client.post(base + "/article-media", files={"file": ("one.png", png(), "image/png")}).json()["data"]
    client.cookies.clear()
    payload = {"title": "标题", "content": "<p>正文</p>", "revision": article["revision"],
               "publicationVersion": article["publicationVersion"]}
    save = client.put(base + "/articles/" + article["id"], json=payload)
    preview = client.get(image["previewUrl"])
    for response in (save, preview):
        assert response.status_code == 401 and response.json()["errorKey"] == "login_required"
    client.cookies.set("fire_session", "test-session")
    assert client.get(image["previewUrl"]).headers["content-type"] == "image/png"
    assert client.put(base + "/articles/" + article["id"], json=payload).status_code == 200


def test_cross_organization_access_rejected(app, client, article):
    from sqlalchemy import update
    from app.models import Article
    with app.state.database.begin() as db:
        db.execute(update(Article).where(Article.id == article["id"]).values(organization="other"))
    assert client.get(f"/api/fire/admin/v1/articles/{article['id']}").status_code == 404


def test_no_external_image_or_unowned_media(client):
    response = client.post("/api/fire/admin/v1/articles", json={"title": "图", "content": '<p>内容</p><img src="https://untrusted.test/a.png">'})
    assert response.status_code == 422


def test_cursor_paging_and_no_duplicates(client):
    for i in range(3):
        value = client.post("/api/fire/admin/v1/articles", json={"title": f"文章{i}", "content": "正文"}).json()["data"]
        publish(client, value)
    first = client.get("/api/fire/v1/news?pageSize=2").json()["data"]
    second = client.get("/api/fire/v1/news", params={"pageSize": 2, "cursor": first["nextCursor"]}).json()["data"]
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not set(i["id"] for i in first["items"]) & set(i["id"] for i in second["items"])
