"""Production API startup must execute persisted appointments using its own identity adapter."""
from fastapi.testclient import TestClient
from sqlalchemy import func, select
import threading
import time

from app import models as m, publication_loop
from app.main import create_app
from test_publication import clock, schedule


def wait_for_publication(database, article_id):
    wait_for_job(database, article_id, "published")


def wait_for_job(database, article_id, status):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with database() as db:
            if db.scalar(select(m.PublicationJob.status).where(m.PublicationJob.article_id == article_id)) == status:
                return
        threading.Event().wait(0.01)
    raise AssertionError("The API did not execute the due appointment")


def test_api_restart_publishes_overdue_appointment_without_separate_worker(app, client, article, clock):
    schedule(client, article, clock)
    clock["time"] += 180
    restarted = create_app(app.state.settings, app.state.providers)
    try:
        with TestClient(restarted):
            wait_for_publication(restarted.state.database, article["id"])
            with restarted.state.database() as db:
                item = db.get(m.Article, article["id"])
                assert item.published_revision == 1
                assert item.published_at == clock["time"]
                assert item.scheduled_at is None
                assert db.scalar(select(m.PublicationJob.status)) == "published"
                assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
                assert db.scalar(select(func.count()).select_from(m.DeliveryAttempt)) == 0
        with TestClient(restarted):
            with restarted.state.database() as db:
                assert db.scalar(select(func.count()).select_from(m.Audit).where(
                    m.Audit.action == "article.scheduled_publish", m.Audit.target == article["id"])) == 1
    finally:
        restarted.state.database.dispose()


def test_api_startup_still_blocks_revoked_publication_permission(app, client, article, clock):
    schedule(client, article, clock)
    app.state.test_identity.permissions.discard("fire.content.publish")
    clock["time"] += 180
    restarted = create_app(app.state.settings, app.state.providers)
    try:
        with TestClient(restarted):
            wait_for_job(restarted.state.database, article["id"], "blocked")
            with restarted.state.database() as db:
                assert db.get(m.Article, article["id"]).published_revision is None
                job = db.scalar(select(m.PublicationJob))
                assert (job.status, job.reason) == ("blocked", "publication_permission_revoked")
    finally:
        restarted.state.database.dispose()


def test_running_api_polls_until_due_and_stops_on_shutdown(app, client, article, clock, monkeypatch):
    schedule(client, article, clock)
    monkeypatch.setattr(publication_loop, "POLL_SECONDS", 0.01)
    restarted = create_app(app.state.settings, app.state.providers)
    try:
        with TestClient(restarted):
            with restarted.state.database() as db:
                assert db.get(m.Article, article["id"]).published_revision is None
            clock["time"] += 120
            wait_for_publication(restarted.state.database, article["id"])
        # 退出生命周期后，新的到期预约不会被已停止的循环偷偷执行。
        other = client.post("/api/fire/admin/v1/articles", json={"title": "停止后", "content": "<p>正文</p>"}).json()["data"]
        schedule(client, other, clock)
        clock["time"] += 120
        threading.Event().wait(0.05)
        with restarted.state.database() as db:
            assert db.get(m.Article, other["id"]).published_revision is None
    finally:
        restarted.state.database.dispose()


def test_api_loop_recovers_from_tick_error_without_logging_exception_content(app, client, article, clock, monkeypatch, caplog):
    schedule(client, article, clock)
    clock["time"] += 180
    original = publication_loop.run_once
    failed = False

    def interrupted(*args, **kwargs):
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("private-adapter-credential")
        return original(*args, **kwargs)

    monkeypatch.setattr(publication_loop, "run_once", interrupted)
    monkeypatch.setattr(publication_loop, "POLL_SECONDS", 0.01)
    restarted = create_app(app.state.settings, app.state.providers)
    try:
        with TestClient(restarted):
            wait_for_publication(restarted.state.database, article["id"])
        assert "publication_tick_failed" in caplog.text
        assert "private-adapter-credential" not in caplog.text
    finally:
        restarted.state.database.dispose()


def test_blocked_identity_does_not_block_api_start_or_publish_after_shutdown(app, client, article, clock, monkeypatch, caplog):
    schedule(client, article, clock)
    clock["time"] += 180
    entered, release = threading.Event(), threading.Event()
    original = app.state.providers.identity.current_identity

    def blocked(subject, organization):
        entered.set()
        release.wait(5)
        return original(subject, organization)

    monkeypatch.setattr(app.state.providers.identity, "current_identity", blocked)
    monkeypatch.setattr(publication_loop, "SHUTDOWN_SECONDS", 0.05)
    restarted = create_app(app.state.settings, app.state.providers)
    began = time.monotonic()
    try:
        with TestClient(restarted) as browser:
            assert entered.wait(1)
            assert browser.get("/healthz").status_code == 200
        assert time.monotonic() - began < 2
        assert "publication_shutdown_pending" in caplog.text
    finally:
        release.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with restarted.state.database() as db:
                state = db.get(m.WorkerState, "publication")
                if state and state.lease_until == 0:
                    break
            threading.Event().wait(0.01)
        else:
            raise AssertionError("Stopped publication loop did not release its lease")
        with restarted.state.database() as db:
            assert db.get(m.Article, article["id"]).published_revision is None
            assert db.scalar(select(m.PublicationJob.status)) == "scheduled"
        restarted.state.database.dispose()


def test_two_api_loops_share_publication_lease_and_publish_once(app, client, article, clock, monkeypatch):
    schedule(client, article, clock)
    clock["time"] += 180
    monkeypatch.setattr(publication_loop, "POLL_SECONDS", 0.01)
    entered, release = threading.Event(), threading.Event()
    original = app.state.providers.identity.current_identity

    def blocked(subject, organization):
        entered.set()
        release.wait(3)
        return original(subject, organization)

    monkeypatch.setattr(app.state.providers.identity, "current_identity", blocked)
    first = create_app(app.state.settings, app.state.providers)
    second = create_app(app.state.settings, app.state.providers)
    try:
        with TestClient(first):
            assert entered.wait(1)
            with TestClient(second):
                release.set()
                wait_for_publication(second.state.database, article["id"])
        with app.state.database() as db:
            assert db.scalar(select(func.count()).select_from(m.Audit).where(
                m.Audit.action == "article.scheduled_publish", m.Audit.target == article["id"])) == 1
            assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
    finally:
        release.set()
        first.state.database.dispose()
        second.state.database.dispose()
