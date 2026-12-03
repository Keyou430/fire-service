"""Read-only, organization- and permission-scoped business audit evidence."""
from datetime import datetime
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, or_, and_
from . import models as m, schemas as s
from .db import get_db
from .errors import DomainError
from .security import require_any_permission
from .time import iso

router = APIRouter(prefix="/api/fire/admin/v1")


def visible_actions(identity):
    prefixes = []
    if "fire.content.publish" in identity.permissions:
        prefixes.extend(["article.", "manual_yiyi."])
    if "fire.weather.review" in identity.permissions:
        prefixes.append("weather.")
    if "fire.map.manage" in identity.permissions:
        prefixes.append("floor.")
    return or_(*(m.Audit.action.startswith(prefix) for prefix in prefixes))


def timestamp(value):
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainError(422, "audit_time_invalid", "日志筛选时间必须包含时区")
    return value.timestamp()


@router.get("/audit-logs", response_model=s.Envelope[s.AuditPage])
def audit_logs(pageSize: int = Query(50, ge=1, le=100),
               cursor: str | None = Query(None, pattern=r"^[a-f0-9]{32}$"),
               action: str = Query("", max_length=64), actor: str = Query("", max_length=128),
               target: str = Query("", max_length=128), since: datetime | None = None, until: datetime | None = None,
               identity=Depends(require_any_permission("fire.content.publish", "fire.weather.review")), db=Depends(get_db)):
    start, end = timestamp(since), timestamp(until)
    if start is not None and end is not None and start > end:
        raise DomainError(422, "audit_time_invalid", "开始时间不能晚于结束时间")
    scope = [m.Audit.organization == identity.organization, visible_actions(identity)]
    query = select(m.Audit).where(*scope)
    for column, value in [(m.Audit.action, action), (m.Audit.actor, actor), (m.Audit.target, target)]:
        if value:
            query = query.where(column == value)
    if start is not None:
        query = query.where(m.Audit.created_at >= start)
    if end is not None:
        query = query.where(m.Audit.created_at <= end)
    if cursor:
        marker = db.scalar(select(m.Audit).where(*scope, m.Audit.id == cursor))
        if marker is None:
            raise DomainError(422, "audit_cursor_invalid", "日志游标已失效，请重新查询")
        query = query.where(or_(m.Audit.created_at < marker.created_at,
                               and_(m.Audit.created_at == marker.created_at, m.Audit.id < marker.id)))
    items = list(db.scalars(query.order_by(m.Audit.created_at.desc(), m.Audit.id.desc()).limit(pageSize + 1)))
    has_more = len(items) > pageSize
    items = items[:pageSize]
    return {"data": {"items": [{"id": item.id, "actor": item.actor, "action": item.action, "target": item.target,
                              "createdAt": iso(item.created_at)} for item in items],
                     "hasMore": has_more, "nextCursor": items[-1].id if has_more else None}}
