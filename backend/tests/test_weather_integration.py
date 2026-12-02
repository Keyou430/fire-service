"""Isolated HTTP contracts only; no real weather accounts or production requests."""
import json
from dataclasses import replace
from datetime import datetime, timezone

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from sqlalchemy import select, func, update

from app import models as m
from app.config import Settings
from app.integrations import Identity
from app.qweather import QWeather, WeatherFailure, configured_weather
from app.time import now, iso
from app.weather_sync import poll_once
from conftest import publish

BASE = "/api/fire/admin/v1"


def location(**changes):
    return {"revision": 0, "label": "隔离测试大厦", "latitude": 23.123456, "longitude": 113.123456,
        "source": "manual", "confirmed": True, **changes}


def current_payload():
    return {"metadata": {"attributions": ["TEST ONLY - not real weather"]}, "validTime": iso(now()),
        "condition": {"text": "测试少云"}, "temperature": {"value": 25, "unit": "°C"},
        "humidity": 0.38, "wind": {"speed": {"value": 2.3, "unit": "m/s"}}}


def source_alert(source_id="a", code="1025", kind="alert", supersedes=None, issued=None):
    return {"id": source_id, "issuedTime": iso(now() - 30 if issued is None else issued),
        "effectiveTime": iso(now() - 60), "expireTime": iso(now() + 3600),
        "messageType": {"code": kind, "supersedes": supersedes or []},
        "eventType": {"code": code, "name": "测试森林火险"}, "headline": "隔离测试预警",
        "description": "仅用于HTTP契约验证", "severity": "moderate"}


def alerts_payload(values=None):
    values = [source_alert()] if values is None else values
    return {"metadata": {"zeroResult": not values, "attributions": ["TEST ONLY"]}, "alerts": values}


@pytest.fixture
def weather_provider(app, tmp_path):
    key = Ed25519PrivateKey.generate()
    key_file = tmp_path / "isolated-test-key.pem"
    key_file.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    settings = replace(app.state.settings, qweather_api_host="isolated-test.qweatherapi.com",
        qweather_credential_id="TEST-KID", qweather_developer_id="TEST-ISS", qweather_project_id="TEST-SUB",
        qweather_private_key_file=str(key_file))
    state = {"current": current_payload(), "alerts": alerts_payload(), "status": 200, "requests": [], "hook": None}
    def handler(request):
        state["requests"].append(request)
        assert request.url.host == "isolated-test.qweatherapi.com"
        claims = jwt.decode(request.headers["Authorization"][7:], key.public_key(), algorithms=["EdDSA"], issuer="TEST-ISS")
        assert claims["sub"] == "TEST-SUB" and claims["exp"] - now() <= 900
        assert jwt.get_unverified_header(request.headers["Authorization"][7:])["kid"] == "TEST-KID"
        assert "key" not in request.url.params
        if state["hook"]:
            state["hook"]()
        target = "current" if request.url.path.startswith("/weather/v1/") else "alerts"
        status = state.get(target + "Status", state["status"])
        if status == "timeout":
            raise httpx.ReadTimeout("isolated timeout", request=request)
        return httpx.Response(status, json=state[target])
    provider = QWeather(settings, transport=httpx.MockTransport(handler))
    assert provider.connected
    app.state.providers.weather = provider
    state["provider"] = provider
    with app.state.database.begin() as db:
        db.add(m.WeatherSettings(organization="org-a", revision=1, enabled=True, poll_seconds=300, fresh_seconds=900,
            event_codes=json.dumps(["1025", "1026", "1041", "1077", "1084"]), updated_by="test-fixture"))
    return state


def poll(app):
    with app.state.database.begin() as db:
        db.execute(update(m.WeatherLocation).values(poll_after=0))
    poll_once(app.state.database, app.state.settings, app.state.providers)


def test_location_is_explicit_versioned_and_not_public(app, client):
    assert client.get(BASE + "/weather-monitor").json()["data"]["location"] is None
    assert client.put(BASE + "/weather-location", json=location()).status_code == 200
    first = client.get(BASE + "/weather-monitor").json()["data"]
    assert first["location"]["confirmedBy"] == "tester"
    assert first["location"]["queryLatitude"] == 23.12
    assert first["observation"] is None and first["observationStatus"] == "disabled"
    assert client.put(BASE + "/weather-location", json=location()).status_code == 409
    assert client.put(BASE + "/weather-location", json=location(revision=1, confirmed=False)).status_code == 422
    assert client.put(BASE + "/weather-location", json=location(revision=1), headers={"X-CSRF-Token": "invalid"}).status_code == 403
    app.state.test_identity.permissions.remove("fire.weather.configure")
    assert client.put(BASE + "/weather-location", json=location(revision=1)).status_code == 403
    assert client.get(BASE + "/weather-monitor").json()["data"]["location"] == first["location"]
    app.state.test_identity.permissions.remove("fire.weather.review")
    assert client.get(BASE + "/weather-monitor").status_code == 403
    client.cookies.clear()
    assert client.get(BASE + "/weather-monitor").status_code == 401


@pytest.mark.parametrize("changes", [{"latitude": 91}, {"longitude": -181}, {"label": "  "},
    {"source": "browser"}, {"source": "manual", "accuracy": 10},
    {"source": "browser", "accuracy": 10, "locatedAt": "2020-01-01T00:00:00Z"},
    {"source": "browser", "accuracy": 10, "locatedAt": "2026-11-24T08:00:00"}])
def test_invalid_location_does_not_change_saved_config(client, changes):
    assert client.put(BASE + "/weather-location", json=location()).status_code == 200
    assert client.put(BASE + "/weather-location", json=location(revision=1, **changes)).status_code == 422
    assert client.get(BASE + "/weather-monitor").json()["data"]["location"]["revision"] == 1


def test_browser_location_and_organization_isolation(app, client):
    payload = location(source="browser", accuracy=42.5, locatedAt=iso(now()))
    result = client.put(BASE + "/weather-location", json=payload)
    assert result.status_code == 200
    assert result.json()["data"]["accuracy"] == 42.5
    app.state.test_identity.current_identity = lambda *_: Identity("other-admin", "org-b", frozenset(app.state.test_identity.permissions), "p1", "csrf-test")
    assert client.get(BASE + "/weather-monitor").json()["data"]["location"] is None
    assert client.put(BASE + "/weather-location", json=location()).status_code == 200
    with app.state.database() as db:
        assert db.get(m.WeatherLocation, "org-a").confirmed_by == "tester"
        assert db.get(m.WeatherLocation, "org-b").confirmed_by == "other-admin"


def test_missing_or_invalid_credentials_never_request(app):
    assert not configured_weather(Settings()).connected
    bad = replace(app.state.settings, qweather_api_host="evil.invalid/path", qweather_credential_id="x")
    provider = QWeather(bad, transport=httpx.MockTransport(lambda _: pytest.fail("must not request")))
    assert not provider.connected and provider.status == "invalid_config"
    with pytest.raises(WeatherFailure):
        provider.current(location())


def test_poll_uses_fixed_coordinates_and_deduplicates(app, client, weather_provider):
    assert client.put(BASE + "/weather-location", json=location()).status_code == 200
    poll(app)
    result = client.get(BASE + "/weather-monitor").json()["data"]
    assert result["observationStatus"] == result["alertsStatus"] == "fresh"
    assert result["observation"]["humidity"] == 38
    assert result["observation"]["attributions"] == ["TEST ONLY - not real weather"]
    assert [r.url.path for r in weather_provider["requests"]] == ["/weather/v1/current/23.12/113.12", "/weatheralert/v1/current/23.12/113.12"]
    poll(app)
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.WeatherAlert)) == 1
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 1
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
        assert db.scalar(select(func.count()).select_from(m.Article)) == 0
        assert db.scalar(select(func.count()).select_from(m.AlertDecision)) == 0
    serialized = json.dumps(result)
    assert "TEST-KID" not in serialized and "PRIVATE KEY" not in serialized


@pytest.mark.parametrize("status,error", [(401, "weather_credentials_rejected"), (429, "weather_rate_limited"),
    (503, "weather_provider_failed"), (302, "weather_provider_failed"), ("timeout", "weather_timeout")])
def test_faults_keep_last_data_without_claiming_no_alert(app, client, weather_provider, status, error):
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    before = client.get(BASE + "/weather-monitor").json()["data"]
    weather_provider["status"] = status
    poll(app)
    after = client.get(BASE + "/weather-monitor").json()["data"]
    assert after["observation"] == before["observation"]
    assert after["alertsCheckedAt"] == before["alertsCheckedAt"]
    assert after["observationStatus"] == after["alertsStatus"] == "error"
    assert after["alertsError"] == error
    with app.state.database() as db:
        assert db.scalar(select(m.WeatherAlert)).status == "active"


@pytest.mark.parametrize("malformed", [{}, {"metadata": {"zeroResult": False, "attributions": ["TEST"]}, "alerts": []},
    {"metadata": {"zeroResult": True, "attributions": ["TEST"]}, "alerts": [source_alert()]},
    {"metadata": {"zeroResult": True, "attributions": ["TEST"]}}])
def test_incomplete_alert_response_never_ends_alerts(app, client, weather_provider, malformed):
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    weather_provider["alerts"] = malformed
    poll(app)
    result = client.get(BASE + "/weather-monitor").json()["data"]
    assert result["observationStatus"] == "fresh" and result["alertsError"] == "weather_invalid_response"
    with app.state.database() as db:
        assert db.scalar(select(m.WeatherAlert)).status == "active"


def test_lifecycle_update_cancel_empty_and_no_resurrection(app, client, weather_provider):
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    weather_provider["alerts"] = alerts_payload([source_alert("b", kind="update", supersedes=["a"], issued=now()-20)])
    poll(app)
    with app.state.database() as db:
        states = {a.source_id: a.status for a in db.scalars(select(m.WeatherAlert))}
        assert states == {"a": "superseded", "b": "active"}
    weather_provider["alerts"] = alerts_payload([source_alert("c", kind="cancel", supersedes=["b"], issued=now()-10)])
    poll(app)
    with app.state.database() as db:
        states = {a.source_id: a.status for a in db.scalars(select(m.WeatherAlert))}
        assert states == {"a": "superseded", "b": "cancelled", "c": "cancelled"}
    weather_provider["alerts"] = alerts_payload([source_alert("a")])
    poll(app)
    with app.state.database() as db:
        assert db.scalar(select(m.WeatherAlert).where(m.WeatherAlert.source_id == "a")).status == "superseded"
    weather_provider["alerts"] = alerts_payload([source_alert("d")])
    poll(app)
    weather_provider["alerts"] = alerts_payload([])
    poll(app)
    with app.state.database() as db:
        assert db.scalar(select(m.WeatherAlert).where(m.WeatherAlert.source_id == "d")).status == "ended"


def test_unrelated_categories_do_not_notify(app, client, weather_provider):
    client.put(BASE + "/weather-location", json=location())
    weather_provider["alerts"] = alerts_payload([source_alert(code="1003")])
    poll(app)
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 0


def test_inflight_result_is_discarded_after_location_change(app, client, weather_provider):
    client.put(BASE + "/weather-location", json=location())
    def switch():
        weather_provider["hook"] = None
        result = client.put(BASE + "/weather-location", json=location(revision=1, latitude=24.5))
        assert result.status_code == 200
    weather_provider["hook"] = switch
    poll(app)
    result = client.get(BASE + "/weather-monitor").json()["data"]
    assert result["location"]["revision"] == 2 and result["observation"] is None
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.WeatherAlert)) == 0


def test_freshness_and_location_changes_invalidate_weather_and_pending_notification(app, client, article, weather_provider):
    from app.weather_monitor import alert_data_ready
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    item = client.get(BASE + "/weather-alerts").json()["data"]["items"][0]
    with app.state.database.begin() as db:
        db.get(m.WeatherLocation, "org-a").alerts_checked_at = now() - 901
        assert not alert_data_ready(db, db.get(m.WeatherAlert, item["id"]))
    assert client.put(BASE + "/weather-location", json=location(revision=1, longitude=114.5)).status_code == 200
    with app.state.database() as db:
        assert db.get(m.WeatherAlert, item["id"]).status == "location_changed"
        assert db.scalar(select(m.AdminNotification)).status == "blocked"


def test_same_id_content_change_invalidates_old_version(app, client, weather_provider):
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    weather_provider["alerts"]["alerts"][0]["severity"] = "severe"
    poll(app)
    with app.state.database() as db:
        item = db.scalar(select(m.WeatherAlert))
        assert item.revision == 2
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 2
        statuses = list(db.scalars(select(m.AdminNotification.status).order_by(m.AdminNotification.alert_revision)))
        assert statuses == ["blocked", "pending"]


def test_poll_requires_location_and_honors_interval_and_lease(app, client, weather_provider):
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert weather_provider["requests"] == []
    client.put(BASE + "/weather-location", json=location())
    poll_once(app.state.database, app.state.settings, app.state.providers)
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert len(weather_provider["requests"]) == 2
    with app.state.database.begin() as db:
        lease = db.get(m.WorkerState, "weather")
        lease.owner, lease.lease_until = "other-worker", now() + 120
    poll(app)
    assert len(weather_provider["requests"]) == 2


def test_attribution_refresh_does_not_create_duplicate_alert_and_location_keeps_ended_history(app, client, weather_provider):
    client.put(BASE + "/weather-location", json=location())
    poll(app)
    weather_provider["alerts"]["metadata"]["attributions"] = ["UPDATED TEST ATTRIBUTION"]
    poll(app)
    with app.state.database() as db:
        item = db.scalar(select(m.WeatherAlert))
        assert item.revision == 1 and json.loads(item.attributions) == ["UPDATED TEST ATTRIBUTION"]
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 1
    weather_provider["alerts"] = alerts_payload([])
    poll(app)
    with app.state.database() as db:
        item = db.scalar(select(m.WeatherAlert))
        ended_revision = item.revision
        assert item.status == "ended"
    client.put(BASE + "/weather-location", json=location(revision=1, latitude=25))
    with app.state.database() as db:
        item = db.scalar(select(m.WeatherAlert))
        assert item.status == "ended" and item.revision == ended_revision
        assert set(db.scalars(select(m.AdminNotification.status))) == {"blocked"}


@pytest.mark.parametrize("host", ["isolated-test.qweatherapi.com", "isolated-test.xy.qweatherapi.com"])
def test_account_api_host_accepts_documented_subdomains(weather_provider, host):
    requests = []
    def handler(request):
        requests.append(request)
        assert request.url.host == host
        return httpx.Response(200, json=current_payload())
    settings = replace(weather_provider["provider"].settings, qweather_api_host=host)
    provider = QWeather(settings, transport=httpx.MockTransport(handler))
    assert provider.connected
    assert provider.current(location())["humidity"] == 38
    assert len(requests) == 1


@pytest.mark.parametrize("host", ["qweatherapi.com", "test.qweatherapi.com.evil.invalid", "test.qweatherapi.com/path",
    "https://test.qweatherapi.com", "test.qweatherapi.com:443", "test..qweatherapi.com", "-test.qweatherapi.com",
    "test-.qweatherapi.com", "test@host.qweatherapi.com"])
def test_account_api_host_rejects_non_host_or_untrusted_domain(weather_provider, host):
    settings = replace(weather_provider["provider"].settings, qweather_api_host=host)
    provider = QWeather(settings, transport=httpx.MockTransport(lambda _: pytest.fail("invalid host must never request")))
    assert not provider.connected and provider.status == "invalid_config"
    with pytest.raises(WeatherFailure):
        provider.current(location())
