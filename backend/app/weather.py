"""Weather adapter output is processed here; no public ingestion or auto-broadcast."""
import json
from sqlalchemy import select, update
from . import models as m
from .errors import DomainError, not_found, conflict
from .audit import record
from .time import now, iso


def alert_view(item):
    return {"id": item.id, "revision": item.revision, "title": item.title, "description": item.description,
            "category": item.category, "region": item.region, "source": item.source, "status": item.status,
            "validFrom": iso(item.valid_from), "expiresAt": iso(item.expires_at), "observedAt": iso(item.observed_at),
            "attributions": json.loads(item.attributions)}


def decide(db, providers, identity, alert_id, data):
    alert = db.get(m.WeatherAlert, alert_id)
    if not alert or alert.organization != identity.organization:
        not_found()
    if alert.revision != data.revision:
        conflict()
    item = m.AlertDecision(alert_id=alert.id, alert_revision=alert.revision, action=data.action,
        actor=identity.subject, permissions_version=identity.permissions_version)
    db.add(item)
    db.flush()
    record(db, identity, "weather." + data.action, alert.id)
    return {"id": item.id, "action": item.action}


def upsert_alert(db, organization, source, value, allowed_categories, region):
    # Called only by trusted external adapters, never by a public HTTP endpoint.
    if value["category"] not in allowed_categories or value["region"] != region:
        return None
    item = db.scalar(select(m.WeatherAlert).where(m.WeatherAlert.organization == organization,
                     m.WeatherAlert.source == source, m.WeatherAlert.source_id == value["sourceId"]))
    if item and value["revision"] <= item.revision:
        return item
    fields = {"revision": value["revision"], "title": value["title"], "description": value["description"],
              "category": value["category"], "region": value["region"], "status": value["status"],
              "valid_from": value["validFrom"], "expires_at": value["expiresAt"], "observed_at": value["observedAt"]}
    if fields["expires_at"] <= fields["valid_from"] or fields["observed_at"] > now() + 60:
        raise DomainError(422, "invalid_alert_time", "预警时间依据无效")
    if not item:
        item = m.WeatherAlert(organization=organization, source=source, source_id=value["sourceId"], **fields)
        db.add(item)
    else:
        for key, field in fields.items():
            setattr(item, key, field)
    db.flush()
    db.execute(update(m.AdminNotification).where(m.AdminNotification.alert_id == item.id,
        m.AdminNotification.status == "pending").values(status="blocked", reason="alert_changed"))
    db.add(m.AdminNotification(organization=organization, alert_id=item.id, alert_revision=item.revision,
                               event_key=f"{organization}:{item.id}:{item.revision}", status="pending"))
    # Only administrator notification outbox is created. No Article or Dispatch is created here.
    return item
