import hashlib
import secrets
from typing import Literal
from fastapi import APIRouter, Depends, Header, Request, Query
from sqlalchemy import select, and_, or_, func
from . import models as m, schemas as s, content, media, admin_articles
from .db import get_db
from .security import require_permission, require_any_permission
from .time import now, business_date
from .errors import DomainError

router = APIRouter()
admin_read = require_permission("fire.content.edit")
employee = require_permission("fire.read")


def output(db, settings, item, published=False):
    result = content.view(db, item, published)
    if published:
        result["content"], result["mediaExpiresAt"] = media.article_html(db, settings, item, result["content"])
    return result


@router.get("/api/fire/admin/v1/articles", response_model=s.Envelope[s.ArticlePage])
def articles(request: Request, pageSize: int = Query(200, ge=1, le=200), cursor: str | None = Query(None, max_length=64),
             status: Literal['all', 'draft', 'scheduled', 'published'] = 'all',
             identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send")), db=Depends(get_db)):
    items, has_more, next_cursor = admin_articles.page(db, identity, status, pageSize, cursor)
    result = {"items": [output(db, request.app.state.settings, item, published=not admin_articles.can_manage(identity)) for item in items],
              "hasMore": has_more, "nextCursor": next_cursor}
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles", response_model=s.Envelope[s.ArticleView])
def create_article(data: s.ArticleInput, idempotency_key: str | None = Header(None, alias="Idempotency-Key",
                   pattern=r"^[0-9a-f]{32}$"), identity=Depends(admin_read), db=Depends(get_db)):
    item = content.create(db, identity, data, idempotency_key)
    result = content.view(db, item)
    db.commit()
    return {"data": result}


@router.get("/api/fire/admin/v1/articles/{article_id}", response_model=s.Envelope[s.ArticleView])
def get_article(article_id: str, request: Request, identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send")), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    result = output(db, request.app.state.settings, item, published=not admin_articles.can_manage(identity))
    db.commit()
    return {"data": result}


@router.put("/api/fire/admin/v1/articles/{article_id}", response_model=s.Envelope[s.ArticleView])
def save_article(article_id: str, data: s.ArticleUpdate, identity=Depends(admin_read), db=Depends(get_db)):
    result = content.view(db, content.save(db, identity, article_id, data))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/preview", response_model=s.Envelope[s.ArticleView])
def preview_article(article_id: str, request: Request, identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send")), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    result = output(db, request.app.state.settings, item, published=not admin_articles.can_manage(identity))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/image-preview", response_model=s.Envelope[s.ImagePreviewView])
def preview_article_image(article_id: str, data: s.ImagePreviewInput, request: Request,
                          identity=Depends(require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send")), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    result = media.article_image_preview(db, request.app.state.settings, item, data.source,
                                        published=not admin_articles.can_manage(identity))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/publish", response_model=s.Envelope[s.ArticleView])
def publish_article(article_id: str, data: s.PublicationInput, request: Request, identity=Depends(require_permission("fire.content.publish")), db=Depends(get_db)):
    result = content.view(db, content.publish(db, request.app.state.settings, identity, article_id, data))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/withdraw", response_model=s.Envelope[s.ArticleView])
def withdraw_article(article_id: str, data: s.PublicationInput, identity=Depends(require_permission("fire.content.publish")), db=Depends(get_db)):
    result = content.view(db, content.withdraw(db, identity, article_id, data))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/schedule", response_model=s.Envelope[s.ArticleView])
def schedule_article(article_id: str, data: s.PublicationScheduleInput, request: Request, identity=Depends(require_permission("fire.content.publish")), db=Depends(get_db)):
    result = content.view(db, content.schedule(db, request.app.state.settings, identity, article_id, data))
    db.commit()
    return {"data": result}


@router.post("/api/fire/admin/v1/articles/{article_id}/cancel-publication", response_model=s.Envelope[s.ArticleView])
def cancel_publication(article_id: str, data: s.PublicationInput, identity=Depends(require_permission("fire.content.publish")), db=Depends(get_db)):
    result = content.view(db, content.cancel(db, identity, article_id, data))
    db.commit()
    return {"data": result}


@router.get("/api/fire/v1/news", response_model=s.Envelope[s.ArticlePage])
def news(request: Request, pageSize: int = Query(10, ge=1, le=50), cursor: str | None = Query(None, max_length=64), keyword: str = Query("", max_length=80),
         identity=Depends(employee), db=Depends(get_db)):
    query = select(m.Article).where(m.Article.organization == identity.organization, m.Article.kind == "news",
             m.Article.published_revision.is_not(None), m.Article.withdrawn == False)
    keyword = keyword.strip()
    search_key = hashlib.sha256(keyword.encode("utf-8")).hexdigest()[:16] if keyword else ""
    if keyword:
        query = query.join(m.ArticleRevision, and_(m.ArticleRevision.article_id == m.Article.id,
                           m.ArticleRevision.revision == m.Article.published_revision)).where(m.ArticleRevision.title.contains(keyword, autoescape=True))
    upper_time, upper_id = now(), "f" * 32
    upper_order = db.scalar(select(func.max(m.Article.publication_order))) or 0
    if cursor:
        marker = db.get(m.NewsCursor, cursor)
        cursor_search = cursor.split(".", 1)[0] if "." in cursor else ""
        if cursor_search != search_key or not marker or marker.organization != identity.organization or marker.expires_at <= now():
            raise DomainError(422, "cursor_expired", "列表游标失效，请刷新")
        upper_time, upper_id = marker.upper_time, marker.upper_id
        upper_order = marker.upper_order
        query = query.where(or_(m.Article.published_at < marker.after_time,
                                 and_(m.Article.published_at == marker.after_time, m.Article.id < marker.after_id)))
    query = query.where(m.Article.publication_order <= upper_order).where(or_(m.Article.published_at < upper_time,
                             and_(m.Article.published_at == upper_time, m.Article.id <= upper_id)))
    items = list(db.scalars(query.order_by(m.Article.published_at.desc(), m.Article.id.desc()).limit(pageSize + 1)))
    has_more = len(items) > pageSize
    items = items[:pageSize]
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = (search_key + "." if search_key else "") + secrets.token_urlsafe(24)
        db.add(m.NewsCursor(token=next_cursor, organization=identity.organization, upper_time=upper_time,
                             upper_id=upper_id, upper_order=upper_order, after_time=last.published_at, after_id=last.id, expires_at=now() + 900))
    result = {"items": [content.view(db, item, published=True) for item in items], "hasMore": has_more, "nextCursor": next_cursor}
    db.commit()
    return {"data": result}


@router.get("/api/fire/v1/news/{article_id}", response_model=s.Envelope[s.ArticleView])
def news_detail(article_id: str, request: Request, identity=Depends(employee), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    result = output(db, request.app.state.settings, item, published=True)
    db.commit()
    return {"data": result}


@router.get("/api/fire/v1/daily-news", response_model=s.Envelope[s.DailyNews])
def daily(request: Request, date: str | None = None, identity=Depends(employee), db=Depends(get_db)):
    # Client dates never authorize future content or change the server business date.
    item = db.scalar(select(m.Article).where(m.Article.organization == identity.organization, m.Article.kind == "news",
             m.Article.published_revision.is_not(None), m.Article.withdrawn == False).order_by(
                 m.Article.published_at.desc(), m.Article.publication_order.desc(), m.Article.id.desc()).limit(1))
    return {"data": {"businessDate": business_date(), "article": content.view(db, item, True) if item else None}}


@router.get("/api/fire/v1/notices", response_model=s.Envelope[s.ArticlePage])
def notices(request: Request, identity=Depends(employee), db=Depends(get_db)):
    items = list(db.scalars(select(m.Article).where(m.Article.organization == identity.organization, m.Article.kind == "notice",
             m.Article.published_revision.is_not(None), m.Article.withdrawn == False).order_by(m.Article.published_at.desc(), m.Article.id.desc())))
    result = [output(db, request.app.state.settings, item, True) for item in items]
    db.commit()
    return {"data": {"items": result, "hasMore": False}}
