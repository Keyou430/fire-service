from app import models as m
from conftest import publish

ADMIN = "/api/fire/admin/v1/articles"
NEWS = "/api/fire/v1/news"


def create_published(client, title, kind="news"):
    item = client.post(ADMIN, json={"title": title, "content": "<p>独立正文</p>", "kind": kind}).json()["data"]
    return publish(client, item).json()["data"]


def test_title_search_reads_only_published_revision_and_escapes_wildcards(client, app):
    matching = create_published(client, "消防 100% 安全_检查")
    create_published(client, "消防 100X 安全A检查")
    create_published(client, "固定消防 100% 安全_检查", "notice")
    client.post(ADMIN, json={"title": "草稿消防 100% 安全_检查", "content": "<p>不可见</p>"})
    # The search must use the employee-visible revision even if a later draft exists.
    with app.state.database() as db:
        item = db.get(m.Article, matching["id"])
        db.add(m.ArticleRevision(article_id=item.id, revision=item.revision + 1, title="未发布的新标题", content="<p>草稿</p>", author="tester"))
        item.revision += 1
        db.commit()
    result = client.get(NEWS, params={"keyword": "100% 安全_"}).json()["data"]
    assert [item["id"] for item in result["items"]] == [matching["id"]]
    assert result["items"][0]["title"] == "消防 100% 安全_检查"
    assert client.get(NEWS, params={"keyword": "未发布的新标题"}).json()["data"]["items"] == []


def test_search_cursor_is_bound_to_keyword_and_normalizes_whitespace(client):
    for title in ["消防知识一", "消防知识二", "其他知识"]:
        create_published(client, title)
    first = client.get(NEWS, params={"keyword": " 消防 ", "pageSize": 1}).json()["data"]
    assert first["hasMore"] and first["nextCursor"]
    cursor = first["nextCursor"]
    next_page = client.get(NEWS, params={"keyword": "消防", "pageSize": 1, "cursor": cursor})
    assert next_page.status_code == 200
    second = next_page.json()["data"]
    assert not second["hasMore"]
    assert second["items"][0]["id"] != first["items"][0]["id"]
    for keyword in ["其他", ""]:
        response = client.get(NEWS, params={"keyword": keyword, "cursor": cursor})
        assert response.status_code == 422
        assert response.json()["errorKey"] == "cursor_expired"
    all_rows = client.get(NEWS, params={"pageSize": 1}).json()["data"]
    assert client.get(NEWS, params={"keyword": "消防", "cursor": all_rows["nextCursor"]}).status_code == 422


def test_search_preserves_employee_permission_and_organization(client, app):
    create_published(client, "消防安全")
    assert client.get(NEWS, params={"keyword": "字" * 81}).status_code == 422
    assert client.get(NEWS, params={"keyword": "不存在"}).json()["data"]["items"] == []
    app.state.test_identity.permissions.discard("fire.read")
    assert client.get(NEWS, params={"keyword": "消防"}).status_code == 403
