"""Worker-side weather polling. Network calls never hold a database write lock."""
import json
import uuid
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import models as m
from .qweather import WeatherFailure
from .integrations import weather_for
from .time import now
from .weather import upsert_alert
from .weather_monitor import block_pending

SOURCE = "qweather"


def end_alert(db, alert, status):
    if alert.status == status:
        return
    alert.status, alert.revision = status, alert.revision + 1
    block_pending(db, alert.id, "alert_changed")
    db.add(m.AdminNotification(organization=alert.organization, alert_id=alert.id, alert_revision=alert.revision,
        event_key=f"{alert.organization}:{alert.id}:{alert.revision}", status="pending"))


def apply_snapshot(db, location, values, allowed_categories):
    items = list(db.scalars(select(m.WeatherAlert).where(m.WeatherAlert.organization == location.organization,
        m.WeatherAlert.source == SOURCE)))
    by_source = {item.source_id: item for item in items}
    superseded = {source_id: value for value in values for source_id in value["supersedes"]}
    # Explicit cancellation/update relationships take precedence over stale entries in the same response.
    for source_id, value in superseded.items():
        item = by_source.get(source_id)
        if item and item.location_revision == location.revision and item.observed_at <= value["observedAt"] and item.status == "active":
            end_alert(db, item, "cancelled" if value["status"] == "cancelled" else "superseded")
    for value in sorted(values, key=lambda item: (item["observedAt"], item["sourceId"])):
        if value["category"] not in allowed_categories:
            continue
        item = by_source.get(value["sourceId"])
        status = value["status"]
        if value["sourceId"] in superseded:
            status = "superseded"
        elif status == "active" and value["expiresAt"] <= now():
            status = "expired"
        if item and item.location_revision == location.revision:
            item.attributions = json.dumps(value["attributions"], ensure_ascii=False)
            if item.observed_at > value["observedAt"]:
                continue
            if item.status not in {"active", "filtered"} and status == "active":
                continue  # Never resurrect an ended source message from a delayed snapshot.
            if item.source_digest == value["digest"] and item.status == status:
                continue
        normalized = {**value, "status": status, "revision": item.revision + 1 if item else 1}
        item = upsert_alert(db, location.organization, SOURCE, normalized, allowed_categories, location.label)
        item.location_revision, item.source_digest = location.revision, value["digest"]
        item.attributions = json.dumps(value["attributions"], ensure_ascii=False)
    present = {value["sourceId"] for value in values}
    for item in items:
        if item.location_revision == location.revision and item.status == "active" and item.source_id not in present:
            end_alert(db, item, "ended")


def collect(call, location):
    try:
        return call(location), ""
    except WeatherFailure as error:
        return None, error.key
    except Exception:
        # No provider response bodies, request headers or credentials are persisted/logged.
        return None, "weather_collection_failed"


def poll_once(database, settings, providers):
    from .worker import acquire
    owner = uuid.uuid4().hex
    try:
        if not acquire(database, owner, key="weather"):
            return
    except IntegrityError:
        return
    try:
        with database.begin() as db:
            expired = db.scalars(select(m.WeatherAlert).where(m.WeatherAlert.source == SOURCE,
                m.WeatherAlert.status == "active", m.WeatherAlert.expires_at <= now()))
            for alert in expired:
                end_alert(db, alert, "expired")
            candidates = list(db.scalars(select(m.WeatherLocation).join(m.WeatherSettings,
                m.WeatherSettings.organization == m.WeatherLocation.organization).where(
                    m.WeatherSettings.enabled.is_(True), m.WeatherLocation.poll_after <= now())
                .order_by(m.WeatherLocation.poll_after, m.WeatherLocation.organization).limit(1)))
            locations = [{"organization": item.organization, "revision": item.revision,
                "label": item.label, "latitude": item.latitude, "longitude": item.longitude} for item in candidates]
        for location in locations:
            with database.begin() as db:
                lease = db.get(m.WorkerState, "weather")
                if not lease or lease.owner != owner or lease.lease_until <= now():
                    break
                policy = db.get(m.WeatherSettings, location["organization"])
                if not policy or not policy.enabled:
                    continue
                policy_revision, allowed = policy.revision, set(json.loads(policy.event_codes))
                credentials = db.get(m.WeatherCredentials, location["organization"])
                credentials_revision = credentials.revision if credentials else 0
                provider = weather_for(providers, db, location["organization"])
                claimed = db.execute(update(m.WeatherLocation).where(
                    m.WeatherLocation.organization == location["organization"],
                    m.WeatherLocation.revision == location["revision"], m.WeatherLocation.poll_after <= now())
                    .values(poll_after=now() + policy.poll_seconds, last_attempt_at=now())).rowcount
                if not claimed:
                    continue
            if provider.connected:
                observation, observation_error = collect(provider.current, location)
                alerts, alerts_error = collect(provider.alerts, location)
            else:
                observation = alerts = None
                observation_error = alerts_error = "weather_invalid_config"
            with database.begin() as db:
                # Acquire a write lock and compare all versions before applying network results.
                same_policy = db.execute(update(m.WeatherSettings).where(
                    m.WeatherSettings.organization == location["organization"],
                    m.WeatherSettings.revision == policy_revision, m.WeatherSettings.enabled.is_(True))
                    .values(revision=policy_revision)).rowcount
                credentials = db.get(m.WeatherCredentials, location["organization"])
                if not same_policy or (credentials.revision if credentials else 0) != credentials_revision:
                    continue
                claimed = db.execute(update(m.WeatherLocation).where(
                    m.WeatherLocation.organization == location["organization"],
                    m.WeatherLocation.revision == location["revision"])
                    .values(observation_error=observation_error, alerts_error=alerts_error)).rowcount
                if not claimed:
                    continue
                item = db.get(m.WeatherLocation, location["organization"])
                if observation is not None:
                    previous = json.loads(item.observation) if item.observation else None
                    if previous and observation["observedAt"] < previous["observedAt"]:
                        item.observation_error = "weather_stale_response"
                    else:
                        item.observation = json.dumps(observation, ensure_ascii=False)
                if alerts is not None:
                    apply_snapshot(db, item, alerts, allowed)
                    item.alerts_checked_at = now()
    finally:
        with database.begin() as db:
            db.execute(update(m.WorkerState).where(m.WorkerState.key == "weather", m.WorkerState.owner == owner)
                .values(lease_until=0, heartbeat_at=now()))
