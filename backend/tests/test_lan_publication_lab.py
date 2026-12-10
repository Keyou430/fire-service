import json
from pathlib import Path
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import lanPublicationLab as lab

ORIGIN = "http://127.0.0.1:5174"
API = "/api/fire/admin/v1"


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return {"mode": lab.MODE, "origin": ORIGIN, "subnet": "127.0.0.0/24", "backend_port": 8767, "data_dir": str(lab.runtime_root() / "run" / "data"), "expires_at": int(time.time()) + 3600, "access_token": "test-ticket-" + "x" * 40}


@pytest.fixture
def application(config):
    value = lab.build_lab(config)
    yield value
    value.state.database.dispose()


@pytest.fixture
def client(application):
    with TestClient(application, base_url=ORIGIN) as value:
        yield value


def login(client, config):
    response = client.get("/auth/lan-test/access/" + config["access_token"], follow_redirects=False)
    assert response.status_code == 303
    session = client.get(API + "/session")
    assert session.status_code == 200, session.text
    value = session.json()["data"]
    client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": value["csrfToken"]})
    return response, value


def test_anonymous_and_production_cookies_cannot_enter(client):
    assert client.get(API + "/session").status_code == 401
    client.cookies.set("fire_session", "production-cookie-must-not-be-used")
    assert client.get(API + "/session").status_code == 401
    assert client.get("/").status_code == 401
    assert client.get("/auth/lan-test/access/wrong-ticket").status_code == 403


def test_test_cookie_and_banner_do_not_claim_real_sso(client, config):
    client.cookies.set("fire_session", "existing-production-cookie")
    response, session = login(client, config)
    assert response.headers["location"] == "/"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(lab.COOKIE + "=") and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.cookies.get("fire_session") == "existing-production-cookie"
    assert session["organization"] == "LAN_PUBLICATION_TEST"
    assert "fire.content.send" not in session["permissions"]
    assert "fire.weather.credentials.manage" not in session["permissions"]
    assert "独立测试库" in client.get("/").text
    statuses = client.get(API + "/integrations").json()["data"]
    assert set(statuses.values()) == {"not_connected"}
    assert client.get(API + "/manual-yiyi/capabilities").json()["data"]["available"] is False


def test_each_browser_gets_an_independent_session(client, application, config):
    _, first = login(client, config)
    with TestClient(application, base_url=ORIGIN) as second:
        _, another = login(second, config)
        assert first["subjectId"] != another["subjectId"]
        assert first["csrfToken"] != another["csrfToken"]
        assert client.cookies.get(lab.COOKIE) != second.cookies.get(lab.COOKIE)


def test_lab_keeps_yiyi_disabled_even_when_host_has_service_credentials(config, tmp_path, monkeypatch):
    settings = tmp_path / "yiyi.json"
    settings.write_text(json.dumps({"origin": "https://upstream.example.invalid",
        "organization": "LAN_PUBLICATION_TEST", "bindings": []}), encoding="utf-8")
    monkeypatch.setenv("FIRE_YIYI_CONFIG_FILE", str(settings))
    monkeypatch.setenv("FIRE_YIYI_TOKEN", "fixture-service-token")
    application = lab.build_lab(config)
    try:
        assert application.state.providers.manual_yiyi.connected is False
    finally:
        application.state.database.dispose()


def test_cross_origin_and_invalid_csrf_cannot_save(client, config):
    login(client, config)
    body = {"title": "测试", "content": "<p>测试正文</p>"}
    assert client.post(API + "/articles", json=body, headers={"Origin": "https://untrusted.example.invalid"}).status_code == 403
    assert client.post(API + "/articles", json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert client.get(API + "/articles").json()["data"]["items"] == []


def test_real_save_publish_update_and_withdraw(client, config):
    login(client, config)
    created = client.post(API + "/articles", json={"title": "内网发布测试", "content": "<p>真实测试草稿</p>", "kind": "news"})
    assert created.status_code == 200, created.text
    draft = created.json()["data"]
    assert draft["status"] == "draft"
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []
    url = API + "/articles/" + draft["id"]
    published = client.post(url + "/publish", json={"revision": draft["revision"], "publicationVersion": draft["publicationVersion"]})
    assert published.status_code == 200, published.text
    current = published.json()["data"]
    assert current["status"] == "published"
    assert client.get(url).json()["data"]["status"] == "published"
    assert client.get("/api/fire/v1/news").json()["data"]["items"][0]["title"] == "内网发布测试"
    rejected = client.put(url, json={"title": "不可直接修改已发布文章", "content": "<p>更新正文</p>", "kind": "news", "revision": current["revision"], "publicationVersion": current["publicationVersion"]})
    assert rejected.status_code == 409
    returned = client.post(url + "/withdraw", json={"revision": current["revision"], "publicationVersion": current["publicationVersion"]})
    assert returned.status_code == 200, returned.text
    current = returned.json()["data"]
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []
    saved = client.put(url, json={"title": "内网更新发布测试", "content": "<p>更新正文</p>", "kind": "news", "revision": current["revision"], "publicationVersion": current["publicationVersion"]})
    assert saved.status_code == 200, saved.text
    updated = saved.json()["data"]
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []
    republished = client.post(url + "/publish", json={"revision": updated["revision"], "publicationVersion": updated["publicationVersion"]})
    assert republished.status_code == 200, republished.text
    current = republished.json()["data"]
    assert client.get("/api/fire/v1/news").json()["data"]["items"][0]["title"] == "内网更新发布测试"
    withdrawn = client.post(url + "/withdraw", json={"revision": current["revision"], "publicationVersion": current["publicationVersion"]})
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["data"]["status"] == "draft"
    assert client.get("/api/fire/v1/news").json()["data"]["items"] == []


def test_invalid_content_and_scheduling_are_rejected(client, config):
    login(client, config)
    assert client.post(API + "/articles", json={"title": "  ", "content": "<p>测试</p>"}).status_code == 422
    assert client.post(API + "/articles/unknown/schedule", json={}).status_code == 409


def test_expired_sessions_and_links_are_rejected(client, config, application):
    login(client, config)
    application.state.lab_identity.expires_at = time.time() - 1
    config["expires_at"] = time.time() - 1
    assert client.get(API + "/session").status_code == 401
    assert client.get("/auth/lan-test/access/" + config["access_token"]).status_code == 403


def test_unexpected_host_is_rejected(client):
    assert client.get(API + "/session", headers={"Host": "untrusted.example.invalid"}).status_code == 403


def test_refuses_existing_database_without_test_marker(config):
    directory = Path(config["data_dir"])
    directory.mkdir(parents=True)
    (directory / "fire.db").write_bytes(b"do-not-modify")
    with pytest.raises(ValueError, match="without a lab marker"):
        lab.build_lab(config)
    assert (directory / "fire.db").read_bytes() == b"do-not-modify"


def test_refuses_data_outside_lab_root(config, tmp_path):
    config["data_dir"] = str(tmp_path / "production")
    with pytest.raises(ValueError, match="outside"):
        lab.build_lab(config)
    assert not Path(config["data_dir"]).exists()


@pytest.mark.parametrize("field,value", [("mode", "production"), ("origin", "https://example.invalid"), ("subnet", "0.0.0.0/0"), ("backend_port", 5174), ("access_token", "short")])
def test_invalid_configuration_is_rejected(config, field, value):
    config[field] = value
    with pytest.raises((ValueError, TypeError)):
        lab.validate_config(config)


def test_prepare_stores_ticket_only_outside_repository(config, tmp_path, monkeypatch):
    # 这里只检查生成文件，不启动 Node；固定查找结果，避免依赖宿主机是否安装 Node。
    node = tmp_path / "node"
    monkeypatch.setattr(lab.shutil, "which", lambda executable: str(node) if executable == "node" else None)
    result = lab.prepare(ORIGIN, "127.0.0.0/24", 8767, 1)
    private = json.loads(Path(result["config"]).read_text(encoding="utf-8"))
    assert Path(result["runtime"]).is_relative_to(lab.runtime_root())
    assert private["access_token"] not in json.dumps(result)
    assert private["access_token"] in Path(result["accessInstructions"]).read_text(encoding="utf-8")
    firewall = (Path(result["runtime"]) / "enable-firewall.ps1").read_text(encoding="utf-8-sig")
    assert "#Requires -RunAsAdministrator" in firewall
    assert str(node) in firewall
    assert "-LocalPort 5174" in firewall and "-RemoteAddress '127.0.0.0/24'" in firewall
    assert "Set-NetFirewallProfile" not in firewall


def test_production_default_identity_is_unchanged(application):
    from app.main import app
    from app.integrations import MissingIdentity
    assert isinstance(app.state.providers.identity, MissingIdentity)
    assert not isinstance(app.state.providers.identity, lab.LabIdentity)
