"""Permission-scoped keyset pagination for the independent admin content library."""
import hashlib
import secrets
from sqlalchemy import select, and_, or_, func, literal_column
from . import models as m
from .errors import DomainError
from .time import now


def can_manage(identity):
    return bool({'fire.content.edit', 'fire.content.publish'} & identity.permissions)


def published_only(query):
    return query.where(m.Article.published_revision.is_not(None), m.Article.withdrawn == False)


def page(db, identity, status, page_size, cursor):
    manager = can_manage(identity)
    query = select(m.Article).where(m.Article.organization == identity.organization)
    if not manager:
        query = published_only(query)
    if status == 'published':
        query = published_only(query)
    elif status == 'scheduled':
        query = query.where(m.Article.scheduled_at.is_not(None))
    elif status == 'draft':
        query = query.where(or_(m.Article.published_revision.is_(None), m.Article.withdrawn == True), m.Article.scheduled_at.is_(None))
    scope = hashlib.sha256(f'{identity.organization}:{identity.subject}:{manager}:{status}'.encode()).hexdigest()[:16]
    prefix = 'admin-' + scope + '.'
    rowid = literal_column('articles.rowid')
    upper_order = db.scalar(select(func.max(rowid)).select_from(m.Article)) or 0
    if cursor:
        marker = db.get(m.NewsCursor, cursor)
        if not cursor.startswith(prefix) or not marker or marker.organization != identity.organization or marker.expires_at <= now():
            raise DomainError(422, 'cursor_expired', '列表游标失效，请刷新')
        upper_order = marker.upper_order
        query = query.where(or_(m.Article.created_at < marker.after_time,
            and_(m.Article.created_at == marker.after_time, m.Article.id < marker.after_id)))
    items = list(db.scalars(query.where(rowid <= upper_order).order_by(m.Article.created_at.desc(), m.Article.id.desc()).limit(page_size + 1)))
    has_more = len(items) > page_size
    items = items[:page_size]
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = prefix + secrets.token_urlsafe(24)
        db.add(m.NewsCursor(token=next_cursor, organization=identity.organization, upper_time=now(), upper_id='f' * 32,
            upper_order=upper_order, after_time=last.created_at, after_id=last.id, expires_at=now() + 900))
    return items, has_more, next_cursor
