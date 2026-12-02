"""Linkage regression using isolated source payloads; never calls real weather or Yiyi."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import sqlite3
from dataclasses import replace
from threading import Barrier
import httpx
import pytest
from sqlalchemy import select, func
from fastapi.testclient import TestClient
from app import models as m, weather_content, weather_sync, worker, manual_yiyi, yiyi_schedule
from app.backup import full_backup, restore_isolated
from app.errors import DomainError
from app.integrations import weather_for
from app.time import now
from test_weather_settings import managed, configure
from test_manual_yiyi import yiyi, confirm
from test_yiyi_schedule import timer, appointment, tick, get_task
from test_local_fixed_yiyi import setup_bridge, send
from conftest import publish, transition

BASE = "/api/fire/admin/v1"


@pytest.fixture
def source(app, client, managed):
    configure(client, managed)
    weather_sync.poll_once(app.state.database, app.state.settings, app.state.providers)
    with app.state.database() as db:
        return db.scalar(select(m.WeatherAlert)).id


def generate(client, source, revision=1):
    return client.post(BASE + "/weather-alerts/" + source + "/article-draft", json={"revision": revision})


def draft(client, source):
    response = generate(client, source)
    assert response.status_code == 200, response.text
    return response.json()["data"]["article"]


def links(client, article, public=False):
    prefix = "/api/fire/v1/news/" if public else BASE + "/articles/"
    return client.get(prefix + article["id"] + "/links")


def mutate(app, source, target, field, value):
    with app.state.database.begin() as db:
        identity = source if target == m.WeatherAlert else "org-a"
        setattr(db.get(target, identity), field, value)


@pytest.mark.parametrize("permission", ["fire.weather.review", "fire.content.edit"])
def test_generate_requires_both_permissions(app, client, source, permission):
    app.state.test_identity.permissions.remove(permission)
    assert generate(client, source).status_code == 403
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Article)) == 0


def test_generation_is_draft_idempotent_audited_and_publicly_hidden(app, client, source):
    first = generate(client, source).json()["data"]
    second = generate(client, source).json()["data"]
    assert first["created"] and not second["created"]
    assert first["article"]["id"] == second["article"]["id"]
    article = first["article"]
    assert article["kind"] == "news" and article["status"] == "draft"
    assert "本单位提醒" in article["content"] and "生效时间" in article["content"]
    assert links(client, article, public=True).status_code == 404
    value = links(client, article).json()["data"]["weather"]
    assert value["alertId"] == source and value["status"] == "active" and value["capturedAt"]
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Article)) == 1
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
        assert db.scalar(select(func.count()).select_from(m.PublicationJob)) == 0
        assert db.get(m.WeatherArticleLink, article["id"]).created_by == "tester"


def test_concurrent_generation_creates_one_article(app, client, source):
    barrier = Barrier(2)
    identity = app.state.providers.identity.current_identity("tester", "org-a")
    def create():
        with app.state.database() as db:
            barrier.wait()
            item, created = weather_content.generate_draft(db, identity, source, 1)
            value = item.id
            db.commit()
            return value, created
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: create(), range(2)))
    assert results[0][0] == results[1][0]
    assert sorted(value[1] for value in results) == [False, True]


def test_external_html_is_text_not_executable(app, client, source):
    mutate(app, source, m.WeatherAlert, "description", '<img src="https://evil.test/x" onerror="alert(1)"><script>bad()</script>')
    article = draft(client, source)
    assert "<img" not in article["content"] and "<script" not in article["content"]
    assert "&lt;img" in article["content"]


@pytest.mark.parametrize("target,field,value,key", [
    (m.WeatherAlert,"revision",2,"weather_source_changed"),
    (m.WeatherAlert,"source_digest","changed","weather_source_changed"),
    (m.WeatherAlert,"status","cancelled","weather_source_inactive"),
    (m.WeatherAlert,"expires_at",1,"weather_source_inactive"),
    (m.WeatherLocation,"alerts_error","weather_timeout","weather_source_unavailable"),
    (m.WeatherLocation,"alerts_checked_at",1,"weather_source_unavailable"),
    (m.WeatherLocation,"revision",2,"weather_source_changed"),
    (m.WeatherSettings,"revision",2,"weather_source_changed"),
    (m.WeatherSettings,"enabled",False,"weather_source_unavailable"),
    (m.WeatherCredentials,"revision",2,"weather_source_changed"),
])
def test_publish_fails_closed_for_source_changes(app, client, source, target, field, value, key):
    article = draft(client, source)
    mutate(app, source, target, field, value)
    response = publish(client, article)
    assert response.status_code == 409 and response.json()["errorKey"] == key
    assert links(client, article).json()["data"]["weather"]["reason"]
    assert client.get(BASE + "/articles/" + article["id"]).json()["data"]["content"] == article["content"]


def test_source_scope_and_csrf_are_enforced(app, client, source):
    assert generate(client, "not-found").status_code == 404
    assert client.post(BASE + "/weather-alerts/" + source + "/article-draft", json={"revision": 1}, headers={"X-CSRF-Token": "bad"}).status_code == 403
    mutate(app, source, m.WeatherAlert, "organization", "org-b")
    assert generate(client, source).status_code == 404


def test_new_source_revision_never_overwrites_edited_draft(app, client, source):
    article = draft(client, source)
    update = client.put(BASE + "/articles/" + article["id"], json={"revision": 1, "publicationVersion": 1,
        "title": "管理员已修改", "content": "<p>保留编辑</p>"}).json()["data"]
    mutate(app, source, m.WeatherAlert, "revision", 2)
    assert generate(client, source).status_code == 409
    fresh = generate(client, source, 2).json()["data"]["article"]
    assert fresh["id"] != article["id"]
    assert client.get(BASE + "/articles/" + article["id"]).json()["data"]["title"] == update["title"]


def test_notice_selection_scope_withdrawal_and_reader_privacy(app, client, source):
    article = draft(client, source)
    notice = client.post(BASE + "/articles", json={"title":"固定宣导", "content":"<p>人离断电</p>", "kind":"notice"}).json()["data"]
    published = publish(client, notice).json()["data"]
    payload = {"revision":article["revision"],"publicationVersion":article["publicationVersion"],"noticeIds":[notice["id"]]}
    assert client.put(BASE + "/articles/" + article["id"] + "/links", json={**payload,"noticeIds":[notice["id"],notice["id"]]}).status_code == 422
    article = client.put(BASE + "/articles/" + article["id"] + "/links", json=payload).json()["data"]
    formal = publish(client, article).json()["data"]
    assert links(client, formal, True).json()["data"]["notices"][0]["id"] == notice["id"]
    transition(client, published, "withdraw")
    result = links(client, formal, True).json()["data"]
    assert result["notices"][0]["id"] is None and not result["noticeIds"]
    assert result["notices"][0]["available"] is False
    with app.state.database() as db:
        with pytest.raises(DomainError) as error:
            weather_content.require_current(db, db.get(m.Article, formal["id"]))
        assert error.value.key == "weather_notice_unavailable"
    mutate(app, source, m.WeatherAlert, "status", "cancelled")
    assert client.get("/api/fire/v1/news/" + formal["id"]).status_code == 200
    assert links(client, formal, True).json()["data"]["weather"]["status"] == "review_required"
    app.state.test_identity.permissions = {"fire.read"}
    assert links(client, formal).status_code == 403
    assert links(client, formal, True).status_code == 200


def test_cross_org_and_unpublished_notices_rejected(app, client, source):
    article = draft(client, source)
    notice = client.post(BASE + "/articles", json={"title":"草稿宣导","content":"<p>知识</p>","kind":"notice"}).json()["data"]
    path = BASE + "/articles/" + article["id"] + "/links"
    payload = {"revision":1,"publicationVersion":1,"noticeIds":[notice["id"]]}
    assert client.put(path,json=payload).status_code == 409
    publish(client, notice)
    with app.state.database.begin() as db:
        db.get(m.Article,notice["id"]).organization = "org-b"
    assert client.put(path,json=payload).status_code == 409
    assert client.get(BASE + "/notice-options").json()["data"]["items"] == []


def test_scheduled_publication_blocks_on_expired_source(app, client, source, monkeypatch):
    article = draft(client, source)
    target = (now() // 60 + 2) * 60
    result = transition(client, article, "schedule", scheduledAt=datetime.fromtimestamp(target,timezone.utc).isoformat())
    assert result.status_code == 200, result.text
    mutate(app, source, m.WeatherAlert, "expires_at", 1)
    monkeypatch.setattr(worker,"now",lambda:target+1)
    assert worker.run_once(app.state.database,app.state.settings,app.state.providers) == {"published":0,"blocked":1}
    current = client.get(BASE + "/articles/" + article["id"]).json()["data"]
    assert current["status"] == "draft" and current["publicationReason"] == "weather_source_inactive"


def test_formal_immediate_and_scheduled_send_check_source(app,client,source,yiyi,timer):
    article = publish(client,draft(client,source)).json()["data"]
    _, task = appointment(client,article,timer)
    mutate(app,source,m.WeatherAlert,"status","cancelled")
    response = client.post(BASE + "/articles/" + article["id"] + "/yiyi/previews", json={"publishedRevision":article["revision"],"publicationVersion":article["publicationVersion"],"scope":"all","memberIds":[]})
    assert response.status_code == 409 and response.json()["errorKey"] == "weather_source_inactive"
    timer["time"] += 660
    assert tick(app)["blocked"] == 1 and not yiyi.sent
    assert get_task(client,task)["status"] == "blocked"
    assert tick(app) == {"submitted":0,"blocked":0}


def test_local_fixed_two_immediate_and_due_send_check_source(app,client,source,tmp_path,monkeypatch):
    calls = setup_bridge(app,client,tmp_path)
    article = publish(client,draft(client,source)).json()["data"]
    target = (now() // 60 + 2) * 60
    assert send(client,article,sendMode="schedule",scheduledAt=datetime.fromtimestamp(target,timezone.utc).isoformat()).status_code == 200
    mutate(app,source,m.WeatherAlert,"expires_at",1)
    assert send(client,article,requestKey="fixed-expired-source-002").status_code == 409
    import localFixedYiyiSchedule as local
    monkeypatch.setattr(local,"now",lambda:target+1)
    assert local.run_once(app)["blocked"] == 1
    assert not calls
    assert local.run_once(app) == {"executed":0,"blocked":0}
    with app.state.fixed_two_test.connect() as db:
        value = json.loads(db.execute("SELECT result FROM sends").fetchone()[0])
    assert value["status"] == "blocked" and value["blockReason"] == "weather_source_inactive"


def test_backup_preserves_linkage_and_disables_restored_jobs(app,client,source,tmp_path):
    article = draft(client,source)
    backup, restored = tmp_path.parent / (tmp_path.name + "-backup"), tmp_path.parent / (tmp_path.name + "-restored")
    assert full_backup(app.state.settings,backup)["verified"]
    assert restore_isolated(app.state.settings,backup,restored)["liveJobsDisabled"]
    with sqlite3.connect(restored / "fire.db") as db:
        assert db.execute("SELECT article_id,alert_id FROM weather_article_links").fetchone() == (article["id"],source)
        assert db.execute("SELECT enabled FROM weather_settings").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_api_key_is_write_only_header_auth_and_backed_up(app,client,tmp_path):
    from app.weather_settings import ManagedWeather
    from test_weather_settings import policy
    from test_weather_integration import location,current_payload,alerts_payload
    fake = "ISOLATEDTESTKEY0123456789abcdef"
    requests = []
    def handler(request):
        requests.append(request)
        assert request.headers.get("X-QW-Api-Key") == fake
        assert "authorization" not in request.headers and "key" not in request.url.params
        return httpx.Response(200,json=current_payload() if request.url.path.startswith("/weather/v1/") else alerts_payload())
    app.state.providers.weather = ManagedWeather(app.state.settings,httpx.MockTransport(handler))
    data = {"revision":0,"authType":"api_key","apiHost":"isolated.qweatherapi.com","projectId":"TEST-PROJECT","apiKey":fake}
    response = client.put(BASE + "/weather-credentials",json=data)
    assert response.status_code == 200, response.text
    assert fake not in response.text and response.json()["data"]["hasApiKey"] and not response.json()["data"]["hasPrivateKey"]
    assert client.put(BASE + "/weather-settings",json=policy(enabled=True)).status_code == 200
    assert client.put(BASE + "/weather-location",json=location()).status_code == 200
    weather_sync.poll_once(app.state.database,app.state.settings,app.state.providers)
    assert len(requests) == 2
    with app.state.database() as db:
        credentials = db.get(m.WeatherCredentials,"org-a")
        assert credentials.auth_type == "api_key" and fake not in credentials.api_host
        assert weather_for(app.state.providers,db,"org-a").connected
    backup = tmp_path.parent / (tmp_path.name + "-api-key-backup")
    full_backup(app.state.settings,backup)
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf8"))
    assert any(item["path"].endswith(".key") for item in manifest["files"])
    assert fake not in json.dumps(manifest)


def test_source_change_during_formal_confirmation_never_claims_or_sends(app,client,source,yiyi):
    from test_manual_yiyi import preview
    article = publish(client,draft(client,source)).json()["data"]
    snapshot = preview(client,article).json()["data"]
    yiyi.on_resolve = lambda: mutate(app,source,m.WeatherAlert,"status","cancelled")
    response = confirm(client,snapshot)
    assert response.status_code == 409 and response.json()["errorKey"] == "weather_source_inactive"
    assert not yiyi.sent
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0


def test_source_change_after_scheduled_claim_is_blocked_without_replay(app,client,source,yiyi,timer,monkeypatch):
    article = publish(client,draft(client,source)).json()["data"]
    _, task = appointment(client,article,timer)
    original = manual_yiyi.submit_claimed
    def intervene(db,provider,identity,task_id):
        mutate(app,source,m.WeatherAlert,"status","cancelled")
        return original(db,provider,identity,task_id)
    monkeypatch.setattr(manual_yiyi,"submit_claimed",intervene)
    timer["time"] += 660
    assert tick(app)["blocked"] == 1 and not yiyi.sent
    assert get_task(client,task)["status"] == "blocked"
    assert tick(app) == {"submitted":0,"blocked":0}
