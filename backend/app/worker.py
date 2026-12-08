"""Persistent publishing and explicitly confirmed Yiyi appointments; weather remains independent."""
import time
import logging
import json
import uuid
from sqlalchemy import select, update, func, text
from sqlalchemy.exc import IntegrityError
from . import models as m
from .time import now
from .errors import DomainError
from .content import require_media
from .audit import record
from .integrations import MissingIdentity


def acquire(database, owner, key="publication"):
    timestamp = now()
    with database.begin() as db:
        state = db.get(m.WorkerState, key)
        if state is None:
            db.add(m.WorkerState(key=key, owner=owner, lease_until=timestamp + 120, heartbeat_at=timestamp))
            return True
        return bool(db.execute(update(m.WorkerState).where(m.WorkerState.key == key,
            m.WorkerState.lease_until <= timestamp).values(owner=owner, lease_until=timestamp + 120,
                heartbeat_at=timestamp, last_result="{}")).rowcount)


def run_once(database, settings, providers, *, stop_requested=None):
    # 未接入身份的独立 worker 不应抢占发布租约或改写预约原因，由已接入的 API 执行。
    if isinstance(providers.identity, MissingIdentity):
        return None
    stopped = stop_requested or (lambda: False)
    owner = uuid.uuid4().hex
    try:
        if not acquire(database, owner):
            return
    except IntegrityError:
        return
    counts = {"published": 0, "blocked": 0}
    try:
        with database() as db:
            ids = list(db.scalars(select(m.PublicationJob.id).where(m.PublicationJob.status == "scheduled",
                m.PublicationJob.scheduled_at <= now()).order_by(m.PublicationJob.scheduled_at, m.PublicationJob.id).limit(20)))
        for job_id in ids:
            if stopped():
                break
            with database() as db:
                job = db.get(m.PublicationJob, job_id)
                subject, organization = job.created_by, job.organization
            identity, temporary_reason, permanent_reason = None, "", ""
            # Network permission checks precede the write transaction; real adapters must be bounded.
            try:
                identity = providers.identity.current_identity(subject, organization)
                if identity.subject != subject or identity.organization != organization or "fire.content.publish" not in identity.permissions:
                    permanent_reason = "publication_permission_revoked"
            except Exception:
                temporary_reason = "publication_identity_unavailable"
            if stopped():
                break
            with database.begin() as db:
                # API 立即发布也会写 publication_order；把读取 MAX 与 CAS 更新放在同一 SQLite 写锁内。
                db.execute(text("BEGIN IMMEDIATE"))
                state = db.get(m.WorkerState, "publication")
                if stopped() or not state or state.owner != owner or state.lease_until <= now():
                    break
                claimed = db.execute(update(m.PublicationJob).where(m.PublicationJob.id == job_id,
                    m.PublicationJob.status == "scheduled").values(status="scheduled")).rowcount
                if not claimed:
                    continue
                job = db.get(m.PublicationJob, job_id)
                item = db.get(m.Article, job.article_id)
                matches = bool(item and item.organization == job.organization and item.revision == job.article_revision
                    and item.publication_version == job.publication_version and item.scheduled_at == job.scheduled_at
                    and item.scheduled_revision == job.article_revision and item.published_revision is None)
                if not matches:
                    job.status, job.reason, job.finished_at = "blocked", "publication_changed", now()
                    counts["blocked"] += 1
                    continue
                if temporary_reason:
                    job.reason = item.publication_reason = temporary_reason
                    continue
                if not permanent_reason:
                    try:
                        require_media(db, settings, item, job.article_revision)
                    except DomainError as error:
                        permanent_reason = error.key
                if permanent_reason:
                    job.status, job.reason, job.finished_at = "blocked", permanent_reason, now()
                    item.scheduled_at = item.scheduled_revision = None
                    item.publication_reason = permanent_reason
                    item.publication_version += 1
                    counts["blocked"] += 1
                    continue
                order = (db.scalar(select(func.max(m.Article.publication_order))) or 0) + 1
                changed = db.execute(update(m.Article).where(m.Article.id == item.id,
                    m.Article.publication_version == job.publication_version,
                    m.Article.scheduled_revision == job.article_revision,
                    m.Article.scheduled_at == job.scheduled_at, m.Article.published_revision.is_(None))
                    .values(published_revision=job.article_revision, published_at=now(), publication_order=order,
                        publication_version=job.publication_version + 1, scheduled_at=None, scheduled_revision=None,
                        publication_reason="", withdrawn=False)).rowcount
                if not changed:
                    job.status, job.reason, job.finished_at = "blocked", "publication_changed", now()
                    continue
                job.status, job.reason, job.finished_at = "published", "", now()
                record(db, identity, "article.scheduled_publish", item.id)
                counts["published"] += 1
        return counts
    finally:
        with database.begin() as db:
            db.execute(update(m.WorkerState).where(m.WorkerState.key == "publication", m.WorkerState.owner == owner)
                .values(lease_until=0, heartbeat_at=now(), last_result=json.dumps(counts)))


def main():
    from .config import Settings
    from .db import connect
    from .integrations import configured_providers
    from .weather_sync import poll_once
    from .notifications import run_once as notify_once
    from .maintenance import run_once as clean_once
    from .yiyi_schedule import run_once as yiyi_once
    settings = Settings()
    providers = configured_providers(settings)
    database = connect(settings)
    try:
        while True:
            for key, job in [("publication", run_once), ("manual-yiyi", yiyi_once), ("weather", poll_once),
                    ("notifications", notify_once), ("maintenance", clean_once)]:
                try:
                    job(database, settings, providers)
                except Exception:
                    logging.error("fire worker job failed: %s", key)
                    with database.begin() as db:
                        state = db.get(m.WorkerState, key)
                        if state:
                            state.last_result = json.dumps({"error": "worker_job_failed"})
            time.sleep(5)
    finally:
        database.dispose()


if __name__ == "__main__":
    main()
