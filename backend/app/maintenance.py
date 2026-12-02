"""Bounded expiry cleanup. Business and delivery history is never purged."""
import json
import uuid
from sqlalchemy import select, delete, update
from sqlalchemy.exc import IntegrityError
from . import models as m
from .time import now


def run_once(database, settings=None, providers=None, *, batch_size=500, interval=300):
    from .worker import acquire
    owner = uuid.uuid4().hex
    with database() as db:
        state = db.get(m.WorkerState, "maintenance")
        if state and state.heartbeat_at > now() - interval:
            return
    try:
        if not acquire(database, owner, "maintenance"):
            return
    except IntegrityError:
        return
    counts = {}
    try:
        with database.begin() as db:
            for model, key, label in [(m.FileGrant, m.FileGrant.digest, "fileGrants"),
                                       (m.NewsCursor, m.NewsCursor.token, "newsCursors")]:
                ids = list(db.scalars(select(key).where(model.expires_at <= now())
                    .order_by(model.expires_at, key).limit(batch_size)))
                counts[label] = db.execute(delete(model).where(key.in_(ids), model.expires_at <= now())).rowcount if ids else 0
        return counts
    finally:
        with database.begin() as db:
            db.execute(update(m.WorkerState).where(m.WorkerState.key == "maintenance", m.WorkerState.owner == owner)
                .values(lease_until=0, heartbeat_at=now(), last_result=json.dumps(counts)))
