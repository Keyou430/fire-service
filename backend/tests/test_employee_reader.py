import json
import hashlib
import re

import httpx
import pytest
from sqlalchemy import text, update

from app.models import Article
from conftest import publish


def test_host_exchange_then_read_published_article(app, client, article, tmp_path, monkeypatch):
    config = tmp_path / "reader.json"
    config.write_text(json.dumps({"subjectPath": ["employeeId"], "organizationPath": ["unitId"],
        "bindings": [{"employee": "e-27", "unit": "u-5", "subject": "tester", "organization": "org-a"}]}))
    monkeypatch.setenv("FIRE_BDC_READER_CONFIG", str(config))
    monkeypatch.delenv("FIRE_BDC_READER_SIGNING_KEY", raising=False)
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
    monkeypatch.delenv("FIRE_BDC_READER_SIGNING_KEY", raising=False)
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(200,
        json={"code": 200, "data": {"employeeId": "e-27", "unitId": "u-5"}}))
    return config, mapping


def test_reader_without_signing_key_stores_only_digest_and_survives_app_restart(reader_env, app, client, article):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.integrations import Providers
    from app.yiyi_fixed import MissingConfiguredYiyi

    assert publish(client, article).status_code == 200
    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 200, response.text
    session = response.json()["data"]
    token = session["accessToken"]
    assert re.fullmatch(r"bdc-reader\.[A-Za-z0-9_-]{43}", token)
    with app.state.database() as db:
        row = db.execute(text("SELECT * FROM employee_reader_sessions")).mappings().one()
        assert row["digest"] == hashlib.sha256(token.encode()).hexdigest()
        assert row["subject"] == "tester" and row["organization"] == "org-a"
        assert row["employee"] == "e-27" and row["unit"] == "u-5"
        assert row["expires_at"] - row["issued_at"] == 300
        assert "fixture-business" not in str(dict(row)) and token not in str(dict(row))
    restarted = create_app(app.state.settings, Providers(identity=app.state.test_identity, manual_yiyi=MissingConfiguredYiyi()))
    try:
        with TestClient(restarted) as reader:
            headers = {"Authorization": "Bearer " + token}
            assert reader.get("/api/fire/v1/news", headers=headers).json()["data"]["items"][0]["id"] == article["id"]
            assert reader.get("/api/fire/admin/v1/session", headers=headers).status_code == 403
            assert reader.post("/api/fire/admin/v1/articles", headers=headers, json={"title": "禁止", "content": ""}).status_code == 403
        changed = token[:-1] + ("A" if token[-1] != "A" else "B")
        expired_response = client.get("/api/fire/v1/news", headers={"Authorization": "Bearer " + changed})
        assert expired_response.status_code == 401
    finally:
        restarted.state.database.dispose()


def test_reader_sessions_expire_and_are_cleaned_during_next_exchange(reader_env, app, client, monkeypatch):
    from app.employee_reader import now

    issued = now()
    monkeypatch.setattr("app.employee_reader.now", lambda: issued)
    first = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert first.status_code == 200, first.text
    first_token = first.json()["data"]["accessToken"]
    monkeypatch.setattr("app.employee_reader.now", lambda: issued + 300)
    denied = client.get("/api/fire/v1/news", headers={"Authorization": "Bearer " + first_token})
    assert denied.status_code == 401 and denied.json()["errorKey"] == "employee_session_expired"
    second = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert second.status_code == 200 and second.json()["data"]["accessToken"] != first_token
    with app.state.database() as db:
        assert db.execute(text("SELECT count(*) FROM employee_reader_sessions")).scalar_one() == 1


@pytest.mark.parametrize("token", ["bdc-reader." + "A" * 43, "bdc-reader.legacy.jwt.signature", "bdc-reader.short"])
def test_reader_rejects_unknown_or_legacy_signed_sessions(reader_env, client, token):
    response = client.get("/api/fire/v1/news", headers={"Authorization": "Bearer " + token})
    assert response.status_code == 401 and response.json()["errorKey"] == "employee_session_expired"


def test_reader_session_is_bound_to_its_origin(reader_env, app, client):
    from dataclasses import replace

    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 200, response.text
    app.state.settings = replace(app.state.settings, public_origin="https://other.example.test")
    denied = client.get("/api/fire/v1/news", headers={"Authorization": "Bearer " + response.json()["data"]["accessToken"]})
    assert denied.status_code == 401 and denied.json()["errorKey"] == "employee_session_expired"


@pytest.mark.parametrize("status,body,expected", [(401, {}, 401), (403, {}, 403),
    (200, {"code": 401}, 401), (200, {"code": 403}, 403), (200, {"code": 200, "data": None}, 502)])
def test_reader_does_not_issue_session_when_existing_login_cannot_be_verified(reader_env, app, client, monkeypatch, status, body, expected):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(status, json=body))
    response = client.post("/api/fire/v1/employee-session", headers={"token": "unverified-business"})
    assert response.status_code == expected and "accessToken" not in response.text
    with app.state.database() as db:
        assert db.execute(text("SELECT count(*) FROM employee_reader_sessions")).scalar_one() == 0


def test_reader_session_migration_preserves_existing_content(tmp_path):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from app.config import Settings
    from app.db import connect, migrate

    settings = Settings(data_dir=tmp_path)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "0010_cos_image_url")
    database = connect(settings)
    try:
        with database.begin() as db:
            db.add(Article(id="prior-content", organization="org-a", revision=7, published_revision=5))
        migrate(settings)
        with database() as db:
            item = db.get(Article, "prior-content")
            assert (item.organization, item.revision, item.published_revision) == ("org-a", 7, 5)
            assert db.execute(text("SELECT count(*) FROM employee_reader_sessions")).scalar_one() == 0
            assert db.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0011_reader_sessions"
    finally:
        database.dispose()


def test_restored_backup_invalidates_existing_reader_sessions(reader_env, app, client, tmp_path):
    import sqlite3
    from app.backup import full_backup, restore_isolated

    response = client.post("/api/fire/v1/employee-session", headers={"token": "fixture-business"})
    assert response.status_code == 200, response.text
    backup = tmp_path.parent / (tmp_path.name + "-reader-backup")
    restored = tmp_path.parent / (tmp_path.name + "-reader-restore")
    full_backup(app.state.settings, backup)
    restore_isolated(app.state.settings, backup, restored)
    with sqlite3.connect(restored / "fire.db") as db:
        assert db.execute("SELECT count(*) FROM employee_reader_sessions").fetchone()[0] == 0
    headers = {"Authorization": "Bearer " + response.json()["data"]["accessToken"]}
    assert client.get("/api/fire/v1/news", headers=headers).status_code == 200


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
