"""Confirmed fixed locations and weather freshness; no browser tracking."""
import json
from sqlalchemy import select, update

from . import models as m
from .audit import record
from .errors import conflict
from .integrations import weather_for
from .time import now, iso


def location_view(item):
    return {"revision": item.revision, "label": item.label, "latitude": item.latitude, "longitude": item.longitude,
        "queryLatitude": float(f"{item.latitude:.2f}"), "queryLongitude": float(f"{item.longitude:.2f}"),
        "source": item.source, "accuracy": item.accuracy, "locatedAt": iso(item.located_at),
        "confirmedBy": item.confirmed_by, "confirmedAt": iso(item.confirmed_at)}


def monitor_view(db, identity, settings, providers):
    item = db.get(m.WeatherLocation, identity.organization)
    observation = json.loads(item.observation) if item and item.observation else None
    policy = db.get(m.WeatherSettings, identity.organization)
    enabled = bool(policy and policy.enabled)
    fresh_seconds = policy.fresh_seconds if policy else 900
    provider = weather_for(providers, db, identity.organization)
    provider_status = getattr(provider, "status", "connected" if provider.connected else "not_connected")
    def status(error, checked):
        if not item:
            return "location_required"
        if not enabled:
            return "disabled"
        if not provider.connected:
            return "not_connected"
        if error:
            return "error"
        if checked is None:
            return "pending"
        return "fresh" if now() - checked <= fresh_seconds else "stale"
    observation_status = status(item.observation_error if item else "", observation["observedAt"] if observation else None)
    if observation:
        observation["observedAt"] = iso(observation["observedAt"])
    return {"providerStatus": provider_status, "pollSeconds": policy.poll_seconds if policy else 300,
        "location": location_view(item) if item else None, "observation": observation,
        "observationStatus": observation_status, "observationError": item.observation_error if item else "",
        "alertsStatus": status(item.alerts_error if item else "", item.alerts_checked_at if item else None),
        "alertsError": item.alerts_error if item else "", "alertsCheckedAt": iso(item.alerts_checked_at) if item else None,
        "lastAttemptAt": iso(item.last_attempt_at) if item else None}


def save_location(db, identity, data):
    item = db.get(m.WeatherLocation, identity.organization)
    fields = {"label": data.label, "latitude": round(data.latitude, 6), "longitude": round(data.longitude, 6),
        "source": data.source, "accuracy": data.accuracy,
        "located_at": int(data.locatedAt.timestamp()) if data.locatedAt else None,
        "confirmed_by": identity.subject, "confirmed_at": now(), "poll_after": 0,
        "observation": None, "observation_error": "", "alerts_checked_at": None, "alerts_error": "", "last_attempt_at": None}
    if item is None:
        if data.revision != 0:
            conflict()
        item = m.WeatherLocation(organization=identity.organization, revision=1, **fields)
        db.add(item)
        db.flush()
    else:
        changed = db.execute(update(m.WeatherLocation).where(m.WeatherLocation.organization == identity.organization,
            m.WeatherLocation.revision == data.revision).values(**fields, revision=data.revision + 1)).rowcount
        if not changed:
            conflict()
        db.expire(item)
    # Keep history but revoke approvals tied to every older confirmed location.
    old_alerts = list(db.scalars(select(m.WeatherAlert).where(m.WeatherAlert.organization == identity.organization,
        m.WeatherAlert.source == "qweather", m.WeatherAlert.location_revision.is_not(None))))
    for alert in old_alerts:
        if alert.status == "active":
            alert.status, alert.revision = "location_changed", alert.revision + 1
        block_pending(db, alert.id, "location_changed")
    record(db, identity, "weather.location.confirm", identity.organization)
    return location_view(item)


def block_pending(db, alert_id, reason):
    db.execute(update(m.AdminNotification).where(m.AdminNotification.alert_id == alert_id,
        m.AdminNotification.status == "pending").values(status="blocked", reason=reason))


def alert_data_ready(db, alert):
    if alert.location_revision is None:
        return True  # Existing trusted adapter records retain their original contract.
    location = db.get(m.WeatherLocation, alert.organization)
    policy = db.get(m.WeatherSettings, alert.organization)
    return bool(policy and policy.enabled and alert.category in json.loads(policy.event_codes)
        and location and location.revision == alert.location_revision and not location.alerts_error
        and location.alerts_checked_at is not None and now() - location.alerts_checked_at <= policy.fresh_seconds)
