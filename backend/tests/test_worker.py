from sqlalchemy import select
from app import models as m
from app.worker import acquire, run_once
from app.integrations import configured_providers
from test_publication import clock, schedule


def test_worker_does_not_execute_historical_content_delivery(app, client, article, clock):
    with app.state.database.begin() as db:
        db.add(m.Dispatch(organization="org-a", article_id=article["id"], article_revision=1, business_key="legacy",
            request_key="legacy", request_digest="legacy", audience_key="legacy", audience_version="legacy", mode="immediate",
            scheduled_at=clock["time"]-60, status="queued", created_by="tester"))
    run_once(app.state.database, app.state.settings, app.state.providers)
    with app.state.database() as db:
        assert db.scalar(select(m.Dispatch)).status == "queued"
        assert list(db.scalars(select(m.DeliveryAttempt))) == []


def test_lease_prevents_another_publication_worker(app, client, article, clock):
    schedule(client, article, clock)
    assert acquire(app.state.database, "other")
    clock["time"] += 120
    # Extend the other worker lease after the appointment becomes due.
    with app.state.database.begin() as db:
        db.get(m.WorkerState, "publication").lease_until = clock["time"] + 120
    assert run_once(app.state.database, app.state.settings, app.state.providers) is None
    with app.state.database() as db:
        assert db.get(m.Article, article["id"]).published_revision is None


def test_worker_without_identity_adapter_does_not_compete_with_configured_api(app, client, article, clock):
    schedule(client, article, clock)
    clock["time"] += 120
    assert run_once(app.state.database, app.state.settings, configured_providers(app.state.settings)) is None
    with app.state.database() as db:
        assert db.get(m.WorkerState, "publication") is None
        assert db.get(m.Article, article["id"]).publication_reason == ""
    assert run_once(app.state.database, app.state.settings, app.state.providers)["published"] == 1
