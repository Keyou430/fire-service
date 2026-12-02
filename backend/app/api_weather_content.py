"""Weather/content linkage endpoints, independent of source ingestion and delivery."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from . import models as m, schemas as s, content, weather_content as service
from .db import get_db
from .security import require_permission, require_any_permission

router = APIRouter()
admin_reader = require_any_permission("fire.content.edit", "fire.content.publish", "fire.content.send")


@router.post("/api/fire/admin/v1/weather-alerts/{alert_id}/article-draft", response_model=s.Envelope[s.WeatherDraftView])
def generate(alert_id: str, data: s.WeatherDraftInput,
        identity=Depends(require_permission("fire.weather.review")),
        editor=Depends(require_permission("fire.content.edit")), db=Depends(get_db)):
    item, created = service.generate_draft(db, identity, alert_id, data.revision)
    result = {"article": content.view(db, item), "created": created}
    db.commit()
    return {"data": result}


@router.get("/api/fire/admin/v1/notice-options", response_model=s.Envelope[s.NoticeOptions])
def options(identity=Depends(require_permission("fire.content.edit")), db=Depends(get_db)):
    items = db.scalars(select(m.Article).where(m.Article.organization == identity.organization,
        m.Article.kind == "notice", m.Article.published_revision.is_not(None), m.Article.withdrawn.is_(False))
        .order_by(m.Article.published_at.desc(), m.Article.id))
    return {"data": {"items": [{"id": item.id, "title": db.get(m.ArticleRevision,
        (item.id, item.published_revision)).title} for item in items]}}


@router.get("/api/fire/admin/v1/articles/{article_id}/links", response_model=s.Envelope[s.ArticleLinksView])
def admin_links(article_id: str, identity=Depends(admin_reader), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    if not {"fire.content.edit", "fire.content.publish"}.intersection(identity.permissions):
        content.view(db, item, published=True)
    return {"data": service.links_view(db, item)}


@router.put("/api/fire/admin/v1/articles/{article_id}/links", response_model=s.Envelope[s.ArticleView])
def save_links(article_id: str, data: s.ArticleLinksInput,
        identity=Depends(require_permission("fire.content.edit")), db=Depends(get_db)):
    db.rollback()
    from sqlalchemy import text
    db.execute(text("BEGIN IMMEDIATE"))
    item = service.save_links(db, identity, article_id, data)
    result = content.view(db, item)
    db.commit()
    return {"data": result}


@router.get("/api/fire/v1/news/{article_id}/links", response_model=s.Envelope[s.ArticleLinksView])
def reader_links(article_id: str, identity=Depends(require_permission("fire.read")), db=Depends(get_db)):
    item = content.get_article(db, article_id, identity.organization)
    content.view(db, item, published=True)
    return {"data": service.links_view(db, item, published=True)}
