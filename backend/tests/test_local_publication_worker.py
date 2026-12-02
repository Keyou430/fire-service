"""Local lifecycle tests: no upstream message provider is started."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import sys
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app import content, models as m, worker
from conftest import transition

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import localPublicationWorker as local_worker


def localize(app):
    app.state.settings = replace(app.state.settings, public_origin="https://127.0.0.1:8766")


def test_local_worker_is_not_installed_on_production_app(app):
    with pytest.raises(RuntimeError, match="loopback"):
        local_worker.install(app)


def test_local_worker_requires_positive_interval(app):
    localize(app)
    with pytest.raises(ValueError):
        local_worker.install(app, interval=0)


def test_startup_publishes_overdue_job_with_original_audit_and_no_delivery(app, client, article, monkeypatch):
    clock = {"now": (worker.now() // 60 + 1) * 60}
    monkeypatch.setattr(content, "now", lambda: clock["now"])
    monkeypatch.setattr(worker, "now", lambda: clock["now"])
    planned = clock["now"] + 60
    queued = transition(client, article, "schedule", scheduledAt=datetime.fromtimestamp(planned, timezone.utc).isoformat())
    assert queued.status_code == 200
    clock["now"] += 120
    localize(app)
    local_worker.install(app)
    with TestClient(app):
        assert client.get("/api/fire/admin/v1/articles/" + article["id"]).json()["data"]["status"] == "published"
    with app.state.database() as db:
        job = db.scalar(select(m.PublicationJob).where(m.PublicationJob.article_id == article["id"]))
        assert job.status == "published" and job.finished_at == clock["now"]
        assert job.finished_at > job.scheduled_at  # Never pretend a late execution was on time.
        assert db.scalar(select(func.count()).select_from(m.Dispatch)) == 0
        actions = list(db.scalars(select(m.Audit.action).where(m.Audit.target == article["id"])))
        assert actions.count("article.scheduled_publish") == 1
    with TestClient(app):
        pass
    with app.state.database() as db:
        assert db.scalar(select(func.count()).select_from(m.Audit).where(m.Audit.action == "article.scheduled_publish")) == 1


def test_loop_retries_errors_and_stops_on_shutdown(app, monkeypatch, caplog):
    localize(app)
    calls = []
    recovered = threading.Event()
    def tick(*args):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("isolated failure")
        if len(calls) == 3:
            recovered.set()
        return {"published": 0, "blocked": 0}
    monkeypatch.setattr(local_worker, "run_once", tick)
    local_worker.install(app, interval=0.01)
    with TestClient(app):
        assert recovered.wait(3)
    assert "publication_tick_failed" in caplog.text
    count = len(calls)
    assert count >= 3
    threading.Event().wait(0.05)
    assert len(calls) == count


def test_startup_failure_does_not_report_ready(app, monkeypatch):
    localize(app)
    def fail(*args):
        raise RuntimeError("isolated startup failure")
    monkeypatch.setattr(local_worker, "run_once", fail)
    local_worker.install(app)
    with pytest.raises(RuntimeError, match="startup failure"):
        with TestClient(app):
            pytest.fail("Server must not report readiness without a working publication loop")
