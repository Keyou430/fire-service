"""Explicit draft generation and fail-closed source/notice review; no delivery side effects."""
from html import escape
import json
from sqlalchemy import select, delete, text, update
from . import models as m, content, schemas as s
from .audit import record
from .errors import DomainError, conflict, not_found
from .time import now, iso
from .weather_monitor import alert_data_ready

REASONS = {
    "weather_source_changed": "天气来源版本、监测地点或账号规则已变化，请核对最新预警并重新生成草稿",
    "weather_source_inactive": "关联预警尚未生效、已撤销或已过期，不能发布或发送当期提醒",
    "weather_source_unavailable": "天气来源未接通、采集失败或数据陈旧，无法可信核验，请恢复采集后重新核对",
    "weather_notice_unavailable": "关联固定宣导已撤回、改为其他分类或不可读，请回到草稿重新选择",
}


def reject(key):
    raise DomainError(409, key, REASONS[key])


def current_source(db, link):
    alert = db.get(m.WeatherAlert, link.alert_id)
    policy = db.get(m.WeatherSettings, link.organization)
    credentials = db.get(m.WeatherCredentials, link.organization)
    location = db.get(m.WeatherLocation, link.organization)
    if not alert or alert.organization != link.organization:
        reject("weather_source_unavailable")
    if alert.status != "active" or not alert.valid_from <= now() < alert.expires_at:
        reject("weather_source_inactive")
    if (alert.revision != link.alert_revision or alert.source_digest != link.source_digest
            or alert.location_revision != link.location_revision or not location or location.revision != link.location_revision
            or not policy or policy.revision != link.settings_revision
            or not credentials or credentials.revision != link.credentials_revision):
        reject("weather_source_changed")
    if (alert.source != "qweather" or not policy.enabled or not alert_data_ready(db, alert)
            or location.alerts_checked_at > now() + 60):
        reject("weather_source_unavailable")
    return alert


def readable_notice(db, article, notice_id):
    notice = db.get(m.Article, notice_id)
    return notice if (notice and notice.organization == article.organization and notice.kind == "notice"
        and notice.published_revision is not None and not notice.withdrawn and notice.id != article.id) else None


def notice_ids(db, article):
    return list(db.scalars(select(m.ArticleNoticeLink.notice_id).where(
        m.ArticleNoticeLink.article_id == article.id).order_by(m.ArticleNoticeLink.notice_id)))


def require_current(db, article):
    link = db.get(m.WeatherArticleLink, article.id)
    if link:
        if link.organization != article.organization:
            reject("weather_source_unavailable")
        current_source(db, link)
    for notice_id in notice_ids(db, article):
        if not readable_notice(db, article, notice_id):
            reject("weather_notice_unavailable")


def links_view(db, article, published=False):
    link = db.get(m.WeatherArticleLink, article.id)
    weather = None
    if link and link.organization == article.organization:
        weather = json.loads(link.snapshot)
        try:
            current_source(db, link)
            weather.update(status="active", reason="")
        except DomainError as error:
            weather.update(status="review_required", reason=error.message)
    notices, ids = [], []
    for notice_id in notice_ids(db, article):
        notice = readable_notice(db, article, notice_id)
        if notice:
            version = db.get(m.ArticleRevision, (notice.id, notice.published_revision))
            notices.append({"id": notice.id, "title": version.title, "available": True, "reason": ""})
            ids.append(notice.id)
        else:
            notices.append({"id": None, "title": "关联固定宣导不可读", "available": False,
                "reason": "该宣导已撤回或不再属于当前可读范围"})
            if not published:
                ids.append(notice_id)
    return {"weather": weather, "notices": notices, "noticeIds": ids}


def generate_draft(db, identity, alert_id, revision):
    # Serialize duplicate clicks before reading either source or unique association.
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    alert = db.get(m.WeatherAlert, alert_id)
    if not alert or alert.organization != identity.organization:
        not_found()
    if alert.revision != revision:
        conflict()
    policy = db.get(m.WeatherSettings, identity.organization)
    credentials = db.get(m.WeatherCredentials, identity.organization)
    link = m.WeatherArticleLink(organization=identity.organization, alert_id=alert.id,
        alert_revision=revision, source_digest=alert.source_digest,
        location_revision=alert.location_revision or 0,
        settings_revision=policy.revision if policy else 0,
        credentials_revision=credentials.revision if credentials else 0)
    current_source(db, link)
    existing = db.scalar(select(m.WeatherArticleLink).where(m.WeatherArticleLink.organization == identity.organization,
        m.WeatherArticleLink.alert_id == alert.id, m.WeatherArticleLink.alert_revision == revision))
    if existing:
        return content.get_article(db, existing.article_id, identity.organization), False
    captured = db.get(m.WeatherLocation, identity.organization).alerts_checked_at
    snapshot = {"alertId": alert.id, "revision": revision, "source": alert.source, "title": alert.title,
        "description": alert.description, "category": alert.category, "region": alert.region,
        "validFrom": iso(alert.valid_from), "expiresAt": iso(alert.expires_at),
        "observedAt": iso(alert.observed_at), "capturedAt": iso(captured), "attributions": json.loads(alert.attributions)}
    paragraphs = [alert.description[:12000], "影响区域：" + alert.region,
        "来源：" + alert.source, "生效时间：" + iso(alert.valid_from), "失效时间：" + iso(alert.expires_at),
        "获取时间：" + iso(captured)] + snapshot["attributions"]
    html = "".join("<p>" + escape(value).replace("\n", "<br>") + "</p>" for value in paragraphs)
    html += "<h2>本单位提醒</h2><p>请管理员核对适用范围并补充提醒后发布。</p>"
    article = content.create(db, identity, s.ArticleInput(title=alert.title, summary=alert.description[:1000], content=html, kind="news"))
    link.article_id, link.snapshot, link.created_by, link.created_at = article.id, json.dumps(snapshot, ensure_ascii=False), identity.subject, now()
    db.add(link)
    record(db, identity, "weather.article_draft", article.id)
    db.flush()
    return article, True


def save_links(db, identity, article_id, data):
    article = content.get_article(db, article_id, identity.organization)
    content.check_version(article, data)
    if article.published_revision is not None or article.scheduled_at is not None:
        raise DomainError(409, "article_not_draft", "请先撤回或取消预约，再修改关联宣导")
    for notice_id in data.noticeIds:
        if not readable_notice(db, article, notice_id):
            reject("weather_notice_unavailable")
    changed = db.execute(update(m.Article).where(m.Article.id == article.id, m.Article.revision == data.revision,
        m.Article.publication_version == data.publicationVersion, m.Article.published_revision.is_(None),
        m.Article.scheduled_at.is_(None)).values(publication_version=data.publicationVersion + 1)).rowcount
    if not changed:
        conflict()
    db.execute(delete(m.ArticleNoticeLink).where(m.ArticleNoticeLink.article_id == article.id))
    db.add_all([m.ArticleNoticeLink(article_id=article.id, notice_id=value) for value in data.noticeIds])
    record(db, identity, "article.notices.update", article.id)
    db.flush()
    db.refresh(article)
    return article
