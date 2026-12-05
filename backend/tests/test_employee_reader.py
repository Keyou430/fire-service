import json

import httpx
from sqlalchemy import update

from app.models import Article
from conftest import publish


def test_host_exchange_then_read_published_article(app, client, article, tmp_path, monkeypatch):
    config = tmp_path / "reader.json"
    config.write_text(json.dumps({"subjectPath": ["employeeId"], "organizationPath": ["unitId"],
        "bindings": [{"employee": "e-27", "unit": "u-5", "subject": "tester", "organization": "org-a"}]}))
    monkeypatch.setenv("FIRE_BDC_READER_CONFIG", str(config))
    monkeypatch.setenv("FIRE_BDC_READER_SIGNING_KEY", "only-for-fixture" * 4)
    assert publish(client, article).status_code == 200
    second = client.post("/api/fire/admin/v1/articles", json={"title": "别的单位", "content": "<p>其他</p>"}).json()["data"]
    assert publish(client, second).status_code == 200
    with app.state.database.begin() as db:
        db.execute(update(Article).where(Article.id == second["id"]).values(organization="org-b"))
    draft = client.post("/api/fire/admin/v1/articles", json={"title": "草稿", "content": "<p>草稿</p>"}).json()["data"]
    def verify(url, *, headers, json, **kwargs):
        assert url == "https://grayscale.wygzc.cn/v1/api/hr/query/self"
        assert headers == {"token": "fixture-business"} and json["dto"]["status"] == "self"
        return httpx.Response(200, json={"code": 200, "data": {"employeeId": "e-27", "unitId": "u-5"}})
    monkeypatch.setattr(httpx, "post", verify)
    client.cookies.clear()
    route = "/api/fire/v1/employee-session"
    assert client.post(route).status_code == 401
    reader = client.post(route, headers={"token": "fixture-business"})
    assert reader.status_code == 200, reader.text
    session = reader.json()["data"]
    assert session["accessToken"] != "fixture-business" and session["origin"] == "https://fire.example.test"
    client.headers["Authorization"] = "Bearer " + session["accessToken"]
    items = client.get("/api/fire/v1/news").json()["data"]["items"]
    assert [item["id"] for item in items] == [article["id"]]
    assert client.get("/api/fire/v1/news/" + article["id"]).json()["data"]["title"] == article["title"]
    for hidden in (second, draft):
        assert client.get("/api/fire/v1/news/" + hidden["id"]).status_code == 404
    assert client.get("/api/fire/admin/v1/session").status_code == 403
    app.state.test_identity.permissions.discard("fire.read")
    assert client.get("/api/fire/v1/news").status_code == 403
    assert client.post(route, headers={"token": "fixture-business"}).status_code == 403
