"""Run only explicitly confirmed manual-yiyi appointments; never replay attempts."""
import json
import uuid
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from . import models as m, manual_yiyi as service
from .audit import record
from .errors import DomainError
from .time import now
from .worker import acquire

KEY = "manual-yiyi"


def sender(providers, subject, organization):
    identity = providers.identity.current_identity(subject, organization)
    if identity.subject != subject or identity.organization != organization or "fire.content.send" not in identity.permissions:
        raise DomainError(403, "manual_yiyi_permission_revoked", "发送权限已变化")
    return identity


def execute_due(database, providers, task_id, owner):
    with database() as db:
        item = db.get(m.Dispatch, task_id)
        if not item or item.mode != "manual-yiyi" or item.status != "scheduled" or item.scheduled_at > now():
            return None
        snapshot = db.scalar(select(m.ManualYiyiPreview).where(m.ManualYiyiPreview.dispatch_id == item.id))
        subject, organization = item.created_by, item.organization
        snapshot_ok = bool(snapshot and snapshot.organization == organization and snapshot.actor == subject
            and snapshot.scheduled_at == item.scheduled_at and snapshot.article_id == item.article_id
            and snapshot.published_revision == item.article_revision)
    # The read session is closed before bounded source calls; no write lock over I/O.
    reason, identity = "", None
    if not snapshot_ok:
        reason = "manual_yiyi_snapshot_invalid"
    else:
        try:
            identity = sender(providers, subject, organization)
        except DomainError as error:
            reason = "manual_yiyi_permission_revoked" if error.status in {401, 403, 404} else "manual_yiyi_identity_unavailable"
        except Exception:
            reason = "manual_yiyi_identity_unavailable"
        if not reason:
            try:
                service.require_provider(providers.manual_yiyi)
                audience = service.resolve(providers.manual_yiyi, identity, snapshot.scope, json.loads(snapshot.member_ids))
                if service.digest(audience.model_dump()) != snapshot.audience_digest:
                    reason = "manual_yiyi_audience_changed"
            except DomainError as error:
                reason = error.key if error.key in service.BLOCK_REASONS else "manual_yiyi_directory_unavailable"
            except Exception:
                reason = "manual_yiyi_directory_unavailable"
        if not reason:
            try:
                identity = sender(providers, subject, organization)
            except DomainError as error:
                reason = "manual_yiyi_permission_revoked" if error.status in {401, 403, 404} else "manual_yiyi_identity_unavailable"
            except Exception:
                reason = "manual_yiyi_identity_unavailable"
    with database() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        state = db.get(m.WorkerState, KEY)
        if not state or state.owner != owner or state.lease_until <= now():
            return None
        item = db.get(m.Dispatch, task_id)
        if not item or item.mode != "manual-yiyi" or item.status != "scheduled" or item.scheduled_at > now():
            return None  # Cancellation or another claimant won the same write lock.
        current = db.scalar(select(m.ManualYiyiPreview).where(m.ManualYiyiPreview.dispatch_id == item.id))
        if not current or not snapshot_ok or current.audience_digest != snapshot.audience_digest or current.scheduled_at != item.scheduled_at:
            reason = "manual_yiyi_snapshot_invalid"
        if not reason:
            try:
                service.check_publication(db, identity, item.article_id, current.published_revision, current.publication_version)
            except DomainError as error:
                reason = error.key if error.key in service.BLOCK_REASONS else "manual_yiyi_publication_changed"
        if reason:
            item.status, item.reason = "blocked", reason
            item.revision += 1
            db.add(m.Audit(organization=organization, actor=subject, action="manual_yiyi.block", target=task_id))
            db.commit()
            return "blocked"
        item.status, item.reason, item.send_started_at = "sending", "", now()
        item.revision += 1
        db.add(m.DeliveryAttempt(dispatch_id=item.id, attempt_no=1, status="sending"))
        record(db, identity, "manual_yiyi.start_scheduled", item.id)
        db.commit()  # No other worker can submit this task after this durable claim.
        result = service.submit_claimed(db, providers.manual_yiyi, identity, item.id)
        return "blocked" if result["status"] == "blocked" else "submitted"


def run_once(database, settings, providers):
    owner = uuid.uuid4().hex
    try:
        if not acquire(database, owner, KEY):
            return None
    except IntegrityError:
        return None
    counts = {"submitted": 0, "blocked": 0}
    try:
        with database() as db:
            ids = list(db.scalars(select(m.Dispatch.id).where(m.Dispatch.mode == "manual-yiyi",
                m.Dispatch.status == "scheduled", m.Dispatch.scheduled_at <= now())
                .order_by(m.Dispatch.scheduled_at, m.Dispatch.id).limit(20)))
        for task_id in ids:
            outcome = execute_due(database, providers, task_id, owner)
            if outcome:
                counts[outcome] += 1
        return counts
    finally:
        with database.begin() as db:
            db.execute(update(m.WorkerState).where(m.WorkerState.key == KEY, m.WorkerState.owner == owner)
                .values(lease_until=0, heartbeat_at=now(), last_result=json.dumps(counts)))
