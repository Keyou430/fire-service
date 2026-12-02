"""Persistent, explicit appointments with isolated directory and channel only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
import sqlite3
import pytest
from sqlalchemy import select, func
from app import manual_yiyi, yiyi_schedule, worker, models as m
from app.db import connect
from app.integrations import Identity
from app.yiyi_provider import MissingManualYiyi
from app.time import now
from conftest import transition
from test_manual_yiyi import API, yiyi, formal, confirm


@pytest.fixture
def timer(monkeypatch):
    clock = {"time": (now() // 60 + 1) * 60}
    for module in [manual_yiyi, yiyi_schedule, worker]:
        monkeypatch.setattr(module, "now", lambda: clock["time"])
    return clock


def at(timer, offset=600):
    return datetime.fromtimestamp(timer["time"] + offset, timezone.utc).isoformat()


def make_preview(client, formal, timer, **extra):
    payload = {"publishedRevision": formal["publishedRevision"], "publicationVersion": formal["publicationVersion"],
        "scope": "all", "memberIds": [], "scheduledAt": at(timer), **extra}
    return client.post(API + f"/articles/{formal['id']}/yiyi/previews", json=payload)


def appointment(client, formal, timer, **extra):
    response = make_preview(client, formal, timer, **extra)
    assert response.status_code == 200, response.text
    snapshot = response.json()["data"]
    value = confirm(client, snapshot, "appointment-" + snapshot["id"])
    assert value.status_code == 200, value.text
    return snapshot, value.json()["data"]


def tick(app):
    return yiyi_schedule.run_once(app.state.database, app.state.settings, app.state.providers)


def get_task(client, task):
    response = client.get(API + f"/manual-yiyi/tasks/{task['id']}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def cancel(client, task):
    return client.post(API + f"/manual-yiyi/tasks/{task['id']}/cancel", json={})


def attempts(app):
    with app.state.database() as db:
        return db.scalar(select(func.count()).select_from(m.DeliveryAttempt))


def test_confirm_only_persists_then_due_after_preview_expiry_sends_once(app, client, formal, yiyi, timer):
    snapshot, task = appointment(client, formal, timer)
    assert task["status"] == "scheduled" and task["unknownCount"] == 0 and task["startedAt"] is None
    assert task["scheduledAt"] == snapshot["scheduledAt"] == at(timer)
    assert not yiyi.sent and attempts(app) == 0
    assert tick(app) == {"submitted": 0, "blocked": 0}
    assert not yiyi.sent
    timer["time"] += 660  # A confirmed appointment remains valid after the 5-minute preview expiry.
    assert tick(app) == {"submitted": 1, "blocked": 0}
    value = get_task(client, task)
    assert value["status"] == "accepted" and value["acceptedCount"] == 2
    assert value["scheduledAt"] == task["scheduledAt"] and value["startedAt"] == at(timer, 0)
    assert yiyi.sent[0][0]["memberIds"] == ["a", "c"]
    assert tick(app) == {"submitted": 0, "blocked": 0}
    assert len(yiyi.sent) == 1 and attempts(app) == 1


def test_unconfirmed_preview_and_cancelled_appointments_never_send(app, client, formal, yiyi, timer):
    assert make_preview(client, formal, timer).status_code == 200
    _, task = appointment(client, formal, timer)
    value = cancel(client, task).json()["data"]
    assert value["status"] == "cancelled" and value["unknownCount"] == 0
    assert cancel(client, task).json()["data"]["status"] == "cancelled"
    timer["time"] += 660
    assert tick(app) == {"submitted": 0, "blocked": 0}
    assert not yiyi.sent and attempts(app) == 0


@pytest.mark.parametrize("offset", [-60, 0])
def test_past_or_current_time_rejected_before_task_creation(app, client, formal, yiyi, timer, offset):
    assert make_preview(client, formal, timer, scheduledAt=at(timer, offset)).status_code == 422
    assert not yiyi.sent and attempts(app) == 0


@pytest.mark.parametrize("value", ["2036-12-12T09:20:00", "2036-12-12T09:20:01+08:00", "2036-12-12T09:20:00.001+08:00", "2036-02-30T09:20:00+08:00", "bad", 1234567890])
def test_invalid_time_formats_are_rejected(client, formal, yiyi, timer, value):
    assert make_preview(client, formal, timer, scheduledAt=value).status_code == 422
    assert not yiyi.sent


def test_timezone_normalizes_and_time_rechecked_at_confirm(client, formal, yiyi, timer):
    planned = datetime.fromisoformat(at(timer, 60)).astimezone(__import__("app.time", fromlist=["SHANGHAI"]).SHANGHAI).isoformat()
    response = make_preview(client, formal, timer, scheduledAt=planned)
    assert response.status_code == 200
    snapshot = response.json()["data"]
    assert snapshot["scheduledAt"] == at(timer, 60)
    timer["time"] += 61
    assert confirm(client, snapshot).status_code == 422
    assert not yiyi.sent


def test_same_confirmation_and_appointment_are_idempotent(app, client, formal, yiyi, timer):
    snapshot, first = appointment(client, formal, timer)
    assert confirm(client, snapshot, "appointment-duplicate").json()["data"]["id"] == first["id"]
    _, second = appointment(client, formal, timer)
    assert second["id"] == first["id"] and not yiyi.sent
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 1
    assert attempts(app) == 0


def test_cancel_then_reappoint_same_time_preserves_original_confirmation(app, client, formal, yiyi, timer):
    snapshot, first = appointment(client, formal, timer)
    assert cancel(client, first).status_code == 200
    _, second = appointment(client, formal, timer)
    assert second["id"] != first["id"]
    assert confirm(client, snapshot, "appointment-" + snapshot["id"]).json()["data"]["status"] == "cancelled"
    timer["time"] += 600
    assert tick(app)["submitted"] == 1
    assert len(yiyi.sent) == 1 and attempts(app) == 1


def test_appointment_and_immediate_are_distinct_but_repeated_schedule_is_not(app, client, formal, yiyi, timer):
    response = make_preview(client, formal, timer, scheduledAt=None)
    immediate = confirm(client, response.json()["data"], "immediate-before-schedule")
    assert immediate.status_code == 200 and len(yiyi.sent) == 1
    _, planned = appointment(client, formal, timer)
    assert planned["status"] == "scheduled" and planned["id"] != immediate.json()["data"]["id"]
    assert len(yiyi.sent) == 1
    timer["time"] += 600
    tick(app)
    assert len(yiyi.sent) == 2


def test_scheduled_confirmation_concurrency_creates_one_task(app, client, formal, yiyi, timer):
    snapshot = make_preview(client, formal, timer).json()["data"]
    yiyi.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: confirm(client, snapshot), range(2)))
    assert [r.status_code for r in replies] == [200, 200]
    assert replies[0].json()["data"]["id"] == replies[1].json()["data"]["id"]
    assert not yiyi.sent and attempts(app) == 0


def test_concurrent_due_claims_submit_once(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    timer["time"] += 600
    owner = "isolated-dual-worker"
    assert worker.acquire(app.state.database, owner, yiyi_schedule.KEY)
    yiyi.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: yiyi_schedule.execute_due(app.state.database, app.state.providers, task["id"], owner), range(2)))
    assert sorted(outcomes, key=lambda x: x or "") == [None, "submitted"]
    assert len(yiyi.sent) == 1 and attempts(app) == 1


def test_cancel_wins_during_directory_validation(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    timer["time"] += 600
    yiyi.on_resolve = lambda: cancel(client, task)
    assert tick(app)["submitted"] == 0
    assert get_task(client, task)["status"] == "cancelled"
    assert not yiyi.sent and attempts(app) == 0


def test_cancel_after_claim_refuses_to_claim_message_recall(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    original = yiyi.submit
    cancellations = []
    def submit(identity, payload, key):
        cancellations.append(cancel(client, task).status_code)
        return original(identity, payload, key)
    yiyi.submit = submit
    timer["time"] += 600
    tick(app)
    assert cancellations == [409] and len(yiyi.sent) == 1
    assert cancel(client, task).status_code == 409


@pytest.mark.parametrize("change,expected", [
    ("permission", "manual_yiyi_permission_revoked"), ("identity-error", "manual_yiyi_identity_unavailable"),
    ("identity-org", "manual_yiyi_permission_revoked"), ("member-org", "manual_yiyi_scope_invalid"),
    ("binding", "manual_yiyi_audience_changed"), ("new-member", "manual_yiyi_audience_changed"),
    ("scope", "manual_yiyi_audience_changed"), ("withdraw", "manual_yiyi_publication_changed"),
    ("republish", "manual_yiyi_publication_changed"), ("provider", "manual_yiyi_not_connected"),
    ("directory", "manual_yiyi_directory_unavailable"), ("revoke-during-directory", "manual_yiyi_permission_revoked")])
def test_due_revalidation_blocks_without_attempt_or_automatic_retry(app, client, formal, yiyi, timer, change, expected):
    _, task = appointment(client, formal, timer)
    if change == "permission":
        app.state.test_identity.permissions.discard("fire.content.send")
    elif change == "identity-error":
        def unavailable(*args):
            raise TimeoutError("isolated secret never in output")
        app.state.providers.identity.current_identity = unavailable
    elif change == "identity-org":
        app.state.providers.identity.current_identity = lambda *args: Identity("tester", "other", frozenset({"fire.content.send"}), "test", "")
    elif change == "member-org":
        yiyi.people[0].organization = "other"
    elif change == "binding":
        yiyi.people[0].bound = False
    elif change == "new-member":
        yiyi.people.append(yiyi.people[0].model_copy(update={"id": "new-member"}))
    elif change == "scope":
        yiyi.version = "new-version"
    elif change == "withdraw":
        assert transition(client, formal, "withdraw").status_code == 200
    elif change == "republish":
        with app.state.database.begin() as db:
            db.get(m.Article, formal["id"]).publication_version += 1
    elif change == "provider":
        app.state.providers.manual_yiyi = MissingManualYiyi()
    elif change == "directory":
        yiyi.resolve = lambda *args: {"invalid": "result"}
    elif change == "revoke-during-directory":
        yiyi.on_resolve = lambda: app.state.test_identity.permissions.discard("fire.content.send")
    timer["time"] += 600
    assert tick(app)["blocked"] == 1
    assert tick(app) == {"submitted": 0, "blocked": 0}
    with app.state.database() as db:
        item = db.get(m.Dispatch, task["id"])
        assert (item.status, item.reason) == ("blocked", expected)
    assert not yiyi.sent and attempts(app) == 0


def test_missing_provider_also_blocks_new_appointment(app, client, formal, yiyi, timer):
    app.state.providers.manual_yiyi = MissingManualYiyi()
    assert make_preview(client, formal, timer).status_code == 503
    assert not yiyi.sent


def test_restart_uses_persisted_appointment_without_browser(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    restarted = connect(app.state.settings)
    try:
        timer["time"] += 600
        yiyi_schedule.run_once(restarted, app.state.settings, app.state.providers)
    finally:
        restarted.dispose()
    assert get_task(client, task)["status"] == "accepted" and len(yiyi.sent) == 1


def test_expired_worker_lease_cannot_submit_then_new_worker_can(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    timer["time"] += 600
    def expire():
        timer["time"] += 121
        yiyi.on_resolve = None
    yiyi.on_resolve = expire
    assert tick(app)["submitted"] == 0 and not yiyi.sent
    assert get_task(client, task)["status"] == "scheduled"
    assert tick(app)["submitted"] == 1 and len(yiyi.sent) == 1


def test_timeout_after_due_is_unknown_and_never_retried(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    yiyi.failure = TimeoutError("isolated delivery result")
    timer["time"] += 600
    tick(app)
    assert get_task(client, task)["status"] == "unknown"
    tick(app)
    result = client.post(API + f"/manual-yiyi/tasks/{task['id']}/refresh", json={}).json()["data"]
    assert result["status"] == "partial" and len(yiyi.sent) == 1


def test_crash_after_claim_does_not_replay_on_restart(app, client, formal, yiyi, timer, monkeypatch):
    _, task = appointment(client, formal, timer)
    timer["time"] += 600
    def crash(*args):
        raise RuntimeError("isolated process interruption")
    with monkeypatch.context() as scoped:
        scoped.setattr(manual_yiyi, "submit_claimed", crash)
        with pytest.raises(RuntimeError):
            tick(app)
    timer["time"] += 91
    assert tick(app)["submitted"] == 0
    assert get_task(client, task)["status"] == "unknown"
    assert attempts(app) == 1 and not yiyi.sent


def test_cancel_requires_current_permission_origin_and_owner(app, client, formal, yiyi, timer):
    _, task = appointment(client, formal, timer)
    path = API + f"/manual-yiyi/tasks/{task['id']}/cancel"
    assert client.post(path, json={}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    app.state.test_identity.permissions.discard("fire.content.send")
    assert cancel(client, task).status_code == 403
    app.state.test_identity.permissions.add("fire.content.send")
    with app.state.database.begin() as db:
        db.get(m.Dispatch, task["id"]).created_by = "other"
    assert cancel(client, task).status_code == 404
    with app.state.database.begin() as db:
        db.get(m.Dispatch, task["id"]).created_by = "tester"
        db.get(m.Dispatch, task["id"]).organization = "other"
    assert cancel(client, task).status_code == 404
    assert not yiyi.sent


def test_restore_blocks_appointments_and_worker_never_replays(app, client, formal, yiyi, timer, tmp_path_factory):
    from app.backup import full_backup, restore_isolated
    from app.config import Settings
    _, task = appointment(client, formal, timer)
    folder = tmp_path_factory.mktemp("schedule-recovery")
    source, restored = folder / "backup", folder / "restored"
    full_backup(app.state.settings, source)
    restore_isolated(app.state.settings, source, restored)
    settings = Settings(data_dir=restored)
    database = connect(settings)
    try:
        timer["time"] += 600
        assert yiyi_schedule.run_once(database, settings, app.state.providers)["submitted"] == 0
        with database() as db:
            item = db.get(m.Dispatch, task["id"])
            assert (item.status, item.reason) == ("blocked", "restored_requires_review")
            assert db.scalar(select(m.ManualYiyiPreview)).expires_at == 0
            assert db.scalar(select(func.count()).select_from(m.DeliveryAttempt)) == 0
    finally:
        database.dispose()
    assert not yiyi.sent


def test_new_worker_ignores_legacy_scheduled_dispatches(app, client, formal, yiyi, timer):
    with app.state.database.begin() as db:
        db.add(m.Dispatch(organization="org-a", article_id=formal["id"], article_revision=1, business_key="legacy",
            request_key="legacy", request_digest="legacy", audience_key="legacy", audience_version="old", mode="schedule",
            scheduled_at=timer["time"] - 60, status="scheduled", created_by="tester"))
    assert tick(app) == {"submitted": 0, "blocked": 0}
    assert not yiyi.sent and attempts(app) == 0
