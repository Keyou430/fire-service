"""Administrator-only outbox. Unknown outcomes never re-enter the send queue."""
import uuid
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from . import models as m
from .errors import DomainError
from .time import now
from .weather import alert_view
from .weather_monitor import alert_data_ready

DEPENDENCY = "shuguan_notifications_not_connected"
RESUMABLE = {DEPENDENCY, "weather_data_not_fresh", "notification_identity_unavailable", "notification_recipients_invalid"}


def invalid_reason(db, item):
    alert = db.get(m.WeatherAlert, item.alert_id)
    if not alert or alert.organization != item.organization or alert.revision != item.alert_revision:
        return "alert_changed"
    if alert.status == "active":
        if not alert.valid_from <= now() < alert.expires_at:
            return "alert_changed"
        if not alert_data_ready(db, alert):
            return "weather_data_not_fresh"
    elif alert.status not in {"cancelled", "superseded", "ended", "expired"}:
        return "alert_changed"
    return ""


def recipients(providers, organization):
    value = providers.notifications.recipients(organization)
    ids = value.get("subjectIds")
    if (value.get("organization") != organization or not isinstance(value.get("version"), str)
            or not 0 < len(value["version"]) <= 128 or not isinstance(ids, list)
            or not 0 < len(ids) <= 100 or any(not isinstance(v, str) or not 0 < len(v) <= 128 for v in ids)):
        raise ValueError("invalid recipients contract")
    ids = sorted(set(ids))
    for subject in ids:
        identity = providers.identity.current_identity(subject, organization)
        if (identity.subject != subject or identity.organization != organization
                or "fire.weather.review" not in identity.permissions):
            raise ValueError("administrator permission changed")
    return ids, value["version"]


def run_once(database, settings, providers):
    from .worker import acquire
    owner = uuid.uuid4().hex
    try:
        if not acquire(database, owner, "notifications"):
            return
    except IntegrityError:
        return
    try:
        with database.begin() as db:
            stale = list(db.scalars(select(m.AdminNotification.id).where(
                m.AdminNotification.status == "sending", m.AdminNotification.send_started_at <= now() - 120)))
            if stale:
                db.execute(update(m.AdminNotification).where(m.AdminNotification.id.in_(stale)).values(
                    status="unknown", reason="interrupted_send"))
                db.execute(update(m.NotificationAttempt).where(m.NotificationAttempt.notification_id.in_(stale),
                    m.NotificationAttempt.status == "sending").values(status="unknown", finished_at=now()))
            # Only pre-send blocks may be rechecked; failed/unknown are never sent again.
            ids = list(db.scalars(select(m.AdminNotification.id).where(
                (m.AdminNotification.status == "pending") | ((m.AdminNotification.status == "blocked") &
                m.AdminNotification.reason.in_(RESUMABLE))).order_by(m.AdminNotification.created_at, m.AdminNotification.id).limit(20)))
        for notification_id in ids:
            with database() as db:
                state = db.get(m.WorkerState, "notifications")
                if not state or state.owner != owner or state.lease_until <= now():
                    break
                item = db.get(m.AdminNotification, notification_id)
                organization = item.organization
                reason = invalid_reason(db, item)
            resolved, version = [], ""
            if not reason:
                if not providers.notifications.connected:
                    reason = DEPENDENCY
                else:
                    try:
                        resolved, version = recipients(providers, organization)
                    except DomainError:
                        reason = "notification_identity_unavailable"
                    except Exception:
                        reason = "notification_recipients_invalid"
            with database.begin() as db:
                # Lock and recheck alert and lease after external recipient/permission resolution.
                eligible = (m.AdminNotification.status == "pending") | ((m.AdminNotification.status == "blocked") &
                    m.AdminNotification.reason.in_(RESUMABLE))
                claimed = db.execute(update(m.AdminNotification).where(m.AdminNotification.id == notification_id,
                    eligible).values(status="pending")).rowcount
                if not claimed:
                    continue
                item = db.get(m.AdminNotification, notification_id)
                state = db.get(m.WorkerState, "notifications")
                reason = invalid_reason(db, item) or reason
                if not state or state.owner != owner or state.lease_until <= now():
                    continue
                if reason:
                    item.status, item.reason = "blocked", reason
                    continue
                item.status, item.reason, item.send_started_at = "sending", "", now()
                attempt = m.NotificationAttempt(notification_id=item.id, attempt_no=1, status="sending",
                    recipient_count=len(resolved), recipients_version=version)
                db.add(attempt)
                db.flush()
                attempt_id, event_key = attempt.id, item.event_key
                payload = {"organization": organization, "subjectIds": resolved, "recipientsVersion": version,
                    "notificationId": item.id, "alert": alert_view(db.get(m.WeatherAlert, item.alert_id)),
                    "detailPath": "/admin/?page=weather"}
            try:
                result = providers.notifications.send(payload, event_key)
                if result.get("accepted") is not True and result.get("accepted") is not False:
                    raise ValueError("ambiguous receipt")
                status = "accepted" if result["accepted"] is True else "failed"
                message_id = result.get("messageId")
                if message_id is not None and (not isinstance(message_id, str) or len(message_id) > 200):
                    raise ValueError("invalid receipt")
                reason = "" if status == "accepted" else "notification_rejected"
            except Exception:
                status, message_id, reason = "unknown", None, "notification_result_unknown"
            with database.begin() as db:
                item = db.get(m.AdminNotification, notification_id)
                item.status, item.reason, item.submitted_at = status, reason, item.send_started_at
                attempt = db.get(m.NotificationAttempt, attempt_id)
                attempt.status, attempt.provider_message_id, attempt.finished_at = status, message_id, now()
    finally:
        with database.begin() as db:
            db.execute(update(m.WorkerState).where(m.WorkerState.key == "notifications", m.WorkerState.owner == owner)
                .values(lease_until=0, heartbeat_at=now()))
