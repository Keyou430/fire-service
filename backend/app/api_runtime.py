"""Organization-scoped operating evidence; no secrets or guessed delivery receipts."""
import json
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, func
from . import models as m, schemas as s
from .db import get_db
from .errors import not_found
from .security import require_permission, require_any_permission
from .time import now, iso
from .weather_monitor import monitor_view

router = APIRouter(prefix="/api/fire/admin/v1")


def attempt_view(item):
    return {"id": item.id, "attemptNo": item.attempt_no, "status": item.status,
        "startedAt": iso(item.started_at), "finishedAt": iso(item.finished_at),
        "providerMessageId": item.provider_message_id,
        "recipientCount": getattr(item, "recipient_count", None),
        "recipientsVersion": getattr(item, "recipients_version", None)}


def counts(db, model, organization):
    return dict(db.execute(select(model.status, func.count()).where(model.organization == organization).group_by(model.status)).all())


@router.get("/runtime", response_model=s.Envelope[s.RuntimeView])
def runtime(request: Request, identity=Depends(require_any_permission("fire.content.publish", "fire.weather.review")), db=Depends(get_db)):
    workers = []
    for key in ["publication", "manual-yiyi", "weather", "notifications", "maintenance"]:
        state = db.get(m.WorkerState, key)
        workers.append({"key": key, "status": "not_started" if not state else "recent" if now() - state.heartbeat_at <= 120 else "stale",
            "heartbeatAt": iso(state.heartbeat_at) if state else None,
            "leaseUntil": iso(state.lease_until) if state and state.lease_until else None,
            "lastResult": json.loads(state.last_result) if state else {}})
    return {"data": {"serverTime": iso(now()), "workers": workers,
        "publicationCounts": counts(db, m.PublicationJob, identity.organization) if "fire.content.publish" in identity.permissions else {},
        "notificationCounts": counts(db, m.AdminNotification, identity.organization) if "fire.weather.review" in identity.permissions else {},
        "weather": monitor_view(db, identity, request.app.state.settings, request.app.state.providers)
            if "fire.weather.review" in identity.permissions else None}}


@router.get("/admin-notifications", response_model=s.Envelope[s.NotificationPage])
def notifications(identity=Depends(require_permission("fire.weather.review")), db=Depends(get_db)):
    items = db.scalars(select(m.AdminNotification).where(m.AdminNotification.organization == identity.organization)
        .order_by(m.AdminNotification.created_at.desc(), m.AdminNotification.id).limit(200))
    return {"data": {"items": [{"id": i.id, "alertId": i.alert_id, "alertRevision": i.alert_revision,
        "status": i.status, "reason": i.reason, "createdAt": iso(i.created_at), "submittedAt": iso(i.submitted_at)} for i in items]}}


@router.get("/admin-notifications/{notification_id}/attempts", response_model=s.Envelope[s.AttemptPage])
def notification_attempts(notification_id: str, identity=Depends(require_permission("fire.weather.review")), db=Depends(get_db)):
    item = db.get(m.AdminNotification, notification_id)
    if not item or item.organization != identity.organization:
        not_found()
    items = db.scalars(select(m.NotificationAttempt).where(m.NotificationAttempt.notification_id == item.id).order_by(m.NotificationAttempt.attempt_no))
    return {"data": {"items": [attempt_view(i) for i in items]}}
