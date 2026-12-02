from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.models import WeatherAlert, Dispatch, AdminNotification, AlertDecision
from app.main import create_app
from app.weather import upsert_alert
from app.time import now
from conftest import publish


def alert(app):
    with app.state.database.begin() as db:
        item = WeatherAlert(organization="org-a", source="authorized-test-source", source_id="alert-a", revision=1,
                  title="测试预警", description="仅测试，不是真实天气", category="fire-risk", region="test-region",
                  status="active", valid_from=now()-60, expires_at=now()+3600, observed_at=now())
        db.add(item)
        db.flush()
        return item.id


def test_production_has_no_default_login_or_claimed_integrations(tmp_path):
    from app.config import Settings
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.get("/auth/shuguan/start").status_code == 503
        assert client.get("/api/fire/admin/v1/session").status_code == 401
        assert client.post("/api/fire/admin/v1/articles", json={"title": "x", "content": "x"}).status_code == 401
        assert client.get("/readyz").status_code == 503
    app.state.database.dispose()


def test_ignoring_or_viewing_never_broadcasts(app, client):
    alert_id = alert(app)
    client.get("/api/fire/admin/v1/weather-alerts")
    result = client.post(f"/api/fire/admin/v1/weather-alerts/{alert_id}/decisions", json={"revision": 1, "action": "ignore"})
    assert result.status_code == 200 and "dispatch" not in result.json()["data"]
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(Dispatch)) == 0


def test_weather_broadcast_is_retired_and_decisions_preserve_version_checks(app, client, article):
    alert_id = alert(app)
    payload = {"revision": 1, "action": "approve", "dispatch": {"articleId": article["id"]}}
    assert client.post(f"/api/fire/admin/v1/weather-alerts/{alert_id}/decisions", json=payload).status_code == 422
    assert client.post(f"/api/fire/admin/v1/weather-alerts/{alert_id}/decisions", json={"revision": 2, "action": "defer"}).status_code == 409
    app.state.test_identity.permissions.remove("fire.weather.review")
    assert client.post(f"/api/fire/admin/v1/weather-alerts/{alert_id}/decisions", json={"revision": 1, "action": "defer"}).status_code == 403
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(Dispatch)) == 0


def test_external_alert_dedup_only_creates_admin_outbox(app):
    value = {"sourceId": "external-test", "revision": 1, "title": "测试", "description": "测试资料", "category": "fire-risk", "region": "test-region", "status": "active", "validFrom": now()-60, "expiresAt": now()+3600, "observedAt": now()}
    with app.state.database.begin() as db:
        assert upsert_alert(db, "org-a", "test-source", value, {"fire-risk"}, "different-region") is None
        upsert_alert(db, "org-a", "test-source", value, {"fire-risk"}, "test-region")
        upsert_alert(db, "org-a", "test-source", value, {"fire-risk"}, "test-region")
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(AdminNotification)) == 1
        assert db.scalar(select(func.count()).select_from(Dispatch)) == 0
        assert db.scalar(select(func.count()).select_from(AlertDecision)) == 0


def test_inspection_reminders_are_not_exposed_by_fire_service(client, app):
    # Inspection reminders run in Feishu; the independent fire service has no API for them.
    for method, url in (("GET", "/api/fire/admin/v1/reminder-config"),
                        ("POST", "/api/fire/admin/v1/reminder-config"),
                        ("POST", "/api/fire/admin/v1/reminder-config/legacy/activate"),
                        ("POST", "/api/fire/admin/v1/reminder-config/legacy/pause"),
                        ("GET", "/api/fire/admin/v1/recipients"),
                        ("GET", "/api/fire/admin/v1/reminder-events")):
        assert client.request(method, url, json={}).status_code == 404
    contract = app.openapi()
    assert not any("reminder" in route or route.endswith("/recipients") for route in contract["paths"])
    assert not any("Reminder" in name for name in contract["components"]["schemas"])
