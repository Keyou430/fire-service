"""Backend-managed weather configuration. All network and credentials are isolated test data."""
import json
import os
import sqlite3
from dataclasses import replace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from sqlalchemy import select, func

from app import models as m
from app.config import Settings
from app.errors import DomainError
from app.integrations import Identity, configured_providers, weather_for
from app.time import now
from app.weather_monitor import alert_data_ready
from app.weather_settings import ManagedWeather, secret_path
from app.weather_sync import poll_once
from test_weather_integration import BASE, location, current_payload, alerts_payload
from conftest import publish


def policy(**changes):
    return {"revision": 0, "enabled": False, "pollSeconds": 300, "freshSeconds": 900,
        "eventCodes": ["1025", "1026", "1041", "1077", "1084"], **changes}


def pem(key):
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


@pytest.fixture
def managed(app):
    key = Ed25519PrivateKey.generate()
    state = {"key": key, "keys": [key], "current": current_payload(), "alerts": alerts_payload(), "requests": [], "hook": None}
    def handler(request):
        state["requests"].append(request)
        assert request.url.host == "backend-test.xy.qweatherapi.com"
        token = request.headers["Authorization"][7:]
        claims = None
        for candidate in state["keys"]:
            try:
                claims = jwt.decode(token, candidate.public_key(), algorithms=["EdDSA"], issuer="TEST-DEV")
                break
            except jwt.InvalidSignatureError:
                continue
        assert claims and claims["sub"] == "TEST-PROJECT"
        assert jwt.get_unverified_header(token)["kid"] == "TEST-CREDENTIAL"
        if state["hook"]:
            state["hook"]()
        return httpx.Response(200, json=state["current"] if request.url.path.startswith("/weather/v1/") else state["alerts"])
    state["transport"] = httpx.MockTransport(handler)
    app.state.providers.weather = ManagedWeather(app.state.settings, transport=state["transport"])
    state["credentials"] = {"revision": 0, "apiHost": "backend-test.xy.qweatherapi.com",
        "credentialId": "TEST-CREDENTIAL", "developerId": "TEST-DEV", "projectId": "TEST-PROJECT", "privateKey": pem(key)}
    return state


def configure(client, state):
    assert client.put(BASE + "/weather-credentials", json=state["credentials"]).status_code == 200
    response = client.put(BASE + "/weather-settings", json=policy(enabled=True))
    assert response.status_code == 200, response.text
    assert client.put(BASE + "/weather-location", json=location()).status_code == 200


def test_weather_settings_default_disabled_and_old_environment_ignored(app, client, managed, monkeypatch):
    monkeypatch.setenv("FIRE_QWEATHER_API_HOST", "old-account.qweatherapi.com")
    monkeypatch.setenv("FIRE_WEATHER_POLL_SECONDS", "60")
    assert Settings().qweather_api_host == "" and Settings().weather_poll_seconds == 300
    assert client.get(BASE + "/weather-settings").json()["data"]["enabled"] is False
    assert client.get(BASE + "/weather-credentials").json()["data"]["hasPrivateKey"] is False
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert managed["requests"] == []
    assert client.get(BASE + "/integrations").json()["data"]["externalWeather"] == "disabled"
    result = client.put(BASE + "/weather-settings", json=policy(enabled=True))
    assert result.status_code == 422 and result.json()["errorKey"] == "weather_credentials_required"
    assert client.get(BASE + "/weather-settings").json()["data"]["revision"] == 0


def test_configuration_permission_is_separate_from_credentials(app, client, managed):
    app.state.test_identity.permissions.remove("fire.weather.credentials.manage")
    assert client.get(BASE + "/weather-settings").status_code == 200
    assert client.put(BASE + "/weather-settings", json=policy()).status_code == 200
    assert client.get(BASE + "/weather-credentials").status_code == 403
    assert client.put(BASE + "/weather-credentials", json=managed["credentials"]).status_code == 403
    app.state.test_identity.permissions.remove("fire.weather.configure")
    assert client.get(BASE + "/weather-settings").status_code == 403
    assert client.put(BASE + "/weather-settings", json=policy(revision=1)).status_code == 403
    assert managed["requests"] == []


def test_all_weather_writes_require_csrf_and_authenticated_identity(app, client, managed):
    for name, payload in [("weather-settings", policy()), ("weather-credentials", managed["credentials"])]:
        assert client.put(BASE + "/" + name, json=payload, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    client.cookies.clear()
    for name in ["weather-settings", "weather-credentials"]:
        assert client.get(BASE + "/" + name).status_code == 401
    assert not (app.state.settings.data_dir / "weather-secrets").exists()


@pytest.mark.parametrize("changes", [{"pollSeconds": 59}, {"pollSeconds": 3601}, {"freshSeconds": 599},
    {"freshSeconds": 10801}, {"pollSeconds": 1200, "freshSeconds": 1800}, {"eventCodes": []},
    {"eventCodes": ["unknown"]}, {"eventCodes": ["1025", "10 9"]}, {"autoBroadcast": True}])
def test_invalid_policy_is_rejected_without_changing_saved_settings(client, managed, changes):
    assert client.put(BASE + "/weather-settings", json=policy()).status_code == 200
    assert client.put(BASE + "/weather-settings", json=policy(revision=1, **changes)).status_code == 422
    assert client.get(BASE + "/weather-settings").json()["data"]["revision"] == 1


@pytest.mark.parametrize("changes", [{"apiHost": "https://backend-test.qweatherapi.com"}, {"apiHost": "backend-test.qweatherapi.com.evil.invalid"},
    {"apiHost": "backend-test.qweatherapi.com/path"}, {"credentialId": "bad\nheader"},
    {"privateKey": "PRIVATE-TEST-INVALID"}, {"privateKey": "x" * 4097}, {"keyStorageKey": "../outside.pem"}])
def test_invalid_credentials_never_echo_secret_or_save_files(app, client, managed, changes):
    response = client.put(BASE + "/weather-credentials", json={**managed["credentials"], **changes})
    assert response.status_code == 422
    assert "PRIVATE-TEST-INVALID" not in response.text and "BEGIN PRIVATE KEY" not in response.text
    assert client.get(BASE + "/weather-credentials").json()["data"]["revision"] == 0
    assert not (app.state.settings.data_dir / "weather-secrets").exists()
    assert managed["requests"] == []


def test_private_key_is_write_only_and_stored_outside_media(app, client, managed):
    result = client.put(BASE + "/weather-credentials", json=managed["credentials"])
    assert result.status_code == 200, result.text
    view = result.json()["data"]
    assert view["hasPrivateKey"] is True and view["revision"] == 1 and view["keyUpdatedAt"]
    assert not {"privateKey", "keyStorageKey", "keyFile"}.intersection(view)
    assert "BEGIN PRIVATE KEY" not in result.text
    with app.state.database() as db:
        item = db.get(m.WeatherCredentials, "org-a")
        key_file = secret_path(app.state.settings, item.key_storage_key)
        assert key_file.read_text(encoding="utf-8").strip() == managed["credentials"]["privateKey"].strip()
        assert key_file.parent.name == "weather-secrets" and not key_file.is_relative_to(app.state.settings.media_dir)
        assert "PRIVATE KEY" not in str(list(db.execute(select(m.WeatherCredentials.api_host, m.WeatherCredentials.key_storage_key))))
        audit = list(db.scalars(select(m.Audit)))
        assert len(audit) == 1 and audit[0].actor == "tester" and audit[0].action == "weather.credentials.replace"
    if os.name != "nt":
        assert key_file.stat().st_mode & 0o777 == 0o600
    for name in ["weather-credentials", "weather-settings", "weather-monitor", "integrations"]:
        response = client.get(BASE + "/" + name)
        assert response.status_code == 200 and "BEGIN PRIVATE KEY" not in response.text
        assert item.key_storage_key not in response.text
    assert client.get("/api/fire/media/" + item.key_storage_key).status_code == 404
    schema = app.openapi()["components"]["schemas"]
    assert schema["WeatherCredentialsInput"]["properties"]["privateKey"]["anyOf"][0]["writeOnly"] is True
    assert "privateKey" not in schema["WeatherCredentialsView"]["properties"]
    assert managed["requests"] == []


def test_key_preserved_when_omitted_and_rotated_only_explicitly(app, client, managed):
    client.put(BASE + "/weather-credentials", json=managed["credentials"])
    with app.state.database() as db:
        previous = db.get(m.WeatherCredentials, "org-a").key_storage_key
    data = {**managed["credentials"], "revision": 1, "privateKey": ""}
    assert client.put(BASE + "/weather-credentials", json=data).status_code == 200
    with app.state.database() as db:
        assert db.get(m.WeatherCredentials, "org-a").key_storage_key == previous
    data["revision"], data["privateKey"] = 2, pem(Ed25519PrivateKey.generate())
    assert client.put(BASE + "/weather-credentials", json=data).status_code == 200
    with app.state.database() as db:
        changed = db.get(m.WeatherCredentials, "org-a").key_storage_key
        assert changed != previous and secret_path(app.state.settings, previous).is_file()
    assert len(list((app.state.settings.data_dir / "weather-secrets").iterdir())) == 2
    assert client.put(BASE + "/weather-credentials", json=data).status_code == 409
    assert len(list((app.state.settings.data_dir / "weather-secrets").iterdir())) == 2


def test_failed_transaction_rolls_back_credentials_and_new_file(app, client, managed, monkeypatch):
    import app.weather_settings as module
    def fail_record(*args):
        raise DomainError(503, "isolated_failure", "隔离回滚测试")
    monkeypatch.setattr(module, "record", fail_record)
    assert client.put(BASE + "/weather-credentials", json=managed["credentials"]).status_code == 503
    with app.state.database() as db:
        assert db.get(m.WeatherCredentials, "org-a") is None
    assert list((app.state.settings.data_dir / "weather-secrets").iterdir()) == []


def test_dynamic_config_persists_across_provider_recreation(app, client, managed):
    configure(client, managed)
    app.state.providers.weather = ManagedWeather(app.state.settings, transport=managed["transport"])
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert len(managed["requests"]) == 2
    view = client.get(BASE + "/weather-monitor").json()["data"]
    assert view["observationStatus"] == "fresh" and view["alertsStatus"] == "fresh"
    assert client.get(BASE + "/integrations").json()["data"]["externalWeather"] == "configured"
    assert client.put(BASE + "/weather-settings", json=policy(revision=1, enabled=True, pollSeconds=600, freshSeconds=1800)).status_code == 200
    assert client.get(BASE + "/weather-monitor").json()["data"]["pollSeconds"] == 600
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert len(managed["requests"]) == 4
    with app.state.database() as db:
        location_row = db.get(m.WeatherLocation, "org-a")
        assert now() + 590 <= location_row.poll_after <= now() + 601
    result = client.put(BASE + "/weather-settings", json=policy(revision=2, enabled=False))
    assert result.status_code == 200
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert len(managed["requests"]) == 4
    assert client.get(BASE + "/weather-monitor").json()["data"]["observationStatus"] == "disabled"


@pytest.mark.parametrize("change", ["policy", "credentials"])
def test_inflight_results_discarded_on_policy_or_credentials_change(app, client, managed, change):
    configure(client, managed)
    def switch():
        managed["hook"] = None
        if change == "policy":
            result = client.put(BASE + "/weather-settings", json=policy(revision=1, enabled=True, pollSeconds=600, freshSeconds=1800))
        else:
            result = client.put(BASE + "/weather-credentials", json={**managed["credentials"], "revision": 1})
        assert result.status_code == 200
    managed["hook"] = switch
    poll_once(app.state.database, app.state.settings, app.state.providers)
    result = client.get(BASE + "/weather-monitor").json()["data"]
    assert result["observation"] is None and result["alertsCheckedAt"] is None
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.WeatherAlert)) == 0


def test_filter_change_rechecks_local_filtered_record_without_reopening_ended_source(app, client, managed):
    configure(client, managed)
    poll_once(app.state.database, app.state.settings, app.state.providers)
    response = client.put(BASE + "/weather-settings", json=policy(revision=1, enabled=True, eventCodes=["1009"]))
    assert response.status_code == 200
    with app.state.database() as db:
        alert = db.scalar(select(m.WeatherAlert))
        assert alert.status == "filtered"
        assert set(db.scalars(select(m.AdminNotification.status))) == {"blocked"}
    client.put(BASE + "/weather-settings", json=policy(revision=2, enabled=True))
    poll_once(app.state.database, app.state.settings, app.state.providers)
    with app.state.database() as db:
        alert = db.scalar(select(m.WeatherAlert))
        assert alert.status == "active" and alert.revision == 3
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 2


def test_policy_changes_invalidate_freshness_and_pending_admin_notification(app, client, article, managed):
    configure(client, managed)
    client.put(BASE + "/weather-settings", json=policy(revision=1, enabled=True, freshSeconds=1800))
    poll_once(app.state.database, app.state.settings, app.state.providers)
    alert = client.get(BASE + "/weather-alerts").json()["data"]["items"][0]
    with app.state.database.begin() as db:
        db.get(m.WeatherLocation, "org-a").alerts_checked_at = now() - 1000
        assert alert_data_ready(db, db.get(m.WeatherAlert, alert["id"]))
    client.put(BASE + "/weather-settings", json=policy(revision=2, enabled=False))
    with app.state.database() as db:
        assert not alert_data_ready(db, db.get(m.WeatherAlert, alert["id"]))
        notice = db.scalar(select(m.AdminNotification))
        assert notice.status == "blocked" and notice.reason == "weather_configuration_changed"


def test_units_have_independent_credentials_and_policy(app, client, managed):
    configure(client, managed)
    app.state.test_identity.current_identity = lambda *_: Identity("other-admin", "org-b", frozenset(app.state.test_identity.permissions), "p1", "csrf-test")
    assert client.get(BASE + "/weather-credentials").json()["data"]["revision"] == 0
    assert client.get(BASE + "/weather-settings").json()["data"]["enabled"] is False
    assert client.put(BASE + "/weather-settings", json=policy(enabled=True)).status_code == 422
    assert client.put(BASE + "/weather-credentials", json=managed["credentials"]).status_code == 200
    assert client.put(BASE + "/weather-settings", json=policy()).status_code == 200
    with app.state.database() as db:
        first, other = db.get(m.WeatherCredentials, "org-a"), db.get(m.WeatherCredentials, "org-b")
        assert first.key_storage_key != other.key_storage_key
        assert db.get(m.WeatherSettings, "org-a").enabled and not db.get(m.WeatherSettings, "org-b").enabled


def test_missing_server_key_reports_invalid_config_and_never_requests(app, client, managed):
    configure(client, managed)
    with app.state.database() as db:
        item = db.get(m.WeatherCredentials, "org-a")
        secret_path(app.state.settings, item.key_storage_key).unlink()
    assert client.get(BASE + "/weather-credentials").json()["data"]["hasPrivateKey"] is False
    assert client.get(BASE + "/weather-monitor").json()["data"]["providerStatus"] == "invalid_config"
    poll_once(app.state.database, app.state.settings, app.state.providers)
    assert managed["requests"] == []
    assert client.get(BASE + "/weather-monitor").json()["data"]["alertsError"] == "weather_invalid_config"


def test_configuration_recheck_renews_admin_outbox_for_still_active_alert(app, client, managed):
    configure(client, managed)
    poll_once(app.state.database, app.state.settings, app.state.providers)
    response = client.put(BASE + "/weather-settings", json=policy(revision=1, enabled=True, pollSeconds=600, freshSeconds=1800))
    assert response.status_code == 200
    with app.state.database() as db:
        assert db.scalar(select(m.AdminNotification)).status == "blocked"
        assert not alert_data_ready(db, db.scalar(select(m.WeatherAlert)))
    poll_once(app.state.database, app.state.settings, app.state.providers)
    with app.state.database() as db:
        alert = db.scalar(select(m.WeatherAlert))
        assert alert.revision == 2 and alert.status == "active"
        statuses = list(db.scalars(select(m.AdminNotification.status).order_by(m.AdminNotification.alert_revision)))
        assert statuses == ["blocked", "pending"]
        assert alert_data_ready(db, alert)
    # A subsequent identical snapshot still deduplicates normally.
    with app.state.database.begin() as db:
        db.get(m.WeatherLocation, "org-a").poll_after = 0
    poll_once(app.state.database, app.state.settings, app.state.providers)
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.AdminNotification)) == 2
