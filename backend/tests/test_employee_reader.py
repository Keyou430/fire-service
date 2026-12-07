import json

import httpx
import pytest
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


@pytest.fixture
def reader_env(tmp_path, monkeypatch):
    config = tmp_path / "reader.json"
    mapping = {"subjectPath": ["employeeId"], "organizationPath": ["unitId"],
        "bindings": [{"employee": "e-27", "unit": "u-5", "subject": "tester", "organization": "org-a"}]}
    config.write_text(json.dumps(mapping), encoding="utf-8")
    monkeypatch.setenv("FIRE_BDC_READER_CONFIG", str(config))
    monkeypatch.setenv("FIRE_BDC_READER_SIGNING_KEY", "only-for-fixture" * 4)
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(200,
        json={"code": 200, "data": {"employeeId": "e-27", "unitId": "u-5"}}))
    return config, mapping


def test_reader_uses_configured_department_array_path(reader_env, client, article, monkeypatch):
    config, mapping = reader_env
    mapping.update(subjectPath=["id"], organizationPath=["departments", 0, "id"])
    config.write_text(json.dumps(mapping), encoding="utf-8")
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(200,
        json={"code": 200, "data": {"id": "e-27", "departmentId": None,
            "departments": [{"id": "u-5"}]}}))
    assert publish(client, article).status_code == 200
    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 200, response.text
    headers = {"Authorization": "Bearer " + response.json()["data"]["accessToken"]}
    assert client.get("/api/fire/v1/news", headers=headers).json()["data"]["items"][0]["id"] == article["id"]
    assert client.get("/api/fire/admin/v1/session", headers=headers).status_code == 403


@pytest.mark.parametrize("departments", [None, [], [None], [{}], [{"id": None}]])
def test_reader_rejects_missing_department_in_array(reader_env, client, monkeypatch, departments):
    config, mapping = reader_env
    mapping.update(subjectPath=["id"], organizationPath=["departments", 0, "id"])
    config.write_text(json.dumps(mapping), encoding="utf-8")
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(200,
        json={"code": 200, "data": {"id": "e-27", "departments": departments}}))
    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 403
    assert response.json()["errorKey"] == "employee_identity_missing"
    assert "accessToken" not in response.text


def test_reader_does_not_fall_back_to_another_department(reader_env, client, monkeypatch):
    config, mapping = reader_env
    mapping.update(subjectPath=["id"], organizationPath=["departments", 0, "id"])
    config.write_text(json.dumps(mapping), encoding="utf-8")
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(200,
        json={"code": 200, "data": {"id": "e-27", "departments": [{"id": "other-unit"}, {"id": "u-5"}]}}))
    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 403
    assert response.json()["errorKey"] == "employee_unmapped"


def test_reader_sees_new_publications_without_refreshing_the_session(reader_env, client, article):
    assert publish(client, article).status_code == 200
    session = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"}).json()["data"]
    headers = {"Authorization": "Bearer " + session["accessToken"]}
    daily = "/api/fire/v1/daily-news"
    assert client.get(daily, headers=headers).json()["data"]["article"]["id"] == article["id"]
    latest = client.post("/api/fire/admin/v1/articles", json={"title": "最新发布", "content": "<p>新正文</p>"}).json()["data"]
    published = publish(client, latest)
    assert published.status_code == 200
    latest = published.json()["data"]
    assert client.get(daily, headers=headers).json()["data"]["article"]["id"] == latest["id"]
    items = client.get("/api/fire/v1/news", headers=headers).json()["data"]["items"]
    assert {item["id"] for item in items} == {latest["id"], article["id"]}
    assert client.post("/api/fire/admin/v1/articles/" + latest["id"] + "/withdraw", json={
        "revision": latest["revision"], "publicationVersion": latest["publicationVersion"]}).status_code == 200
    assert client.get(daily, headers=headers).json()["data"]["article"]["id"] == article["id"]


@pytest.mark.parametrize("change,error_key", [("remove", "employee_unmapped"),
    ("organization", "employee_binding_changed"), ("permission", "permission_denied")])
def test_reader_rechecks_binding_and_permissions_on_each_request(reader_env, app, client, change, error_key):
    config, mapping = reader_env
    session = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"}).json()["data"]
    if change == "remove":
        mapping["bindings"] = []
    elif change == "organization":
        mapping["bindings"][0]["organization"] = "org-b"
    else:
        app.state.test_identity.permissions.discard("fire.read")
    config.write_text(json.dumps(mapping), encoding="utf-8")
    response = client.get("/api/fire/v1/news", headers={"Authorization": "Bearer " + session["accessToken"]})
    assert response.status_code == 403 and response.json()["errorKey"] == error_key
