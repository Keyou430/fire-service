import json
import pytest
from sqlalchemy import select, func
from app import models as m
from app.integrations import Identity
from app.notifications import run_once
from app.time import now
from app.weather import upsert_alert


def alert(app, organization="org-a", revision=1, status="active"):
    with app.state.database.begin() as db:
        item = upsert_alert(db, organization, "test-source", {"sourceId": "source-1", "revision": revision,
            "title": "测试火险", "description": "隔离测试", "category": "fire-risk", "region": "test-region",
            "status": status, "validFrom": now()-60, "expiresAt": now()+600, "observedAt": now()}, {"fire-risk"}, "test-region")
        return item.id


class Notifications:
    connected = True
    def __init__(self, outcome=True):
        self.outcome, self.calls = outcome, []
        self.recipient_org = "org-a"
        self.on_recipients = lambda: None
    def recipients(self, organization):
        self.on_recipients()
        return {"organization": self.recipient_org, "version": "managers-v1", "subjectIds": ["admin-a", "admin-a"]}
    def send(self, payload, idempotency_key):
        self.calls.append((payload, idempotency_key))
        if self.outcome == "timeout":
            raise TimeoutError("secret response must not be recorded")
        return {"accepted": self.outcome, "messageId": "test-receipt"}


def state(app):
    with app.state.database() as db:
        item = db.scalar(select(m.AdminNotification).order_by(m.AdminNotification.alert_revision.desc()))
        return item.status, item.reason


@pytest.mark.parametrize("outcome,expected", [(True,"accepted"),(False,"failed"),("timeout","unknown"),(None,"unknown")])
def test_notifications_once_and_no_blind_retry(app, client, outcome, expected):
    aid = alert(app)
    channel = Notifications(outcome)
    app.state.providers.notifications = channel
    for _ in range(2):
        run_once(app.state.database, app.state.settings, app.state.providers)
    assert state(app)[0] == expected
    assert len(channel.calls) == 1
    payload, key = channel.calls[0]
    assert payload["subjectIds"] == ["admin-a"] and payload["organization"] == "org-a"
    assert payload["alert"]["id"] == aid and payload["detailPath"] == "/admin/?page=weather"
    assert key.endswith(f":{aid}:1")
    assert "secret response" not in client.get("/api/fire/admin/v1/admin-notifications").text
    notification = client.get("/api/fire/admin/v1/admin-notifications").json()["data"]["items"][0]
    attempt = client.get(f"/api/fire/admin/v1/admin-notifications/{notification['id']}/attempts").json()["data"]["items"][0]
    assert attempt["recipientCount"] == 1 and attempt["status"] == expected


def test_missing_notification_channel_waits_then_resolves_authoritative_admins(app):
    alert(app)
    run_once(app.state.database, app.state.settings, app.state.providers)
    assert state(app) == ("blocked", "shuguan_notifications_not_connected")
    channel = Notifications()
    app.state.providers.notifications = channel
    run_once(app.state.database, app.state.settings, app.state.providers)
    assert state(app)[0] == "accepted" and len(channel.calls) == 1


@pytest.mark.parametrize("invalid", ["organization", "permission", "changed_alert"])
def test_invalid_notification_scope_or_updated_alert_never_sends(app, invalid):
    alert(app)
    channel = Notifications()
    app.state.providers.notifications = channel
    if invalid == "organization":
        channel.recipient_org = "org-b"
    elif invalid == "permission":
        app.state.test_identity.permissions.remove("fire.weather.review")
    else:
        channel.on_recipients = lambda: alert(app, revision=2)
    run_once(app.state.database, app.state.settings, app.state.providers)
    assert not channel.calls
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.NotificationAttempt)) == 0


def test_latest_cancellation_notifies_admins_without_broadcast(app):
    alert(app)
    alert(app, revision=2, status="cancelled")
    channel = Notifications()
    app.state.providers.notifications = channel
    run_once(app.state.database, app.state.settings, app.state.providers)
    assert len(channel.calls) == 1 and channel.calls[0][0]["alert"]["status"] == "cancelled"
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0


def test_expired_inflight_notification_becomes_unknown(app):
    aid = alert(app)
    with app.state.database.begin() as db:
        item = db.scalar(select(m.AdminNotification))
        item.status, item.send_started_at = "sending", now()-121
        db.add(m.NotificationAttempt(notification_id=item.id, attempt_no=1, status="sending", recipient_count=1, recipients_version="v1"))
    channel = Notifications()
    app.state.providers.notifications = channel
    run_once(app.state.database, app.state.settings, app.state.providers)
    assert state(app) == ("unknown", "interrupted_send") and not channel.calls
    with app.state.database() as db:
        assert db.scalar(select(m.NotificationAttempt)).status == "unknown"


def test_runtime_scopes_counts_and_details_to_current_organization(app, client):
    aid = alert(app, organization="org-b")
    result = client.get("/api/fire/admin/v1/runtime")
    assert result.status_code == 200
    assert result.json()["data"]["notificationCounts"] == {}
    assert all(w["status"] == "not_started" for w in result.json()["data"]["workers"])
    with app.state.database() as db:
        nid = db.scalar(select(m.AdminNotification.id))
    assert client.get(f"/api/fire/admin/v1/admin-notifications/{nid}/attempts").status_code == 404
    assert client.get("/api/fire/admin/v1/admin-notifications").json()["data"]["items"] == []
    app.state.test_identity.permissions.clear()
    for endpoint in ["runtime", "admin-notifications", f"admin-notifications/{nid}/attempts"]:
        assert client.get("/api/fire/admin/v1/"+endpoint).status_code == 403


def test_runtime_reports_stale_worker_without_owner_or_secrets(app, client):
    with app.state.database.begin() as db:
        db.add(m.WorkerState(key="weather", owner="private-owner", lease_until=0, heartbeat_at=now()-121,
            last_result=json.dumps({"error": "worker_job_failed"})))
    result = client.get("/api/fire/admin/v1/runtime")
    assert "private-owner" not in result.text
    weather = next(v for v in result.json()["data"]["workers"] if v["key"] == "weather")
    assert weather["status"] == "stale" and weather["lastResult"]["error"] == "worker_job_failed"


def test_maintenance_is_bounded_and_preserves_history(app):
    from app.maintenance import run_once as clean
    aid = alert(app)
    with app.state.database.begin() as db:
        for i in range(4):
            db.add(m.NewsCursor(token=str(i), organization="org-a", upper_time=0, upper_order=0, upper_id="x",
                after_time=0, after_id="x", expires_at=now()-1 if i<3 else now()+600))
    assert clean(app.state.database, batch_size=2) == {"fileGrants": 0, "newsCursors": 2}
    assert clean(app.state.database, batch_size=2) is None
    assert clean(app.state.database, batch_size=2, interval=0)["newsCursors"] == 1
    with app.state.database() as db:
        assert list(db.scalars(select(m.NewsCursor.token))) == ["3"]
        assert db.get(m.WeatherAlert, aid) and db.scalar(select(func.count()).select_from(m.AdminNotification)) == 1
